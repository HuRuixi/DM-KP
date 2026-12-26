"""FastAPI 后端测试（无 API Key / 无外网，使用 DMKP_FAKE_LLM=1 与临时 DMKP_DATA_DIR）。

运行方式：
    $env:PYTHONIOENCODING='utf-8'; .venv\\Scripts\\python.exe tests\\test_server.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

# 确保仓库根目录与 src/ 可导入
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

# 在导入 server 之前强制启用 Fake LLM（并隔离数据目录）
os.environ["DMKP_FAKE_LLM"] = "1"
_TMP_DIR = tempfile.TemporaryDirectory(prefix="dmkp_server_test_")
os.environ["DMKP_DATA_DIR"] = _TMP_DIR.name

from fastapi.testclient import TestClient

from server import deps
from server.app import app, _mount_spa
from fastapi import FastAPI
from trpg import CharacterCard, SessionState
from writing_assistant import WorldWiki, WikiPage


# -------------------- 辅助函数 --------------------


def _parse_sse(raw_text: str) -> List[Dict]:
    """解析 SSE `data: {...}\\n\\n` 文本为事件字典列表。"""
    events: List[Dict] = []
    for line in raw_text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload:
            continue
        events.append(json.loads(payload))
    return events


def _assert_no_private_fields(state_dict: dict) -> None:
    assert "secrets" not in state_dict, "公开会话状态泄露了 secrets！"
    assert "turn_snapshots" not in state_dict, "公开会话状态泄露了 turn_snapshots！"


def _assert_no_state_marker_in_tokens(events: List[Dict]) -> None:
    tokens = "".join(ev.get("text", "") for ev in events if ev.get("type") == "token")
    assert "<<<STATE>>>" not in tokens, f"SSE token 流泄露了 <<<STATE>>>：{tokens!r}"
    assert "<<<STATE" not in tokens, f"SSE token 流泄露了标记前缀：{tokens!r}"


def _make_client() -> TestClient:
    deps.reset_client_cache()
    return TestClient(app)


def _create_coc_session(client: TestClient, seed_wiki: bool = False, companions=None, import_work_id: str = "") -> str:
    rs_resp = client.post("/api/rulesets/coc7/sheet/random", json={"name": "林默"})
    assert rs_resp.status_code == 200, rs_resp.text
    sheet = rs_resp.json()
    body = {
        "title": "雾灯旧档测试团",
        "ruleset": "coc7",
        "scenario": "1927 年秋夜，雾灯岛灯塔守卫失踪。",
        "secrets": "TOP_SECRET_KP_ONLY_DO_NOT_LEAK",
        "persona": {"name": "林默", "description": "调查记者", "sheet": sheet},
        "companions": companions or [],
        "speaker_strategy": "list",
        "auto_roll": False,
        "seed_wiki": seed_wiki,
        "import_work_id": import_work_id,
    }
    resp = client.post("/api/sessions", json=body)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    _assert_no_private_fields(data["state"])
    return data["session_id"]


# -------------------- 测试用例 --------------------


def test_health_and_llm_settings_no_key_leak():
    client = _make_client()
    os.environ["DMKP_FAKE_LLM"] = "1"
    deps.reset_client_cache()

    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["ok"] is True
    assert h.json()["llm_configured"] is True
    assert h.json()["fake"] is True

    # 内存覆盖 API Key：GET 绝不返回明文且不写磁盘
    secret_key = "sk-test-super-secret-value-123456"
    put = client.put(
        "/api/settings/llm",
        json={"model_id": "test-model", "base_url": "https://example.com/v1", "api_key": secret_key},
    )
    assert put.status_code == 200
    put_data = put.json()
    assert put_data["has_key"] is True
    assert secret_key not in json.dumps(put_data), "PUT 响应泄露了明文 API Key"
    assert put_data["key_masked"] != secret_key

    got = client.get("/api/settings/llm")
    assert got.status_code == 200
    got_data = got.json()
    assert got_data["has_key"] is True
    assert secret_key not in json.dumps(got_data), "GET 响应泄露了明文 API Key"
    assert got_data["key_masked"].startswith("sk-") and "****" in got_data["key_masked"]

    # 确认数据目录下未写入 API Key
    for p in Path(_TMP_DIR.name).rglob("*"):
        if p.is_file():
            content = p.read_text(encoding="utf-8", errors="ignore")
            assert secret_key not in content, f"API Key 被错误写入磁盘：{p}"

    # 清理覆盖
    cleared = client.put("/api/settings/llm", json={"model_id": "", "base_url": "", "api_key": ""})
    assert cleared.status_code == 200


def test_rulesets_and_random_sheet():
    client = _make_client()
    r = client.get("/api/rulesets")
    assert r.status_code == 200
    rulesets = r.json()
    ids = {x["id"] for x in rulesets}
    assert {"coc7", "dnd5e", "cpred", "cpred2049", "freeform"}.issubset(ids)

    coc = client.post("/api/rulesets/coc7/sheet/random", json={"name": "苏黎"})
    assert coc.status_code == 200
    sheet = coc.json()
    assert sheet["name"] == "苏黎"
    assert sheet["ruleset"] == "coc7"
    assert "HP" in sheet["resources"] and "SAN" in sheet["resources"]

    dnd = client.post("/api/rulesets/dnd5e/sheet/random", json={"name": "艾琳"})
    assert dnd.status_code == 200
    assert dnd.json()["ruleset"] == "dnd5e"

    red2049 = client.post("/api/rulesets/cpred2049/sheet/random", json={"name": "阿岚"})
    assert red2049.status_code == 200, red2049.text
    assert red2049.json()["ruleset"] == "cpred2049"
    assert "HP" in red2049.json()["resources"] and "HUM" in red2049.json()["resources"]

    bad = client.post("/api/rulesets/nonexistent/sheet/random", json={"name": "X"})
    assert bad.status_code == 404


def test_modules_endpoints():
    client = _make_client()
    r = client.get("/api/modules")
    assert r.status_code == 200
    modules = r.json()
    assert len(modules) >= 2
    for m in modules:
        assert "secrets" not in m, "模组摘要不应包含 secrets"
        assert "id" in m and "title" in m and "ruleset" in m
    by_id = {m["id"]: m for m in modules}
    assert "cpred2049_101_v01" not in by_id
    assert "cpred2049_101_v02" in by_id
    assert by_id["cpred2049_101_v02"]["ruleset"] == "cpred2049"
    d2049 = client.get("/api/modules/cpred2049_101_v02")
    assert d2049.status_code == 200
    detail2049 = d2049.json()
    assert "secrets" not in detail2049 and detail2049["persona"]["name"] == "101"
    assert detail2049["ruleset"] == "cpred2049" and "海伍德" in detail2049["scenario"]
    assert len(detail2049["companions"]) == 1
    assert detail2049["companions"][0]["name"] == "凯瑟琳·沃德"

    mid = modules[0]["id"]
    d = client.get(f"/api/modules/{mid}")
    assert d.status_code == 200
    assert d.json()["id"] == mid
    assert "secrets" not in d.json(), "模组详情接口应剥离 secrets 防剧透"

    # 使用 module_id 且不传 secrets 创建会话：后端应自动填入私密信息，但公开响应仍须剥离
    from trpg.modules import load_module

    mod = load_module(mid)
    assert mod is not None and mod.secrets
    created = client.post(
        "/api/sessions",
        json={
            "title": "模组秘密自动填充测试",
            "ruleset": mod.ruleset,
            "module_id": mid,
            "scenario": mod.scenario,
            "persona": {"name": "测试者", "description": "调查员"},
        },
    )
    assert created.status_code == 200, created.text
    _assert_no_private_fields(created.json()["state"])
    sid = created.json()["session_id"]
    loaded_state = deps.get_trpg_store().load_session(sid)
    assert loaded_state is not None and loaded_state.secrets == mod.secrets
    assert "secrets" not in client.get(f"/api/sessions/{sid}").json()["state"]
    client.delete(f"/api/sessions/{sid}")

    missing = client.get("/api/modules/does_not_exist_xyz")
    assert missing.status_code == 404


def test_cards_crud_import_and_forge():
    client = _make_client()

    # PUT 创建
    card_payload = {
        "name": "陆沉",
        "description": "港口老医官，随身带着磨损的皮质药箱。",
        "personality": "冷静克制，观察细致",
        "first_mes": "{{char}}抬起油灯，扫视着门外雨雾。",
        "talkativeness": 0.6,
        "tags": ["同伴", "医官"],
    }
    put = client.put("/api/cards/陆沉", json=card_payload)
    assert put.status_code == 200
    assert put.json()["name"] == "陆沉"

    # GET 列表与详情
    lst = client.get("/api/cards")
    assert lst.status_code == 200
    assert any(c["name"] == "陆沉" for c in lst.json())

    got = client.get("/api/cards/陆沉")
    assert got.status_code == 200
    assert got.json()["personality"] == "冷静克制，观察细致"

    # ST V2 JSON 导入
    st_v2 = {
        "spec": "chara_card_v2",
        "data": {
            "name": "沈青",
            "description": "年轻的档案管理员",
            "personality": "谨慎好奇",
            "first_mes": "这页旧档似乎被人撕走过。",
            "extensions": {"talkativeness": 0.75},
        },
    }
    imp = client.post("/api/cards/import", json={"text": json.dumps(st_v2, ensure_ascii=False)})
    assert imp.status_code == 200
    assert imp.json()["name"] == "沈青"
    assert imp.json()["talkativeness"] == 0.75

    # 非法 JSON 导入 → 400
    bad_imp = client.post("/api/cards/import", json={"text": "{not json"})
    assert bad_imp.status_code == 400

    # Forge（FakeLLMClient）
    forged = client.post("/api/cards/forge", json={"text": "一名精通机关术的钟表匠，性格孤僻但心细。"})
    assert forged.status_code == 200
    assert forged.json()["name"].strip() != ""

    # DELETE
    dl = client.delete("/api/cards/陆沉")
    assert dl.status_code == 200
    assert client.get("/api/cards/陆沉").status_code == 404


def test_session_full_sse_flow_roll_undo_dice():
    client = _make_client()

    # 准备一张同伴角色卡，验证按名解析同伴
    client.put(
        "/api/cards/同伴甲",
        json={
            "name": "同伴甲",
            "description": "退役船员，熟悉灯塔航道。",
            "personality": "豪爽警惕",
            "first_mes": "这雾气不对劲，小心脚下。",
            "talkativeness": 0.9,
        },
    )

    sid = _create_coc_session(client, seed_wiki=True, companions=["同伴甲"])

    # GET 不含 secrets / turn_snapshots，且不泄露私密标记字符串
    get_resp = client.get(f"/api/sessions/{sid}")
    assert get_resp.status_code == 200
    payload = get_resp.json()
    _assert_no_private_fields(payload["state"])
    assert "TOP_SECRET_KP_ONLY_DO_NOT_LEAK" not in json.dumps(payload)

    # PATCH 更新标题与策略
    patch = client.patch(f"/api/sessions/{sid}", json={"title": "雾灯旧档（已改名）", "speaker_strategy": "natural"})
    assert patch.status_code == 200
    assert patch.json()["state"]["title"] == "雾灯旧档（已改名）"
    _assert_no_private_fields(patch.json()["state"])

    # START SSE 流（含 seed_wiki）
    start_resp = client.post(f"/api/sessions/{sid}/turn", json={"type": "start"})
    assert start_resp.status_code == 200
    assert "text/event-stream" in start_resp.headers.get("content-type", "")
    start_events = _parse_sse(start_resp.text)
    assert any(ev["type"] == "done" for ev in start_events)
    assert any(ev["type"] == "token" for ev in start_events)
    _assert_no_state_marker_in_tokens(start_events)
    for ev in start_events:
        if ev["type"] == "state":
            _assert_no_private_fields(ev["state"])
            assert "TOP_SECRET_KP_ONLY_DO_NOT_LEAK" not in json.dumps(ev)

    # SAY 直到 FakeLLMClient 触发 check_required（通常第 1 或第 2 轮必然触发）
    saw_check_required = False
    for step in range(4):
        say_resp = client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": f"我仔细检查第{step + 1}处线索。"})
        assert say_resp.status_code == 200
        say_events = _parse_sse(say_resp.text)
        _assert_no_state_marker_in_tokens(say_events)
        assert any(ev["type"] == "done" for ev in say_events)
        for ev in say_events:
            if ev["type"] == "state":
                _assert_no_private_fields(ev["state"])
        if any(ev["type"] == "check_required" for ev in say_events):
            saw_check_required = True
            break

    assert saw_check_required, "期望在若干回合内触发 check_required 事件"

    # ROLL 结算挂起检定
    after_say = client.get(f"/api/sessions/{sid}").json()
    pending = after_say["state"]["pending_checks"]
    assert len(pending) >= 1
    roll_resp = client.post(f"/api/sessions/{sid}/turn", json={"type": "roll", "check_ids": [c["id"] for c in pending]})
    assert roll_resp.status_code == 200
    roll_events = _parse_sse(roll_resp.text)
    _assert_no_state_marker_in_tokens(roll_events)
    assert any(ev["type"] == "check_result" for ev in roll_events)
    assert any(ev["type"] == "done" for ev in roll_events)

    after_roll = client.get(f"/api/sessions/{sid}").json()
    assert after_roll["state"]["pending_checks"] == []
    msg_count_before_undo = len(after_roll["messages"])

    # UNDO 撤销上一回合
    undo_resp = client.post(f"/api/sessions/{sid}/undo")
    assert undo_resp.status_code == 200
    undo_data = undo_resp.json()
    assert undo_data["ok"] is True
    _assert_no_private_fields(undo_data["state"])
    assert len(undo_data["messages"]) < msg_count_before_undo

    # DICE 自由掷骰并写入系统消息
    dice_bad = client.post(f"/api/sessions/{sid}/dice", json={"notation": "invalid"})
    assert dice_bad.status_code == 400
    dice_resp = client.post(f"/api/sessions/{sid}/dice", json={"notation": "2d6+3"})
    assert dice_resp.status_code == 200
    dice_data = dice_resp.json()
    assert 5 <= dice_data["total"] <= 15
    assert "2d6" in dice_data["detail"]


def test_concurrency_lock_409():
    client = _make_client()
    sid = _create_coc_session(client)
    lock = deps.get_session_lock(sid)
    assert lock.acquire(blocking=False)
    try:
        assert client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "hello"}).status_code == 409
        assert client.post(f"/api/sessions/{sid}/undo").status_code == 409
        assert client.post(f"/api/sessions/{sid}/dice", json={"notation": "1d20"}).status_code == 409
        assert client.post(f"/api/sessions/{sid}/wiki/maintain").status_code == 409
        assert client.patch(f"/api/sessions/{sid}", json={"title": "改名"}).status_code == 409
        assert client.delete(f"/api/sessions/{sid}").status_code == 409
    finally:
        lock.release()

    # 释放锁后可正常删除
    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_wiki_read_edit_maintain_and_export_to_work():
    client = _make_client()
    sid = _create_coc_session(client, seed_wiki=True)

    # 先执行 start 生成初始 wiki
    start_resp = client.post(f"/api/sessions/{sid}/turn", json={"type": "start"})
    assert start_resp.status_code == 200
    _parse_sse(start_resp.text)

    # 读取 wiki
    w = client.get(f"/api/sessions/{sid}/wiki")
    assert w.status_code == 200
    wiki_data = w.json()
    assert "pages" in wiki_data and "index_markdown" in wiki_data and "version" in wiki_data

    # 人工编辑/新建页面
    edit = client.put(
        f"/api/sessions/{sid}/wiki/pages/地点_雾灯塔",
        json={"title": "雾灯塔", "category": "地点", "content": "屹立在礁石上的古老石塔。", "links": []},
    )
    assert edit.status_code == 200
    assert edit.json()["page"]["title"] == "雾灯塔"

    # 增量维护
    client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "我们走进了雾灯塔一层大厅。"})
    mnt = client.post(f"/api/sessions/{sid}/wiki/maintain")
    assert mnt.status_code == 200
    assert "changed" in mnt.json() and "deleted" in mnt.json()

    # 导出为新作品
    exp = client.post(f"/api/sessions/{sid}/wiki/export-to-work", json={"title": "雾灯塔设定集"})
    assert exp.status_code == 200
    work_id = exp.json()["work_id"]
    assert exp.json()["title"] == "雾灯塔设定集"

    work_store = deps.get_work_store()
    _, mem = work_store.load_work(work_id)
    assert mem.world_wiki is not None
    assert mem.world_wiki.find_by_title("雾灯塔") is not None

    # 导出覆盖既有作品
    exp2 = client.post(f"/api/sessions/{sid}/wiki/export-to-work", json={"work_id": work_id})
    assert exp2.status_code == 200
    assert exp2.json()["work_id"] == work_id

    # 从作品导入新会话（独立副本）
    sid2 = _create_coc_session(client, import_work_id=work_id)
    w2 = client.get(f"/api/sessions/{sid2}/wiki").json()
    assert any(p["title"] == "雾灯塔" for p in w2["pages"])


def test_turn_autosaves_and_releases_lock_on_error():
    client = _make_client()
    sid = _create_coc_session(client)

    class _BoomClient:
        def chat_completion_stream(self, *args, **kwargs):
            yield "开场白片段"
            raise RuntimeError("模拟流式故障")

        def chat_completion(self, *args, **kwargs):
            raise RuntimeError("模拟故障")

        def chat_completion_json(self, *args, **kwargs):
            raise RuntimeError("模拟故障")

        def structured_output(self, *args, **kwargs):
            raise RuntimeError("模拟故障")

    orig_get_client = deps.get_client
    import server.routers.sessions as sessions_mod

    sessions_mod.get_client = lambda: _BoomClient()
    try:
        resp = client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "触发异常测试"})
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        assert any(ev["type"] == "done" for ev in events)
    finally:
        sessions_mod.get_client = orig_get_client

    # 锁必须已释放，且玩家消息已自动保存
    lock = deps.get_session_lock(sid)
    assert lock.acquire(blocking=False), "异常结束后并发锁未释放！"
    lock.release()
    saved = client.get(f"/api/sessions/{sid}").json()
    assert any("触发异常测试" in m["content"] for m in saved["messages"])


def test_spa_fallback_and_api_404():
    with tempfile.TemporaryDirectory(prefix="dmkp_dist_") as dist_tmp:
        dist = Path(dist_tmp)
        (dist / "index.html").write_text("<html><body>SPA_INDEX</body></html>", encoding="utf-8")
        (dist / "assets").mkdir()
        (dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

        mini = FastAPI()

        @mini.get("/api/ping")
        def _ping():
            return {"ok": True}

        _mount_spa(mini, dist)
        c = TestClient(mini)
        assert c.get("/api/ping").json() == {"ok": True}
        assert c.get("/api/missing").status_code == 404
        assert "SPA_INDEX" in c.get("/play/abc123").text
        assert "console.log('ok')" in c.get("/assets/app.js").text


def test_preset_wikis_and_campaign_prep_api():
    client = _make_client()

    # 1. 列出与预览预埋基础世界观 Wiki
    r_list = client.get("/api/preset-wikis")
    assert r_list.status_code == 200
    ids = {item["id"] for item in r_list.json()}
    assert {"coc7_mythos", "dnd5e_fantasy", "cpred_neon", "cpred_shenlong_2049"} <= ids

    r_detail = client.get("/api/preset-wikis/cpred_neon")
    assert r_detail.status_code == 200
    assert len(r_detail.json()["pages"]) >= 5

    # 2049 预置与 RED（2049）变体绑定
    r_2049_list = client.get("/api/preset-wikis?ruleset=cpred2049")
    assert r_2049_list.status_code == 200
    assert {item["id"] for item in r_2049_list.json()} == {"cpred_shenlong_2049"}
    r_2049 = client.get("/api/preset-wikis/cpred_shenlong_2049")
    assert r_2049.status_code == 200
    assert r_2049.json()["ruleset"] == "cpred2049"
    assert len(r_2049.json()["pages"]) == 134
    assert sum(1 for p in r_2049.json()["pages"] if p["category"] == "概况") == 1

    # 2. 开团时显式导入预埋 Wiki
    r_create = client.post(
        "/api/sessions",
        json={
            "title": "预埋导入测试",
            "ruleset": "dnd5e",
            "preset_wiki_id": "dnd5e_fantasy",
            "scenario": "边境酒馆接到地城委托。",
            "persona": {"name": "艾文", "description": "游侠"},
        },
    )
    assert r_create.status_code == 200
    sid = r_create.json()["session_id"]
    w0 = client.get(f"/api/sessions/{sid}/wiki").json()
    assert len(w0["pages"]) >= 5

    # 3. 开团 start 触发隐式备团，但 dm_outline 绝不下发给前端
    r_start = client.post(f"/api/sessions/{sid}/turn", json={"type": "start"})
    assert r_start.status_code == 200
    events = _parse_sse(r_start.text)
    assert any(ev["type"] == "progress" and "备团" in ev["text"] for ev in events)
    for ev in events:
        if ev["type"] == "state":
            assert "dm_outline" not in ev["state"]
            assert ev["state"]["prep_done"] is True

    saved_pub = client.get(f"/api/sessions/{sid}").json()["state"]
    assert "dm_outline" not in saved_pub and saved_pub["prep_done"] is True

    # 4. 玩家在会话中追加合并另一份预埋 Wiki
    r_imp = client.post(
        f"/api/sessions/{sid}/wiki/import-preset",
        json={"preset_wiki_id": "coc7_mythos", "mode": "merge"},
    )
    assert r_imp.status_code == 200
    assert r_imp.json()["added"] >= 5
    assert r_imp.json()["total_pages"] >= 10

    # 5. 大厅入口：玩家新增自定义预埋 Wiki（文本建库）并删除（内置不可删）
    r_add = client.post(
        "/api/preset-wikis",
        json={
            "title": "蒸汽雾都自定义设定",
            "ruleset": "coc7",
            "description": "玩家自建的维多利亚蒸汽背景。",
            "content": "蒸汽与煤烟笼罩着旧城运河。\n\n### 核心法则\n发条机械需定期校准。",
        },
    )
    assert r_add.status_code == 200
    custom_id = r_add.json()["id"]
    assert r_add.json()["builtin"] is False
    assert custom_id in {p["id"] for p in client.get("/api/preset-wikis").json()}
    # 内置不可删
    assert client.delete("/api/preset-wikis/coc7_mythos").status_code == 400
    # 自定义可删
    assert client.delete(f"/api/preset-wikis/{custom_id}").status_code == 200
    assert custom_id not in {p["id"] for p in client.get("/api/preset-wikis").json()}


def test_langgraph_and_unified_characters_api():
    import base64
    import struct
    import zlib

    client = _make_client()

    # 1. LangGraph 状态图自省接口
    r_graph = client.get("/api/trpg/graph")
    assert r_graph.status_code == 200
    g_spec = r_graph.json()
    assert g_spec["engine"] == "langgraph"
    assert len(g_spec["gates"]) == 4
    assert "entry_gate" in g_spec["mermaid"] and "check_dispatch_gate" in g_spec["mermaid"]

    # 2. 统一角色导入：骰娘 .st 录卡指令串（自动识别 cpred 主角）
    r_st = client.post(
        "/api/characters/import",
        json={
            "content": ".st 银狐 INT7 REF8 DEX7 TECH6 COOL7 WILL6 LUCK6 MOVE6 BODY7 EMP6 HP45/45 手枪6",
            "kind": "pc",
            "save": True,
        },
    )
    assert r_st.status_code == 200, r_st.text
    assert r_st.json()["detected_format"] == "st_dice"
    assert r_st.json()["count"] == 1
    silver_fox = r_st.json()["imported"][0]
    assert silver_fox["name"] == "银狐" and silver_fox["ruleset"] == "cpred"

    # 3. 统一文件上传导入：SillyTavern .png 二进制角色卡图片
    def _png_chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I4s", len(data), ctype) + data + struct.pack(">I", crc)

    st_png_card = {
        "spec": "chara_card_v2",
        "data": {
            "name": "脉冲",
            "description": "改装义体医生",
            "personality": "冷静毒舌",
            "first_mes": "躺上手术台前先付定金。",
        },
    }
    b64_chara = base64.b64encode(json.dumps(st_png_card, ensure_ascii=False).encode("utf-8"))
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + _png_chunk(b"tEXt", b"chara\x00" + b64_chara)
        + _png_chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
        + _png_chunk(b"IEND", b"")
    )
    r_png = client.post(
        "/api/characters/import-file",
        files={"file": ("pulse.png", png_bytes, "image/png")},
        data={"ruleset": "cpred", "kind": "companion", "save": "true"},
    )
    assert r_png.status_code == 200, r_png.text
    assert r_png.json()["detected_format"] == "sillytavern_png"
    assert r_png.json()["imported"][0]["name"] == "脉冲"

    # 4. 从内置模组一键提取全部角色入库
    r_src = client.post(
        "/api/characters/import-from-source",
        json={"source_type": "module", "source_id": "cpred_neon_debt", "save": True},
    )
    assert r_src.status_code == 200, r_src.text
    assert r_src.json()["count"] >= 2
    assert (
        client.post(
            "/api/characters/import-from-source",
            json={"source_type": "module", "source_id": "missing_mod_id"},
        ).status_code
        == 404
    )

    # 5. 按条件检索统一角色库 + 视图转换 + 与 /api/cards 双向兼容
    r_filter = client.get("/api/characters", params={"kind": "pc", "ruleset": "cpred"})
    assert r_filter.status_code == 200
    assert any(c["name"] == "银狐" for c in r_filter.json())

    r_detail = client.get("/api/characters/银狐", params={"target_ruleset": "cpred"})
    assert r_detail.status_code == 200
    assert r_detail.json()["as_persona"]["sheet"]["attributes"]["REF"] == 8
    assert r_detail.json()["as_wiki_page"]["category"] == "角色"
    assert any(c["name"] == "银狐" for c in client.get("/api/cards").json())

    # 6. 开团直接引用统一角色库主角（persona_character_id），并向进行中会话导入同伴同步 Wiki
    r_sess = client.post(
        "/api/sessions",
        json={
            "title": "霓虹门禁集成测试团",
            "ruleset": "cpred",
            "scenario": "夜之城沃森区工业码头交接任务。",
            "persona_character_id": "银狐",
            "auto_roll": False,
        },
    )
    assert r_sess.status_code == 200, r_sess.text
    sid = r_sess.json()["session_id"]
    assert r_sess.json()["state"]["persona"]["name"] == "银狐"
    assert r_sess.json()["state"]["persona"]["sheet"]["skills"]["手枪"] == 6

    r_join = client.post(
        f"/api/sessions/{sid}/characters/import",
        json={"character_id": "脉冲", "role": "companion", "sync_wiki": True},
    )
    assert r_join.status_code == 200, r_join.text
    assert any(c["name"] == "脉冲" for c in r_join.json()["state"]["characters"])
    w_pages = client.get(f"/api/sessions/{sid}/wiki").json()["pages"]
    assert any(p["title"] == "脉冲" and p["category"] == "角色" for p in w_pages)

    # 7. SSE 回合触发待检定：默认软门禁放行并给出 gate_notice，切严格模式后才拦截
    assert client.get(f"/api/sessions/{sid}").json()["state"]["gate_mode"] == "soft"
    triggered = False
    for step in range(4):
        r_turn = client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": f"潜入第{step + 1}道闸门。"})
        evs = _parse_sse(r_turn.text)
        if any(e["type"] == "check_required" for e in evs):
            triggered = True
            break
    assert triggered, "期望触发 check_required 进入 awaiting_roll 门禁状态"
    cur_state = client.get(f"/api/sessions/{sid}").json()["state"]
    assert cur_state["phase"] == "awaiting_roll"

    # 软门禁默认不死锁：允许跳过并推进
    r_soft_pass = client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "先退后观望局势。"})
    assert r_soft_pass.status_code == 200
    soft_evs = _parse_sse(r_soft_pass.text)
    assert not any(e["type"] == "gate_blocked" for e in soft_evs)
    assert any(e["type"] == "gate_notice" and e["code"] == "pending_checks_bypassed" for e in soft_evs)

    # 切换严格门禁后，常规 say 被拦截，但 OOC 修正与 dismiss_checks 可通行
    assert client.patch(f"/api/sessions/{sid}", json={"gate_mode": "strict"}).status_code == 200
    triggered2 = False
    for step in range(4):
        r_t2 = client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": f"仔细调查第{step + 1}个终端。"})
        if any(e["type"] == "check_required" for e in _parse_sse(r_t2.text)):
            triggered2 = True
            break
    assert triggered2
    r_blocked = client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "不掷骰强行推进"})
    assert r_blocked.status_code == 200
    blocked_evs = _parse_sse(r_blocked.text)
    assert any(
        e["type"] == "gate_blocked" and e["code"] == "pending_checks_locked" for e in blocked_evs
    )

    # OOC 显式 correct 动作穿透严格门禁并纠偏
    r_corr = client.post(f"/api/sessions/{sid}/turn", json={"type": "correct", "text": "我没有这个技能，改用感知"})
    assert r_corr.status_code == 200
    corr_evs = _parse_sse(r_corr.text)
    assert not any(e["type"] == "gate_blocked" for e in corr_evs)
    assert any(e["type"] == "gate_notice" and e["code"] == "pending_checks_cancelled_by_ooc" for e in corr_evs)

    # 8. 上下文检查器接口与脱敏验证 + graph components 字段
    assert len(g_spec.get("components", [])) == 11
    r_insp = client.get(f"/api/sessions/{sid}/inspector")
    assert r_insp.status_code == 200, r_insp.text
    insp = r_insp.json()
    assert insp["gate_mode"] == "strict"
    assert insp["context_report"]["total_chars"] > 0
    assert insp["memory_count"] >= 1
    assert "dm_outline" not in json.dumps(insp, ensure_ascii=False)
    assert "TOP_SECRET_KP_ONLY_DO_NOT_LEAK" not in json.dumps(insp, ensure_ascii=False)

    # 9. reopen 与 dismiss_checks 动作均在 FastAPI 白名单中可正常调用
    r_dis = client.post(f"/api/sessions/{sid}/turn", json={"type": "dismiss_checks"})
    assert r_dis.status_code == 200
    r_reopen = client.post(f"/api/sessions/{sid}/turn", json={"type": "reopen"})
    assert r_reopen.status_code == 200


def test_adversary_clock_control_and_redaction_api():
    client = _make_client()
    sid = _create_coc_session(client)
    r_start = client.post(f"/api/sessions/{sid}/turn", json={"type": "start"})
    assert r_start.status_code == 200
    assert "SECRET_VILLAIN_AGENDA_NEVER_LEAK" not in r_start.text
    assert "暗影幕后主使" not in r_start.text

    insp = client.get(f"/api/sessions/{sid}/inspector").json()
    assert insp["adversary_enabled"] is True
    assert len(insp["adversary_clocks"]) == 1
    clk = insp["adversary_clocks"][0]
    assert clk["display_name"] == "暗处窥视者"
    assert "secret_agenda" not in clk and "name" not in clk
    assert "SECRET_VILLAIN_AGENDA_NEVER_LEAK" not in json.dumps(insp, ensure_ascii=False)

    # 玩家一键暂停 / 推进 / 回退 / 化解 / 恢复
    cid = clk["id"]
    r_adv = client.patch(f"/api/sessions/{sid}/adversary/{cid}", json={"action": "advance", "step": 2})
    assert r_adv.status_code == 200 and r_adv.json()["clock"]["progress"] == 2
    r_rew = client.patch(f"/api/sessions/{sid}/adversary/{cid}", json={"action": "rewind", "step": 1})
    assert r_rew.status_code == 200 and r_rew.json()["clock"]["progress"] == 1
    r_pause = client.patch(f"/api/sessions/{sid}/adversary/{cid}", json={"action": "pause"})
    assert r_pause.status_code == 200 and r_pause.json()["clock"]["status"] == "paused"
    r_res = client.patch(f"/api/sessions/{sid}/adversary/{cid}", json={"action": "resume"})
    assert r_res.status_code == 200 and r_res.json()["clock"]["status"] == "active"
    r_off = client.patch(f"/api/sessions/{sid}", json={"adversary_enabled": False})
    assert r_off.status_code == 200 and r_off.json()["state"]["adversary_enabled"] is False
    assert client.patch(f"/api/sessions/{sid}/adversary/missing_clk", json={"action": "pause"}).status_code == 404


def test_session_trajectory_inspector_and_reset_api():
    client = _make_client()
    sid = _create_coc_session(client)
    assert client.patch(f"/api/sessions/{sid}", json={"auto_roll": True}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/turn", json={"type": "start"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "清晨我在港口旅馆喝茶休息。"}).status_code == 200
    assert client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "我冲向港口旧仓库，危机逼近！"}).status_code == 200

    insp = client.get(f"/api/sessions/{sid}/inspector").json()
    assert insp["trajectory_enabled"] is True
    assert len(insp["observable_trace"]) >= 2
    assert "压力s:" in insp["trajectory_strip"]

    # 关闭开关
    r_off = client.patch(f"/api/sessions/{sid}", json={"trajectory_enabled": False})
    assert r_off.status_code == 200 and r_off.json()["state"]["trajectory_enabled"] is False
    assert client.get(f"/api/sessions/{sid}/inspector").json()["trajectory_strip"] == ""

    # 一键重置清空轨迹
    r_rst = client.post(f"/api/sessions/{sid}/trajectory/reset")
    assert r_rst.status_code == 200 and r_rst.json()["ok"] is True
    assert r_rst.json()["state"]["observable_trace"] == []
    assert client.get(f"/api/sessions/{sid}/inspector").json()["observable_trace"] == []


def test_experimental_phase_pacer_global_and_session_api():
    from writing_assistant import set_global_pacer_enabled

    client = _make_client()
    try:
        # 1. 全局开关读取与切换（含 /api/health）
        f0 = client.get("/api/settings/features")
        assert f0.status_code == 200 and f0.json()["phase_pacer_enabled"] is True
        assert client.get("/api/health").json()["experimental_features"]["phase_pacer_enabled"] is True

        sid = _create_coc_session(client)
        assert client.patch(f"/api/sessions/{sid}", json={"auto_roll": True}).status_code == 200
        assert client.post(f"/api/sessions/{sid}/turn", json={"type": "start"}).status_code == 200
        assert client.post(f"/api/sessions/{sid}/turn", json={"type": "say", "text": "我冲入旧仓库面对危机。"}).status_code == 200

        insp = client.get(f"/api/sessions/{sid}/inspector").json()
        assert insp["pacer_enabled"] is True and insp["global_pacer_enabled"] is True
        assert "当前压力参数 s=" in insp["pacer_prompt"]

        # 2. 会话级微调：升压 / 降压 / 重置 / 关闭
        r_set = client.patch(f"/api/sessions/{sid}/pacer", json={"action": "set", "value": 0.65})
        assert r_set.status_code == 200 and r_set.json()["pacer"]["regime"] == "convergence"
        r_adj = client.patch(f"/api/sessions/{sid}/pacer", json={"action": "adjust", "delta": -0.20})
        assert r_adj.status_code == 200 and r_adj.json()["pacer"]["regime"] == "bifurcation"
        r_rst = client.patch(f"/api/sessions/{sid}/pacer", json={"action": "reset"})
        assert r_rst.status_code == 200 and r_rst.json()["pacer"]["pressure_s"] == 0.18
        r_dis = client.patch(f"/api/sessions/{sid}/pacer", json={"action": "disable"})
        assert r_dis.status_code == 200 and r_dis.json()["pacer"]["enabled"] is False
        assert client.get(f"/api/sessions/{sid}/inspector").json()["pacer_prompt"] == ""
        assert client.patch(f"/api/sessions/{sid}/pacer", json={"action": "enable"}).status_code == 200

        # 3. 全局总开关关闭立即静音全平台会话
        assert client.put("/api/settings/features", json={"phase_pacer_enabled": False}).json()["phase_pacer_enabled"] is False
        insp_g_off = client.get(f"/api/sessions/{sid}/inspector").json()
        assert insp_g_off["global_pacer_enabled"] is False
        assert insp_g_off["pacer_enabled"] is False
        assert insp_g_off["pacer_prompt"] == ""
    finally:
        set_global_pacer_enabled(None)


def test_new_18_issue_api_endpoints_and_redaction():
    client = _make_client()

    # 1. ENH-004 RED 职业模板与预算校验接口
    rt = client.get("/api/rulesets/cpred/templates")
    assert rt.status_code == 200 and len(rt.json()) == 10
    rs_tpl = client.post("/api/rulesets/cpred/sheet/template", json={"name": "强尼", "role_id": "solo"})
    assert rs_tpl.status_code == 200
    sheet = rs_tpl.json()
    rv = client.post("/api/rulesets/cpred/sheet/validate", json={"sheet": sheet, "mode": "lite"})
    assert rv.status_code == 200 and rv.json()["valid"] is True

    # 2. FEAT-001 open_world 开放世界备团模式开团
    r_sess = client.post(
        "/api/sessions",
        json={
            "title": "沙盒测试局",
            "ruleset": "cpred",
            "prep_mode": "open_world",
            "scenario": "夜之城自由探索",
            "secrets": "API_SECRET_ZERO_LEAK_99",
            "persona": {"name": "强尼", "description": "独狼", "sheet": sheet},
        },
    )
    assert r_sess.status_code == 200
    sid = r_sess.json()["session_id"]
    assert r_sess.json()["state"]["prep_mode"] == "open_world"

    # 3. ENH-001 唯一编号资产 CRUD 与变更原因审计
    ra = client.post(
        f"/api/sessions/{sid}/assets",
        json={"name": "改装步枪", "category": "weapon", "owner": "强尼", "equipped": True, "modifiers": {"attack": 1}, "effect_key": "optic"},
    )
    assert ra.status_code == 200
    aid = ra.json()["asset"]["asset_id"]
    assert aid.startswith("AST-")
    ru = client.patch(f"/api/sessions/{sid}/assets/{aid}", json={"status": "受损", "reason": "巷战中磕碰"})
    assert ru.status_code == 200 and ru.json()["asset"]["status"] == "受损"
    assert any(h["reason"] == "巷战中磕碰" for h in ru.json()["asset"]["history"])
    assert client.get(f"/api/sessions/{sid}/assets").status_code == 200

    # 4. FEAT-002 统一游戏时钟
    rc = client.patch(f"/api/sessions/{sid}/clock", json={"advance_minutes": 45})
    assert rc.status_code == 200 and rc.json()["clock"]["total_minutes"] == 8 * 60 + 45

    # 5. FEAT-003 个人终端、待办与助理问答脱敏
    r_todo = client.post(f"/api/sessions/{sid}/terminal/todos", json={"title": "联络中间人", "priority": "high"})
    assert r_todo.status_code == 200
    tid = r_todo.json()["todo"]["id"]
    assert client.patch(f"/api/sessions/{sid}/terminal/todos/{tid}", json={"done": True}).status_code == 200
    r_ask = client.post(f"/api/sessions/{sid}/terminal/ask", json={"question": "我当前有什么待办？"})
    assert r_ask.status_code == 200
    assert "API_SECRET_ZERO_LEAK_99" not in r_ask.text
    assert client.delete(f"/api/sessions/{sid}/terminal/todos/{tid}").status_code == 200

    # 6. ENH-003 角色记忆隔离接口
    client.post(
        f"/api/sessions/{sid}/memories",
        json={"content": "只有强尼知道的暗号", "visibility": "private", "owner": "强尼"},
    )
    m_self = client.get(f"/api/sessions/{sid}/characters/强尼/memories").json()
    m_other = client.get(f"/api/sessions/{sid}/characters/路人/memories").json()
    assert any("暗号" in m["content"] for m in m_self["private"])
    assert not any("暗号" in m["content"] for m in m_other["private"])
    assert client.delete(f"/api/sessions/{sid}/assets/{aid}").status_code == 200


# -------------------- 入口 --------------------

if __name__ == "__main__":
    tests = [
        test_health_and_llm_settings_no_key_leak,
        test_rulesets_and_random_sheet,
        test_modules_endpoints,
        test_cards_crud_import_and_forge,
        test_session_full_sse_flow_roll_undo_dice,
        test_concurrency_lock_409,
        test_wiki_read_edit_maintain_and_export_to_work,
        test_turn_autosaves_and_releases_lock_on_error,
        test_spa_fallback_and_api_404,
        test_preset_wikis_and_campaign_prep_api,
        test_langgraph_and_unified_characters_api,
        test_adversary_clock_control_and_redaction_api,
        test_session_trajectory_inspector_and_reset_api,
        test_experimental_phase_pacer_global_and_session_api,
        test_new_18_issue_api_endpoints_and_redaction,
    ]
    passed = 0
    try:
        for fn in tests:
            fn()
            passed += 1
            print(f"✅ {fn.__name__}")
        print(f"\n🎉 tests/test_server.py 全部通过：{passed}/{len(tests)}")
    finally:
        _TMP_DIR.cleanup()
