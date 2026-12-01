from __future__ import annotations
from datetime import datetime, timezone
from app.db import db
from app.services.window import window_state


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_dict(row) -> dict:
    return dict(row) if row is not None else {}


def load_rules(conn):
    return conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone()


def session_view(conn, session) -> dict:
    """会话旁读：在持久化字段上叠加由窗长真源派生的有效窗况。"""
    data = row_dict(session)
    state = window_state(session, load_rules(conn))
    for k, v in state.items():
        # 派生窗况为读侧真源，必须覆盖同名持久化列（如 window_sec）。
        data[k] = v
    return data


def project_window(conn, session, note: str = "窗旁读") -> dict:
    """把某会话此刻的有效窗况写进核读廊（窗投影），返回摊平后的视图。

    投影是「读侧快照」：跟随臂改规后会另起一行，锁定臂则稳定不动。
    """
    view = session_view(conn, session)
    proj = (
        f"{note}·有效{view['effective_window_sec']}s"
        f"·{view['window_src']}·{view['window_policy']}"
        f"·快照{view['snapshot_window_sec']}s·规{view['rule_window_sec']}s"
    )
    conn.execute(
        "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
        ("窗投影", view["id"], proj, now_iso()),
    )
    return view
