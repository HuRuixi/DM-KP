"""写作工坊 Studio REST API 测试（无需 API Key 或外网）。

使用 FastAPI TestClient + 临时 DMKP_DATA_DIR + Mock LLM Client，
覆盖作品管理、主/设定文本、.docx 上传下载、快照、世界 wiki 与 5 项写作工具。
运行方式：
    $env:PYTHONIOENCODING='utf-8'; .venv\\Scripts\\python.exe tests\\test_studio_api.py
"""

import os
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Type

# 确保仓库根目录与 src/ 在 sys.path 中
REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for p in (str(REPO_ROOT), str(SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server import deps
from server.routers import studio as studio_router
from writing_assistant.docx_io import DocxIO
from writing_assistant.models import (
    CouncilReport,
    EditorReview,
    RedteamIssue,
    Setting,
)
from writing_assistant.world_wiki import WikiPage
from writing_assistant.world_wiki_agent import LintIssue, LintReport, WikiUpdate


# -------------------- Mock LLM 客户端 --------------------


class MockStudioLLMClient:
    """无网络依赖的模拟 LLM 客户端，按任务类型返回确定性中文结果。"""

    def __init__(self):
        self.calls: List[str] = []

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> str:
        joined = "\n".join(m.get("content", "") for m in messages)
        self.calls.append("chat_completion")
        if "评审" in joined or "世界观" in joined and "市场潜力" in joined:
            return "## 世界观\n- 雾城设定扎实，但需明确蚀雾规则代价。\n## 可改进点\n- 增加主角早期冲突。"
        if "优化" in joined and "润色" in joined:
            return "夜雾如潮水般漫过青石长街，林朔压低帽檐，指节微微发白。"
        if "续写" in joined:
            return "钟楼敲响第三声时，雾幕尽头亮起了一盏暗红色的提灯。"
        return "模拟修改后的文本。"

    def chat_completion_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.4,
        max_tokens: Optional[int] = None,
    ) -> Any:
        joined = "\n".join(m.get("content", "") for m in messages)
        self.calls.append("chat_completion_json")
        if "提示词" in joined:
            return [
                {
                    "prompt": "foggy steampunk city at midnight, lantern light, moody atmosphere --ar 16:9",
                    "negative_prompt": "bright, cartoon",
                    "aspect_ratio": "16:9",
                    "style_notes": "暗黑雾气概念艺术",
                },
                {
                    "prompt": "lone detective silhouette in dense mist, cobblestone alley --ar 16:9",
                    "negative_prompt": "blurry",
                    "aspect_ratio": "16:9",
                    "style_notes": "悬疑电影质感",
                },
            ]
        # 事件抽取返回空列表，确保 Reflection 校验顺利通过
        return []

    def structured_output(
        self,
        messages: List[Dict[str, str]],
        model_class: Type[Any],
        temperature: float = 0.4,
        max_tokens: Optional[int] = None,
    ) -> Any:
        name = model_class.__name__
        self.calls.append(f"structured_output:{name}")
        if name == "Setting":
            return Setting(title="雾城", genre="奇幻悬疑", summary="常年被蚀雾笼罩的古城。")
        if name == "_WikiDraft":
            return model_class(
                world_title="雾城世界",
                pages=[
                    WikiPage(
                        title="雾城世界",
                        category="概况",
                        content="雾城终年被灰白蚀雾笼罩，居民依靠钟楼灯火维持秩序。\n\n### 当前格局\n巡夜人与灯塔议会分治内外城。",
                        links=["林朔"],
                    ),
                    WikiPage(
                        title="林朔",
                        category="角色",
                        infobox={"species": "人类", "status": "存活", "abilities": ["听雾辨位"]},
                        content="林朔是内城最年轻的巡夜人。\n\n### 背景\n师父失踪后独自镇守东门钟楼。",
                        links=["雾城世界"],
                    ),
                ],
            )
        if name == "WikiUpdate":
            return WikiUpdate(
                updated_pages=[
                    WikiPage(
                        title="林朔",
                        category="角色",
                        infobox={"species": "人类", "status": "存活", "abilities": ["听雾辨位", "赤灯引路"]},
                        content="林朔在第三声钟响后发现了赤灯线索。\n\n### 最新进展\n已准备深入雾幕调查。",
                        links=["雾城世界"],
                    )
                ],
                deleted_pages=[],
                log_entry="update | 更新林朔最新进展",
            )
        if name == "LintReport":
            return LintReport(
                issues=[
                    LintIssue(
                        page_title="林朔",
                        issue="缺少目标字段",
                        suggestion="补充 goals 信息框字段",
                    )
                ],
                summary="整体健康，发现 1 处轻微建议。",
            )
        if name == "EditorReview":
            return EditorReview(
                editor_role="编辑",
                aspect="综合",
                overall_assessment="画面感良好，细节到位。",
                score=8,
                strengths=["氛围营造出色"],
                issues=[RedteamIssue(aspect="节奏", description="中段推进略慢", suggestion="删减重复景物描写")],
            )
        if name == "CouncilReport":
            return CouncilReport(
                overall_assessment="整体完成度高，具备较强的悬疑氛围。",
                overall_score=8,
                key_strengths=["氛围营造出色", "主角形象鲜明"],
                prioritized_issues=[
                    RedteamIssue(aspect="节奏", description="中段推进略慢", suggestion="删减重复景物描写")
                ],
                revision_guidance="1. 精简开篇景物；2. 在第二段提前抛出赤灯悬念。",
            )
        raise AssertionError(f"未处理的 structured_output 模型：{name}")


# -------------------- 测试辅助 --------------------


def make_test_env(tmp_dir: str, mock_client: Optional[MockStudioLLMClient] = None):
    """构造隔离的 FastAPI TestClient（使用临时数据目录与模拟 LLM）。"""
    os.environ["DMKP_DATA_DIR"] = tmp_dir
    orig_get_client = deps.get_client
    orig_require_client = deps.require_client

    if mock_client is not None:
        deps.get_client = lambda: mock_client  # type: ignore[assignment]
        deps.require_client = lambda: mock_client  # type: ignore[assignment]
    else:
        def _missing():
            raise RuntimeError("测试模式：LLM 未配置")
        deps.get_client = _missing  # type: ignore[assignment]

        def _missing_http():
            from fastapi import HTTPException
            raise HTTPException(status_code=503, detail="测试模式：LLM 未配置")
        deps.require_client = _missing_http  # type: ignore[assignment]

    app = FastAPI()
    app.include_router(studio_router.router)
    client = TestClient(app)

    def cleanup():
        deps.get_client = orig_get_client
        deps.require_client = orig_require_client

    return client, cleanup


# -------------------- 测试用例 --------------------


def test_works_crud():
    """测试作品列表、新建、激活、重命名、删除及 404 处理。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            r = c.get("/api/studio/works")
            assert r.status_code == 200 and r.json()["works"] == []

            r1 = c.post("/api/studio/works", json={"title": "雾城志"})
            assert r1.status_code == 200
            w1 = r1.json()["id"]

            r2 = c.post("/api/studio/works", json={"title": "第二部作品"})
            assert r2.status_code == 200
            w2 = r2.json()["id"]
            assert r2.json()["active_id"] == w2

            # 激活 w1
            ra = c.post(f"/api/studio/works/{w1}/activate")
            assert ra.status_code == 200 and ra.json()["active_id"] == w1

            # 重命名 w1
            rr = c.patch(f"/api/studio/works/{w1}", json={"title": "雾城志·修订"})
            assert rr.status_code == 200 and rr.json()["title"] == "雾城志·修订"

            # 删除 w2
            rd = c.delete(f"/api/studio/works/{w2}")
            assert rd.status_code == 200

            lst = c.get("/api/studio/works").json()
            assert len(lst["works"]) == 1 and lst["works"][0]["title"] == "雾城志·修订"

            # 未知作品返回 404
            assert c.get("/api/studio/works/not_exists/document").status_code == 404
        finally:
            cleanup()


def test_document_and_setting_channels():
    """测试主文本与设定文本双通道独立读写。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "双通道测试"}).json()["id"]

            r = c.put(
                f"/api/studio/works/{wid}/document",
                json={
                    "document_text": "第一段故事。\n\n第二段故事。",
                    "setting_text": "世界规则：凡人不可触碰赤灯。",
                },
            )
            assert r.status_code == 200
            data = r.json()
            assert data["paragraph_count"] == 2
            assert data["word_count"] > 0

            # 仅更新设定文本，主文本不受影响
            rs = c.put(
                f"/api/studio/works/{wid}/setting",
                json={"setting_text": "更新后的世界规则：赤灯只在子夜亮起。"},
            )
            assert rs.status_code == 200
            assert "子夜" in c.get(f"/api/studio/works/{wid}/setting").json()["setting_text"]
            assert c.get(f"/api/studio/works/{wid}/document").json()["document_text"] == "第一段故事。\n\n第二段故事。"
        finally:
            cleanup()


