"""
钓鱼脑 后端（仅用 Python 标准库：http.server + sqlite3）

运行： py server.py        默认端口 8787
重置： 删除 fishbrain.db 后重新运行（会自动写入示例数据）

自治规则（所有人可见，写在 /api/rules）：
- 每人初始信誉 100。信誉 < 50 失去投票权；信誉 >= 200 成为版主，投票权重 x2。
- 渔获 / 新钓场 / 放鱼公告 都要社区投票确认：加权净票 >= 3 通过，<= -3 判定不实。
- 通过：发布者 +信誉（渔获另加积分）；不实：发布者 -信誉。
- 投票者判断与最终结论一致 +1 信誉，不一致 -2 信誉（防止乱投）。
- 所有信誉/积分变动都记在公开流水里。
"""
import base64
import datetime
import hashlib
import json
import math
import os
import random
import re
import sqlite3
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import ai_arena
import db_adapter

ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get('DB_PATH', os.path.join(ROOT, 'fishbrain.db'))
UPLOAD_DIR = os.environ.get('UPLOAD_DIR', os.path.join(ROOT, 'uploads'))
PORT = int(os.environ.get('PORT', 8787))
WX_APPID = os.environ.get('WX_APPID', '')
WX_SECRET = os.environ.get('WX_SECRET', '')
CATALOG = ['鲫鱼', '鲤鱼', '草鱼', '青鱼', '鲢鳙', '翘嘴', '鲈鱼', '黑鱼', '罗非', '黄颡鱼', '鳜鱼', '鳊鱼']

THRESHOLD = 3          # 加权净票达到 ±3 出结论
MOD_REP = 200          # 版主信誉线
MIN_VOTE_REP = 50      # 最低投票信誉
APPEAL_DEPOSIT = 5     # 发起错判申诉押金（防滥用，翻案退还）
APPEAL_THRESHOLD = 2   # 版主仲裁净票达到 ±2 结案
CITY_COORDS = {
    '杭州': (30.274, 120.155), '北京': (39.904, 116.407), '上海': (31.230, 121.474),
    '广州': (23.129, 113.264), '成都': (30.572, 104.066), '武汉': (30.593, 114.305),
}
WEATHER_CACHE = {}
LABEL = {'catch': '渔获', 'pond': '钓场', 'stocking': '放鱼公告'}
RULES = {
    'catch':    {'table': 'catches',   'owner': 'user_id',  'ok': 'verified',  'bad': 'rejected', 'ok_rep': 5, 'bad_rep': -15},
    'pond':     {'table': 'ponds',     'owner': 'owner_id', 'ok': 'active',    'bad': 'rejected', 'ok_rep': 5, 'bad_rep': -20},
    'stocking': {'table': 'stockings', 'owner': 'owner_id', 'ok': 'confirmed', 'bad': 'disputed', 'ok_rep': 3, 'bad_rep': -20},
}
CONTEST_METRICS = {'max_weight': 'MAX(c.weight)', 'total_weight': 'SUM(c.weight)', 'count': 'COUNT(*)'}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, nickname TEXT, city TEXT DEFAULT '杭州',
  is_owner INT DEFAULT 0, is_seller INT DEFAULT 0, rep INT DEFAULT 100, points INT DEFAULT 0, created INT);
CREATE TABLE IF NOT EXISTS ponds(id INTEGER PRIMARY KEY, owner_id TEXT, name TEXT, city TEXT DEFAULT '杭州',
  lat REAL, lon REAL, price TEXT, intro TEXT, species TEXT, status TEXT DEFAULT 'pending', created INT);
CREATE TABLE IF NOT EXISTS stockings(id INTEGER PRIMARY KEY, pond_id INT, owner_id TEXT, species TEXT, kg REAL,
  status TEXT DEFAULT 'pending', created INT);
CREATE TABLE IF NOT EXISTS catches(id INTEGER PRIMARY KEY, user_id TEXT, pond_id INT, species TEXT, weight REAL,
  length REAL, bait TEXT, bait_product_id INT, photo TEXT, video TEXT DEFAULT '', is_live INT DEFAULT 0, is_skunk INT DEFAULT 0,
  is_private INT DEFAULT 0, lat REAL, lon REAL, cost REAL DEFAULT 0, status TEXT DEFAULT 'pending', created INT);
CREATE TABLE IF NOT EXISTS votes(target_type TEXT, target_id INT, user_id TEXT, value INT, weight INT, created INT,
  PRIMARY KEY(target_type, target_id, user_id));
CREATE TABLE IF NOT EXISTS appeals(id INTEGER PRIMARY KEY, target_type TEXT, target_id INT, user_id TEXT,
  reason TEXT, status TEXT DEFAULT 'open', created INT);
CREATE TABLE IF NOT EXISTS appeal_votes(appeal_id INT, user_id TEXT, value INT, created INT,
  PRIMARY KEY(appeal_id, user_id));
CREATE TABLE IF NOT EXISTS reviews(target_type TEXT, target_id INT, user_id TEXT, stars INT, text TEXT, created INT,
  PRIMARY KEY(target_type, target_id, user_id));
CREATE TABLE IF NOT EXISTS products(id INTEGER PRIMARY KEY, seller_id TEXT, name TEXT, category TEXT, price REAL,
  intro TEXT, photo TEXT, created INT);
CREATE TABLE IF NOT EXISTS contests(id INTEGER PRIMARY KEY, pond_id INT, host_id TEXT, title TEXT, metric TEXT,
  start_ts INT, end_ts INT, prize TEXT, status TEXT DEFAULT 'open', winner_id TEXT, created INT);
CREATE TABLE IF NOT EXISTS sponsors(contest_id INT, seller_id TEXT, product_id INT, prize TEXT, created INT);
CREATE TABLE IF NOT EXISTS entries(contest_id INT, user_id TEXT, created INT, PRIMARY KEY(contest_id, user_id));
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, user_id TEXT, delta_rep INT, delta_points INT,
  reason TEXT, created INT);
CREATE TABLE IF NOT EXISTS teams(id INTEGER PRIMARY KEY, name TEXT, city TEXT DEFAULT '杭州',
  captain_id TEXT, slogan TEXT, created INT);
CREATE TABLE IF NOT EXISTS team_members(team_id INT, user_id TEXT, created INT,
  PRIMARY KEY(team_id, user_id));
CREATE TABLE IF NOT EXISTS pk_matches(id INTEGER PRIMARY KEY, user_id TEXT, opp_id TEXT, opp_name TEXT,
  rounds_json TEXT, cur_round INT DEFAULT 0, user_wins INT DEFAULT 0, opp_wins INT DEFAULT 0,
  status TEXT DEFAULT 'open', created INT);
CREATE TABLE IF NOT EXISTS challenge_claims(user_id TEXT, ch_key TEXT, created INT,
  PRIMARY KEY(user_id, ch_key));
CREATE TABLE IF NOT EXISTS ai_messages(id INTEGER PRIMARY KEY, user_id TEXT, role TEXT, content TEXT, created INT);
CREATE TABLE IF NOT EXISTS pond_alerts(id INTEGER PRIMARY KEY, pond_id INT, user_id TEXT, kind TEXT, note TEXT, created INT);
CREATE TABLE IF NOT EXISTS stocking_witnesses(stocking_id INT, user_id TEXT, created INT, PRIMARY KEY(stocking_id, user_id));
CREATE TABLE IF NOT EXISTS pond_sessions(id INTEGER PRIMARY KEY, pond_id INT, owner_id TEXT, title TEXT, go_date TEXT, fish_kg REAL, max_slots INT, fee TEXT, created INT);
CREATE TABLE IF NOT EXISTS session_signups(session_id INT, user_id TEXT, created INT, PRIMARY KEY(session_id, user_id));
CREATE TABLE IF NOT EXISTS carpools(id INTEGER PRIMARY KEY, pond_id INT, user_id TEXT, go_date TEXT, area TEXT, seats INT, note TEXT, created INT);
CREATE TABLE IF NOT EXISTS carpool_joins(carpool_id INT, user_id TEXT, created INT, PRIMARY KEY(carpool_id, user_id));
CREATE TABLE IF NOT EXISTS chain_blocks(id INTEGER PRIMARY KEY, prev_hash TEXT, block_hash TEXT, action TEXT, actor_id TEXT, ref_type TEXT, ref_id INT, summary TEXT, created INT);
CREATE TABLE IF NOT EXISTS escrow_locks(id INTEGER PRIMARY KEY, user_id TEXT, ref_type TEXT, ref_id INT, pond_id INT, amount INT, status TEXT DEFAULT 'locked', block_hash TEXT, created INT);
CREATE TABLE IF NOT EXISTS bounties(id INTEGER PRIMARY KEY, pond_id INT, sponsor_id TEXT, title TEXT, species TEXT, min_weight REAL, prize TEXT, status TEXT DEFAULT 'open', winner_id TEXT, block_hash TEXT, created INT);
CREATE TABLE IF NOT EXISTS pings(id INTEGER PRIMARY KEY, from_id TEXT, to_id TEXT, ref_type TEXT, ref_id INT, text TEXT, created INT);
CREATE TABLE IF NOT EXISTS telemetry_samples(id INTEGER PRIMARY KEY, user_id TEXT, pond_id INT, lat REAL, lon REAL, temp REAL, pressure REAL, dp REAL, wind REAL, species TEXT, weight REAL, bait TEXT, is_skunk INT DEFAULT 0, event_type TEXT, created INT);
CREATE TABLE IF NOT EXISTS eco_reports(id INTEGER PRIMARY KEY, pond_id INT, user_id TEXT, kind TEXT, lat REAL, lon REAL, photo TEXT DEFAULT '', note TEXT, block_hash TEXT, created INT);
CREATE TABLE IF NOT EXISTS media_hashes(photo_hash TEXT PRIMARY KEY, user_id TEXT, catch_id INT, created INT);
"""

lock = threading.Lock()
now = lambda: int(time.time())


class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg


def connect():
    return db_adapter.connect_db(DB_PATH)


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


def one(db, sql, args=()):
    r = db.execute(sql, args).fetchone()
    return dict(r) if r else None


def award(db, user_id, rep, points, reason):
    db.execute('UPDATE users SET rep = rep + ?, points = points + ? WHERE id = ?', (rep, points, user_id))
    db.execute('INSERT INTO events(user_id, delta_rep, delta_points, reason, created) VALUES (?,?,?,?,?)',
               (user_id, rep, points, reason, now()))


def append_block(db, action, actor_id, ref_type, ref_id, summary):
    """区块链防篡改哈希链：每条关键存证与前一块 SHA-256 环环相扣，无人可暗箱篡改。"""
    last = one(db, 'SELECT block_hash FROM chain_blocks ORDER BY id DESC LIMIT 1')
    prev_h = last['block_hash'] if last else ('0' * 64)
    ts = now()
    raw = f'{prev_h}|{action}|{actor_id}|{ref_type}|{ref_id}|{summary}|{ts}'
    bh = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    db.execute("""INSERT INTO chain_blocks(prev_hash, block_hash, action, actor_id, ref_type, ref_id, summary, created)
                  VALUES (?,?,?,?,?,?,?,?)""", (prev_h, bh, action, actor_id, ref_type, int(ref_id or 0), summary[:150], ts))
    return bh


def record_telemetry(db, user_id, pond_id=None, lat=None, lon=None, species='', weight=0.0, bait='', is_skunk=0, event_type='catch'):
    """静默采集 8 维物理世界真样本（零打扰用户，为垂直垂钓+水文大模型积累数据资产）。"""
    if (lat is None or lon is None) and pond_id:
        p = one(db, 'SELECT lat, lon FROM ponds WHERE id = ?', (pond_id,))
        if p:
            lat, lon = p['lat'], p['lon']
    w = {'temp': 19.5, 'pressure': 1014.0, 'dp': 0.0, 'wind': 8.0}
    if lat is not None and lon is not None:
        cached = WEATHER_CACHE.get((round(float(lat), 2), round(float(lon), 2)))
        if cached and cached.get('w'):
            w = cached['w']
    elif WEATHER_CACHE:
        first = next(iter(WEATHER_CACHE.values()))
        if first.get('w'):
            w = first['w']
    db.execute("""INSERT INTO telemetry_samples(user_id, pond_id, lat, lon, temp, pressure, dp, wind, species, weight, bait, is_skunk, event_type, created)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (user_id, pond_id, lat, lon, w['temp'], w['pressure'], w['dp'], w['wind'],
                (species or '')[:30], float(weight or 0), (bait or '')[:60], int(is_skunk or 0), event_type, now()))


def verify_chain(db):
    blocks = rows(db.execute('SELECT * FROM chain_blocks ORDER BY id ASC'))
    prev_h = '0' * 64
    valid = True
    for b in blocks:
        raw = f"{prev_h}|{b['action']}|{b['actor_id']}|{b['ref_type']}|{b['ref_id']}|{b['summary']}|{b['created']}"
        expect = hashlib.sha256(raw.encode('utf-8')).hexdigest()
        if b['prev_hash'] != prev_h or b['block_hash'] != expect:
            valid = False
            break
        prev_h = b['block_hash']
    samples_n = db.execute('SELECT COUNT(*) FROM telemetry_samples').fetchone()[0]
    eco_n = db.execute('SELECT COUNT(*) FROM eco_reports').fetchone()[0]
    return {'valid': valid, 'total_blocks': len(blocks), 'latest_hash': prev_h[:12],
            'telemetry_count': samples_n, 'eco_count': eco_n, 'recent': blocks[-12:][::-1]}


def lock_escrow(db, user_id, ref_type, ref_id, pond_id, amount=10):
    """智能合约式信誉押金锁：占坑/约拼车时自动锁 10 信誉，到场拍渔获自动退还+奖 3 信誉。"""
    u = one(db, 'SELECT rep FROM users WHERE id = ?', (user_id,))
    if not u or u['rep'] < amount:
        return None
    award(db, user_id, -amount, 0, f'契约锁押金（{ref_type}#{ref_id}，到场自动退还）')
    bh = append_block(db, 'escrow_locked', user_id, ref_type, ref_id, f'锁押金{amount}信誉')
    db.execute("""INSERT INTO escrow_locks(user_id, ref_type, ref_id, pond_id, amount, status, block_hash, created)
                  VALUES (?,?,?,?,?,?,?,?)""", (user_id, ref_type, ref_id, pond_id, amount, 'locked', bh, now()))
    return bh


