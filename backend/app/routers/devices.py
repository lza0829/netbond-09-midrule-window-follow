from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import row_dict

router = APIRouter(tags=["待入网册"])


def _device_view(conn, row):
    """待入网册旁读：附上该设备在途会话的有效窗况（走窗长真源）。"""
    from app.services.common import load_rules
    from app.services.window import window_state

    data = row_dict(row)
    s = conn.execute(
        "SELECT * FROM join_sessions WHERE device_id=? AND status IN ('开闸中','握手中') ORDER BY id DESC LIMIT 1",
        (data["id"],),
    ).fetchone()
    if s:
        st = window_state(s, load_rules(conn))
        data["session_id"] = s["id"]
        data["session_status"] = s["status"]
        data["effective_window_sec"] = st["effective_window_sec"]
        data["window_src"] = st["window_src"]
        data["window_policy"] = st["window_policy"]
    return data


class DeviceIn(BaseModel):
    name: str
    serial: str
    note: str | None = None


@router.get("/待入网册")
def list_devices():
    with db() as conn:
        rows = conn.execute("SELECT * FROM devices ORDER BY id").fetchall()
        return [_device_view(conn, r) for r in rows]


@router.post("/待入网册")
def add_device(body: DeviceIn):
    with db() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO devices(name, serial, join_state, note) VALUES (?,?,?,?)",
                (body.name, body.serial, "待入网", body.note),
            )
        except Exception as e:
            raise HTTPException(400, f"登记失败: {e}") from e
        return row_dict(conn.execute("SELECT * FROM devices WHERE id=?", (cur.lastrowid,)).fetchone())


@router.post("/待入网册/{device_id}/撤册")
def retire_device(device_id: int):
    with db() as conn:
        d = conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
        if not d:
            raise HTTPException(404, "设备不存在")
        open_s = conn.execute(
            "SELECT id FROM join_sessions WHERE device_id=? AND status IN ('开闸中','握手中')",
            (device_id,),
        ).fetchone()
        if open_s:
            raise HTTPException(409, "有未收口配网会话，拒撤")
        conn.execute("UPDATE devices SET join_state='已撤' WHERE id=?", (device_id,))
        return row_dict(conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone())
