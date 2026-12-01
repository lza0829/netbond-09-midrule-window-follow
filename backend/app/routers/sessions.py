from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db, begin_immediate
from app.services.window import policy_of
from app.services.common import now_iso, row_dict, session_view, project_window

router = APIRouter(tags=["配网闸"])

OPEN_STATES = ("开闸中", "握手中")


class OpenIn(BaseModel):
    device_id: int
    window_sec: int | None = None


@router.get("/配网闸")
def list_sessions():
    with db() as conn:
        rows = conn.execute("SELECT * FROM join_sessions ORDER BY id DESC").fetchall()
        return [session_view(conn, r) for r in rows]


@router.post("/配网闸/开闸")
def open_session(body: OpenIn):
    with db() as conn:
        begin_immediate(conn)
        d = conn.execute("SELECT * FROM devices WHERE id=?", (body.device_id,)).fetchone()
        if not d:
            raise HTTPException(404, "设备不存在")
        if d["join_state"] == "已撤":
            raise HTTPException(409, "已撤设备不可开闸")
        rules = conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone()
        contend = rules["contend"] if rules else "互斥拒开"
        existing = conn.execute(
            "SELECT id FROM join_sessions WHERE device_id=? AND status IN ('开闸中','握手中')",
            (body.device_id,),
        ).fetchone()
        if existing and contend == "互斥拒开":
            raise HTTPException(409, "已有开闸会话，互斥拒开")
        # 开闸快照：把此刻的窗长与在途窗策略一起钉进会话行。锁定臂此后只读
        # window_sec，跟随臂读规且不抹掉 window_sec（留作对照快照）。
        policy = policy_of(rules)
        win = body.window_sec if body.window_sec is not None else (rules["window_sec"] if rules else 120)
        if win is None or win <= 0:
            raise HTTPException(400, "窗秒必须为正整数")
        cur = conn.execute(
            "INSERT INTO join_sessions(device_id, status, window_sec, window_policy, opened_at, detail)"
            " VALUES (?,?,?,?,?,?)",
            (body.device_id, "开闸中", win, policy, now_iso(), f"配网窗已开·快照{win}s·{policy}"),
        )
        sid = cur.lastrowid
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("会话", sid, f"开闸中·快照{win}s·{policy}", now_iso()),
        )
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (sid,)).fetchone()
        return session_view(conn, s)


@router.get("/配网闸/{session_id}/窗旁读")
def window_side_read(session_id: int, project: int = 0):
    """会话窗旁读：与配网规当前窗秒同屏对拍的数字，走唯一派生根。

    project=1 时顺带写一行核读廊窗投影（复核用），默认保持只读。
    """
    with db() as conn:
        begin_immediate(conn)
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (session_id,)).fetchone()
        if not s:
            raise HTTPException(404, "会话不存在")
        if project:
            return project_window(conn, s, note="窗旁读")
        return session_view(conn, s)


@router.post("/配网闸/{session_id}/关闸")
def close_session(session_id: int):
    with db() as conn:
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (session_id,)).fetchone()
        if not s:
            raise HTTPException(404, "会话不存在")
        if s["status"] in ("已关闸", "已回退"):
            raise HTTPException(409, "会话已收口")
        conn.execute(
            "UPDATE join_sessions SET status='已关闸', closed_at=? WHERE id=?",
            (now_iso(), session_id),
        )
        return session_view(conn, conn.execute("SELECT * FROM join_sessions WHERE id=?", (session_id,)).fetchone())