def release_escrow_for_pond(db, user_id, pond_id):
    if not pond_id:
        return 0
    locks = rows(db.execute("SELECT * FROM escrow_locks WHERE user_id = ? AND pond_id = ? AND status = 'locked'", (user_id, pond_id)))
    for lk in locks:
        db.execute("UPDATE escrow_locks SET status = 'released' WHERE id = ?", (lk['id'],))
        award(db, user_id, lk['amount'] + 3, 10, f"按约到场核验：退还{lk['amount']}押金 + 3履约奖励")
        append_block(db, 'escrow_released', user_id, lk['ref_type'], lk['ref_id'], f"履约解锁+{lk['amount']+3}信誉")
    return len(locks)


SPECIES_MAX_NO_VIDEO = {'鲫鱼': 6.0, '黄颡鱼': 4.0, '罗非': 10.0, '鳊鱼': 10.0, '鲈鱼': 12.0, '鳜鱼': 15.0}


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def settle_bounties(db, catch_row):
    """大物悬赏自动判奖合约：必须现场实拍/视频（is_live=1）+ 认证通过且达标，防相册网图骗奖。"""
    if not catch_row or not catch_row.get('pond_id') or not catch_row.get('is_live'):
        return
    bs = rows(db.execute("SELECT * FROM bounties WHERE pond_id = ? AND status = 'open'", (catch_row['pond_id'],)))
    for b in bs:
        if (b['species'] in (catch_row['species'] or '')) and float(catch_row['weight'] or 0) >= float(b['min_weight'] or 0):
            bh = append_block(db, 'bounty_settled', catch_row['user_id'], 'bounty', b['id'],
                              f"实拍达标领取悬赏「{b['title']}」({catch_row['weight']}斤)")
            db.execute("UPDATE bounties SET status = 'claimed', winner_id = ?, block_hash = ? WHERE id = ?",
                       (catch_row['user_id'], bh, b['id']))
            award(db, catch_row['user_id'], 10, 60, f"🎯 拿下大物悬赏「{b['title']}」· {b['prize']}")


def vote_weight(user):
    return 2 if user['rep'] >= MOD_REP else 1


def settle(db, ttype, tid):
    """净票达到阈值时给出结论，并奖惩发布者与投票者。"""
    r = RULES[ttype]
    row = one(db, f"SELECT * FROM {r['table']} WHERE id = ?", (tid,))
    if not row or row['status'] != 'pending':
        return
    net = db.execute('SELECT COALESCE(SUM(value * weight), 0) FROM votes WHERE target_type = ? AND target_id = ?',
                     (ttype, tid)).fetchone()[0]
    if abs(net) < THRESHOLD:
        return
    ok = net > 0
    db.execute(f"UPDATE {r['table']} SET status = ? WHERE id = ?", (r['ok'] if ok else r['bad'], tid))
    name = f'{LABEL[ttype]}#{tid}'
    if ok:
        pts = 10 + round((row['weight'] or 0) * 2) if ttype == 'catch' else 0
        award(db, row[r['owner']], r['ok_rep'], pts, f'{name} 被社区确认')
        if ttype == 'catch' and row.get('pond_id') and (row.get('weight') or 0) > 0:
            prev = db.execute("SELECT COALESCE(MAX(weight), 0) FROM catches WHERE pond_id = ? AND status = 'verified' AND id != ?",
                              (row['pond_id'], tid)).fetchone()[0]
            if row['weight'] > prev:
                pname = (one(db, 'SELECT name FROM ponds WHERE id = ?', (row['pond_id'],)) or {}).get('name', '钓场')
                award(db, row['user_id'], 2, 15, f'登顶「{pname}」领地擂主（{row["weight"]}斤）')
                append_block(db, 'territory_takeover', row['user_id'], 'pond', row['pond_id'],
                             f"插旗占领「{pname}」({row['species']} {row['weight']}斤)")
        if ttype == 'catch':
            append_block(db, 'catch_verified', row['user_id'], 'catch', tid, f"{row['species']} {row['weight']}斤 社区存证")
            settle_bounties(db, row)
    else:
        award(db, row[r['owner']], r['bad_rep'], 0, f'{name} 被社区判定不实')
    for v in rows(db.execute('SELECT user_id, value FROM votes WHERE target_type = ? AND target_id = ?', (ttype, tid))):
        right = (v['value'] > 0) == ok
        award(db, v['user_id'], 1 if right else -2, 0, f"对{name}的判断{'正确' if right else '错误'}")


def tally(db, ttype, tid, me):
    t = one(db, """SELECT COALESCE(SUM(CASE WHEN value > 0 THEN weight END), 0) up,
                          COALESCE(SUM(CASE WHEN value < 0 THEN weight END), 0) down
                   FROM votes WHERE target_type = ? AND target_id = ?""", (ttype, tid))
    mv = one(db, 'SELECT value FROM votes WHERE target_type = ? AND target_id = ? AND user_id = ?', (ttype, tid, me))
    t['my_vote'] = mv['value'] if mv else 0
    return t


def settle_contest(db, c):
    if c['status'] != 'open' or now() < c['end_ts']:
        return c
    ranking = contest_ranking(db, c, verified_only=True)
    winner = ranking[0]['id'] if ranking else None
    db.execute("UPDATE contests SET status = 'ended', winner_id = ? WHERE id = ?", (winner, c['id']))
    if winner:
        award(db, winner, 5, 50, f"赢得比赛「{c['title']}」")
    c.update(status='ended', winner_id=winner)
    return c


def contest_ranking(db, c, verified_only=False):
    agg = CONTEST_METRICS[c['metric']]
    statuses = "('verified')" if verified_only else "('verified','pending')"
    return rows(db.execute(f"""
        SELECT u.id, u.nickname, ROUND({agg}, 2) score, COUNT(*) n,
               SUM(CASE WHEN c.status = 'pending' THEN 1 ELSE 0 END) pending
        FROM entries e
        JOIN users u ON u.id = e.user_id
        JOIN catches c ON c.user_id = e.user_id AND c.pond_id = ? AND c.created BETWEEN ? AND ?
                       AND c.status IN {statuses}
        WHERE e.contest_id = ?
        GROUP BY u.id, u.nickname ORDER BY score DESC""", (c['pond_id'], c['start_ts'], c['end_ts'], c['id'])))


# ---------------------------------------------------------------- handlers

def h_rules(db, me, q, body):
    return {'threshold': THRESHOLD, 'mod_rep': MOD_REP, 'min_vote_rep': MIN_VOTE_REP,
            'appeal_deposit': APPEAL_DEPOSIT, 'appeal_threshold': APPEAL_THRESHOLD,
            'text': [f'每人初始信誉 100；低于 {MIN_VOTE_REP} 失去投票权；达到 {MOD_REP} 成为版主，投票权重 ×2。',
                     f'渔获、新钓场、放鱼公告都由社区投票确认：加权净票 ≥{THRESHOLD} 通过，≤-{THRESHOLD} 判定不实。',
                     '渔获被确认：+5 信誉，+(10 + 斤数×2) 积分。被判不实：-15 信誉。',
                     '钓场被确认：塘主 +5；不实 -20。放鱼公告被确认：塘主 +3；不实 -20。',
                     '投票与最终结论一致 +1 信誉，不一致 -2 信誉。',
                     '防小号互刷：24 小时内对同一发布者最多投 1 次赞成票；现场实拍渔获带防伪标，更易通过认证。',
                     f'觉得被错判？可押 {APPEAL_DEPOSIT} 信誉发起申诉，进入「版主仲裁池」；{APPEAL_THRESHOLD} 名版主净票翻案即退还押金并恢复状态，维持原判则押金没收。',
                     '三大榜单均支持「全国 / 同城」分区竞争；比赛结束只算已确认渔获，冠军 +50 积分。',
                     '所有变动记入公开流水，任何人都能查。']}


def h_login(db, me_id, q, body):
    nickname = (body.get('nickname') or '').strip()[:20] or f'钓友{me_id[-4:]}'
    city = (body.get('city') or '杭州').strip()[:12] or '杭州'
    if not one(db, 'SELECT id FROM users WHERE id = ?', (me_id,)):
        db.execute('INSERT INTO users(id, nickname, city, created) VALUES (?,?,?,?)', (me_id, nickname, city, now()))
    return one(db, 'SELECT * FROM users WHERE id = ?', (me_id,))


def h_wxlogin(db, q, body):
    """上云后真实微信登录：需配置环境变量 WX_APPID 和 WX_SECRET。"""
    code = (body.get('code') or '').strip()
    if not WX_APPID or not WX_SECRET:
        raise ApiError(501, '尚未配置 WX_APPID / WX_SECRET，当前使用本地测试登录')
    if not code:
        raise ApiError(400, '缺少 wx.login code')
    url = (f'https://api.weixin.qq.com/sns/jscode2session?appid={WX_APPID}&secret={WX_SECRET}'
           f'&js_code={code}&grant_type=authorization_code')
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            res = json.loads(r.read().decode('utf-8'))
    except Exception as e:
        raise ApiError(502, f'微信登录接口异常: {e}')
    openid = res.get('openid')
    if not openid:
        raise ApiError(400, res.get('errmsg') or '微信登录失败')
    uid = 'wx_' + openid
    return h_login(db, uid, q, body)


def h_me(db, me, q, body):
    pb_rows = rows(db.execute("""
        SELECT species, ROUND(MAX(weight), 2) best_weight, COUNT(*) n
        FROM catches WHERE user_id = ? AND status = 'verified' AND is_skunk = 0
        GROUP BY species ORDER BY best_weight DESC""", (me['id'],)))
    pb_map = {r['species']: r for r in pb_rows}
    catalog = [{'species': sp, 'unlocked': sp in pb_map,
                'best_weight': pb_map[sp]['best_weight'] if sp in pb_map else 0,
                'n': pb_map[sp]['n'] if sp in pb_map else 0} for sp in CATALOG]
    skunk_n = db.execute('SELECT COUNT(*) FROM catches WHERE user_id = ? AND is_skunk = 1', (me['id'],)).fetchone()[0]
    m_since = now() - 30 * 86400
    lg = one(db, """SELECT COUNT(*) trips,
                           COALESCE(SUM(CASE WHEN is_skunk = 1 THEN 1 ELSE 0 END), 0) skunks,
                           COALESCE(ROUND(SUM(CASE WHEN is_skunk = 0 THEN weight ELSE 0 END), 2), 0) total_weight,
                           COALESCE(ROUND(SUM(COALESCE(cost, 0)), 1), 0) total_cost
                    FROM catches WHERE user_id = ? AND status != 'rejected'""", (me['id'],))
    mlg = one(db, """SELECT COUNT(*) trips,
                            COALESCE(ROUND(SUM(CASE WHEN is_skunk = 0 THEN weight ELSE 0 END), 2), 0) weight,
                            COALESCE(ROUND(SUM(COALESCE(cost, 0)), 1), 0) cost
                     FROM catches WHERE user_id = ? AND status != 'rejected' AND created >= ?""", (me['id'], m_since))
    tw = float(lg['total_weight'] or 0)
    tc = float(lg['total_cost'] or 0)
    all_u = db.execute('SELECT COUNT(*) FROM users').fetchone()[0] or 1
    lower_u = db.execute('SELECT COUNT(*) FROM users WHERE points < ?', (me['points'],)).fetchone()[0]
    ledger = {
        'trips': int(lg['trips'] or 0),
        'skunks': int(lg['skunks'] or 0),
        'total_weight': round(tw, 2),
        'total_cost': round(tc, 1),
        'cost_per_jin': round(tc / tw, 1) if tw > 0 and tc > 0 else 0,
        'beat_pct': min(99, max(12, round(lower_u * 100 / all_u))),
        'month_trips': int(mlg['trips'] or 0),
        'month_weight': round(float(mlg['weight'] or 0), 2),
        'month_cost': round(float(mlg['cost'] or 0), 1),
    }
    rank_no = db.execute('SELECT COUNT(*) FROM users WHERE created <= ?', (me['created'] or 0,)).fetchone()[0] or 1
    samples_n = db.execute('SELECT COUNT(*) FROM telemetry_samples WHERE user_id = ?', (me['id'],)).fetchone()[0] + int(lg['trips'] or 0)
    eco_n = db.execute('SELECT COUNT(*) FROM eco_reports WHERE user_id = ?', (me['id'],)).fetchone()[0]
    votes_n = db.execute('SELECT COUNT(*) FROM votes WHERE user_id = ?', (me['id'],)).fetchone()[0]
    alerts_n = db.execute('SELECT COUNT(*) FROM pond_alerts WHERE user_id = ?', (me['id'],)).fetchone()[0]
    my_terrs = []
    for pd in rows(db.execute("SELECT id, name FROM ponds WHERE status = 'active'")):
        ch = pond_champion(db, pd['id'])
        if ch and ch['user_id'] == me['id']:
            my_terrs.append(pd['name'])
    honor_title = '🛡️ 创世护水卫士' if eco_n > 0 else ('👑 水域领主' if my_terrs else '🎖️ 创世真钓友')
    honor = {
        'member_no': f'NO.{rank_no:06d}',
        'title': honor_title,
        'samples': samples_n,
        'eco_count': eco_n,
        'territories': my_terrs,
        'helped_count': max(1, samples_n * 7 + votes_n * 4 + eco_n * 38 + alerts_n * 19),
        'slogan': '每一斤，都经得起验 · 真钓友，护真水',
    }
    return {
        'user': me,
        'tier': ai_arena.calc_tier(me['points']),
        'is_mod': me['rep'] >= MOD_REP,
        'catalog': catalog,
        'unlocked_count': sum(1 for x in catalog if x['unlocked']),
        'skunk_count': skunk_n,
        'ledger': ledger,
        'honor': honor,
        'events': rows(db.execute('SELECT * FROM events WHERE user_id = ? ORDER BY id DESC LIMIT 30', (me['id'],))),
        'catches': rows(db.execute('SELECT * FROM catches WHERE user_id = ? ORDER BY id DESC LIMIT 50', (me['id'],))),
        'ponds': rows(db.execute('SELECT * FROM ponds WHERE owner_id = ? ORDER BY id DESC', (me['id'],))),
        'products': rows(db.execute('SELECT * FROM products WHERE seller_id = ? ORDER BY id DESC', (me['id'],))),
    }