def test_docx_upload_and_download():
    """测试 .docx 上传（主文本/设定文本）与中文文件名下载往返。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "中文文档"}).json()["id"]
            src_text = "第一章 雾起\n\n街道在夜色中沉默。"
            docx_bytes = DocxIO.to_bytes(src_text)

            ru = c.post(
                f"/api/studio/works/{wid}/docx/upload?target=document",
                files={"file": ("雾城手稿.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert ru.status_code == 200
            assert "街道在夜色中沉默" in ru.json()["text"]

            # 上传到设定通道
            ru2 = c.post(
                f"/api/studio/works/{wid}/docx/upload?target=setting",
                files={"file": ("setting.docx", DocxIO.to_bytes("设定甲：蚀雾规则"), "application/octet-stream")},
            )
            assert ru2.status_code == 200
            assert "蚀雾规则" in c.get(f"/api/studio/works/{wid}/setting").json()["setting_text"]

            # 下载主文本（验证中文 Content-Disposition 编码不报错）
            rd = c.get(f"/api/studio/works/{wid}/docx/download?target=document")
            assert rd.status_code == 200
            assert "filename*=UTF-8''" in rd.headers.get("content-disposition", "")
            roundtrip = DocxIO.read_docx(rd.content)
            assert roundtrip == src_text
        finally:
            cleanup()


def test_snapshots_lifecycle_and_safety():
    """测试快照创建、列表、恢复、删除及路径穿越拦截。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "快照测试"}).json()["id"]
            c.put(f"/api/studio/works/{wid}/document", json={"document_text": "初始版本内容"})

            cs = c.post(f"/api/studio/works/{wid}/snapshots", json={"reason": "manual"})
            assert cs.status_code == 200
            snap_name = cs.json()["name"]
            assert len(cs.json()["snapshots"]) == 1

            # 修改文档后恢复快照
            c.put(f"/api/studio/works/{wid}/document", json={"document_text": "改坏后的内容"})
            rr = c.post(f"/api/studio/works/{wid}/snapshots/{snap_name}/restore")
            assert rr.status_code == 200
            assert rr.json()["document"]["document_text"] == "初始版本内容"

            # 删除快照
            assert c.delete(f"/api/studio/works/{wid}/snapshots/{snap_name}").status_code == 200
            assert c.get(f"/api/studio/works/{wid}/snapshots").json()["snapshots"] == []

            # 路径穿越防御
            assert c.delete(f"/api/studio/works/{wid}/snapshots/..%5Cevil.txt").status_code == 400
            assert c.delete(f"/api/studio/works/{wid}/snapshots/bad.json").status_code == 400
        finally:
            cleanup()


