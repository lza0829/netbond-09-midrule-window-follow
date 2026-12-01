from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import now_iso, row_dict, load_rules
from app.services.window import window_state

router = APIRouter(tags=["凭证匣"])


def _cred_view(conn, row):
    """凭证旁读：附上其会话的有效窗况（走窗长真源，不另算）。"""
    data = row_dict(row)
    sid = data.get("session_id")
    if sid is not None:
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (sid,)).fetchone()
        if s:
            st = window_state(s, load_rules(conn))
            data["session_status"] = s["status"]
            data["effective_window_sec"] = st["effective_window_sec"]
            data["window_src"] = st["window_src"]
    return data


class IssueIn(BaseModel):
    device_id: int
    session_id: int
    ssid: str = "home-edge"


@router.get("/凭证匣")
def list_creds():
    with db() as conn:
        rows = conn.execute("SELECT * FROM credentials ORDER BY id DESC").fetchall()
        return [_cred_view(conn, r) for r in rows]


@router.post("/凭证匣/下发")
def issue_cred(body: IssueIn):
    with db() as conn:
        s = conn.execute("SELECT * FROM join_sessions WHERE id=?", (body.session_id,)).fetchone()
        if not s:
            raise HTTPException(404, "会话不存在")
        if s["device_id"] != body.device_id:
            raise HTTPException(400, "会话与设备不匹配")
        if s["status"] not in ("开闸中", "握手中"):
            raise HTTPException(409, "会话未开闸，拒下发")
        ver = (
            conn.execute(
                "SELECT COALESCE(MAX(token_ver),0)+1 AS v FROM credentials WHERE device_id=?",
                (body.device_id,),
            ).fetchone()["v"]
        )
        cur = conn.execute(
            "INSERT INTO credentials(device_id, session_id, ssid, token_ver, status, issued_at) VALUES (?,?,?,?,?,?)",
            (body.device_id, body.session_id, body.ssid, ver, "有效", now_iso()),
        )
        cid = cur.lastrowid
        conn.execute(
            "UPDATE join_sessions SET status='握手中', detail=? WHERE id=?",
            ("凭证已下发，待握手", body.session_id),
        )
        conn.execute(
            "INSERT INTO verify_proj(kind, ref_id, projection, at) VALUES (?,?,?,?)",
            ("凭证", cid, f"有效·v{ver}·{body.ssid}", now_iso()),
        )
        return row_dict(conn.execute("SELECT * FROM credentials WHERE id=?", (cid,)).fetchone())
