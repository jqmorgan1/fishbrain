"""
双模数据库适配层：
- 本地开发（未配置 MYSQL_ADDRESS / MYSQL_HOST）：自动使用 Python 内置 SQLite，零依赖开箱即用。
- 微信云托管生产环境（配置了 MYSQL_ADDRESS / MYSQL_USERNAME / MYSQL_PASSWORD）：自动切换 MySQL，
  数据独立持久化，容器休眠/重启/发版绝不丢失。
"""
import decimal
import os
import re
import sqlite3
import time

try:
    import pymysql
    import pymysql.err
    HAS_PYMYSQL = True
except ImportError:
    pymysql = None
    HAS_PYMYSQL = False

DBIntegrityError = (sqlite3.IntegrityError, pymysql.err.IntegrityError) if HAS_PYMYSQL else (sqlite3.IntegrityError,)

MYSQL_SCHEMA_STMTS = [
    """CREATE TABLE IF NOT EXISTS users(
        id VARCHAR(64) PRIMARY KEY,
        nickname VARCHAR(64),
        city VARCHAR(32) DEFAULT '杭州',
        is_owner INT DEFAULT 0,
        is_seller INT DEFAULT 0,
        rep INT DEFAULT 100,
        points INT DEFAULT 0,
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS ponds(
        id INT AUTO_INCREMENT PRIMARY KEY,
        owner_id VARCHAR(64),
        name VARCHAR(64),
        city VARCHAR(32) DEFAULT '杭州',
        lat DOUBLE,
        lon DOUBLE,
        price VARCHAR(64),
        intro TEXT,
        species VARCHAR(128),
        status VARCHAR(32) DEFAULT 'pending',
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS stockings(
        id INT AUTO_INCREMENT PRIMARY KEY,
        pond_id INT,
        owner_id VARCHAR(64),
        species VARCHAR(64),
        kg DOUBLE,
        status VARCHAR(32) DEFAULT 'pending',
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS catches(
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id VARCHAR(64),
        pond_id INT,
        species VARCHAR(64),
        weight DOUBLE,
        length DOUBLE,
        bait VARCHAR(128),
        bait_product_id INT,
        photo VARCHAR(512) DEFAULT '',
        video VARCHAR(512) DEFAULT '',
        is_live INT DEFAULT 0,
        is_skunk INT DEFAULT 0,
        is_private INT DEFAULT 0,
        lat DOUBLE,
        lon DOUBLE,
        cost DOUBLE DEFAULT 0,
        status VARCHAR(32) DEFAULT 'pending',
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS votes(
        target_type VARCHAR(32),
        target_id INT,
        user_id VARCHAR(64),
        value INT,
        weight INT,
        created BIGINT,
        PRIMARY KEY(target_type, target_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS appeals(
        id INT AUTO_INCREMENT PRIMARY KEY,
        target_type VARCHAR(32),
        target_id INT,
        user_id VARCHAR(64),
        reason TEXT,
        status VARCHAR(32) DEFAULT 'open',
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS appeal_votes(
        appeal_id INT,
        user_id VARCHAR(64),
        value INT,
        created BIGINT,
        PRIMARY KEY(appeal_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS reviews(
        target_type VARCHAR(32),
        target_id INT,
        user_id VARCHAR(64),
        stars INT,
        text TEXT,
        created BIGINT,
        PRIMARY KEY(target_type, target_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS products(
        id INT AUTO_INCREMENT PRIMARY KEY,
        seller_id VARCHAR(64),
        name VARCHAR(64),
        category VARCHAR(32),
        price DOUBLE,
        intro TEXT,
        photo VARCHAR(512) DEFAULT '',
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS contests(
        id INT AUTO_INCREMENT PRIMARY KEY,
        pond_id INT,
        host_id VARCHAR(64),
        title VARCHAR(64),
        metric VARCHAR(32),
        start_ts BIGINT,
        end_ts BIGINT,
        prize VARCHAR(128),
        status VARCHAR(32) DEFAULT 'open',
        winner_id VARCHAR(64),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS sponsors(
        contest_id INT,
        seller_id VARCHAR(64),
        product_id INT,
        prize VARCHAR(128),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS entries(
        contest_id INT,
        user_id VARCHAR(64),
        created BIGINT,
        PRIMARY KEY(contest_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS events(
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id VARCHAR(64),
        delta_rep INT,
        delta_points INT,
        reason VARCHAR(255),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS teams(
        id INT AUTO_INCREMENT PRIMARY KEY,
        name VARCHAR(64),
        city VARCHAR(32) DEFAULT '杭州',
        captain_id VARCHAR(64),
        slogan VARCHAR(128),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS team_members(
        team_id INT,
        user_id VARCHAR(64),
        created BIGINT,
        PRIMARY KEY(team_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS pk_matches(
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id VARCHAR(64),
        opp_id VARCHAR(64),
        opp_name VARCHAR(64),
        rounds_json TEXT,
        cur_round INT DEFAULT 0,
        user_wins INT DEFAULT 0,
        opp_wins INT DEFAULT 0,
        status VARCHAR(32) DEFAULT 'open',
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS challenge_claims(
        user_id VARCHAR(64),
        ch_key VARCHAR(64),
        created BIGINT,
        PRIMARY KEY(user_id, ch_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS ai_messages(
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id VARCHAR(64),
        role VARCHAR(32),
        content TEXT,
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS pond_alerts(
        id INT AUTO_INCREMENT PRIMARY KEY,
        pond_id INT,
        user_id VARCHAR(64),
        kind VARCHAR(32),
        note VARCHAR(128),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS stocking_witnesses(
        stocking_id INT,
        user_id VARCHAR(64),
        created BIGINT,
        PRIMARY KEY(stocking_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS pond_sessions(
        id INT AUTO_INCREMENT PRIMARY KEY,
        pond_id INT,
        owner_id VARCHAR(64),
        title VARCHAR(64),
        go_date VARCHAR(32),
        fish_kg DOUBLE,
        max_slots INT,
        fee VARCHAR(32),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS session_signups(
        session_id INT,
        user_id VARCHAR(64),
        created BIGINT,
        PRIMARY KEY(session_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS carpools(
        id INT AUTO_INCREMENT PRIMARY KEY,
        pond_id INT,
        user_id VARCHAR(64),
        go_date VARCHAR(32),
        area VARCHAR(64),
        seats INT,
        note VARCHAR(128),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS carpool_joins(
        carpool_id INT,
        user_id VARCHAR(64),
        created BIGINT,
        PRIMARY KEY(carpool_id, user_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS chain_blocks(
        id INT AUTO_INCREMENT PRIMARY KEY,
        prev_hash VARCHAR(64),
        block_hash VARCHAR(64),
        action VARCHAR(32),
        actor_id VARCHAR(64),
        ref_type VARCHAR(32),
        ref_id INT,
        summary VARCHAR(160),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS escrow_locks(
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id VARCHAR(64),
        ref_type VARCHAR(32),
        ref_id INT,
        pond_id INT,
        amount INT,
        status VARCHAR(24) DEFAULT 'locked',
        block_hash VARCHAR(64),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS bounties(
        id INT AUTO_INCREMENT PRIMARY KEY,
        pond_id INT,
        sponsor_id VARCHAR(64),
        title VARCHAR(64),
        species VARCHAR(32),
        min_weight DOUBLE,
        prize VARCHAR(128),
        status VARCHAR(24) DEFAULT 'open',
        winner_id VARCHAR(64),
        block_hash VARCHAR(64),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS pings(
        id INT AUTO_INCREMENT PRIMARY KEY,
        from_id VARCHAR(64),
        to_id VARCHAR(64),
        ref_type VARCHAR(32),
        ref_id INT,
        text VARCHAR(160),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS telemetry_samples(
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id VARCHAR(64),
        pond_id INT,
        lat DOUBLE,
        lon DOUBLE,
        temp DOUBLE,
        pressure DOUBLE,
        dp DOUBLE,
        wind DOUBLE,
        species VARCHAR(64),
        weight DOUBLE,
        bait VARCHAR(128),
        is_skunk INT DEFAULT 0,
        event_type VARCHAR(24),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS eco_reports(
        id INT AUTO_INCREMENT PRIMARY KEY,
        pond_id INT,
        user_id VARCHAR(64),
        kind VARCHAR(32),
        lat DOUBLE,
        lon DOUBLE,
        photo VARCHAR(512) DEFAULT '',
        note VARCHAR(160),
        block_hash VARCHAR(64),
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS media_hashes(
        photo_hash VARCHAR(64) PRIMARY KEY,
        user_id VARCHAR(64),
        catch_id INT,
        created BIGINT
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
]


def _normalize_val(v):
    if isinstance(v, decimal.Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


class DBRow(dict):
    """兼容 sqlite3.Row：同时支持 row['col']、dict(row) 和 row[0] 按位置取值。"""
    def __init__(self, cols, vals):
        norm = [_normalize_val(v) for v in vals]
        super().__init__(zip(cols, norm))
        self._vals = norm

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._vals[key]
        return super().__getitem__(key)


def translate_sql_to_mysql(sql):
    """把 server.py 中的 SQLite 语法安全转换为 MySQL 语法。"""
    s = sql
    s = re.sub(r'\bINSERT\s+OR\s+REPLACE\s+INTO\b', 'REPLACE INTO', s, flags=re.IGNORECASE)
    s = re.sub(r'\bINSERT\s+OR\s+IGNORE\s+INTO\b', 'INSERT IGNORE INTO', s, flags=re.IGNORECASE)
    s = re.sub(r'\bRANDOM\s*\(\s*\)', 'RAND()', s, flags=re.IGNORECASE)
    # 仅将单引号字面量之外的 ? 占位符替换为 %s
    out = []
    in_quote = False
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "'":
            if in_quote and i + 1 < n and s[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            in_quote = not in_quote
            out.append(ch)
        elif ch == '?' and not in_quote:
            out.append('%s')
        else:
            out.append(ch)
        i += 1
    return ''.join(out)


class MySQLCursorWrapper:
    def __init__(self, cur):
        self._cur = cur

    @property
    def lastrowid(self):
        return self._cur.lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount

    def _cols(self):
        return [d[0] for d in (self._cur.description or [])]

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        return DBRow(self._cols(), row)

    def fetchall(self):
        cols = self._cols()
        return [DBRow(cols, r) for r in self._cur.fetchall()]


class MySQLConnectionWrapper:
    def __init__(self, conn):
        self._conn = conn
        self.backend = 'mysql'

    def execute(self, sql, args=()):
        cur = self._conn.cursor()
        cur.execute(translate_sql_to_mysql(sql), args or ())
        return MySQLCursorWrapper(cur)

    def executemany(self, sql, seq):
        cur = self._conn.cursor()
        cur.executemany(translate_sql_to_mysql(sql), seq)
        return MySQLCursorWrapper(cur)

    def executescript(self, _script):
        for stmt in MYSQL_SCHEMA_STMTS:
            self.execute(stmt)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def get_mysql_config():
    """读取微信云托管标准 MySQL 环境变量（MYSQL_ADDRESS=host:port）。"""
    addr = (os.environ.get('MYSQL_ADDRESS') or '').strip()
    host = (os.environ.get('MYSQL_HOST') or '').strip()
    port = int(os.environ.get('MYSQL_PORT') or 3306)
    if addr:
        if ':' in addr:
            h, p = addr.rsplit(':', 1)
            host = h.strip()
            port = int(p.strip() or 3306)
        else:
            host = addr
    if not host:
        return None
    return {
        'host': host,
        'port': port,
        'user': (os.environ.get('MYSQL_USERNAME') or os.environ.get('MYSQL_USER') or 'root').strip(),
        'password': os.environ.get('MYSQL_PASSWORD') or '',
        'database': (os.environ.get('MYSQL_DATABASE') or 'fishbrain').strip(),
    }


def is_mysql_enabled():
    return get_mysql_config() is not None


def ensure_mysql_database():
    """启动时自动创建数据库（如不存在），带短暂重试以兼容云托管冷启动。"""
    cfg = get_mysql_config()
    if not cfg:
        return
    if not HAS_PYMYSQL:
        raise RuntimeError('检测到 MYSQL_ADDRESS 环境变量，但未安装 PyMySQL')
    db_name = re.sub(r'[^a-zA-Z0-9_]', '', cfg['database']) or 'fishbrain'
    last_err = None
    for attempt in range(5):
        try:
            conn = pymysql.connect(
                host=cfg['host'], port=cfg['port'], user=cfg['user'], password=cfg['password'],
                charset='utf8mb4', autocommit=True, connect_timeout=6, read_timeout=15, write_timeout=15,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db_name}` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            finally:
                conn.close()
            return
        except Exception as e:
            last_err = e
            print(f'[DB] 等待 MySQL 就绪 ({attempt + 1}/5): {e}')
            time.sleep(2)
    raise RuntimeError(f'无法连接 MySQL ({cfg["host"]}:{cfg["port"]}): {last_err}')


def connect_db(sqlite_path):
    cfg = get_mysql_config()
    if cfg:
        if not HAS_PYMYSQL:
            raise RuntimeError('未安装 PyMySQL')
        conn = pymysql.connect(
            host=cfg['host'],
            port=cfg['port'],
            user=cfg['user'],
            password=cfg['password'],
            database=cfg['database'],
            charset='utf8mb4',
            autocommit=False,
            connect_timeout=6,
            read_timeout=15,
            write_timeout=15,
        )
        return MySQLConnectionWrapper(conn)
    db = sqlite3.connect(sqlite_path)
    db.row_factory = sqlite3.Row
    return db


def migrate_columns(db, columns):
    """兼容 SQLite 与 MySQL 的增量补列迁移。"""
    is_mysql = getattr(db, 'backend', 'sqlite') == 'mysql'
    for table, col, sqlite_ddl, mysql_ddl in columns:
        if is_mysql:
            existing = [r['Field'] for r in [dict(x) for x in db.execute(f'SHOW COLUMNS FROM `{table}`').fetchall()]]
            if col not in existing:
                db.execute(f'ALTER TABLE `{table}` ADD COLUMN `{col}` {mysql_ddl}')
        else:
            existing = [r['name'] for r in [dict(x) for x in db.execute(f'PRAGMA table_info({table})').fetchall()]]
            if col not in existing:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {sqlite_ddl}')
