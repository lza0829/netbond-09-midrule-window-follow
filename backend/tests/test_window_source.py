"""在途窗长真源验收：跟随 vs 锁定两臂对拍。

钉子（每例都在断言，不是只看拨杆）：
1. 开闸后只改配网规窗秒，会话旁读数字在「锁定」臂不跳、在「跟随」臂跳。
2. 到期禁握回执写明「因窗到期」，且与窗旁读同源；锁定/跟随互不串台。
3. 改规与握手交错、改规半截失败，旁读都回到改规前水位。
4. 空闲无在途改规，绝不写幽灵会话窗。
5. 先改长再开闸（快照=长）与先开闸再改短（锁定=长/跟随=短）对称可核。
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NETBOND_DB", str(tmp_path / "netbond.db"))
    # config 在 import 时读 NETBOND_DB；整套 app 模块都要重新加载。
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    main = importlib.import_module("app.main")
    # 真实服务会把后台异常翻成 500；测试里不让 TestClient 再抛出，便于断言回滚。
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


# ---------- helpers ----------

def _first_device(client, join_state="待入网"):
    rows = client.get("/api/待入网册").json()
    return next(r for r in rows if r["join_state"] == join_state)


def _new_device(client, serial):
    return client.post("/api/待入网册", json={"name": serial, "serial": serial}).json()


def _set_rules(client, **kw):
    r = client.post("/api/配网规", json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def _open(client, device_id):
    r = client.post("/api/配网闸/开闸", json={"device_id": device_id})
    assert r.status_code == 200, r.text
    return r.json()


def _side(client, sid):
    r = client.get(f"/api/配网闸/{sid}/窗旁读?project=0")
    assert r.status_code == 200, r.text
    return r.json()


def _step(client, sid, ok=True):
    return client.post("/api/握手轨/推进一步", json={"session_id": sid, "ok": ok})


def _sessions(client):
    return client.get("/api/配网闸").json()


# ---------- 1. 在途窗长分叉断言（两臂相反可核） ----------

def test_lock_arm_pins_snapshot_after_shorter_rule(client):
    _set_rules(client, window_sec=120, window_policy="锁定")
    dev = _first_device(client)
    s = _open(client, dev["id"])
    assert s["effective_window_sec"] == 120 and s["window_src"] == "开闸快照"

    _set_rules(client, window_sec=30)  # 开闸后改短
    side = _side(client, s["id"])
    assert side["snapshot_window_sec"] == 120
    assert side["rule_window_sec"] == 30
    assert side["effective_window_sec"] == 120, "锁定臂窗旁读不得跟随新规"
    assert side["window_src"] == "开闸快照"


def test_follow_arm_tracks_shorter_rule_after_open(client):
    _set_rules(client, window_sec=120, window_policy="跟随")
    dev = _first_device(client)
    s = _open(client, dev["id"])
    assert s["effective_window_sec"] == 120

    _set_rules(client, window_sec=30)
    side = _side(client, s["id"])
    assert side["snapshot_window_sec"] == 120
    assert side["rule_window_sec"] == 30
    assert side["effective_window_sec"] == 30, "跟随臂窗旁读必须跟新规"
    assert side["window_src"] == "跟随新规"


def test_two_arms_read_opposite_numbers_on_same_scenario(client):
    """同一「开闸后改短」场景，两臂对窗旁读数字须相反。

    每臂在开闸时各自快照自己的臂（锁定/跟随），随后同一条改短规同时作用于
    两条在途会话：锁定臂数字不跳，跟随臂数字跟新规。
    """
    _set_rules(client, window_sec=100, window_policy="锁定")
    d1 = _new_device(client, "NB-LOCK")
    s_lock = _open(client, d1["id"])
    assert s_lock["window_policy"] == "锁定"

    _set_rules(client, window_policy="跟随")
    d2 = _new_device(client, "NB-FOLLOW")
    s_follow = _open(client, d2["id"])
    assert s_follow["window_policy"] == "跟随"

    # 同一改短事件：窗秒 100 -> 40，两臂在途会话同时受影响
    _set_rules(client, window_sec=40)

    lock_win = _side(client, s_lock["id"])["effective_window_sec"]
    follow_win = _side(client, s_follow["id"])["effective_window_sec"]
    assert lock_win == 100 and follow_win == 40
    assert lock_win != follow_win


# ---------- 2. 锁定连改两次旁读不跳；跟随核读廊跟新规 ----------

def test_lock_arm_two_rule_changes_do_not_bump_side_read(client):
    _set_rules(client, window_sec=90, window_policy="锁定")
    dev = _first_device(client)
    s = _open(client, dev["id"])
    base = _side(client, s["id"])["effective_window_sec"]

    _set_rules(client, window_sec=15)
    first = _side(client, s["id"])["effective_window_sec"]
    _set_rules(client, window_sec=200)
    second = _side(client, s["id"])["effective_window_sec"]

    assert base == first == second == 90


def test_follow_arm_projection_reflects_new_rule(client):
    _set_rules(client, window_sec=80, window_policy="跟随")
    dev = _first_device(client)
    s = _open(client, dev["id"])
    client.get(f"/api/配网闸/{s['id']}/窗旁读?project=1")  # 投影1
    _set_rules(client, window_sec=25)
    client.get(f"/api/配网闸/{s['id']}/窗旁读?project=1")  # 投影2

    projs = [r for r in client.get("/api/核读廊").json() if r["kind"] == "窗投影" and r["ref_id"] == s["id"]]
    texts = " ".join(r["projection"] for r in projs)
    assert "有效80s" in texts and "有效25s" in texts
    # 跟随臂投影来源标注应始终是「跟随新规」
    assert all("跟随新规" in r["projection"] for r in projs)


# ---------- 3. 空闲无在途改规不得写幽灵会话窗 ----------

def test_idle_rule_change_writes_no_ghost_session(client):
    before = _sessions(client)
    _set_rules(client, window_sec=77, window_policy="跟随")
    _set_rules(client, window_sec=33, window_policy="锁定")
    after = _sessions(client)
    assert len(after) == len(before), "空闲改规不得凭空造会话行"

    projs = client.get("/api/核读廊").json()
    assert not [r for r in projs if r["kind"] == "窗投影"], "空闲改规不得写幽灵窗投影"


# ---------- 4. 跟随改短后到期禁握（回执写明因窗到期） ----------

def test_follow_short_triggers_expiry_receipt_not_step_shortfall(client):
    _set_rules(client, window_sec=600, window_policy="跟随")
    dev = _first_device(client)
    s = _open(client, dev["id"])

    _set_rules(client, window_sec=1)  # 改短到 1s，跟随臂随即到期
    # 让 1s 窗自然过去
    import time

    time.sleep(1.2)

    side = _side(client, s["id"])
    assert side["expired"] is True
    assert side["effective_window_sec"] == 1 and side["window_src"] == "跟随新规"

    r = _step(client, s["id"])
    assert r.status_code == 409
    body = r.json()["detail"]
    assert body["因由"] == "窗到期"
    assert body["有效窗秒"] == 1
    assert body["窗来源"] == "跟随新规"
    assert "窗到期禁握，非满步未达" in body["说明"]

    # 会话状态与回执一致：已过期，detail 写明因窗到期
    row = next(x for x in _sessions(client) if x["id"] == s["id"])
    assert row["status"] == "已过期"
    assert "窗到期" in row["detail"]


def test_lock_arm_does_not_expire_when_rule_shrinks(client):
    """锁定臂改短不入到期：到期判定与跟随臂互不串台。"""
    _set_rules(client, window_sec=600, window_policy="锁定")
    dev = _first_device(client)
    s = _open(client, dev["id"])
    _set_rules(client, window_sec=1)
    import time

    time.sleep(1.2)
    side = _side(client, s["id"])
    assert side["expired"] is False, "锁定臂有效窗仍为 600s，不应因改短到期"
    assert _step(client, s["id"]).status_code == 200


# ---------- 5. 先改长再开闸 与 先开闸再改短 对称可核 ----------

def test_shorten_after_open_vs_lengthen_before_open_symmetric(client):
    # 路径A（锁定）：开闸时规=60 → 开闸后改短到 20，锁定臂有效=60
    _set_rules(client, window_sec=60, window_policy="锁定")
    dA = _new_device(client, "NB-A")
    sA = _open(client, dA["id"])
    _set_rules(client, window_sec=20)
    winA = _side(client, sA["id"])["effective_window_sec"]

    # 路径B（锁定）：先改长到 60，再开闸 → 快照=60，再改短到 20
    _set_rules(client, window_sec=10, window_policy="锁定")
    _set_rules(client, window_sec=60)
    dB = _new_device(client, "NB-B")
    sB = _open(client, dB["id"])
    _set_rules(client, window_sec=20)
    winB = _side(client, sB["id"])["effective_window_sec"]

    assert winA == winB == 60, "先改长再开闸与先开闸再改短应得同一快照窗"


# ---------- 6. 改规与握手交错半截：不串台、可复核 ----------

def test_rule_change_interleaved_with_handshake_keeps_single_source(client):
    _set_rules(client, window_sec=300, window_policy="锁定")
    dev = _first_device(client)
    s = _open(client, dev["id"])

    assert _step(client, s["id"]).status_code == 200  # 步1
    _set_rules(client, window_sec=5)  # 改规半截
    assert _step(client, s["id"]).status_code == 200  # 步2，锁定臂不受影响
    _set_rules(client, window_sec=300)
    assert _step(client, s["id"]).status_code == 200  # 步3 满步入网

    row = next(x for x in _sessions(client) if x["id"] == s["id"])
    assert row["status"] == "已入网"
    assert row["effective_window_sec"] == 300  # 全程锁定快照


# ---------- 7. 改规半截失败须退回改规前水位且旁读可复核 ----------

def test_failed_rule_change_rolls_back_to_prior_watermark(client, monkeypatch):
    _set_rules(client, window_sec=120, window_policy="锁定")
    dev = _first_device(client)
    s = _open(client, dev["id"])
    before = client.get("/api/配网规").json()
    before_side = _side(client, s["id"])["effective_window_sec"]

    # 让改规在落库中途抛错：注入到 db 提交路径
    import app.routers.rules as rules_mod

    orig_iso = rules_mod.now_iso

    def boom():
        raise RuntimeError("改规半截失败")

    monkeypatch.setattr(rules_mod, "now_iso", boom)
    r = client.post("/api/配网规", json={"window_sec": 5, "window_policy": "跟随"})
    assert r.status_code == 500

    # 事务回滚：规回到改规前水位，rev 不前进
    after = client.get("/api/配网规").json()
    assert after["window_sec"] == before["window_sec"] == 120
    assert after["window_policy"] == before["window_policy"] == "锁定"
    assert after["rev"] == before["rev"]
    # 旁读仍可复核且未跳
    assert _side(client, s["id"])["effective_window_sec"] == before_side == 120


# ---------- 8. 凭证匣 / 待入网册旁读随有效窗一致 ----------

def test_credential_and_registry_surfaces_present(client):
    _set_rules(client, window_sec=120, window_policy="锁定")
    dev = _new_device(client, "NB-CRED")
    s = _open(client, dev["id"])
    # 凭证匣：在途会话可下发，下发后会话进入握手中，窗旁读仍为锁定快照
    cred = client.post(
        "/api/凭证匣/下发",
        json={"device_id": dev["id"], "session_id": s["id"], "ssid": "home-edge"},
    )
    assert cred.status_code == 200, cred.text
    assert cred.json()["status"] == "有效"
    _set_rules(client, window_sec=5)  # 改短不影响凭证会话的锁定窗
    side = _side(client, s["id"])
    assert side["effective_window_sec"] == 120 and side["window_src"] == "开闸快照"

    # 待入网册：设备仍在册，且与凭证匣可同时读到同一设备
    reg = client.get("/api/待入网册").json()
    dev_row = next(r for r in reg if r["id"] == dev["id"])
    creds = client.get("/api/凭证匣").json()
    cred_row = next(c for c in creds if c["session_id"] == s["id"])
    # 三处旁读同源：凭证匣 / 待入网册 / 配网闸窗旁读数字一致
    assert dev_row["effective_window_sec"] == side["effective_window_sec"] == 120
    assert cred_row["effective_window_sec"] == side["effective_window_sec"] == 120
    assert dev_row["window_src"] == cred_row["window_src"] == "开闸快照"


# ---------- 9. 旧库迁移：缺 window_policy 列也能起库 ----------

def test_legacy_db_migration_backfills_policy(tmp_path, monkeypatch):
    import sqlite3

    legacy = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy)
    conn.executescript(
        """
        CREATE TABLE devices (id INTEGER PRIMARY KEY, name TEXT NOT NULL, serial TEXT NOT NULL UNIQUE,
          join_state TEXT NOT NULL DEFAULT '待入网', note TEXT);
        INSERT INTO devices(id, name, serial) VALUES (1, '旧设备', 'NB-OLD');
        CREATE TABLE join_rules (id INTEGER PRIMARY KEY CHECK (id=1), window_sec INTEGER NOT NULL DEFAULT 120,
          contend TEXT NOT NULL DEFAULT '互斥拒开', rollback_default TEXT NOT NULL DEFAULT '收回凭证',
          rotate_policy TEXT NOT NULL DEFAULT '旧证即废');
        INSERT INTO join_rules(id, window_sec) VALUES (1, 120);
        CREATE TABLE join_sessions (id INTEGER PRIMARY KEY, device_id INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT '开闸中', window_sec INTEGER NOT NULL DEFAULT 120,
          opened_at TEXT NOT NULL, closed_at TEXT, detail TEXT);
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("NETBOND_DB", str(legacy))
    for name in list(sys.modules):
        if name == "app" or name.startswith("app."):
            del sys.modules[name]
    main = importlib.import_module("app.main")
    with TestClient(main.app, raise_server_exceptions=False) as c:
        rules = c.get("/api/配网规").json()
        assert rules["window_policy"] == "锁定", "旧库应回填默认锁定臂"
        assert "rev" in rules and "updated_at" in rules
        # 迁移后会话表也应带 window_policy 列
        s = c.post("/api/配网闸/开闸", json={"device_id": c.get("/api/待入网册").json()[0]["id"]}).json()
        assert s["window_policy"] == "锁定"