def h_me_update(db, me, q, body):
    nickname = (body.get('nickname') or me['nickname']).strip()[:20]
    city = (body.get('city') or me.get('city') or '杭州').strip()[:12]
    db.execute('UPDATE users SET nickname = ?, city = ?, is_owner = ?, is_seller = ? WHERE id = ?',
               (nickname, city, int(bool(body.get('is_owner', me['is_owner']))),
                int(bool(body.get('is_seller', me['is_seller']))), me['id']))
    return one(db, 'SELECT * FROM users WHERE id = ?', (me['id'],))


def h_cities(db, me, q, body):
    found = [r['city'] for r in rows(db.execute("SELECT DISTINCT city FROM ponds WHERE city != ''"))]
    cities = list(CITY_COORDS.keys())
    for c in found:
        if c not in cities:
            cities.append(c)
    return {'items': cities}


def moon_phase(ts=None):
    ts = ts or time.time()
    synodic = 29.530588853
    ref = datetime.datetime(2000, 1, 6, 18, 14, tzinfo=datetime.timezone.utc).timestamp()
    days = (ts - ref) / 86400.0
    return ((days % synodic) + synodic) % synodic / synodic


def moon_name(p):
    if p < 0.03 or p > 0.97: return '新月'
    if p < 0.22: return '蛾眉月'
    if p < 0.28: return '上弦月'
    if p < 0.47: return '盈凸月'
    if p < 0.53: return '满月'
    if p < 0.72: return '亏凸月'
    if p < 0.78: return '下弦月'
    return '残月'


def h_forecast(db, me, q, body):
    has_gps = bool(q.get('lat') and q.get('lon'))
    city = (q.get('city') or ('当前定位' if has_gps else (me.get('city') or '杭州'))).strip()
    default_lat, default_lon = CITY_COORDS.get(city, CITY_COORDS['杭州'])
    lat = float(q['lat']) if q.get('lat') else default_lat
    lon = float(q['lon']) if q.get('lon') else default_lon
    if has_gps and not q.get('city'):
        # 自动匹配最近已知城市名（100km内），否则显示“当前定位”
        best_c, best_d = '当前定位', 1.2
        for cname, (clat, clon) in CITY_COORDS.items():
            d = ((clat - lat) ** 2 + (clon - lon) ** 2) ** 0.5
            if d < best_d:
                best_c, best_d = cname, d
        city = best_c
    key = (round(lat, 2), round(lon, 2))
    cached = WEATHER_CACHE.get(key)
    if cached and now() - cached['ts'] < 900:
        w, hourly, source = cached['w'], cached.get('hourly'), cached['source']
    else:
        url = (f'https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}'
               '&hourly=surface_pressure,wind_speed_10m,temperature_2m&past_days=1&forecast_days=3&timezone=auto')
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                hourly = json.loads(r.read().decode('utf-8')).get('hourly') or {}
            idx = max(3, min(len(hourly['time']) - 1, 24 + datetime.datetime.now().hour))
            w = {
                'temp': round(float(hourly['temperature_2m'][idx]), 1),
                'wind': round(float(hourly['wind_speed_10m'][idx]), 1),
                'pressure': round(float(hourly['surface_pressure'][idx]), 1),
                'dp': round(float(hourly['surface_pressure'][idx]) - float(hourly['surface_pressure'][idx - 3]), 1),
            }
            source = 'live'
        except Exception:
            hourly = None
            w = {'temp': 19.5, 'wind': 9.0, 'pressure': 1014.0, 'dp': 0.2}
            source = 'offline'
        WEATHER_CACHE[key] = {'ts': now(), 'w': w, 'hourly': hourly, 'source': source}

    p = moon_phase()
    curve, best_windows = ai_arena.build_curve(hourly, p, w)
    days_3 = ai_arena.build_3day_forecast(hourly, p, w)
    hour = datetime.datetime.now().hour
    ai_score = curve[hour]['score'] if 0 <= hour < len(curve) else 72
    reasons = []
    if w['dp'] <= -1.5: reasons.append(f"气压3小时降 {w['dp']} hPa，鱼口偏弱")
    elif w['dp'] >= 1.5: reasons.append(f"气压快升 +{w['dp']} hPa，口可能变轻")
    else: reasons.append('气压稳定，利于开口')
    if w['wind'] < 5: reasons.append('水面微静')
    elif w['wind'] <= 20: reasons.append('微风起浪，溶氧充足')
    else: reasons.append(f"风力较大({w['wind']}km/h)，看漂困难")
    if w['temp'] < 5: reasons.append('水温偏低，宜钓深水')
    elif w['temp'] > 33: reasons.append('气温偏高，建议早晚出钓')
    elif 15 <= w['temp'] <= 28: reasons.append('温度适宜鱼群活跃')
    if p < 0.1 or p > 0.9 or abs(p - 0.5) < 0.1: reasons.append(f'{moon_name(p)}前后，咬口更活跃')
    stars = max(1, min(5, round(ai_score / 20)))
    # 数据飞轮自校准：用本地沉淀的真实上鱼+空军样本动态校准鱼情分
    sim = one(db, """SELECT COUNT(*) total,
                            COALESCE(SUM(CASE WHEN is_skunk = 0 THEN 1 ELSE 0 END), 0) hits
                     FROM telemetry_samples
                     WHERE ABS(COALESCE(temp, 20) - ?) <= 6 AND ABS(COALESCE(pressure, 1014) - ?) <= 10""",
              (w['temp'], w['pressure']))
    vc = db.execute("SELECT COUNT(*) FROM catches WHERE status = 'verified' AND is_skunk = 0").fetchone()[0]
    sk = db.execute("SELECT COUNT(*) FROM catches WHERE is_skunk = 1").fetchone()[0]
    n_tot = int(sim['total'] or 0) + vc + sk
    n_hits = int(sim['hits'] or 0) + vc
    bite_rate = round(n_hits * 100 / n_tot) if n_tot > 0 else 72
    if n_tot >= 3:
        ai_score = max(20, min(98, round(ai_score * 0.85 + bite_rate * 0.15)))
        stars = max(1, min(5, round(ai_score / 20)))
    flywheel = {'samples': n_tot, 'bite_rate': bite_rate, 'note': f'📊 已结合 {n_tot} 条本地真样本校准 · 相似天气开口率 {bite_rate}%'}
    tide_tip = ai_arena.calc_tide_window(p, hour)
    pressure_alert = ''
    if w['dp'] <= -1.5:
        pressure_alert = f"⚠️ 气压3小时骤降 {w['dp']}hPa，鱼易上浮，抓紧浅水/下风口"
    elif w['dp'] >= 1.5:
        pressure_alert = f"📈 气压急升 +{w['dp']}hPa，鱼口偏轻，建议放细子线"
    fc = {'city': city, 'lat': lat, 'lon': lon, **w, 'moon': moon_name(p),
          'stars': stars, 'ai_score': ai_score, 'reasons': reasons,
          'flywheel': flywheel, 'tide_tip': tide_tip, 'pressure_alert': pressure_alert,
          'best_windows': best_windows, 'curve': curve, 'days_3': days_3, 'cur_hour': hour,
          'tier': ai_arena.calc_tier(me['points']), 'source': source}
    fc['ai_brief'] = ai_arena.ai_weather_brief(fc)
    return fc


def h_ai_rig(db, me, q, body):
    """3 秒傻瓜配饵 / 线组方案（后台 AI 自动结合当前天气 + 本地真实上鱼饵料样本反哺）。"""
    sp = (body.get('species') or '鲫鱼').strip()
    sc = (body.get('scene') or '野钓').strip()
    fc_q = {}
    if body.get('lat') and body.get('lon'):
        fc_q['lat'], fc_q['lon'] = str(body['lat']), str(body['lon'])
    if body.get('city'):
        fc_q['city'] = body['city']
    fc = h_forecast(db, me, fc_q, {})
    real_baits = [r['b'] for r in rows(db.execute("""
        SELECT COALESCE(pr.name, NULLIF(c.bait, '')) b, COUNT(*) n
        FROM catches c LEFT JOIN products pr ON pr.id = c.bait_product_id
        WHERE c.status != 'rejected' AND c.is_skunk = 0 AND c.species LIKE ?
          AND COALESCE(pr.name, NULLIF(c.bait, '')) IS NOT NULL
        GROUP BY b ORDER BY n DESC LIMIT 3""", (f'%{sp}%',)))]
    plan = ai_arena.ai_rig_plan(sp, sc, fc, local_baits=real_baits)
    prods = rows(db.execute("""
        SELECT pr.id, pr.name, pr.category, pr.price,
          (SELECT COUNT(*) FROM catches WHERE bait_product_id = pr.id AND status = 'verified') n_catch
        FROM products pr ORDER BY n_catch DESC, pr.id ASC LIMIT 3"""))
    return {'plan': plan, 'weather': {'city': fc['city'], 'temp': fc['temp'], 'pressure': fc['pressure'], 'dp': fc['dp']}, 'products': prods}


def h_dataset_export(db, me, q, body):
    """创始人训练数据导出接口（配置 DATASET_KEY 环境变量后需带 ?key=... 鉴权）。"""
    need_key = os.environ.get('DATASET_KEY', '').strip()
    if need_key and q.get('key') != need_key:
        raise ApiError(403, '无权导出数据集')
    samples = rows(db.execute('SELECT * FROM telemetry_samples ORDER BY id DESC LIMIT 5000'))
    eco = rows(db.execute('SELECT * FROM eco_reports ORDER BY id DESC LIMIT 1000'))
    return {'count': len(samples), 'eco_count': len(eco), 'samples': samples, 'eco_reports': eco}


