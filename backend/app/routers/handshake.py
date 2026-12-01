from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db, begin_immediate, CommittedConflict
from app.services.common import now_iso, row_dict, session_view

router = APIRouter(tags=["握手轨"])

OPEN_STATES = ("开闸中", "握手中")
STEP_GOAL = 3


class StepIn(BaseModel):
    session_id: int
    ok: bool = True
    detail: str | None = None


@router.get("/握手轨")
def list_steps():
    with db() as conn:
        return [row_dict(r) for r in conn.execute("SELECT * FROM handshake_steps ORDER BY id DESC").fetchall()]


def _expiry_receipt(view) -> str:
    return (
        f"窗到期·有效{view['effective_window_sec']}s·{view['window_src']}"
        f"·到期{view['expires_at']}"
    )


@router.post("/握手轨/推进一步")
def advance(body: StepIn):
    with db() as conn:
        begin_immediate(conn)
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (body.session_id,)).fetchone()
        if not s:
            raise HTTPException(404, "会话不存在")
        if s["status"] not in OPEN_STATES:
            raise HTTPException(409, "会话不可握手")
        # 到期判定与窗旁读同源：都用 session_view 的有效窗况，避免到期双真源。
        view = session_view(conn, s)
        n = conn.execute(
            "SELECT COALESCE(MAX(step_no),0)+1 AS n FROM handshake_steps WHERE session_id=?",
            (body.session_id,),
        ).fetchone()["n"]
        if view["expired"]:
            # 到期禁握：回执必须写明因窗到期，而非满步未达。先把会话收口为
            # 已过期并提交（CommittedConflict 会让上下文提交而非回滚），再报 409。
            conn.execute(
                "UPDATE join_sessions SET status='已过期', closed_at=?, detail=? WHERE id=?",
                (now_iso(), _expiry_receipt(view), body.session_id),
            )
            raise CommittedConflict(
                {
                    "因由": "窗到期",
                    "会话": body.session_id,
                    "有效窗秒": view["effective_window_sec"],
                    "窗来源": view["window_src"],
                    "窗策略": view["window_policy"],
                    "到期时刻": view["expires_at"],
                    "说明": "窗到期禁握，非满步未达",
                }
            )
        result = "通过" if body.ok else "失败"
        cur = conn.execute(
            "INSERT INTO handshake_steps(session_id, step_no, result, at, detail) VALUES (?,?,?,?,?)",
            (body.session_id, n, result, now_iso(), body.detail or ""),
        )
        if not body.ok:
            conn.execute(
                "UPDATE join_sessions SET status='握手失败', detail=? WHERE id=?",
                (f"第{n}步失败", body.session_id),
            )
        elif n >= STEP_GOAL:
            # complete join
            conn.execute(
                "UPDATE join_sessions SET status='已入网', closed_at=?, detail=? WHERE id=?",
                (now_iso(), "握手满三步", body.session_id),
            )
            conn.execute(
                "UPDATE devices SET join_state='已入网' WHERE id=?",
                (s["device_id"],),
            )
            lamp = conn.execute(
                "SELECT id FROM online_lamps WHERE device_id=?", (s["device_id"],)
            ).fetchone()
            if lamp:
                conn.execute(
                    "UPDATE online_lamps SET lamp='亮', updated_at=? WHERE device_id=?",
                    (now_iso(), s["device_id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO online_lamps(device_id, lamp, updated_at) VALUES (?,?,?)",
                    (s["device_id"], "亮", now_iso()),
                )
            conn.execute(
                "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
                ("在线", s["device_id"], "亮·握手满步", now_iso()),
            )
        else:
            conn.execute(
                "UPDATE join_sessions SET status='握手中', detail=? WHERE id=?",
                (f"已至第{n}步", body.session_id),
            )
        return row_dict(conn.execute("SELECT * FROM handshake_steps WHERE id=?", (cur.lastrowid,)).fetchone())