def test_wiki_full_workflow():
    """测试世界 wiki 生成、页面 CRUD、Markdown 编辑、增量更新、天意干预、维护、体检与修复。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "维基测试"}).json()["id"]
            c.put(
                f"/api/studio/works/{wid}/document",
                json={
                    "document_text": "第一幕：林朔登上钟楼。",
                    "setting_text": "雾城常年大雾，巡夜人负责守卫钟楼。",
                },
            )

            # 生成前 exists 为 False
            w0 = c.get(f"/api/studio/works/{wid}/wiki").json()
            assert w0["exists"] is False

            # 生成初始 wiki
            rg = c.post(f"/api/studio/works/{wid}/wiki/generate", json={})
            assert rg.status_code == 200
            assert rg.json()["changed_count"] == 2
            assert rg.json()["wiki"]["exists"] is True

            # 页面 CRUD
            rp = c.post(
                f"/api/studio/works/{wid}/wiki/pages",
                json={"title": "赤灯", "category": "概念", "content": "子夜燃起的诡异灯火。"},
            )
            assert rp.status_code == 200
            pid = rp.json()["page"]["page_id"]
            assert c.get(f"/api/studio/works/{wid}/wiki/pages/{pid}").status_code == 200
            ru = c.put(
                f"/api/studio/works/{wid}/wiki/pages/{pid}",
                json={"content": "子夜燃起、能驱散蚀雾的灯火。"},
            )
            assert ru.status_code == 200 and "驱散蚀雾" in ru.json()["page"]["content"]
            assert c.delete(f"/api/studio/works/{wid}/wiki/pages/{pid}").status_code == 200
            assert c.get(f"/api/studio/works/{wid}/wiki/pages/{pid}").status_code == 404

            # Markdown 可逆编辑 + 非法格式拒存
            md = c.get(f"/api/studio/works/{wid}/wiki/markdown").json()["markdown"]
            assert "<!--wiki" in md
            assert c.put(f"/api/studio/works/{wid}/wiki/markdown", json={"markdown": "无标记文本"}).status_code == 400
            assert c.put(f"/api/studio/works/{wid}/wiki/markdown", json={"markdown": md}).status_code == 200

            # 按主文本增量更新
            r_upd = c.post(f"/api/studio/works/{wid}/wiki/update-from-doc", json={})
            assert r_upd.status_code == 200 and "林朔" in r_upd.json()["changed"]
            # 再次调用且主文本未变动 → mode == none
            r_upd2 = c.post(f"/api/studio/works/{wid}/wiki/update-from-doc", json={})
            assert r_upd2.status_code == 200 and r_upd2.json()["mode"] == "none"

            # 天意干预（同步写回 setting_text）
            r_int = c.post(
                f"/api/studio/works/{wid}/wiki/intervene",
                json={"setting_text": "天意：赤灯实际上是上古信标。"},
            )
            assert r_int.status_code == 200
            assert "上古信标" in c.get(f"/api/studio/works/{wid}/setting").json()["setting_text"]

            # 对话维护 refine
            r_ref = c.post(f"/api/studio/works/{wid}/wiki/refine", json={"instruction": "补充林朔能力"})
            assert r_ref.status_code == 200 and "林朔" in r_ref.json()["changed"]

            # 体检与批量修复
            r_lint = c.post(f"/api/studio/works/{wid}/wiki/lint", json={"full": False})
            assert r_lint.status_code == 200
            issues = r_lint.json()["issues"]
            assert len(issues) == 1
            r_fix = c.post(f"/api/studio/works/{wid}/wiki/fix", json={"issues": issues})
            assert r_fix.status_code == 200 and "林朔" in r_fix.json()["changed"]
        finally:
            cleanup()


def test_writing_tools():
    """测试设定评价、续写、优化、文生图提示词与集群审议。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "工具测试"}).json()["id"]
            c.put(
                f"/api/studio/works/{wid}/document",
                json={
                    "document_text": "夜色降临，雾气漫过石街。林朔站在钟楼下等待。",
                    "setting_text": "蒸汽奇幻都市，蚀雾会在子夜吞噬火光。",
                },
            )

            # 设定评价
            rf = c.post(f"/api/studio/works/{wid}/tools/feedback", json={})
            assert rf.status_code == 200 and "世界观" in rf.json()["feedback"]

            # 自动续写并追加
            rc = c.post(f"/api/studio/works/{wid}/tools/continue", json={"append": True})
            assert rc.status_code == 200
            assert rc.json()["appended"] is True and rc.json()["is_valid"] is True
            assert "提灯" in rc.json()["document_text"]

            # 写作优化并替换
            ro = c.post(
                f"/api/studio/works/{wid}/tools/optimize",
                json={"selected_text": "林朔站在钟楼下等待。", "replace": True},
            )
            assert ro.status_code == 200
            assert ro.json()["replaced"] is True
            assert "青石长街" in ro.json()["document_text"]

            # 文生图提示词
            ri = c.post(
                f"/api/studio/works/{wid}/tools/image-prompts",
                json={"image_type": "场景", "target_model": "midjourney", "count": 2},
            )
            assert ri.status_code == 200
            prompts = ri.json()["prompts"]
            assert len(prompts) == 2 and all(p["target_model"] == "midjourney" for p in prompts)

            # 集群审议
            rco = c.post(f"/api/studio/works/{wid}/tools/council", json={})
            assert rco.status_code == 200
            report = rco.json()
            assert report["overall_score"] == 8
            assert len(report["editor_reviews"]) == 5
            assert "赤灯" in report["revision_guidance"]
        finally:
            cleanup()


def test_errors_when_llm_unconfigured():
    """测试未配置 LLM 时返回 503，空输入返回 400。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, mock_client=None)
        try:
            wid = c.post("/api/studio/works", json={"title": "异常测试"}).json()["id"]
            assert c.post(f"/api/studio/works/{wid}/tools/feedback", json={}).status_code == 400
            assert c.post(f"/api/studio/works/{wid}/tools/feedback", json={"setting_text": "测试"}).status_code == 503
        finally:
            cleanup()


def main():
    tests = [
        test_works_crud,
        test_document_and_setting_channels,
        test_docx_upload_and_download,
        test_snapshots_lifecycle_and_safety,
        test_wiki_full_workflow,
        test_writing_tools,
        test_errors_when_llm_unconfigured,
    ]
    passed = 0
    for fn in tests:
        try:
            fn()
            print(f"✅ {fn.__name__}")
            passed += 1
        except Exception:
            print(f"❌ {fn.__name__}")
            traceback.print_exc()
    print(f"\n结果：{passed}/{len(tests)} 通过")
    if passed != len(tests):
        sys.exit(1)


if __name__ == "__main__":
    main()
