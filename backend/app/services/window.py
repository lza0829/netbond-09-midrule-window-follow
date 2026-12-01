"""窗长真源：在途配网会话「有效窗长」的唯一派生点。

本夹具只裁定一件事：开闸之后配网规的 window_sec 变了，在途会话的有效窗长
听「跟随新规」还是听「开闸快照」。

- 锁定（默认）：有效窗长 = 会话开闸时落库的 window_sec，规再改也不动。
- 跟随：有效窗长 = 当前配网规 window_sec。

旁读（配网闸/窗旁读）、到期禁握（握手轨）与核读廊窗投影都必须调用这里的
derive_window / window_state，绝不允许各自再算一份——否则就是双真源。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

POLICY_FOLLOW = "跟随"
POLICY_LOCK = "锁定"
POLICIES = (POLICY_FOLLOW, POLICY_LOCK)

SRC_FOLLOW = "跟随新规"
SRC_LOCK = "开闸快照"

_ISO = "%Y-%m-%dT%H:%M:%SZ"


def _parse_iso(ts):
    if not ts:
        return None
    try:
        return datetime.strptime(ts, _ISO).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _get(row, key, default=None):
    if row is None:
        return default
    try:
        if key in row.keys():
            return row[key]
    except AttributeError:
        pass
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return default


def policy_of(rules) -> str:
    """读取当前规的窗策略，非法/缺失一律按锁定处理（默认真源）。"""
    policy = _get(rules, "window_policy", POLICY_LOCK)
    return policy if policy in POLICIES else POLICY_LOCK


def derive_window(session, rules):
    """返回 (有效窗长, 来源, 策略)。这是唯一允许推导有效窗长的地方。

    在途会话的「臂」在开闸时快照进会话行（window_policy）。改规只动规档，
    不回写已开闸会话的臂——因此两臂可以在同一改规事件下并存对拍。
    缺快照（旧数据）时才回落到当前规策略。
    """
    policy = _get(session, "window_policy") or policy_of(rules)
    if policy not in POLICIES:
        policy = policy_of(rules)
    if policy == POLICY_FOLLOW and rules is not None:
        return int(_get(rules, "window_sec")), SRC_FOLLOW, policy
    return int(_get(session, "window_sec")), SRC_LOCK, policy


def window_state(session, rules, now: datetime | None = None) -> dict:
    """把一条会话的窗况一次性摊平，供旁读/到期判定/投影共用。"""
    effective, src, policy = derive_window(session, rules)
    opened = _parse_iso(_get(session, "opened_at"))
    now = now or datetime.now(timezone.utc)
    rule_win = _get(rules, "window_sec")
    base = {
        "snapshot_window_sec": int(_get(session, "window_sec")),
        "window_sec": effective,  # 读侧真源：覆盖持久化快照列
        "rule_window_sec": int(rule_win) if rule_win is not None else None,
        "effective_window_sec": effective,
        "window_src": src,
        "window_policy": policy,
        "expires_at": None,
        "expired": False,
        "remain_sec": None,
    }
    if opened is None:
        return base
    exp = opened + timedelta(seconds=effective)
    remaining = int((exp - now).total_seconds())
    base.update(
        expires_at=exp.strftime(_ISO),
        expired=now >= exp,
        remain_sec=max(0, remaining),
    )
    return base
