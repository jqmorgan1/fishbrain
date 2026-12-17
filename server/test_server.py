"""冒烟测试：py test_server.py（使用临时数据库，不影响正式数据）"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402

tmp = tempfile.mkdtemp()
server.DB_PATH = os.path.join(tmp, 't.db')
server.UPLOAD_DIR = os.path.join(tmp, 'up')
os.makedirs(server.UPLOAD_DIR)
db = server.connect(); db.executescript(server.SCHEMA); server.seed(db); db.commit(); db.close()
httpd = server.ThreadingHTTPServer(('127.0.0.1', 8799), server.Handler)
server.Handler.log_message = lambda *a: None
threading.Thread(target=httpd.serve_forever, daemon=True).start()


def call(method, path, uid, body=None):
    req = urllib.request.Request('http://127.0.0.1:8799' + path, method=method,
                                 data=json.dumps(body or {}).encode() if method == 'POST' else None,
                                 headers={'X-User': uid, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def check(cond, msg):
    print(('PASS ' if cond else 'FAIL ') + msg)
    if not cond:
        global failed
        failed = True


failed = False
A, B, C = 'test_userA', 'test_userB', 'test_userC'
for u in (A, B, C):
    s, r = call('POST', '/api/login', u, {'nickname': u})
    check(s == 200 and r['rep'] == 100, f'login {u}')

s, r = call('GET', '/api/feed', A)
check(s == 200 and len(r['items']) >= 5, f'feed has {len(r["items"])} items')

# 投票让种子渔获 #4 通过（已有 2 票）
s, r = call('POST', '/api/vote', A, {'target_type': 'catch', 'target_id': 4, 'value': 1})
check(s == 200 and r['status'] == 'verified', 'vote settles catch #4 -> verified')
s, r = call('POST', '/api/vote', B, {'target_type': 'catch', 'target_id': 4, 'value': 1})
check(s == 400, 'cannot vote after verdict')
s, me = call('GET', '/api/me', A)
check(me['user']['rep'] == 101, 'correct voter +1 rep')

# 新渔获 + 自投禁止 + 判定不实
s, r = call('POST', '/api/catches', A, {'species': '青鱼', 'weight': 50, 'pond_id': 1})
cid = r['id']
check(s == 200, 'post catch')
s, r = call('POST', '/api/vote', A, {'target_type': 'catch', 'target_id': cid, 'value': 1})
check(s == 400, 'self vote blocked')
call('POST', '/api/vote', B, {'target_type': 'catch', 'target_id': cid, 'value': -1})
s, r = call('POST', '/api/vote', 'seed_mod1', {'target_type': 'catch', 'target_id': cid, 'value': -1})
check(r['status'] == 'rejected', 'mod weight x2 rejects fake catch')
s, me = call('GET', '/api/me', A)
check(me['user']['rep'] == 101 - 15, f'fake catch -15 rep (now {me["user"]["rep"]})')

# 无需人工塘主开关：任何钓友都能建点，社区确认即生效；镇塘擂主自动享有塘主管理权
s, r = call('POST', '/api/ponds', C, {'name': '测试塘', 'lat': 30, 'lon': 120, 'price': '50'})
pid = r['id']
check(s == 200, 'any angler can submit pond (pending)')
s, p1_champ = call('GET', '/api/ponds/1', 'seed_mod1')
check(p1_champ['is_owner'] is True, 'pond #1 reigning champion automatically gets manager rights')
s, r = call('POST', '/api/stockings', C, {'pond_id': pid, 'species': '鲤鱼', 'kg': 100})
check(s == 403, 'pending pond cannot post stocking')
call('POST', '/api/vote', B, {'target_type': 'pond', 'target_id': pid, 'value': 1})
s, r = call('POST', '/api/vote', 'seed_mod2', {'target_type': 'pond', 'target_id': pid, 'value': 1})
check(r['status'] == 'active', 'pond confirmed by community')
s, r = call('POST', '/api/contests', C, {'pond_id': pid, 'title': '测试赛', 'metric': 'count', 'days': 2})
contest = r['id']
check(s == 200, 'creator creates contest')

# 无需人工商家开关：好物与赞助自然融入
s, r = call('POST', '/api/products', B, {'name': '测试饵', 'price': 10})
prod = r['id']
check(s == 200, 'anyone can list gear/bait')
s, r = call('POST', f'/api/contests/{contest}/sponsor', B, {'product_id': prod, 'prize': '送 3 包'})
check(s == 200, 'anyone can sponsor contest')
s, r = call('POST', '/api/reviews', B, {'target_type': 'product', 'target_id': prod, 'stars': 5})
check(s == 400, 'seller cannot review own product')

# 比赛
call('POST', f'/api/contests/{contest}/join', A)
call('POST', '/api/catches', A, {'species': '鲤鱼', 'weight': 3, 'pond_id': pid, 'bait_product_id': prod})
s, r = call('GET', f'/api/contests/{contest}', A)
check(s == 200 and r['joined'] and len(r['ranking']) == 1 and len(r['sponsors']) == 1, 'contest ranking + sponsor')

for kind in ('anglers', 'ponds', 'products'):
    s, r = call('GET', f'/api/rank/{kind}?period=all', A)
    check(s == 200 and len(r['items']) > 0, f'rank {kind}: top = {r["items"][0].get("nickname") or r["items"][0].get("name")}')

s, r = call('POST', '/api/upload', A, {'data': 'iVBORw0KGgo=', 'ext': 'png'})
check(s == 200 and r['url'].startswith('/uploads/'), 'upload image')
s, r = call('GET', '/api/pending', A)
check(s == 200 and isinstance(r['items'], list), f'pending queue ({len(r["items"])} items)')
s, r = call('GET', '/api/contests', A)
check(s == 200 and len(r['items']) >= 2, f'contests list ({len(r["items"])} items)')
s, r = call('GET', '/api/users', A)
check(s == 200 and len(r['items']) >= 5, f'users list ({len(r["items"])} users)')
s, r = call('GET', '/api/cities', A)
check(s == 200 and '杭州' in r['items'] and '北京' in r['items'], f'cities list ({len(r["items"])})')
s, r = call('GET', '/api/forecast?city=%E6%9D%AD%E5%B7%9E', A)
check(s == 200 and 1 <= r['stars'] <= 5 and r['moon'], f'forecast stars={r["stars"]} ({r["source"]})')
s, r = call('GET', '/api/rank/ponds?city=%E5%8C%97%E4%BA%AC', A)
check(s == 200 and len(r['items']) == 1 and r['items'][0]['name'] == '怀柔水库钓场', 'city rank filter (北京)')

# 错判申诉 + 版主仲裁池
s, r = call('POST', '/api/appeals', A, {'target_type': 'catch', 'target_id': cid, 'reason': '确实有秤，请版主复核'})
aid = r.get('id')
check(s == 200 and aid, f'user files appeal #{aid} (deposit -5 rep)')
s, r = call('POST', f'/api/appeals/{aid}/vote', B, {'value': 1})
check(s == 403, 'non-mod cannot vote on appeal')
call('POST', f'/api/appeals/{aid}/vote', 'seed_mod1', {'value': 1})
s, r = call('POST', f'/api/appeals/{aid}/vote', 'seed_mod2', {'value': 1})
check(s == 200 and r['status'] == 'overturned', '2 mods overturn appeal')
s, r = call('GET', '/api/appeals', 'seed_mod1')
check(s == 200 and any(x['id'] == aid and x['status'] == 'overturned' for x in r['items']), 'appeals list shows overturned')

s, r = call('GET', '/api/ponds/1', A)
check(s == 200 and r['pond'].get('champion') and r['pond']['champion']['weight'] == 50.0, f'pond #1 champion updated to {r["pond"]["champion"]["weight"]} jin after overturn')
s, r = call('POST', '/api/teams', A, {'name': '西湖夜钓帮', 'city': '杭州', 'slogan': '只钓大货'})
tid = r.get('id')
check(s == 200 and tid, f'create team #{tid}')
s, r = call('POST', f'/api/teams/{tid}/join', B)
check(s == 200, 'user B joins team')
s, r = call('GET', '/api/rank/teams', A)
check(s == 200 and len(r['items']) >= 3, f'team rank ({len(r["items"])} teams)')

s, r = call('GET', '/api/catches/1', A)
check(s == 200 and r['item']['is_live'] == 1, 'catch #1 detail with is_live=1')

# 防小号互刷：A 刚给 seed_angler 的 catch #4 投过赞成票，24h 内再给 seed_angler 新渔获投赞成票应被拦截
s, r = call('POST', '/api/catches', 'seed_angler', {'species': '鲤鱼', 'weight': 2.5, 'pond_id': 1, 'is_live': 1})
cid_live = r['id']
s, r = call('POST', '/api/vote', A, {'target_type': 'catch', 'target_id': cid_live, 'value': 1})
check(s == 400 and '24小时' in r.get('error', ''), 'anti-collusion blocks 2nd upvote to same user within 24h')

# 空军打卡 + 个人 PB 鱼种图鉴 + /health
s, r = call('POST', '/api/catches', A, {'is_skunk': True, 'pond_id': 1, 'bait': '蚯蚓'})
check(s == 200 and r['is_skunk'] == 1, 'skunk check-in posted')
s, me_full = call('GET', '/api/me', A)
check(s == 200 and me_full['skunk_count'] == 1 and len(me_full['catalog']) == 12, f'me catalog (12 species, unlocked={me_full["unlocked_count"]}, skunk={me_full["skunk_count"]})')
s, r = call('GET', '/health', A)
check(s == 200 and r['ok'] is True, '/health endpoint ok')

# 2.0: 24h鱼情曲线 + AI识鱼 + 钓点AI攻略 + 5回合PK + 挑战任务 + AI钓手对话历史
s, fc = call('GET', '/api/forecast?city=%E6%9D%AD%E5%B7%9E', A)
check(s == 200 and len(fc.get('curve', [])) == 24 and 0 <= fc.get('ai_score', -1) <= 100 and len(fc.get('best_windows', [])) == 2,
      f'forecast 2.0 curve=24 ai_score={fc.get("ai_score")} windows={fc.get("best_windows")}')
s, idf = call('POST', '/api/ai/identify', A, {'hint': '草鱼', 'is_live': True})
check(s == 200 and idf['species'] == '草鱼' and idf['trust_score'] >= 90, f'ai identify ({idf["species"]}, trust={idf["trust_score"]})')
s, pd = call('GET', '/api/ponds/1', A)
check(s == 200 and pd.get('ai_guide') and pd['ai_guide'].get('bait_plan'), 'pond #1 includes ai_guide')

s, pk = call('POST', '/api/pk', A, {'opp_id': 'seed_mod1'})
mid = pk['match']['id']
check(s == 200 and len(pk['match']['rounds']) == 5, f'5-round PK #{mid} started')
for r_i in range(5):
    best = pk['match']['rounds'][r_i]['best']
    s, pr = call('POST', f'/api/pk/{mid}/play', A, {'choice': best})
check(s == 200 and pr['status'] in ('won', 'lost') and pr['cur_round'] == 5, f'5-round PK finished ({pr["status"]} {pr["user_wins"]}:{pr["opp_wins"]})')

s, ch = call('GET', '/api/challenges', A)
check(s == 200 and len(ch['items']) == 4, 'challenges list (4 missions)')
s, cl = call('POST', '/api/challenges/pk_1/claim', A)
check(s == 200 and cl['pts'] == 25, 'claim pk_1 challenge (+25 pts)')

s, cr = call('POST', '/api/ai/chat', A, {'message': '怎么调漂钓大鲤鱼？'})
check(s == 200 and len(cr['reply']) > 10, 'ai chat reply ok')
s, clist = call('GET', '/api/ai/chat', A)
check(s == 200 and len(clist['items']) == 2, 'ai chat history saved (2 msgs)')
s, _ = call('POST', '/api/ai/chat/clear', A)
check(s == 200, 'ai chat cleared')

# 未来3天鱼情预测 + 私密标点（防泄露给他人）
check(len(fc.get('days_3', [])) == 3 and any(d['is_best'] for d in fc['days_3']),
      f'3-day forecast: {[(d["label"], d["score"]) for d in fc.get("days_3", [])]}')
s, pv = call('POST', '/api/catches', A, {'species': '草鱼', 'weight': 9.2, 'is_private': True, 'lat': 30.251, 'lon': 120.112})
check(s == 200 and pv.get('id'), 'post private catch with GPS')
s, my_sp = call('GET', '/api/my/spots', A)
check(s == 200 and len(my_sp['items']) == 1 and my_sp['items'][0]['lat'] == 30.251, 'owner sees private GPS spot')
s, b_sp = call('GET', '/api/my/spots', B)
check(s == 200 and len(b_sp['items']) == 0, 'other user cannot see A private spots')
s, b_fd = call('GET', '/api/feed', B)
pv_in_b = [x for x in b_fd['items'] if x.get('id') == pv['id'] and x.get('type') == 'catch']
check(bool(pv_in_b) and pv_in_b[0]['lat'] is None and '私密' in (pv_in_b[0].get('pond_name') or ''), 'private GPS masked in public feed')

# 1-6 高频钓鱼佬功能验证
check(bool(fc.get('tide_tip')), f'tide window tip: {fc.get("tide_tip")}')
s, rig = call('POST', '/api/ai/rig', A, {'species': '草鱼', 'scene': '黑坑'})
check(s == 200 and rig['plan']['main_line'] and rig['plan']['bait_formula'], '3s AI rig/bait calculator ok')
s, al = call('POST', '/api/ponds/1/alert', A, {'kind': 'banned', 'note': '今日检修'})
check(s == 200 and any('禁钓' in t['text'] for t in al['live_tags']), 'pond banned alert shows in live_tags')
s, wt = call('POST', '/api/stockings/2/witness', A, {})
check(s == 200 and wt['witness_count'] == 1, 'stocking witness 1/2')
s, wt2 = call('POST', '/api/stockings/2/witness', B, {})
check(s == 200 and wt2['is_witnessed'] is True, 'stocking witness 2/2 gold badge')
s, ss = call('POST', '/api/ponds/1/sessions', 'seed_owner', {'title': '周日爆护场', 'go_date': '本周日 07:00', 'fish_kg': 600, 'max_slots': 20, 'fee': '120元'})
check(s == 200 and ss.get('id'), 'owner creates pond session')
s, sg = call('POST', f'/api/sessions/{ss["id"]}/signup', A, {})
check(s == 200 and sg['joined'] is True, 'angler signs up session slot')
s, cp = call('POST', '/api/ponds/1/carpools', A, {'go_date': '明天 05:30', 'area': '城西出发', 'seats': 2, 'note': '互抄鱼'})
check(s == 200 and cp.get('id'), 'angler posts carpool')
s, cpj = call('POST', f'/api/carpools/{cp["id"]}/join', B, {})
check(s == 200 and cpj['joined'] is True, 'other angler joins carpool')
s, _ = call('POST', '/api/catches', A, {'species': '鲤鱼', 'weight': 4.0, 'cost': 120})
s, me_l = call('GET', '/api/me', A)
check(s == 200 and me_l['ledger']['total_cost'] >= 120 and me_l['ledger']['trips'] >= 1, f'angler ledger ok (cost={me_l["ledger"]["total_cost"]})')

# 区块链哈希链存证 + 押金自动解锁 + AI一键破冰 + 大物悬赏自动判奖
s, chv = call('GET', '/api/chain/verify', A)
check(s == 200 and chv['valid'] is True and chv['total_blocks'] >= 4, f'SHA-256 chain verified ({chv["total_blocks"]} blocks)')
s, bn = call('POST', '/api/ponds/1/bounties', B, {'species': '青鱼', 'min_weight': 12.0, 'prize': '高端大物竿'})
check(s == 200 and bn.get('block_hash'), 'big-fish bounty written to chain')
s, ib = call('POST', '/api/ai/icebreak', A, {'species': '草鱼', 'weight': 8.5, 'pond_name': '青山湖垂钓园'})
check(s == 200 and len(ib['lines']) == 3, 'AI icebreaker 3 lines ok')
s, _ = call('POST', '/api/pings', A, {'to_id': B, 'ref_type': 'catch', 'ref_id': 1, 'text': ib['lines'][0]})
s, pgs = call('GET', '/api/pings', B)
check(s == 200 and len(pgs['items']) == 1, 'angler icebreaker ping delivered')
s, mt = call('GET', '/api/ai/matches', A)
check(s == 200 and len(mt['items']) >= 1, 'AI matchmaker ok')

# 静默数据湖 + 保护/入侵物种识别 + 水文灾情哨兵上链
s, _ = call('POST', '/api/bite_tick', A, {'pond_id': 1})
check(s == 200, 'silent bite_tick telemetry logged')
s, id_prot = call('POST', '/api/ai/identify', A, {'hint': '胭脂鱼', 'is_live': True})
check(s == 200 and id_prot.get('eco_alert', {}).get('level') == 'protected', 'protected species warning ok')
s, id_inv = call('POST', '/api/ai/identify', A, {'hint': '鳄雀鳝', 'is_live': True})
check(s == 200 and id_inv.get('eco_alert', {}).get('level') == 'invasive', 'invasive species warning ok')
s, eco = call('POST', '/api/eco/report', A, {'pond_id': 1, 'kind': 'flood', 'note': '上游突涨浑水请下游撤离'})
check(s == 200 and eco.get('block_hash'), 'eco flood alert chained')
s, chv2 = call('GET', '/api/chain/verify', A)
check(s == 200 and chv2['valid'] is True and chv2['telemetry_count'] >= 1 and chv2['eco_count'] >= 1,
      f'data lake + eco chain ok (samples={chv2["telemetry_count"]}, eco={chv2["eco_count"]})')

# 6层硬核防造假校验
s, dup1 = call('POST', '/api/catches', B, {'species': '鲤鱼', 'weight': 3.5, 'photo_hash': 'deadbeef' * 8})
check(s == 200, 'first catch with unique photo hash ok')
s, dup2 = call('POST', '/api/catches', C, {'species': '鲤鱼', 'weight': 3.5, 'photo_hash': 'deadbeef' * 8})
check(s == 400 and '重复' in dup2.get('error', '') or '发过' in dup2.get('error', ''), 'duplicate/stolen photo hash blocked')
s, giant = call('POST', '/api/catches', B, {'species': '鲫鱼', 'weight': 15.0})
check(s == 400 and '视频' in giant.get('error', ''), 'impossible giant crucian without video blocked')
s, spoof = call('POST', '/api/catches', B, {'species': '草鱼', 'weight': 5.0, 'pond_id': 1, 'is_live': True, 'lat': 39.9, 'lon': 116.4})
check(s == 200 and '定位距该钓场' in spoof.get('gps_warn', ''), 'GPS >5km mismatch strips live badge')
s, eco_dup = call('POST', '/api/eco/report', A, {'pond_id': 1, 'kind': 'pollution', 'note': 'spam'})
check(s == 429, 'eco report rate-limited within 30min')

# 数据飞轮闭环校准 + 训练集导出
s, fc_fw = call('GET', '/api/forecast', A)
check(s == 200 and fc_fw.get('flywheel', {}).get('samples', 0) >= 3, f'flywheel self-calibrated forecast ({fc_fw.get("flywheel", {}).get("note")})')
s, exp = call('GET', '/api/dataset/export', A)
check(s == 200 and exp['count'] >= 1, f'dataset export ok ({exp["count"]} samples)')
s, vl = call('POST', '/api/ai/voice_log', A, {'text': '东岸水深2.5米，嫩玉米连起两条4.5斤草鱼'})
check(s == 200 and vl['parsed']['species'] == '草鱼' and vl['parsed']['weight'] == 4.5, f'voice log parsed ok ({vl["parsed"]["summary"]})')

s, r = call('POST', '/api/wxlogin', A, {'code': 'dummy'})
check(s == 501, 'wxlogin returns 501 when env not configured')
s, r = call('GET', '/api/pond/1', A)
check(s == 404, 'unknown route 404')

httpd.shutdown()
print('\nALL PASSED' if not failed else '\nSOME FAILED')
sys.exit(1 if failed else 0)