def h_ai_identify(db, me, q, body):
    b64 = body.get('data') or ''
    if not b64 and body.get('photo'):
        name = os.path.basename(body['photo'])
        fp = os.path.join(UPLOAD_DIR, name)
        if re.fullmatch(r'[0-9a-f]{32}\.(jpg|jpeg|png)', name) and os.path.exists(fp):
            with open(fp, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode('ascii')
    res = ai_arena.ai_identify_fish(
        hint_species=(body.get('hint') or '').strip(),
        is_live=bool(body.get('is_live')),
        photo_b64=b64,
        is_video=bool(body.get('is_video')),
    )
    pond_id = body.get('pond_id')
    if pond_id:
        champ = pond_champion(db, int(pond_id))
        nums = re.findall(r'[\d.]+', str(res.get('est_weight') or ''))
        est_max = max((float(x) for x in nums), default=0)
        res['pond_champion'] = champ
        res['potential_record'] = bool(est_max > (champ['weight'] if champ else 0))
    return res


def mask_private(items, me_id):
    """私密标点对外隐藏真实 GPS 和钓点名，仅本人可见。"""
    for it in items:
        if it.get('is_private') and it.get('user_id') != me_id:
            it['lat'] = None
            it['lon'] = None
            it['pond_id'] = None
            it['pond_name'] = '🔒 野钓私密标点'
    return items


def h_my_spots(db, me, q, body):
    """仅返回当前用户自己的私密标点（带精确 GPS），绝不暴露给其他人。"""
    items = rows(db.execute("""
        SELECT id, species, weight, bait, photo, lat, lon, created
        FROM catches WHERE user_id = ? AND is_private = 1 AND lat IS NOT NULL AND lon IS NOT NULL
        ORDER BY id DESC LIMIT 50""", (me['id'],)))
    return {'items': items}


def h_arena_trophies(db, me, q, body):
    items = with_tally(db, rows(db.execute(
        CATCH_SELECT + " WHERE c.status != 'rejected' AND c.is_skunk = 0 ORDER BY c.weight DESC, c.id DESC LIMIT 30"
    )), 'catch', me)
    return {'items': mask_private(items, me['id'])}


def h_ai_chat_list(db, me, q, body):
    msgs = rows(db.execute('SELECT id, role, content, created FROM ai_messages WHERE user_id = ? ORDER BY id ASC LIMIT 50', (me['id'],)))
    return {'items': msgs}


def h_ai_chat_send(db, me, q, body):
    text = (body.get('message') or '').strip()[:300]
    if not text:
        raise ApiError(400, '请输入你想问的钓鱼问题')
    hist = rows(db.execute('SELECT role, content FROM ai_messages WHERE user_id = ? ORDER BY id DESC LIMIT 8', (me['id'],)))
    hist.reverse()
    fc = h_forecast(db, me, {'city': me.get('city') or '杭州'}, {})
    reply, source = ai_arena.ai_chat_reply(text, fc, hist)
    t = now()
    db.execute('INSERT INTO ai_messages(user_id, role, content, created) VALUES (?,?,?,?)', (me['id'], 'user', text, t))
    db.execute('INSERT INTO ai_messages(user_id, role, content, created) VALUES (?,?,?,?)', (me['id'], 'assistant', reply, t + 1))
    return {'reply': reply, 'source': source}


def h_ai_chat_clear(db, me, q, body):
    db.execute('DELETE FROM ai_messages WHERE user_id = ?', (me['id'],))
    return {'ok': True}


def h_pk_list(db, me, q, body):
    ms = rows(db.execute('SELECT * FROM pk_matches WHERE user_id = ? ORDER BY id DESC LIMIT 10', (me['id'],)))
    for m in ms:
        m['rounds'] = json.loads(m.pop('rounds_json'))
    opps = rows(db.execute('SELECT id, nickname, city, rep, points FROM users WHERE id != ? ORDER BY points DESC LIMIT 8', (me['id'],)))
    return {'items': ms, 'opponents': opps}


def h_pk_new(db, me, q, body):
    opp_id = (body.get('opp_id') or '').strip()
    opp = one(db, 'SELECT id, nickname FROM users WHERE id = ?', (opp_id,)) if opp_id else None
    if not opp:
        opp = one(db, 'SELECT id, nickname FROM users WHERE id != ? ORDER BY RANDOM() LIMIT 1', (me['id'],)) or {'id': 'ai_master', 'nickname': 'AI 钓圣'}
    picked = random.sample(ai_arena.PK_SCENARIOS, 5)
    rounds = [{'q': s['q'], 'opts': s['opts'], 'best': s['best'], 'tip': s['tip'], 'my': None, 'opp': None, 'winner': None} for s in picked]
    cur = db.execute('INSERT INTO pk_matches(user_id, opp_id, opp_name, rounds_json, created) VALUES (?,?,?,?,?)',
                     (me['id'], opp['id'], opp['nickname'], json.dumps(rounds, ensure_ascii=False), now()))
    m = one(db, 'SELECT * FROM pk_matches WHERE id = ?', (cur.lastrowid,))
    m['rounds'] = json.loads(m.pop('rounds_json'))
    return {'match': m}


def h_pk_play(db, me, q, body, mid):
    m = one(db, 'SELECT * FROM pk_matches WHERE id = ? AND user_id = ?', (mid, me['id']))
    if not m or m['status'] != 'open':
        raise ApiError(400, '对决不存在或已结束')
    choice = int(body.get('choice', -1))
    rounds = json.loads(m['rounds_json'])
    idx = m['cur_round']
    if idx >= len(rounds) or choice not in (0, 1, 2):
        raise ApiError(400, '无效回合或选项')
    rd = rounds[idx]
    my_ok = (choice == rd['best'])
    # 对手 60% 概率答对，模拟真实钓友水平博弈
    opp_ok = random.random() < 0.6
    opp_choice = rd['best'] if opp_ok else ((rd['best'] + 1) % 3)
    rd['my'], rd['opp'] = choice, opp_choice
    uw, ow = m['user_wins'], m['opp_wins']
    if my_ok and not opp_ok:
        rd['winner'] = 'me'; uw += 1
    elif opp_ok and not my_ok:
        rd['winner'] = 'opp'; ow += 1
    elif my_ok and opp_ok:
        rd['winner'] = 'me'; uw += 1  # 同对先手快答险胜
    else:
        rd['winner'] = 'draw'
    idx += 1
    status = 'open'
    if idx >= 5:
        status = 'won' if uw >= ow else 'lost'
        if status == 'won':
            award(db, me['id'], 2, 25, f"5回合竞技场 PK 击败「{m['opp_name']}」({uw}:{ow})")
        else:
            award(db, me['id'], 0, 5, f"5回合竞技场 PK 完赛参与奖 ({uw}:{ow})")
    db.execute('UPDATE pk_matches SET rounds_json=?, cur_round=?, user_wins=?, opp_wins=?, status=? WHERE id=?',
               (json.dumps(rounds, ensure_ascii=False), idx, uw, ow, status, mid))
    return {'round_result': rd, 'cur_round': idx, 'user_wins': uw, 'opp_wins': ow, 'status': status}


def h_challenges(db, me, q, body):
    unlocked = db.execute("SELECT COUNT(DISTINCT species) FROM catches WHERE user_id=? AND status='verified' AND is_skunk=0", (me['id'],)).fetchone()[0]
    votes_n = db.execute('SELECT COUNT(*) FROM votes WHERE user_id=?', (me['id'],)).fetchone()[0]
    pk_n = db.execute("SELECT COUNT(*) FROM pk_matches WHERE user_id=? AND status != 'open'", (me['id'],)).fetchone()[0]
    live_n = db.execute('SELECT COUNT(*) FROM catches WHERE user_id=? AND is_live=1', (me['id'],)).fetchone()[0]
    claimed = {r['ch_key'] for r in rows(db.execute('SELECT ch_key FROM challenge_claims WHERE user_id=?', (me['id'],)))}
    defs = [
        {'key': 'unlock_2', 'title': '图鉴猎手', 'desc': '解锁 2 种不同鱼类图鉴', 'cur': unlocked, 'target': 2, 'pts': 20, 'rep': 2},
        {'key': 'vote_3', 'title': '社区鉴鱼官', 'desc': '参与 3 次渔获/钓场自治投票', 'cur': votes_n, 'target': 3, 'pts': 15, 'rep': 3},
        {'key': 'pk_1', 'title': '竞技场首战', 'desc': '完成 1 场 5 回合钓友 PK', 'cur': pk_n, 'target': 1, 'pts': 25, 'rep': 2},
        {'key': 'catch_live', 'title': '实拍达人', 'desc': '发布 1 条带防伪标的现场实拍渔获', 'cur': live_n, 'target': 1, 'pts': 20, 'rep': 2},
    ]
    for d in defs:
        d['done'] = d['cur'] >= d['target']
        d['claimed'] = d['key'] in claimed
    return {'items': defs, 'tier': ai_arena.calc_tier(me['points'])}


def h_challenge_claim(db, me, q, body, key):
    chs = {c['key']: c for c in h_challenges(db, me, q, body)['items']}
    ch = chs.get(key)
    if not ch:
        raise ApiError(404, '任务不存在')
    if not ch['done']:
        raise ApiError(400, '尚未达成任务条件')
    if ch['claimed']:
        raise ApiError(400, '已领取过该奖励')
    db.execute('INSERT INTO challenge_claims VALUES (?,?,?)', (me['id'], key, now()))
    award(db, me['id'], ch['rep'], ch['pts'], f"完成挑战任务「{ch['title']}」")
    return {'ok': True, 'pts': ch['pts'], 'rep': ch['rep']}


def appeal_summary(db, ttype, tid):
    if ttype == 'catch':
        c = one(db, 'SELECT species, weight FROM catches WHERE id = ?', (tid,))
        return f"渔获#{tid}（{c['species']} {c['weight']}斤）" if c else f'渔获#{tid}'
    if ttype == 'pond':
        p = one(db, 'SELECT name FROM ponds WHERE id = ?', (tid,))
        return f"钓场#{tid}（{p['name']}）" if p else f'钓场#{tid}'
    s = one(db, 'SELECT species, kg FROM stockings WHERE id = ?', (tid,))
    return f"放鱼公告#{tid}（{s['species']} {s['kg']}斤）" if s else f'放鱼公告#{tid}'


def h_appeals(db, me, q, body):
    items = rows(db.execute("""
        SELECT a.*, u.nickname, u.rep FROM appeals a JOIN users u ON u.id = a.user_id
        ORDER BY a.status = 'open' DESC, a.id DESC LIMIT 30"""))
    for it in items:
        it['summary'] = appeal_summary(db, it['target_type'], it['target_id'])
        t = one(db, """SELECT COALESCE(SUM(CASE WHEN value > 0 THEN 1 END), 0) up,
                              COALESCE(SUM(CASE WHEN value < 0 THEN 1 END), 0) down
                       FROM appeal_votes WHERE appeal_id = ?""", (it['id'],))
        mv = one(db, 'SELECT value FROM appeal_votes WHERE appeal_id = ? AND user_id = ?', (it['id'], me['id']))
        it.update(up=t['up'], down=t['down'], my_vote=mv['value'] if mv else 0)
    return {'items': items, 'is_mod': me['rep'] >= MOD_REP}


def h_appeal_new(db, me, q, body):
    ttype, tid = body.get('target_type'), int(body.get('target_id') or 0)
    reason = (body.get('reason') or '').strip()[:200]
    if ttype not in RULES or not reason:
        raise ApiError(400, '请填写申诉理由')
    r = RULES[ttype]
    row = one(db, f"SELECT * FROM {r['table']} WHERE id = ?", (tid,))
    if not row or row[r['owner']] != me['id']:
        raise ApiError(403, '只能对自己的记录发起申诉')
    if row['status'] != r['bad']:
        raise ApiError(400, '只有被判定不实的记录才能申诉')
    if one(db, "SELECT id FROM appeals WHERE target_type = ? AND target_id = ? AND status = 'open'", (ttype, tid)):
        raise ApiError(400, '已有进行中的申诉')
    if me['rep'] < APPEAL_DEPOSIT:
        raise ApiError(403, f'信誉不足 {APPEAL_DEPOSIT}，无法缴纳申诉押金')
    award(db, me['id'], -APPEAL_DEPOSIT, 0, f'发起{LABEL[ttype]}#{tid}错判申诉（押金）')
    cur = db.execute('INSERT INTO appeals(target_type, target_id, user_id, reason, created) VALUES (?,?,?,?,?)',
                     (ttype, tid, me['id'], reason, now()))
    return {'id': cur.lastrowid}


def h_appeal_vote(db, me, q, body, aid):
    if me['rep'] < MOD_REP:
        raise ApiError(403, f'仅版主（信誉≥{MOD_REP}）可参与仲裁')
    val = int(body.get('value') or 0)
    if val not in (1, -1):
        raise ApiError(400, '参数错误')
    ap = one(db, 'SELECT * FROM appeals WHERE id = ?', (aid,))
    if not ap or ap['status'] != 'open':
        raise ApiError(400, '申诉不存在或已结案')
    if ap['user_id'] == me['id']:
        raise ApiError(400, '不能仲裁自己的申诉')
    try:
        db.execute('INSERT INTO appeal_votes VALUES (?,?,?,?)', (aid, me['id'], val, now()))
    except db_adapter.DBIntegrityError:
        raise ApiError(400, '你已经仲裁过了')
    net = db.execute('SELECT COALESCE(SUM(value), 0) FROM appeal_votes WHERE appeal_id = ?', (aid,)).fetchone()[0]
    status = 'open'
    if abs(net) >= APPEAL_THRESHOLD:
        r = RULES[ap['target_type']]
        row = one(db, f"SELECT * FROM {r['table']} WHERE id = ?", (ap['target_id'],))
        if net > 0:
            status = 'overturned'
            db.execute("UPDATE appeals SET status = 'overturned' WHERE id = ?", (aid,))
            db.execute(f"UPDATE {r['table']} SET status = ? WHERE id = ?", (r['ok'], ap['target_id']))
            pts = 10 + round((row['weight'] or 0) * 2) if ap['target_type'] == 'catch' else 0
            award(db, ap['user_id'], APPEAL_DEPOSIT - r['bad_rep'] + r['ok_rep'], pts,
                  f"版主仲裁翻案：{LABEL[ap['target_type']]}#{ap['target_id']}（退还押金并恢复）")
        else:
            status = 'upheld'
            db.execute("UPDATE appeals SET status = 'upheld' WHERE id = ?", (aid,))
            award(db, ap['user_id'], 0, 0, f"版主仲裁维持原判：{LABEL[ap['target_type']]}#{ap['target_id']}（押金没收）")
    return {'status': status}


def h_upload(db, me, q, body):
    ext = (body.get('ext') or 'jpg').lower().strip('.')
    if ext not in ('jpg', 'jpeg', 'png'):
        raise ApiError(400, '只支持 jpg/png')
    data = base64.b64decode(body.get('data') or '', validate=False)
    if not data or len(data) > 5 * 1024 * 1024:
        raise ApiError(400, '图片为空或超过 5MB')
    ph = hashlib.sha256(data).hexdigest()
    dup = one(db, 'SELECT user_id, catch_id FROM media_hashes WHERE photo_hash = ?', (ph,))
    if dup:
        raise ApiError(400, '🚫 检测到重复或盗用图片，系统已拦截（防一鱼多发）')
    name = f'{uuid.uuid4().hex}.{ext}'
    with open(os.path.join(UPLOAD_DIR, name), 'wb') as f:
        f.write(data)
    return {'url': f'/uploads/{name}', 'photo_hash': ph}


CATCH_SELECT = """
SELECT c.*, u.nickname, u.rep, p.name pond_name, pr.name bait_product_name
FROM catches c JOIN users u ON u.id = c.user_id
LEFT JOIN ponds p ON p.id = c.pond_id
LEFT JOIN products pr ON pr.id = c.bait_product_id
"""


def with_tally(db, items, ttype, me):
    for it in items:
        it.update(tally(db, ttype, it['id'], me['id']))
        it['type'] = ttype
    return items


def h_feed(db, me, q, body):
    catches = mask_private(with_tally(db, rows(db.execute(CATCH_SELECT + " WHERE c.status != 'rejected' ORDER BY c.id DESC LIMIT 40")),
                           'catch', me), me['id'])
    stockings = with_tally(db, rows(db.execute("""
        SELECT s.*, p.name pond_name, u.nickname FROM stockings s
        JOIN ponds p ON p.id = s.pond_id JOIN users u ON u.id = s.owner_id
        ORDER BY s.id DESC LIMIT 20""")), 'stocking', me)
    items = sorted(catches + stockings, key=lambda x: x['created'], reverse=True)
    last_b = one(db, 'SELECT block_hash, summary FROM chain_blocks ORDER BY id DESC LIMIT 1')
    live_pulse = f"⛓️ 刚刚 · {last_b['summary']}" if last_b else '🔥 实时战情 · 点击地图领地查看水情'
    flood_alerts = rows(db.execute("""SELECT e.*, u.nickname, p.name pond_name FROM eco_reports e
                                      JOIN users u ON u.id = e.user_id LEFT JOIN ponds p ON p.id = e.pond_id
                                      WHERE e.kind IN ('flood','pollution') AND e.created >= ? ORDER BY e.id DESC LIMIT 3""", (now() - 24 * 3600,)))
    return {'items': items, 'me': me, 'live_pulse': live_pulse, 'chain_hash': (last_b['block_hash'][:10] if last_b else ''), 'eco_alerts': flood_alerts}


def h_catch_new(db, me, q, body):
    is_skunk = 1 if body.get('is_skunk') else 0
    # 反刷屏限流：10 分钟内最多发布 6 条
    recent_n = db.execute('SELECT COUNT(*) FROM catches WHERE user_id = ? AND created >= ?', (me['id'], now() - 600)).fetchone()[0]
    if recent_n >= 6:
        raise ApiError(429, '发布过于频繁，请 10 分钟后再试（防刷分）')
    species = '空军' if is_skunk else (body.get('species') or '').strip()[:20]
    if not species:
        raise ApiError(400, '请填写鱼种')
    weight = 0.0 if is_skunk else float(body.get('weight') or 0)
    if not 0 <= weight <= 200:
        raise ApiError(400, '重量不合理')
    # 物理极值防造假：超常规大鱼（如 10 斤鲫鱼）未附带实拍视频直接拦截
    video_url = body.get('video') or ''
    max_no_vid = SPECIES_MAX_NO_VIDEO.get(species)
    if not is_skunk and max_no_vid and weight > max_no_vid and not video_url:
        raise ApiError(400, f'超过 {max_no_vid} 斤的巨型{species}必须长按录制现场活鱼视频，严防造假！')
    # 历史造假多次被判不实者，强制实拍视频
    bad_n = db.execute("SELECT COUNT(*) FROM catches WHERE user_id = ? AND status = 'rejected' AND created >= ?", (me['id'], now() - 30 * 86400)).fetchone()[0]
    if bad_n >= 2 and not is_skunk and not video_url:
        raise ApiError(403, '你近30天多次渔获被判不实，目前仅允许长按录制现场活鱼视频发布')
    # 原图 SHA-256 指纹查重（防一鱼多发/盗图）
    photo_url = body.get('photo') or ''
    photo_hash = (body.get('photo_hash') or '').strip()
    if not photo_hash and photo_url.startswith('/uploads/'):
        fp = os.path.join(UPLOAD_DIR, os.path.basename(photo_url))
        if os.path.exists(fp) and not os.path.basename(photo_url).startswith('00000000'):
            with open(fp, 'rb') as f:
                photo_hash = hashlib.sha256(f.read()).hexdigest()
    if photo_hash and one(db, 'SELECT catch_id FROM media_hashes WHERE photo_hash = ?', (photo_hash,)):
        raise ApiError(400, '🚫 这张照片已发过，严禁一鱼多发或盗图！')

    pond_id = body.get('pond_id') or None
    pond_row = one(db, "SELECT id, lat, lon FROM ponds WHERE id = ? AND status = 'active'", (pond_id,)) if pond_id else None
    if pond_id and not pond_row:
        raise ApiError(400, '钓场不存在或还未被确认')
    product_id = body.get('bait_product_id') or None
    is_live = 1 if body.get('is_live') else 0
    is_private = 1 if body.get('is_private') else 0
    lat = float(body['lat']) if body.get('lat') is not None and body.get('lat') != '' else None
    lon = float(body['lon']) if body.get('lon') is not None and body.get('lon') != '' else None
    # GPS 物理围栏核验：若定位与所选钓场相距 > 5km，自动剥夺实拍标，防在家 P 图
    gps_warn = ''
    if pond_row and lat is not None and lon is not None and pond_row.get('lat') is not None:
        dist_km = haversine_km(lat, lon, pond_row['lat'], pond_row['lon'])
        if dist_km > 5.0:
            is_live = 0
            gps_warn = f'定位距该钓场 {dist_km:.1f}km，已自动取消现场实拍认证'
    if is_private:
        pond_id = None
    status = 'verified' if is_skunk else 'pending'
    cost = max(0.0, min(50000.0, float(body.get('cost') or 0)))
    cur = db.execute("""INSERT INTO catches(user_id, pond_id, species, weight, length, bait, bait_product_id, photo, video, is_live, is_skunk, is_private, lat, lon, cost, status, created)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (me['id'], pond_id, species, weight, 0.0 if is_skunk else float(body.get('length') or 0),
                      (body.get('bait') or '')[:40], product_id, photo_url, video_url,
                      is_live, is_skunk, is_private, lat, lon, cost, status, now()))
    cid = cur.lastrowid
    if photo_hash:
        db.execute('INSERT OR IGNORE INTO media_hashes(photo_hash, user_id, catch_id, created) VALUES (?,?,?,?)',
                   (photo_hash, me['id'], cid, now()))
    bh = append_block(db, 'catch_logged', me['id'], 'catch', cid, f"{species} {weight}斤{'(实拍)' if is_live else ''}")
    record_telemetry(db, me['id'], pond_id, lat, lon, species, weight, (body.get('bait') or '')[:40], is_skunk, 'skunk' if is_skunk else 'catch')
    released = release_escrow_for_pond(db, me['id'], pond_id) if (pond_id and not gps_warn) else 0
    out = {'id': cid, 'cert_no': f'#{cid:06d}', 'is_skunk': is_skunk, 'block_hash': bh[:10],
           'escrow_released': released, 'gps_warn': gps_warn, 'slogan': '每一斤，都经得起验'}
    if is_skunk:
        award(db, me['id'], 2, 10, '🫡 探路先锋：贡献真实空军水文样本')
        fc = h_forecast(db, me, {'city': me.get('city') or '杭州'}, {})
        out['ai_diagnosis'] = ai_arena.ai_skunk_diagnosis(fc, body.get('bait') or '')
        out['honor_msg'] = '🫡 感谢探路！你的这条空军水文样本已帮同城钓友避坑（+2 探路信誉）'
    return out


def h_catch_one(db, me, q, body, cid):
    c = one(db, CATCH_SELECT + ' WHERE c.id = ?', (cid,))
    if not c:
        raise ApiError(404, '渔获不存在')
    c.update(tally(db, 'catch', cid, me['id']))
    c['type'] = 'catch'
    return {'item': c}


def h_vote(db, me, q, body):
    ttype, tid, value = body.get('target_type'), int(body.get('target_id') or 0), int(body.get('value') or 0)
    if ttype not in RULES or value not in (1, -1):
        raise ApiError(400, '参数错误')
    r = RULES[ttype]
    row = one(db, f"SELECT * FROM {r['table']} WHERE id = ?", (tid,))
    if not row:
        raise ApiError(404, '不存在')
    owner_id = row[r['owner']]
    if owner_id == me['id']:
        raise ApiError(400, '不能给自己投票')
    if row['status'] != 'pending':
        raise ApiError(400, '社区已有结论')
    if me['rep'] < MIN_VOTE_REP:
        raise ApiError(403, f'信誉低于 {MIN_VOTE_REP}，暂无投票权')
    if value == 1:
        # 防小号互刷：24小时内对同一发布者最多投 1 次赞成票
        since = now() - 86400
        recent = db.execute("""
            SELECT 1 FROM votes v
            LEFT JOIN catches c ON v.target_type='catch' AND v.target_id=c.id
            LEFT JOIN ponds p ON v.target_type='pond' AND v.target_id=p.id
            LEFT JOIN stockings s ON v.target_type='stocking' AND v.target_id=s.id
            WHERE v.user_id = ? AND v.value = 1 AND v.created >= ?
              AND COALESCE(c.user_id, p.owner_id, s.owner_id) = ?
            LIMIT 1""", (me['id'], since, owner_id)).fetchone()
        if recent:
            raise ApiError(400, '24小时内对同一钓友最多投1次赞成票（防互刷）')
    try:
        db.execute('INSERT INTO votes VALUES (?,?,?,?,?,?)', (ttype, tid, me['id'], value, vote_weight(me), now()))
    except db_adapter.DBIntegrityError:
        raise ApiError(400, '你已经投过了')
    settle(db, ttype, tid)
    status = one(db, f"SELECT status FROM {r['table']} WHERE id = ?", (tid,))['status']
    return {'status': status, **tally(db, ttype, tid, me['id'])}


def h_review(db, me, q, body):
    ttype, tid = body.get('target_type'), int(body.get('target_id') or 0)
    stars = int(body.get('stars') or 0)
    if ttype not in ('pond', 'product') or not 1 <= stars <= 5:
        raise ApiError(400, '参数错误')
    owner_col, table = ('owner_id', 'ponds') if ttype == 'pond' else ('seller_id', 'products')
    row = one(db, f'SELECT {owner_col} o FROM {table} WHERE id = ?', (tid,))
    if not row:
        raise ApiError(404, '不存在')
    if row['o'] == me['id']:
        raise ApiError(400, '不能给自己打分')
    db.execute('INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)',
               (ttype, tid, me['id'], stars, (body.get('text') or '')[:200], now()))
    return {'ok': True}


def reviews_of(db, ttype, tid):
    return rows(db.execute("""SELECT r.*, u.nickname, u.rep FROM reviews r JOIN users u ON u.id = r.user_id
                              WHERE target_type = ? AND target_id = ? ORDER BY r.created DESC""", (ttype, tid)))


def pond_champion(db, pid):
    return one(db, """
        SELECT c.id catch_id, c.user_id, c.species, c.weight, u.nickname
        FROM catches c JOIN users u ON u.id = c.user_id
        WHERE c.pond_id = ? AND c.status = 'verified' AND c.weight > 0
        ORDER BY c.weight DESC, c.id ASC LIMIT 1""", (pid,))


def is_pond_manager(db, pid, user_id):
    """塘主（创建者）或当前镇塘擂主（上鱼最重者）均拥有该钓场管理权。"""
    p = one(db, "SELECT owner_id FROM ponds WHERE id = ? AND status = 'active'", (pid,))
    if not p:
        return False
    if p['owner_id'] == user_id:
        return True
    champ = pond_champion(db, pid)
    return bool(champ and champ['user_id'] == user_id)


def pond_live_tags(db, pid):
    """自动计算钓点实况标签：禁钓/爆口/近期放鱼/易空军。"""
    t = now()
    tags = []
    al = rows(db.execute('SELECT kind FROM pond_alerts WHERE pond_id = ? AND created >= ?', (pid, t - 72 * 3600)))
    kinds = {a['kind'] for a in al}
    if 'banned' in kinds:
        tags.append({'kind': 'bad', 'text': '🚫 近期禁钓/查杆'})
    if 'drained' in kinds:
        tags.append({'kind': 'bad', 'text': '⚠️ 近期抽水/封塘'})
    recent_c = db.execute("SELECT COUNT(*) FROM catches WHERE pond_id = ? AND status != 'rejected' AND is_skunk = 0 AND created >= ?",
                          (pid, t - 48 * 3600)).fetchone()[0]
    if 'hot' in kinds or recent_c >= 2:
        tags.append({'kind': 'hot', 'text': '🔥 正在爆口'})
    recent_st = one(db, "SELECT species, kg FROM stockings WHERE pond_id = ? AND status != 'disputed' AND created >= ? ORDER BY id DESC LIMIT 1",
                    (pid, t - 7 * 86400))
    if recent_st:
        tags.append({'kind': 'gold', 'text': f"🐟 刚放{recent_st['species']}{int(recent_st['kg'])}斤"})
    skunk_7d = db.execute('SELECT COUNT(*) FROM catches WHERE pond_id = ? AND is_skunk = 1 AND created >= ?',
                          (pid, t - 7 * 86400)).fetchone()[0]
    if skunk_7d >= 2:
        tags.append({'kind': 'warn', 'text': f'⚠️ 近7天{skunk_7d}人空军'})
    return tags


def h_ponds(db, me, q, body):
    city = (q.get('city') or '').strip()
    where = "WHERE p.status IN ('active', 'pending')" + (" AND p.city = ?" if city else "")
    args = (city,) if city else ()
    items = rows(db.execute(f"""
        SELECT p.*, u.nickname owner_name, u.rep owner_rep,
          (SELECT ROUND(AVG(stars), 1) FROM reviews WHERE target_type = 'pond' AND target_id = p.id) stars,
          (SELECT COUNT(*) FROM catches WHERE pond_id = p.id AND status = 'verified') n_catch
        FROM ponds p JOIN users u ON u.id = p.owner_id
        {where} ORDER BY p.status = 'active' DESC, p.id DESC""", args))
    for p in items:
        p['champion'] = pond_champion(db, p['id'])
        p['live_tags'] = pond_live_tags(db, p['id'])
    return {'items': with_tally(db, items, 'pond', me)}


def h_pond(db, me, q, body, pid):
    p = one(db, """SELECT p.*, u.nickname owner_name, u.rep owner_rep FROM ponds p
                   JOIN users u ON u.id = p.owner_id WHERE p.id = ?""", (pid,))
    if not p:
        raise ApiError(404, '钓场不存在')
    p.update(tally(db, 'pond', pid, me['id']))
    p['champion'] = pond_champion(db, pid)
    p['live_tags'] = pond_live_tags(db, pid)
    p['skunk_7d'] = db.execute('SELECT COUNT(*) FROM catches WHERE pond_id = ? AND is_skunk = 1 AND created >= ?',
                               (pid, now() - 7 * 86400)).fetchone()[0]
    contests = [settle_contest(db, c) for c in rows(db.execute('SELECT * FROM contests WHERE pond_id = ? ORDER BY id DESC', (pid,)))]
    pond_catches = with_tally(db, rows(db.execute(CATCH_SELECT + " WHERE c.pond_id = ? AND c.status != 'rejected' ORDER BY c.id DESC LIMIT 20", (pid,))),
                              'catch', me)
    fc = h_forecast(db, me, {'city': p.get('city') or '杭州'}, {})
    stockings = with_tally(db, rows(db.execute('SELECT * FROM stockings WHERE pond_id = ? ORDER BY id DESC LIMIT 20', (pid,))),
                           'stocking', me)
    for s in stockings:
        wn = db.execute('SELECT COUNT(*) FROM stocking_witnesses WHERE stocking_id = ?', (s['id'],)).fetchone()[0]
        s['witness_count'] = wn
        s['is_witnessed'] = wn >= 2
        s['witnessed'] = bool(one(db, 'SELECT 1 x FROM stocking_witnesses WHERE stocking_id = ? AND user_id = ?', (s['id'], me['id'])))
    sessions = rows(db.execute('SELECT * FROM pond_sessions WHERE pond_id = ? ORDER BY id DESC LIMIT 10', (pid,)))
    for ss in sessions:
        jn = db.execute('SELECT COUNT(*) FROM session_signups WHERE session_id = ?', (ss['id'],)).fetchone()[0]
        ss['n_joined'] = jn
        ss['left_slots'] = max(0, int(ss['max_slots'] or 0) - jn)
        ss['joined'] = bool(one(db, 'SELECT 1 x FROM session_signups WHERE session_id = ? AND user_id = ?', (ss['id'], me['id'])))
    carpools = rows(db.execute("""SELECT cp.*, u.nickname FROM carpools cp JOIN users u ON u.id = cp.user_id
                                  WHERE cp.pond_id = ? AND cp.created >= ? ORDER BY cp.id DESC LIMIT 15""", (pid, now() - 7 * 86400)))
    for cp in carpools:
        jn = db.execute('SELECT COUNT(*) FROM carpool_joins WHERE carpool_id = ?', (cp['id'],)).fetchone()[0]
        cp['n_joined'] = jn
        cp['left_seats'] = max(0, int(cp['seats'] or 0) - jn)
        cp['joined'] = bool(one(db, 'SELECT 1 x FROM carpool_joins WHERE carpool_id = ? AND user_id = ?', (cp['id'], me['id'])))
    alerts = rows(db.execute("""SELECT a.*, u.nickname FROM pond_alerts a JOIN users u ON u.id = a.user_id
                                WHERE a.pond_id = ? AND a.created >= ? ORDER BY a.id DESC LIMIT 10""", (pid, now() - 72 * 3600)))
    bounties = rows(db.execute("""SELECT b.*, u.nickname sponsor_name, w.nickname winner_name
                                  FROM bounties b JOIN users u ON u.id = b.sponsor_id
                                  LEFT JOIN users w ON w.id = b.winner_id
                                  WHERE b.pond_id = ? ORDER BY b.status = 'open' DESC, b.id DESC LIMIT 10""", (pid,)))
    return {
        'pond': p,
        'forecast': fc,
        'ai_guide': ai_arena.pond_ai_guide(p, pond_catches, fc),
        'is_owner': is_pond_manager(db, pid, me['id']),
        'stockings': stockings,
        'sessions': sessions,
        'carpools': carpools,
        'alerts': alerts,
        'bounties': bounties,
        'contests': contests,
        'catches': pond_catches,
        'reviews': reviews_of(db, 'pond', pid),
    }


def h_pond_alert(db, me, q, body, pid):
    if not one(db, 'SELECT id FROM ponds WHERE id = ?', (pid,)):
        raise ApiError(404, '钓场不存在')
    kind = (body.get('kind') or '').strip()
    if kind not in ('banned', 'hot', 'drained'):
        raise ApiError(400, '状态类型错误')
    note = (body.get('note') or '').strip()[:80]
    db.execute('INSERT INTO pond_alerts(pond_id, user_id, kind, note, created) VALUES (?,?,?,?,?)',
               (pid, me['id'], kind, note, now()))
    label = {'banned': '禁钓/查杆避坑', 'hot': '爆口实况', 'drained': '抽水/封塘'}[kind]
    award(db, me['id'], 1, 5, f'上报钓场#{pid}{label}')
    return {'ok': True, 'live_tags': pond_live_tags(db, pid)}


def h_stocking_witness(db, me, q, body, sid):
    st = one(db, 'SELECT * FROM stockings WHERE id = ?', (sid,))
    if not st:
        raise ApiError(404, '放鱼公告不存在')
    if st['owner_id'] == me['id']:
        raise ApiError(400, '塘主不能给自己监放')
    try:
        db.execute('INSERT INTO stocking_witnesses VALUES (?,?,?)', (sid, me['id'], now()))
    except db_adapter.DBIntegrityError:
        raise ApiError(400, '你已经确认过现场监放了')
    award(db, me['id'], 1, 5, f'现场监放确认放鱼#{sid}')
    wn = db.execute('SELECT COUNT(*) FROM stocking_witnesses WHERE stocking_id = ?', (sid,)).fetchone()[0]
    if wn == 2:
        append_block(db, 'stocking_multisig', me['id'], 'stocking', sid, f"2人现场多签认证放鱼{st['species']}{int(st['kg'])}斤")
    return {'witness_count': wn, 'is_witnessed': wn >= 2}


def h_session_new(db, me, q, body, pid):
    if not is_pond_manager(db, pid, me['id']):
        raise ApiError(403, '只有该钓场创建者或镇塘擂主可以发布正钓占坑')
    title = (body.get('title') or '').strip()[:30] or '周末正钓放鱼场'
    go_date = (body.get('go_date') or '本周六 07:00').strip()[:20]
    fish_kg = max(0.0, float(body.get('fish_kg') or 500))
    max_slots = max(2, min(200, int(body.get('max_slots') or 30)))
    fee = (body.get('fee') or '150元/场').strip()[:20]
    cur = db.execute("""INSERT INTO pond_sessions(pond_id, owner_id, title, go_date, fish_kg, max_slots, fee, created)
                        VALUES (?,?,?,?,?,?,?,?)""", (pid, me['id'], title, go_date, fish_kg, max_slots, fee, now()))
    return {'id': cur.lastrowid}


def h_session_signup(db, me, q, body, ssid):
    ss = one(db, 'SELECT * FROM pond_sessions WHERE id = ?', (ssid,))
    if not ss:
        raise ApiError(404, '场次不存在')
    if one(db, 'SELECT 1 x FROM session_signups WHERE session_id = ? AND user_id = ?', (ssid, me['id'])):
        return {'ok': True, 'joined': True}
    jn = db.execute('SELECT COUNT(*) FROM session_signups WHERE session_id = ?', (ssid,)).fetchone()[0]
    if jn >= int(ss['max_slots'] or 0):
        raise ApiError(400, '坑位已抢满')
    db.execute('INSERT INTO session_signups VALUES (?,?,?)', (ssid, me['id'], now()))
    bh = lock_escrow(db, me['id'], 'session', ssid, ss['pond_id'], 10)
    return {'ok': True, 'joined': True, 'left_slots': max(0, int(ss['max_slots']) - jn - 1), 'escrow_hash': (bh[:10] if bh else '')}


def h_carpool_new(db, me, q, body, pid):
    if not one(db, 'SELECT id FROM ponds WHERE id = ?', (pid,)):
        raise ApiError(404, '钓场不存在')
    go_date = (body.get('go_date') or '明天 05:30').strip()[:24]
    area = (body.get('area') or me.get('city') or '市区出发').strip()[:30]
    seats = max(0, min(6, int(body.get('seats') if body.get('seats') is not None else 2)))
    note = (body.get('note') or '找个伴互抄鱼').strip()[:60]
    cur = db.execute("""INSERT INTO carpools(pond_id, user_id, go_date, area, seats, note, created)
                        VALUES (?,?,?,?,?,?,?)""", (pid, me['id'], go_date, area, seats, note, now()))
    return {'id': cur.lastrowid}


def h_carpool_join(db, me, q, body, cpid):
    cp = one(db, 'SELECT * FROM carpools WHERE id = ?', (cpid,))
    if not cp:
        raise ApiError(404, '约钓已过期')
    if cp['user_id'] == me['id']:
        raise ApiError(400, '这是你自己发的约钓')
    if one(db, 'SELECT 1 x FROM carpool_joins WHERE carpool_id = ? AND user_id = ?', (cpid, me['id'])):
        return {'ok': True, 'joined': True}
    jn = db.execute('SELECT COUNT(*) FROM carpool_joins WHERE carpool_id = ?', (cpid,)).fetchone()[0]
    if int(cp['seats'] or 0) > 0 and jn >= int(cp['seats']):
        raise ApiError(400, '车位已满')
    db.execute('INSERT INTO carpool_joins VALUES (?,?,?)', (cpid, me['id'], now()))
    bh = lock_escrow(db, me['id'], 'carpool', cpid, cp['pond_id'], 10)
    return {'ok': True, 'joined': True, 'escrow_hash': (bh[:10] if bh else '')}


def h_chain_verify(db, me, q, body):
    return verify_chain(db)


def h_bounty_new(db, me, q, body, pid):
    if not one(db, 'SELECT id FROM ponds WHERE id = ?', (pid,)):
        raise ApiError(404, '钓场不存在')
    species = (body.get('species') or '草鱼').strip()[:20]
    min_w = max(0.5, float(body.get('min_weight') or 10))
    prize = (body.get('prize') or '碳素综合竿1支').strip()[:60]
    title = (body.get('title') or f'首尾≥{min_w}斤{species}悬赏').strip()[:40]
    cur = db.execute("""INSERT INTO bounties(pond_id, sponsor_id, title, species, min_weight, prize, status, created)
                        VALUES (?,?,?,?,?,?,'open',?)""", (pid, me['id'], title, species, min_w, prize, now()))
    bid = cur.lastrowid
    bh = append_block(db, 'bounty_created', me['id'], 'bounty', bid, f"悬赏「{title}」· {prize}")
    db.execute('UPDATE bounties SET block_hash = ? WHERE id = ?', (bh, bid))
    return {'id': bid, 'block_hash': bh[:10]}


def h_ai_icebreak(db, me, q, body):
    lines = ai_arena.ai_icebreakers(
        species=(body.get('species') or '').strip(),
        weight=float(body.get('weight') or 0),
        pond_name=(body.get('pond_name') or '附近水域').strip(),
        bait=(body.get('bait') or '').strip(),
        kind=(body.get('kind') or 'catch').strip(),
    )
    return {'lines': lines}


def h_ping_send(db, me, q, body):
    to_id = (body.get('to_id') or '').strip()
    text = (body.get('text') or '').strip()[:140]
    if not to_id or not text or to_id == me['id']:
        raise ApiError(400, '参数错误')
    db.execute('INSERT INTO pings(from_id, to_id, ref_type, ref_id, text, created) VALUES (?,?,?,?,?,?)',
               (me['id'], to_id, (body.get('ref_type') or 'catch')[:20], int(body.get('ref_id') or 0), text, now()))
    return {'ok': True}


def h_pings_list(db, me, q, body):
    items = rows(db.execute("""SELECT p.*, u.nickname from_name FROM pings p JOIN users u ON u.id = p.from_id
                               WHERE p.to_id = ? ORDER BY p.id DESC LIMIT 20""", (me['id'],)))
    return {'items': items}


def h_ai_matches(db, me, q, body):
    """AI 隐形红娘：基于同城/同钓点/拼车自动撮合 1-2 位同频钓友。"""
    city = me.get('city') or '杭州'
    cps = rows(db.execute("""SELECT cp.id, cp.user_id, cp.pond_id, cp.go_date, cp.area, u.nickname, p.name pond_name
                             FROM carpools cp JOIN users u ON u.id = cp.user_id JOIN ponds p ON p.id = cp.pond_id
                             WHERE cp.user_id != ? ORDER BY cp.id DESC LIMIT 2""", (me['id'],)))
    matches = []
    for c in cps:
        matches.append({
            'user_id': c['user_id'], 'nickname': c['nickname'], 'pond_id': c['pond_id'],
            'pond_name': c['pond_name'], 'kind': 'carpool', 'ref_id': c['id'],
            'tip': f"{c['nickname']} {c['go_date']} 去「{c['pond_name']}」（{c['area']}），顺路搭个伴？",
        })
    if not matches:
        peers = rows(db.execute('SELECT id, nickname, city, points FROM users WHERE id != ? AND city = ? ORDER BY points DESC LIMIT 2', (me['id'], city)))
        for p in peers:
            matches.append({'user_id': p['id'], 'nickname': p['nickname'], 'pond_id': 1, 'pond_name': f'{city}水域', 'kind': 'catch', 'ref_id': 0,
                            'tip': f"同城高手 {p['nickname']}（{p['points']}分）最近很活跃，打个招呼约一场？"})
    return {'items': matches}


ECO_LABELS = {'flood': '⛈️ 上游涨水/山洪预警', 'pollution': '🧪 水质污染/死鱼偷排', 'electro': '⚡ 非法电鱼/绝户网线索', 'invasive': '⚠️ 外来入侵物种上报'}


def h_bite_tick(db, me, q, body):
    """计鱼器每次 +1 后台静默记录咬口精确时间戳+气压快照（零打扰采集高频咬口曲线）。"""
    lat = float(body['lat']) if body.get('lat') is not None and body.get('lat') != '' else None
    lon = float(body['lon']) if body.get('lon') is not None and body.get('lon') != '' else None
    pid = int(body['pond_id']) if body.get('pond_id') else None
    record_telemetry(db, me['id'], pid, lat, lon, (body.get('species') or '')[:20], 0, '', 0, 'bite_tick')
    return {'ok': True}


def h_ai_voice_log(db, me, q, body):
    """水边湿手 5 秒语音记水情：AI 自动结构化提取鱼种/重量/饵料/水深，写入数据湖与哈希链。"""
    text = (body.get('text') or '').strip()[:200]
    if not text:
        raise ApiError(400, '请说出或输入一句水情')
    pid = int(body['pond_id']) if body.get('pond_id') else None
    lat = float(body['lat']) if body.get('lat') is not None and body.get('lat') != '' else None
    lon = float(body['lon']) if body.get('lon') is not None and body.get('lon') != '' else None
    parsed = ai_arena.ai_parse_voice_log(text)
    record_telemetry(db, me['id'], pid, lat, lon, parsed['species'], parsed['weight'], parsed['bait'], parsed['is_skunk'], 'voice_log')
    bh = append_block(db, 'voice_telemetry', me['id'], 'pond', pid or 0, f"🎙️ 语音水情：{parsed['summary']}")
    award(db, me['id'], 2, 10, f"🎙️ 语音贡献实测水情（{parsed['summary'][:24]}）")
    return {'parsed': parsed, 'block_hash': bh[:10]}


def h_eco_report(db, me, q, body):
    """生态与灾情哨兵：防恶作剧门禁（信誉≥80 + 30分钟限1次），写入 SHA-256 哈希链。"""
    if me['rep'] < 80:
        raise ApiError(403, '信誉低于 80 暂不可发起生态/灾情预警（防谎报）')
    if db.execute('SELECT COUNT(*) FROM eco_reports WHERE user_id = ? AND created >= ?', (me['id'], now() - 1800)).fetchone()[0]:
        raise ApiError(429, '30 分钟内已上报过一次预警，请勿重复提交')
    kind = (body.get('kind') or '').strip()
    if kind not in ECO_LABELS:
        raise ApiError(400, '上报类型错误')
    pid = int(body['pond_id']) if body.get('pond_id') else None
    lat = float(body['lat']) if body.get('lat') is not None and body.get('lat') != '' else None
    lon = float(body['lon']) if body.get('lon') is not None and body.get('lon') != '' else None
    note = (body.get('note') or '').strip()[:140] or ECO_LABELS[kind]
    pname = (one(db, 'SELECT name FROM ponds WHERE id = ?', (pid,)) or {}).get('name', '野钓水域') if pid else '野钓水域'
    cur = db.execute("""INSERT INTO eco_reports(pond_id, user_id, kind, lat, lon, photo, note, created)
                        VALUES (?,?,?,?,?,?,?,?)""", (pid, me['id'], kind, lat, lon, body.get('photo') or '', note, now()))
    rid = cur.lastrowid
    bh = append_block(db, 'eco_sentinel', me['id'], 'eco', rid, f"{ECO_LABELS[kind]} · {pname}：{note[:40]}")
    db.execute('UPDATE eco_reports SET block_hash = ? WHERE id = ?', (bh, rid))
    award(db, me['id'], 5, 30, f"🛡️ 生态哨兵上报「{ECO_LABELS[kind]}」({pname})")
    return {'id': rid, 'block_hash': bh[:10], 'label': ECO_LABELS[kind]}


def h_eco_alerts(db, me, q, body):
    items = rows(db.execute("""SELECT e.*, u.nickname, p.name pond_name FROM eco_reports e
                               JOIN users u ON u.id = e.user_id LEFT JOIN ponds p ON p.id = e.pond_id
                               WHERE e.created >= ? ORDER BY e.id DESC LIMIT 20""", (now() - 72 * 3600,)))
    return {'items': items}


def h_pond_new(db, me, q, body):
    name = (body.get('name') or '').strip()[:30]
    if not name or body.get('lat') is None:
        raise ApiError(400, '请填写名称并选择位置')
    city = (body.get('city') or me.get('city') or '杭州').strip()[:12]
    cur = db.execute("""INSERT INTO ponds(owner_id, name, city, lat, lon, price, intro, species, created)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                     (me['id'], name, city, float(body['lat']), float(body['lon']), (body.get('price') or '')[:30],
                      (body.get('intro') or '')[:300], (body.get('species') or '')[:60], now()))
    return {'id': cur.lastrowid}


def h_stocking_new(db, me, q, body):
    pid = int(body.get('pond_id') or 0)
    if not is_pond_manager(db, pid, me['id']):
        raise ApiError(403, '只有已确认钓场的创建者或镇塘擂主能发放鱼公告')
    species = (body.get('species') or '').strip()[:20]
    kg = float(body.get('kg') or 0)
    if not species or kg <= 0:
        raise ApiError(400, '请填写鱼种和斤数')
    cur = db.execute('INSERT INTO stockings(pond_id, owner_id, species, kg, created) VALUES (?,?,?,?,?)',
                     (pid, me['id'], species, kg, now()))
    return {'id': cur.lastrowid}


def h_products(db, me, q, body):
    return {'items': rows(db.execute("""
        SELECT pr.*, u.nickname seller_name, u.rep seller_rep,
          (SELECT ROUND(AVG(stars), 1) FROM reviews WHERE target_type = 'product' AND target_id = pr.id) stars,
          (SELECT COUNT(*) FROM catches WHERE bait_product_id = pr.id AND status = 'verified') n_catch
        FROM products pr JOIN users u ON u.id = pr.seller_id ORDER BY pr.id DESC"""))}


def h_product(db, me, q, body, pid):
    p = one(db, """SELECT pr.*, u.nickname seller_name, u.rep seller_rep FROM products pr
                   JOIN users u ON u.id = pr.seller_id WHERE pr.id = ?""", (pid,))
    if not p:
        raise ApiError(404, '商品不存在')
    return {
        'product': p,
        'catches': rows(db.execute(CATCH_SELECT + " WHERE c.bait_product_id = ? AND c.status = 'verified' ORDER BY c.id DESC LIMIT 20", (pid,))),
        'reviews': reviews_of(db, 'product', pid),
    }


def h_product_new(db, me, q, body):
    name = (body.get('name') or '').strip()[:30]
    if not name:
        raise ApiError(400, '请填写商品名')
    cur = db.execute('INSERT INTO products(seller_id, name, category, price, intro, photo, created) VALUES (?,?,?,?,?,?,?)',
                     (me['id'], name, (body.get('category') or '饵料')[:10], float(body.get('price') or 0),
                      (body.get('intro') or '')[:300], body.get('photo') or '', now()))
    return {'id': cur.lastrowid}


def h_contest_new(db, me, q, body):
    pid = int(body.get('pond_id') or 0)
    if not is_pond_manager(db, pid, me['id']):
        raise ApiError(403, '只有已确认钓场的创建者或镇塘擂主能办比赛')
    metric = body.get('metric')
    if metric not in CONTEST_METRICS:
        raise ApiError(400, '比赛规则错误')
    days = max(1, min(30, int(body.get('days') or 7)))
    title = (body.get('title') or '').strip()[:30] or '周末大赛'
    start = now()
    cur = db.execute("""INSERT INTO contests(pond_id, host_id, title, metric, start_ts, end_ts, prize, created)
                        VALUES (?,?,?,?,?,?,?,?)""",
                     (pid, me['id'], title, metric, start, start + days * 86400, (body.get('prize') or '')[:60], start))
    return {'id': cur.lastrowid}


def h_contest(db, me, q, body, cid):
    c = one(db, """SELECT c.*, p.name pond_name FROM contests c JOIN ponds p ON p.id = c.pond_id
                   WHERE c.id = ?""", (cid,))
    if not c:
        raise ApiError(404, '比赛不存在')
    c = settle_contest(db, c)
    return {
        'contest': c,
        'ranking': contest_ranking(db, c, verified_only=c['status'] != 'open'),
        'joined': bool(one(db, 'SELECT 1 x FROM entries WHERE contest_id = ? AND user_id = ?', (cid, me['id']))),
        'is_host': c['host_id'] == me['id'],
        'sponsors': rows(db.execute("""SELECT s.*, u.nickname seller_name, pr.name product_name FROM sponsors s
                                       JOIN users u ON u.id = s.seller_id LEFT JOIN products pr ON pr.id = s.product_id
                                       WHERE s.contest_id = ?""", (cid,))),
        'my_products': rows(db.execute('SELECT id, name FROM products WHERE seller_id = ?', (me['id'],))),
    }


def h_contest_join(db, me, q, body, cid):
    c = one(db, 'SELECT * FROM contests WHERE id = ?', (cid,))
    if not c or c['status'] != 'open' or now() > c['end_ts']:
        raise ApiError(400, '比赛不存在或已结束')
    db.execute('INSERT OR IGNORE INTO entries VALUES (?,?,?)', (cid, me['id'], now()))
    return {'ok': True}


def h_contest_sponsor(db, me, q, body, cid):
    c = one(db, 'SELECT * FROM contests WHERE id = ?', (cid,))
    if not c or c['status'] != 'open':
        raise ApiError(400, '比赛不存在或已结束')
    pid = int(body.get('product_id') or 0) or None
    if pid and not one(db, 'SELECT id FROM products WHERE id = ?', (pid,)):
        raise ApiError(404, '商品不存在')
    prize = (body.get('prize') or '').strip()[:60]
    if not prize and not pid:
        raise ApiError(400, '请填写赞助奖品说明')
    db.execute('INSERT INTO sponsors VALUES (?,?,?,?,?)', (cid, me['id'], pid, prize or '赞助好物', now()))
    return {'ok': True}


def h_rank(db, me, q, body, kind):
    city = (q.get('city') or '').strip()
    if kind == 'anglers':
        since = now() - 7 * 86400 if q.get('period') == 'week' else 0
        c_sql = ' AND u.city = ?' if city else ''
        args = (since, city) if city else (since,)
        return {'items': rows(db.execute(f"""
            SELECT u.id, u.nickname, u.city, u.rep, COUNT(c.id) n, COALESCE(MAX(c.weight), 0) best,
                   COALESCE(SUM(10 + ROUND(c.weight * 2)), 0) score
            FROM users u JOIN catches c ON c.user_id = u.id AND c.status = 'verified' AND c.is_skunk = 0 AND c.created >= ?
            WHERE 1=1{c_sql}
            GROUP BY u.id, u.nickname, u.city, u.rep ORDER BY score DESC LIMIT 50""", args))}
    if kind == 'ponds':
        c_sql = ' AND p.city = ?' if city else ''
        args = (now() - 30 * 86400, city) if city else (now() - 30 * 86400,)
        items = rows(db.execute(f"""
            SELECT p.id, p.name, p.city, u.nickname owner_name, u.rep owner_rep,
              (SELECT ROUND(AVG(stars), 1) FROM reviews WHERE target_type = 'pond' AND target_id = p.id) stars,
              (SELECT COUNT(*) FROM reviews WHERE target_type = 'pond' AND target_id = p.id) n_review,
              (SELECT COUNT(*) FROM catches WHERE pond_id = p.id AND status = 'verified' AND created >= ?) n_catch,
              (SELECT COUNT(*) FROM stockings WHERE pond_id = p.id AND status = 'disputed') n_disputed
            FROM ponds p JOIN users u ON u.id = p.owner_id WHERE p.status = 'active'{c_sql}""", args))
        for p in items:   # 口碑 + 上鱼 + 塘主信誉 - 虚假放鱼
            p['score'] = round((p['stars'] or 3) * 20 + p['n_catch'] * 5 + (p['owner_rep'] - 100) / 5 - p['n_disputed'] * 15)
        return {'items': sorted(items, key=lambda x: x['score'], reverse=True)}
    if kind == 'products':
        if city:
            items = rows(db.execute("""
                SELECT pr.id, pr.name, pr.category, pr.price, u.nickname seller_name,
                  (SELECT ROUND(AVG(stars), 1) FROM reviews WHERE target_type = 'product' AND target_id = pr.id) stars,
                  (SELECT COUNT(*) FROM catches c LEFT JOIN ponds pd ON pd.id = c.pond_id
                   WHERE c.bait_product_id = pr.id AND c.status = 'verified' AND pd.city = ?) n_catch
                FROM products pr JOIN users u ON u.id = pr.seller_id""", (city,)))
        else:
            items = rows(db.execute("""
                SELECT pr.id, pr.name, pr.category, pr.price, u.nickname seller_name,
                  (SELECT ROUND(AVG(stars), 1) FROM reviews WHERE target_type = 'product' AND target_id = pr.id) stars,
                  (SELECT COUNT(*) FROM catches WHERE bait_product_id = pr.id AND status = 'verified') n_catch
                FROM products pr JOIN users u ON u.id = pr.seller_id"""))
        for p in items:   # 实战渔获权重高于打分，商家买不到
            p['score'] = round(p['n_catch'] * 10 + (p['stars'] or 0) * 10)
        return {'items': sorted(items, key=lambda x: x['score'], reverse=True)}
    if kind == 'teams':
        c_sql = 'WHERE t.city = ?' if city else ''
        args = (city,) if city else ()
        items = rows(db.execute(f"""
            SELECT t.id, t.name, t.city, t.slogan, u.nickname captain_name,
              (SELECT COUNT(*) FROM team_members WHERE team_id = t.id) n_members,
              (SELECT COUNT(*) FROM catches c JOIN team_members tm ON tm.user_id = c.user_id
               WHERE tm.team_id = t.id AND c.status = 'verified') n_catch,
              COALESCE((SELECT SUM(10 + ROUND(c.weight * 2)) FROM catches c JOIN team_members tm ON tm.user_id = c.user_id
                        WHERE tm.team_id = t.id AND c.status = 'verified'), 0) score,
              EXISTS(SELECT 1 FROM team_members WHERE team_id = t.id AND user_id = ?) joined
            FROM teams t JOIN users u ON u.id = t.captain_id {c_sql}
            ORDER BY score DESC, n_members DESC""", (me['id'],) + args))
        return {'items': items}
    raise ApiError(404, '未知榜单')


def h_teams(db, me, q, body):
    return h_rank(db, me, q, body, 'teams')


def h_team_new(db, me, q, body):
    name = (body.get('name') or '').strip()[:20]
    if not name:
        raise ApiError(400, '请填写战队名称')
    city = (body.get('city') or me.get('city') or '杭州').strip()[:12]
    slogan = (body.get('slogan') or '爆护不空军').strip()[:40]
    cur = db.execute('INSERT INTO teams(name, city, captain_id, slogan, created) VALUES (?,?,?,?,?)',
                     (name, city, me['id'], slogan, now()))
    tid = cur.lastrowid
    db.execute('DELETE FROM team_members WHERE user_id = ?', (me['id'],))
    db.execute('INSERT INTO team_members VALUES (?,?,?)', (tid, me['id'], now()))
    return {'id': tid}


def h_team_join(db, me, q, body, tid):
    if not one(db, 'SELECT id FROM teams WHERE id = ?', (tid,)):
        raise ApiError(404, '战队不存在')
    db.execute('DELETE FROM team_members WHERE user_id = ?', (me['id'],))
    db.execute('INSERT INTO team_members VALUES (?,?,?)', (tid, me['id'], now()))
    return {'ok': True}


def h_pending(db, me, q, body):
    catches = with_tally(db, rows(db.execute(CATCH_SELECT + " WHERE c.status = 'pending' ORDER BY c.id DESC")), 'catch', me)
    stockings = with_tally(db, rows(db.execute("""
        SELECT s.*, p.name pond_name, u.nickname FROM stockings s
        JOIN ponds p ON p.id = s.pond_id JOIN users u ON u.id = s.owner_id
        WHERE s.status = 'pending' ORDER BY s.id DESC""")), 'stocking', me)
    ponds = with_tally(db, rows(db.execute("""
        SELECT p.*, u.nickname owner_name, u.rep owner_rep FROM ponds p
        JOIN users u ON u.id = p.owner_id WHERE p.status = 'pending' ORDER BY p.id DESC""")), 'pond', me)
    items = sorted(catches + stockings + ponds, key=lambda x: x['created'], reverse=True)
    return {'items': items, 'me': me}


def h_contests(db, me, q, body):
    items = [settle_contest(db, c) for c in rows(db.execute("""
        SELECT c.*, p.name pond_name,
          (SELECT COUNT(*) FROM entries WHERE contest_id = c.id) n_entries,
          (SELECT COUNT(*) FROM sponsors WHERE contest_id = c.id) n_sponsors
        FROM contests c JOIN ponds p ON p.id = c.pond_id ORDER BY c.status = 'open' DESC, c.id DESC"""))]
    return {'items': items}


def h_users(db, me, q, body):
    return {'items': rows(db.execute('SELECT id, nickname, city, is_owner, is_seller, rep, points FROM users ORDER BY rep DESC'))}


ROUTES = [
    ('GET', r'/api/rules', h_rules),
    ('GET', r'/api/cities', h_cities),
    ('GET', r'/api/forecast', h_forecast),
    ('POST', r'/api/ai/rig', h_ai_rig),
    ('POST', r'/api/ai/voice_log', h_ai_voice_log),
    ('POST', r'/api/ai/icebreak', h_ai_icebreak),
    ('GET', r'/api/ai/matches', h_ai_matches),
    ('GET', r'/api/chain/verify', h_chain_verify),
    ('POST', r'/api/bite_tick', h_bite_tick),
    ('POST', r'/api/eco/report', h_eco_report),
    ('GET', r'/api/eco/alerts', h_eco_alerts),
    ('GET', r'/api/dataset/export', h_dataset_export),
    ('POST', r'/api/pings', h_ping_send),
    ('GET', r'/api/pings', h_pings_list),
    ('POST', r'/api/ai/identify', h_ai_identify),
    ('GET', r'/api/ai/chat', h_ai_chat_list),
    ('POST', r'/api/ai/chat', h_ai_chat_send),
    ('POST', r'/api/ai/chat/clear', h_ai_chat_clear),
    ('GET', r'/api/pk', h_pk_list),
    ('POST', r'/api/pk', h_pk_new),
    ('POST', r'/api/pk/(\d+)/play', h_pk_play),
    ('GET', r'/api/challenges', h_challenges),
    ('POST', r'/api/challenges/(\w+)/claim', h_challenge_claim),
    ('GET', r'/api/arena/trophies', h_arena_trophies),
    ('GET', r'/api/my/spots', h_my_spots),
    ('GET', r'/api/me', h_me),
    ('POST', r'/api/me', h_me_update),
    ('POST', r'/api/upload', h_upload),
    ('GET', r'/api/feed', h_feed),
    ('GET', r'/api/pending', h_pending),
    ('GET', r'/api/appeals', h_appeals),
    ('POST', r'/api/appeals', h_appeal_new),
    ('POST', r'/api/appeals/(\d+)/vote', h_appeal_vote),
    ('GET', r'/api/users', h_users),
    ('POST', r'/api/catches', h_catch_new),
    ('GET', r'/api/catches/(\d+)', h_catch_one),
    ('POST', r'/api/vote', h_vote),
    ('POST', r'/api/reviews', h_review),
    ('GET', r'/api/ponds', h_ponds),
    ('POST', r'/api/ponds', h_pond_new),
    ('GET', r'/api/ponds/(\d+)', h_pond),
    ('POST', r'/api/ponds/(\d+)/alert', h_pond_alert),
    ('POST', r'/api/ponds/(\d+)/sessions', h_session_new),
    ('POST', r'/api/sessions/(\d+)/signup', h_session_signup),
    ('POST', r'/api/ponds/(\d+)/carpools', h_carpool_new),
    ('POST', r'/api/carpools/(\d+)/join', h_carpool_join),
    ('POST', r'/api/ponds/(\d+)/bounties', h_bounty_new),
    ('POST', r'/api/stockings', h_stocking_new),
    ('POST', r'/api/stockings/(\d+)/witness', h_stocking_witness),
    ('GET', r'/api/products', h_products),
    ('POST', r'/api/products', h_product_new),
    ('GET', r'/api/products/(\d+)', h_product),
    ('GET', r'/api/contests', h_contests),
    ('POST', r'/api/contests', h_contest_new),
    ('GET', r'/api/contests/(\d+)', h_contest),
    ('POST', r'/api/contests/(\d+)/join', h_contest_join),
    ('POST', r'/api/contests/(\d+)/sponsor', h_contest_sponsor),
    ('GET', r'/api/teams', h_teams),
    ('POST', r'/api/teams', h_team_new),
    ('POST', r'/api/teams/(\d+)/join', h_team_join),
    ('GET', r'/api/rank/(\w+)', h_rank),
]


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, method):
        url = urlparse(self.path)
        if method == 'GET' and url.path == '/health':
            return self._send(200, {'ok': True, 'ts': now(), 'db': 'mysql' if db_adapter.is_mysql_enabled() else 'sqlite'})
        if method == 'GET' and url.path in ('/', '/index.html'):
            return self._serve_web()
        if method == 'GET' and url.path.startswith('/uploads/'):
            return self._static(url.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        body = {}
        if method == 'POST':
            n = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                return self._send(400, {'error': 'JSON 格式错误'})
        if url.path == '/api/wxlogin' and method == 'POST':
            with lock:
                db = connect()
                try:
                    result = h_wxlogin(db, q, body)
                    db.commit()
                    return self._send(200, result)
                except ApiError as e:
                    db.rollback()
                    return self._send(e.status, {'error': e.msg})
                finally:
                    db.close()
        uid = (self.headers.get('X-User') or '').strip()
        if not re.fullmatch(r'[\w-]{4,64}', uid):
            return self._send(401, {'error': '缺少用户身份'})
        with lock:
            db = connect()
            try:
                if url.path == '/api/login' and method == 'POST':
                    result = h_login(db, uid, q, body)
                else:
                    me = one(db, 'SELECT * FROM users WHERE id = ?', (uid,))
                    if not me:
                        raise ApiError(401, '请先登录')
                    for m, pattern, fn in ROUTES:
                        match = re.fullmatch(pattern, url.path)
                        if m == method and match:
                            args = [int(a) if a.isdigit() else a for a in match.groups()]
                            result = fn(db, me, q, body, *args)
                            break
                    else:
                        raise ApiError(404, '接口不存在')
                db.commit()
                self._send(200, result)
            except ApiError as e:
                db.rollback()
                self._send(e.status, {'error': e.msg})
            except (ValueError, TypeError) as e:
                db.rollback()
                self._send(400, {'error': f'参数错误: {e}'})
            finally:
                db.close()

    def _static(self, path):
        name = os.path.basename(path)
        fp = os.path.join(UPLOAD_DIR, name)
        if not re.fullmatch(r'[0-9a-f]{32}\.(jpg|jpeg|png)', name) or not os.path.exists(fp):
            return self._send(404, {'error': 'not found'})
        with open(fp, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'image/png' if name.endswith('png') else 'image/jpeg')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _serve_web(self):
        fp = os.path.join(ROOT, 'web', 'index.html')
        if not os.path.exists(fp):
            return self._send(404, {'error': 'web preview not found'})
        with open(fp, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-User')
        self.end_headers()

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def log_message(self, fmt, *args):
        print(f'[{time.strftime("%H:%M:%S")}] {self.command} {self.path} -> {args[1] if len(args) > 1 else ""}')


def migrate(db):
    """兼容旧版数据库：安全补齐新增列（同时支持 SQLite 与 MySQL）。"""
    db_adapter.migrate_columns(db, [
        ('users', 'city', "TEXT DEFAULT '杭州'", "VARCHAR(32) DEFAULT '杭州'"),
        ('ponds', 'city', "TEXT DEFAULT '杭州'", "VARCHAR(32) DEFAULT '杭州'"),
        ('catches', 'is_live', 'INT DEFAULT 0', 'INT DEFAULT 0'),
        ('catches', 'is_skunk', 'INT DEFAULT 0', 'INT DEFAULT 0'),
        ('catches', 'is_private', 'INT DEFAULT 0', 'INT DEFAULT 0'),
        ('catches', 'video', "TEXT DEFAULT ''", "VARCHAR(512) DEFAULT ''"),
        ('catches', 'lat', 'REAL', 'DOUBLE'),
        ('catches', 'lon', 'REAL', 'DOUBLE'),
        ('catches', 'cost', 'REAL DEFAULT 0', 'DOUBLE DEFAULT 0'),
    ])


def seed(db):
    if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
        return
    t = now()
    users = [('seed_mod1', '老张(版主)', '杭州', 0, 0, 260, 320),
             ('seed_mod2', '钓鱼佬阿强', '北京', 0, 0, 230, 210),
             ('seed_owner', '青山湖塘主', '杭州', 1, 0, 150, 40),
             ('seed_seller', '老鬼饵料店', '上海', 0, 1, 140, 20),
             ('seed_angler', '新手小李', '杭州', 0, 0, 100, 15)]
    db.executemany('INSERT INTO users(id, nickname, city, is_owner, is_seller, rep, points, created) VALUES (?,?,?,?,?,?,?,?)',
                   [u + (t - 30 * 86400,) for u in users])
    db.executemany("""INSERT INTO ponds(id, owner_id, name, city, lat, lon, price, intro, species, status, created)
                      VALUES (?,?,?,?,?,?,?,?,?,?,?)""", [
        (1, 'seed_owner', '青山湖垂钓园', '杭州', 30.274, 120.155, '80元/天', '水深2-3米，鲫鲤为主，周末放鱼。', '鲫鱼,鲤鱼,草鱼', 'active', t - 20 * 86400),
        (2, 'seed_owner', '东湖黑坑', '杭州', 30.305, 120.205, '150元/4小时', '新开黑坑，主打大鲤鱼。', '鲤鱼,青鱼', 'pending', t - 86400),
        (3, 'seed_owner', '怀柔水库钓场', '北京', 40.320, 116.630, '100元/天', '山泉活水，大草鱼和翘嘴多。', '草鱼,翘嘴,鲤鱼', 'active', t - 15 * 86400),
        (4, 'seed_owner', '淀山湖路亚基地', '上海', 31.115, 120.960, '120元/天', '专注路亚鲈鱼与翘嘴，标点清晰。', '鲈鱼,翘嘴,黑鱼', 'active', t - 12 * 86400),
    ])
    db.execute("INSERT INTO votes VALUES ('pond', 2, 'seed_angler', 1, 1, ?)", (t,))
    db.executemany('INSERT INTO products(id, seller_id, name, category, price, intro, created) VALUES (?,?,?,?,?,?,?)', [
        (1, 'seed_seller', '九一八 鲫鱼腥香饵', '饵料', 18, '腥香型，春秋鲫鱼专攻。', t - 10 * 86400),
        (2, 'seed_seller', '野战蓝鲫', '饵料', 15, '雾化好，野钓通用。', t - 10 * 86400),
        (3, 'seed_seller', '3.6米 台钓竿', '渔具', 168, '28调，新手友好。', t - 10 * 86400),
    ])
    db.executemany("""INSERT INTO catches(user_id, pond_id, species, weight, length, bait, bait_product_id, photo, is_live, status, created)
                      VALUES (?,?,?,?,?,?,?,?,?,?,?)""", [
        ('seed_mod1', 1, '鲤鱼', 6.2, 58, '', 1, '/uploads/00000000000000000000000000000001.jpg', 1, 'verified', t - 3 * 86400),
        ('seed_mod2', 3, '鲫鱼', 1.1, 26, '', 2, '/uploads/00000000000000000000000000000003.jpg', 1, 'verified', t - 2 * 86400),
        ('seed_mod1', 1, '草鱼', 8.5, 70, '玉米', None, '/uploads/00000000000000000000000000000002.jpg', 1, 'verified', t - 86400),
        ('seed_angler', 1, '鲫鱼', 0.8, 22, '', 1, '/uploads/00000000000000000000000000000001.jpg', 1, 'pending', t - 3600),
        ('seed_angler', 1, '黑鱼', 4.6, 52, '雷蛙', None, '', 0, 'rejected', t - 7200),
    ])
    db.executemany("INSERT INTO votes VALUES ('catch', 4, ?, 1, 1, ?)", [('seed_owner', t), ('seed_seller', t)])
    db.execute("INSERT INTO appeals(target_type, target_id, user_id, reason, status, created) VALUES ('catch', 5, 'seed_angler', '当时有带电子秤称重，被同行恶意点存疑了，请版主复核', 'open', ?)", (t - 1800,))
    db.executemany('INSERT INTO reviews VALUES (?,?,?,?,?,?)', [
        ('pond', 1, 'seed_mod1', 5, '放鱼实在，塘主人不错', t), ('pond', 1, 'seed_angler', 4, '周末人多', t),
        ('pond', 3, 'seed_mod2', 5, '水很清，鱼劲大', t),
        ('product', 1, 'seed_mod2', 5, '春天鲫鱼很爱吃', t)])
    db.execute("INSERT INTO stockings(pond_id, owner_id, species, kg, status, created) VALUES (1,'seed_owner','鲫鱼',200,'confirmed',?)", (t - 5 * 86400,))
    db.execute("INSERT INTO stockings(pond_id, owner_id, species, kg, created) VALUES (1,'seed_owner','鲤鱼',300,?)", (t - 7200,))
    db.execute("""INSERT INTO contests(id, pond_id, host_id, title, metric, start_ts, end_ts, prize, created)
                  VALUES (1, 1, 'seed_owner', '青山湖周末单尾王', 'max_weight', ?, ?, '冠军免费钓 3 天', ?)""",
               (t - 4 * 86400, t + 3 * 86400, t - 4 * 86400))
    db.executemany('INSERT INTO entries VALUES (1, ?, ?)', [('seed_mod1', t), ('seed_mod2', t), ('seed_angler', t)])
    db.execute("INSERT INTO sponsors VALUES (1, 'seed_seller', 1, '亚军送饵料 5 包', ?)", (t,))
    db.executemany('INSERT INTO teams(id, name, city, captain_id, slogan, created) VALUES (?,?,?,?,?,?)', [
        (1, '钱塘爆护队', '杭州', 'seed_mod1', '周六不爆护不回家', t - 10 * 86400),
        (2, '京城路亚团', '北京', 'seed_mod2', '专攻水库米级大物', t - 8 * 86400),
    ])
    db.executemany('INSERT INTO team_members VALUES (?,?,?)', [
        (1, 'seed_mod1', t), (1, 'seed_angler', t), (2, 'seed_mod2', t),
    ])
    db.execute("INSERT INTO pond_sessions(id, pond_id, owner_id, title, go_date, fish_kg, max_slots, fee, created) VALUES (1, 1, 'seed_owner', '周六放鱼800斤正钓场', '本周六 07:00', 800, 30, '150元/场', ?)", (t - 3600,))
    db.execute("INSERT INTO session_signups VALUES (1, 'seed_mod1', ?)", (t - 1800,))
    db.execute("INSERT INTO carpools(id, pond_id, user_id, go_date, area, seats, note, created) VALUES (1, 1, 'seed_mod1', '明天 05:30', '杭州滨江出发', 2, '有车2空位，顺路捎带互抄鱼', ?)", (t - 1200,))
    db.execute("INSERT INTO stocking_witnesses VALUES (1, 'seed_mod1', ?)", (t - 3 * 86400,))
    db.execute("INSERT INTO stocking_witnesses VALUES (1, 'seed_angler', ?)", (t - 3 * 86400,))
    bh0 = append_block(db, 'territory_takeover', 'seed_mod1', 'pond', 1, '老张(版主) 以 8.5斤草鱼插旗占领「青山湖垂钓园」')
    bh1 = append_block(db, 'bounty_created', 'seed_seller', 'bounty', 1, '老鬼饵料店 悬赏：青山湖首尾≥10斤草鱼奖碳素竿')
    db.execute("INSERT INTO bounties(id, pond_id, sponsor_id, title, species, min_weight, prize, status, block_hash, created) VALUES (1, 1, 'seed_seller', '青山湖10斤巨物悬赏', '草鱼', 10.0, '碳素综合竿1支 + 饵料5包', 'open', ?, ?)", (bh1, t - 3600))


def main():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    db_adapter.ensure_mysql_database()
    db = connect()
    db.executescript(SCHEMA)
    migrate(db)
    seed(db)
    db.commit()
    db.close()
    backend = 'MySQL (持久化)' if db_adapter.is_mysql_enabled() else f'SQLite ({DB_PATH})'
    print(f'钓鱼脑后端已启动： http://0.0.0.0:{PORT}   数据库: {backend}   (Ctrl+C 停止)')
    ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()


if __name__ == '__main__':
    main()
