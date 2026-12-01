from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except CommittedConflict:
        # 收口类冲突已写好必须保留的状态，先提交再交给路由抛 409。
        conn.commit()
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def begin_immediate(conn: sqlite3.Connection) -> None:
    """在读-判-写跨多表时先拿写锁，避免改规与握手在中间插入形成双真源。"""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


class CommittedConflict(Exception):
    """已经提交了不可回退的状态（如窗到期收口）后再对外返回 409。"""

    def __init__(self, detail):
        super().__init__(str(detail))
        self.detail = detail


def _ensure_columns(conn: sqlite3.Connection, table: str, cols: dict[str, str]) -> None:
    """给已存在的库补列（CREATE TABLE IF NOT EXISTS 不会给旧表加列）。"""
    have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, decl in cols.items():
        if name not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS devices (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          serial TEXT NOT NULL UNIQUE,
          join_state TEXT NOT NULL DEFAULT '待入网',
          note TEXT
        );
        CREATE TABLE IF NOT EXISTS join_sessions (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT '开闸中',
          window_sec INTEGER NOT NULL DEFAULT 120,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          detail TEXT,
          FOREIGN KEY(device_id) REFERENCES devices(id)
        );
        CREATE TABLE IF NOT EXISTS credentials (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          session_id INTEGER,
          ssid TEXT NOT NULL,
          token_ver INTEGER NOT NULL DEFAULT 1,
          status TEXT NOT NULL DEFAULT '有效',
          issued_at TEXT NOT NULL,
          revoked_at TEXT,
          FOREIGN KEY(device_id) REFERENCES devices(id),
          FOREIGN KEY(session_id) REFERENCES join_sessions(id)
        );
        CREATE TABLE IF NOT EXISTS handshake_steps (
          id INTEGER PRIMARY KEY,
          session_id INTEGER NOT NULL,
          step_no INTEGER NOT NULL,
          result TEXT NOT NULL,
          at TEXT NOT NULL,
          detail TEXT,
          FOREIGN KEY(session_id) REFERENCES join_sessions(id)
        );
        CREATE TABLE IF NOT EXISTS rollback_marks (
          id INTEGER PRIMARY KEY,
          session_id INTEGER NOT NULL,
          kind TEXT NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          FOREIGN KEY(session_id) REFERENCES join_sessions(id)
        );
        CREATE TABLE IF NOT EXISTS online_lamps (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL UNIQUE,
          lamp TEXT NOT NULL DEFAULT '熄',
          updated_at TEXT NOT NULL,
          FOREIGN KEY(device_id) REFERENCES devices(id)
        );
        CREATE TABLE IF NOT EXISTS rotate_jobs (
          id INTEGER PRIMARY KEY,
          device_id INTEGER NOT NULL,
          old_cred_id INTEGER,
          new_cred_id INTEGER,
          status TEXT NOT NULL DEFAULT '在途',
          at TEXT NOT NULL,
          detail TEXT,
          FOREIGN KEY(device_id) REFERENCES devices(id)
        );
        CREATE TABLE IF NOT EXISTS verify_proj (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref_id INTEGER NOT NULL,
          projection TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS join_rules (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          window_sec INTEGER NOT NULL DEFAULT 120,
          contend TEXT NOT NULL DEFAULT '互斥拒开',
          rollback_default TEXT NOT NULL DEFAULT '收回凭证',
          rotate_policy TEXT NOT NULL DEFAULT '旧证即废',
          window_policy TEXT NOT NULL DEFAULT '锁定',
          rev INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT
        );
        """
    )
    # 旧库迁移：在途窗长分叉所需的规档字段与会话臂快照。
    _ensure_columns(
        conn,
        "join_rules",
        {
            "window_policy": "TEXT NOT NULL DEFAULT '锁定'",
            "rev": "INTEGER NOT NULL DEFAULT 0",
            "updated_at": "TEXT",
        },
    )
    _ensure_columns(
        conn,
        "join_sessions",
        {"window_policy": "TEXT NOT NULL DEFAULT '锁定'"},
    )
