from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db, begin_immediate
from app.services.common import now_iso, row_dict
from app.services.window import POLICY_LOCK, POLICIES

router = APIRouter(tags=["配网规"])


class RulesIn(BaseModel):
    window_sec: int | None = None
    contend: str | None = None
    rollback_default: str | None = None
    rotate_policy: str | None = None
    window_policy: str | None = None


@router.get("/配网规")
def get_rules():
    with db() as conn:
        return row_dict(conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone())


@router.post("/配网规")
def set_rules(body: RulesIn):
    if body.window_sec is not None and body.window_sec <= 0:
        raise HTTPException(400, "窗秒必须为正整数")
    if body.window_policy is not None and body.window_policy not in POLICIES:
        raise HTTPException(400, f"窗策略只能是 {'/'.join(POLICIES)}")
    with db() as conn:
        begin_immediate(conn)
        cur = conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone()
        if not cur:
            raise HTTPException(500, "配网规未初始化")
        window_sec = body.window_sec if body.window_sec is not None else cur["window_sec"]
        contend = body.contend or cur["contend"]
        rollback_default = body.rollback_default or cur["rollback_default"]
        rotate_policy = body.rotate_policy or cur["rotate_policy"]
        window_policy = body.window_policy or cur["window_policy"] or POLICY_LOCK
        if window_policy not in POLICIES:
            window_policy = POLICY_LOCK
        # 单条 UPDATE + 自增 rev：改规本身是原子的。空闲时改规只动规档，
        # 绝不写任何 join_sessions 行（不落幽灵会话窗）。
        conn.execute(
            "UPDATE join_rules SET window_sec=?, contend=?, rollback_default=?, rotate_policy=?,"
            " window_policy=?, rev=rev+1, updated_at=? WHERE id=1",
            (window_sec, contend, rollback_default, rotate_policy, window_policy, now_iso()),
        )
        return row_dict(conn.execute("SELECT * FROM join_rules WHERE id=1").fetchone())
