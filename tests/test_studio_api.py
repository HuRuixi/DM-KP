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
        if "理解概括" in joined:
            return "核心设定：雾城巡夜人林朔调查蚀雾异变。"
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
        if name == "ReferenceWork":
            return model_class(
                title="雾海手记",
                author="示例作者",
                genre="蒸汽悬疑",
                summary="关于高塔守望者与蚀雾契约的原著设定。",
                tone="冷峻克制",
            )
        if name == "WritingStyleSkill":
            return model_class(
                author="冷峻样本",
                style_summary="短句紧凑，意象克制，善用环境反衬心理。",
                language_traits=["动词精准", "少用叹词"],
                narrative_prefs=["第三人称有限视角"],
                sentence_rhythm="长短交替",
                tone="克制",
                vocabulary=["蚀雾", "钟楼"],
                exemplar_snippets=["灯火晃了一下，街角陷入沉寂。"],
                source_note="测试样本",
            )
        if name == "ResearchBrief":
            return model_class(
                topic="雾城钟楼",
                search_queries=["中世纪钟楼结构"],
                facts=["石砌钟楼常设有狭窄螺旋阶梯。"],
                real_world_prototypes=["格林威治天文塔"],
                sources=[],
            )
        if name == "PlotOutline":
            return model_class(
                plot_direction="林朔循赤灯登上钟楼顶层，发现失踪师父留下的铜牌。",
                style_notes="冷峻克制，节奏渐紧",
                scene_beats=["雾中发现赤灯", "攀登钟楼阶梯", "拾获旧铜牌"],
                characters_involved=["林朔"],
            )
        if name == "RedteamReport":
            return model_class(
                issues=[RedteamIssue(aspect="细节", description="缺少声音描写", suggestion="加入钟摆与风声")],
                revision_plan="在攀登段补足环境声响。",
                user_feedback="希望更有压迫感",
            )
        if name == "SceneBeatProposal":
            return model_class(
                beats=[
                    {
                        "event": {
                            "description": "林朔推开钟楼铁门，发现暗红提灯",
                            "location": "东门钟楼",
                            "participants": ["林朔"],
                            "effects": ["获得赤灯线索"],
                        },
                        "state_changes": [],
                        "dramatic_score": 8,
                        "rationale": "推动悬念升级",
                    }
                ]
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


def test_understanding_reference_and_styles():
    """测试理解对齐、同人参考作品与二重身风格 skill 全流程。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "注入测试"}).json()["id"]
            c.put(
                f"/api/studio/works/{wid}/document",
                json={"document_text": "雾气漫过钟楼，林朔缓缓拔出短刀。", "setting_text": "蚀雾世界观。"},
            )

            # 理解对齐生成与手动保存
            ru = c.post(f"/api/studio/works/{wid}/understanding", json={"source": "document"})
            assert ru.status_code == 200 and "雾城" in ru.json()["understanding"]
            ru2 = c.put(f"/api/studio/works/{wid}/understanding", json={"understanding": "纠偏后的理解"})
            assert ru2.status_code == 200 and ru2.json()["understanding"] == "纠偏后的理解"

            # 同人模式：从文本提炼、读取、清空
            re1 = c.post(f"/api/studio/works/{wid}/reference/extract", json={"text": "原著《雾海手记》设定……"})
            assert re1.status_code == 200 and re1.json()["reference"]["title"] == "雾海手记"
            rg = c.get(f"/api/studio/works/{wid}/reference")
            assert rg.status_code == 200 and rg.json()["reference"]["title"] == "雾海手记"
            assert c.delete(f"/api/studio/works/{wid}/reference").status_code == 200
            assert c.get(f"/api/studio/works/{wid}/reference").json()["reference"] is None

            # 二重身风格：蒸馏、列出、切换、删除
            rd = c.post(
                f"/api/studio/works/{wid}/styles/distill",
                json={"author": "冷峻样本", "source": "document", "activate": True},
            )
            assert rd.status_code == 200 and rd.json()["active_style"] == "冷峻样本"
            ls = c.get("/api/studio/styles").json()
            assert "冷峻样本" in ls["authors"]
            doc = c.get(f"/api/studio/works/{wid}/document").json()
            assert doc["active_style"] == "冷峻样本" and doc["understanding"] == "纠偏后的理解"
            assert c.put(f"/api/studio/works/{wid}/style/active", json={"author": ""}).json()["active_style"] == ""
            assert c.delete("/api/studio/styles/冷峻样本").status_code == 200
        finally:
            cleanup()


def test_collab_pipeline_and_simulation():
    """测试世界推演 + 三智能体协作流水线 + 红队挑刺修改 + 采纳追加。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "协作测试"}).json()["id"]
            c.put(
                f"/api/studio/works/{wid}/document",
                json={"document_text": "钟楼下的石阶湿滑，林朔停下脚步。"},
            )

            # 世界推演
            r_sim = c.post(f"/api/studio/works/{wid}/collab/simulate", json={"depth": 1, "branching": 2, "beam": 1})
            assert r_sim.status_code == 200
            assert len(r_sim.json()["simulation"]["beats"]) == 1
            sim_ctx = r_sim.json()["context_text"]

            # 阶段 2 情节编排（跳过联网，传入空 brief）
            brief = {"topic": "雾城", "search_queries": [], "facts": ["石阶湿滑"], "real_world_prototypes": [], "sources": []}
            r_plot = c.post(
                f"/api/studio/works/{wid}/collab/plot",
                json={"research_brief": brief, "simulation": sim_ctx, "mode": "continue"},
            )
            assert r_plot.status_code == 200
            outline = r_plot.json()["plot_outline"]
            assert outline["scene_beats"]

            # 阶段 3 成文
            r_lang = c.post(
                f"/api/studio/works/{wid}/collab/language",
                json={"research_brief": brief, "plot_outline": outline, "mode": "continue"},
            )
            assert r_lang.status_code == 200 and r_lang.json()["draft_text"]
            draft = r_lang.json()["draft_text"]

            # 阶段 4 红队挑刺 + 修订
            r_rt = c.post(
                f"/api/studio/works/{wid}/collab/redteam",
                json={"draft": draft, "user_feedback": "希望更有压迫感"},
            )
            assert r_rt.status_code == 200 and len(r_rt.json()["redteam_report"]["issues"]) == 1

            r_rev = c.post(
                f"/api/studio/works/{wid}/collab/revise",
                json={
                    "draft": draft,
                    "redteam_report": r_rt.json()["redteam_report"],
                    "user_feedback": "希望更有压迫感",
                },
            )
            assert r_rev.status_code == 200 and r_rev.json()["draft_text"]

            # 追加定稿至正文
            r_app = c.post(f"/api/studio/works/{wid}/collab/append", json={"text": r_rev.json()["draft_text"]})
            assert r_app.status_code == 200 and r_rev.json()["draft_text"] in r_app.json()["document_text"]
        finally:
            cleanup()


def test_cocreation_workflow():
    """测试共创续写会话：生成轮次、人工修订、重生成最新轮、同步正文与重置。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "共创测试"}).json()["id"]
            c.put(f"/api/studio/works/{wid}/document", json={"document_text": "开篇：雨夜钟楼。"})

            # 初始会话
            g0 = c.get(f"/api/studio/works/{wid}/cocreation").json()
            assert g0["turn_count"] == 0

            # 第 1 轮
            t1 = c.post(
                f"/api/studio/works/{wid}/cocreation/turn",
                json={"user_prompt": "林朔推开铁门", "use_research": False},
            )
            assert t1.status_code == 200 and t1.json()["turn"]["turn_index"] == 1

            # 人工修改第 1 轮
            e1 = c.put(
                f"/api/studio/works/{wid}/cocreation/turns/1",
                json={"edited_text": "林朔用力推开沉重的铁门，一股冷风扑面而来。"},
            )
            assert e1.status_code == 200 and e1.json()["edited"] is True
            assert "沉重的铁门" in e1.json()["session"]["story_text"]

            # 重生成最新轮
            rg = c.post(f"/api/studio/works/{wid}/cocreation/turns/1/regenerate", json={"use_research": False})
            assert rg.status_code == 200 and rg.json()["turn"]["is_edited"] is False

            # 再次编辑并追加至正文且清空会话
            c.put(f"/api/studio/works/{wid}/cocreation/turns/1", json={"edited_text": "终版共创段落。"})
            ap = c.post(f"/api/studio/works/{wid}/cocreation/apply", json={"clear_after": True})
            assert ap.status_code == 200
            assert "终版共创段落。" in ap.json()["document"]["document_text"]
            assert ap.json()["session"]["turn_count"] == 0
        finally:
            cleanup()


def test_adversary_clocks_and_coupled_simulation():
    """测试 Studio 耦合反派/势力时钟 CRUD、Wiki 锚定提取与推演同步。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "反派时钟测试"}).json()["id"]
            c.put(
                f"/api/studio/works/{wid}/document",
                json={"document_text": "雨夜旧码头，赤潮教团正在密谋转移货柜。"},
            )
            c.put(
                f"/api/studio/works/{wid}/wiki/markdown",
                json={
                    "markdown": (
                        "<!--wiki {\"title\": \"赤潮教团\", \"category\": \"组织\", \"infobox\": {}, \"links\": []}-->\n"
                        "# 赤潮教团\n暗中筹备献祭阴谋的地下组织。\n"
                    )
                },
            )

            # 1. 自动锚定提取
            r_seed = c.post(f"/api/studio/works/{wid}/adversary/seed")
            assert r_seed.status_code == 200, r_seed.text
            assert r_seed.json()["added"] == 1
            assert r_seed.json()["clocks"][0]["name"] == "赤潮教团"

            # 2. 再次 seed 不重复添加
            assert c.post(f"/api/studio/works/{wid}/adversary/seed").json()["added"] == 0

            # 3. 推演并同步时钟
            r_sim = c.post(
                f"/api/studio/works/{wid}/collab/simulate",
                json={"depth": 1, "branching": 2, "beam": 1, "sync_clocks": True},
            )
            assert r_sim.status_code == 200
            sim_clocks = r_sim.json()["simulation"]["adversary_clocks"]
            assert len(sim_clocks) == 1
            assert sim_clocks[0]["charge"] > 0 or sim_clocks[0]["progress"] > 0

            # 4. 手动更新并关闭开关
            r_put = c.put(
                f"/api/studio/works/{wid}/adversary",
                json={"enabled": False, "clocks": sim_clocks},
            )
            assert r_put.status_code == 200 and r_put.json()["enabled"] is False
            assert c.get(f"/api/studio/works/{wid}/adversary").json()["enabled"] is False
        finally:
            cleanup()


def test_studio_trajectory_live_sync_and_toggle():
    """测试写作工坊低维状态轨迹：实时重算（修改正文/编辑共创即同步）与开关切换。"""
    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            wid = c.post("/api/studio/works", json={"title": "轨迹测试"}).json()["id"]
            # 单段静默
            c.put(f"/api/studio/works/{wid}/document", json={"document_text": "清晨港口微风平静。"})
            t1 = c.get(f"/api/studio/works/{wid}/trajectory").json()
            assert t1["enabled"] is True and t1["strip"] == ""

            # 写入多段紧张冲突正文 -> 实时生成轨迹
            c.put(
                f"/api/studio/works/{wid}/document",
                json={
                    "document_text": (
                        "清晨在港口茶馆休息，阳光温和。\n\n"
                        "警报骤响！黑影持枪包围出口，危机致命！"
                    )
                },
            )
            t2 = c.get(f"/api/studio/works/{wid}/trajectory").json()
            assert len(t2["snapshots"]) == 2 and "压力s:" in t2["strip"]
            high_s = t2["snapshots"][-1]["tension_s"]

            # 编辑最后一段为安全休整 -> 立即同步回落
            c.put(
                f"/api/studio/works/{wid}/document",
                json={
                    "document_text": (
                        "清晨在港口茶馆休息，阳光温和。\n\n"
                        "大家在旅馆安心休息喝茶，危机完全散去。"
                    )
                },
            )
            t3 = c.get(f"/api/studio/works/{wid}/trajectory").json()
            assert t3["snapshots"][-1]["tension_s"] < high_s

            # 切换开关关闭 -> strip 静默
            t_off = c.put(f"/api/studio/works/{wid}/trajectory", json={"enabled": False}).json()
            assert t_off["enabled"] is False and t_off["strip"] == ""
            assert c.get(f"/api/studio/works/{wid}/document").json()["trajectory_enabled"] is False

            # 共创编辑同步
            c.put(f"/api/studio/works/{wid}/trajectory", json={"enabled": True})
            r_turn = c.post(f"/api/studio/works/{wid}/cocreation/turn", json={"user_prompt": "继续推进"})
            assert r_turn.status_code == 200
            r_edit = c.put(
                f"/api/studio/works/{wid}/cocreation/turns/1",
                json={"edited_text": "警报炸响！枪声撕裂黑夜，致命包围！"},
            )
            assert r_edit.status_code == 200
            t_co = c.get(f"/api/studio/works/{wid}/trajectory?source=cocreation").json()
            assert t_co["source"] == "cocreation" and len(t_co["snapshots"]) >= 2
            assert t_co["snapshots"][-1]["tension_s"] > 0.45
        finally:
            cleanup()


def test_studio_phase_pacer_live_eval_manual_and_toggle():
    """测试写作工坊相变节拍器（测试特性 Beta）：实时评估、手动覆盖、作品开关与全局总开关联动。"""
    from writing_assistant import set_global_pacer_enabled

    with tempfile.TemporaryDirectory() as tmp:
        c, cleanup = make_test_env(tmp, MockStudioLLMClient())
        try:
            set_global_pacer_enabled(True)
            wid = c.post("/api/studio/works", json={"title": "节拍器测试"}).json()["id"]
            c.put(
                f"/api/studio/works/{wid}/document",
                json={
                    "document_text": (
                        "警报骤响！黑影持枪包围出口！\n\n"
                        "剧痛与血迹蔓延，致命危机失控！\n\n"
                        "倒计时疯狂跳动，绝境逼近！"
                    )
                },
            )
            p_hot = c.get(f"/api/studio/works/{wid}/pacer").json()
            assert p_hot["enabled"] is True and p_hot["experimental"] is True
            assert "当前压力参数 s=" in p_hot["prompt_preview"]

            # 修改正文为休整后实时评估立即下降
            c.put(
                f"/api/studio/works/{wid}/document",
                json={"document_text": "大家在安全旅馆休息喝茶，清晨微风平静。"},
            )
            p_calm = c.get(f"/api/studio/works/{wid}/pacer").json()
            assert p_calm["pressure_s"] < p_hot["pressure_s"]

            # 手动指定 s 与恢复自动
            p_man = c.put(f"/api/studio/works/{wid}/pacer", json={"manual_s": 0.72}).json()
            assert p_man["manual_override"] == 0.72 and p_man["regime"] == "convergence"
            p_auto = c.put(f"/api/studio/works/{wid}/pacer", json={"clear_manual": True}).json()
            assert p_auto["manual_override"] is None

            # 作品级关闭与全局总开关关闭
            p_off = c.put(f"/api/studio/works/{wid}/pacer", json={"enabled": False}).json()
            assert p_off["enabled"] is False and p_off["prompt_preview"] == ""
            c.put(f"/api/studio/works/{wid}/pacer", json={"enabled": True})
            set_global_pacer_enabled(False)
            p_global_off = c.get(f"/api/studio/works/{wid}/pacer").json()
            assert p_global_off["global_enabled"] is False and p_global_off["prompt_preview"] == ""
        finally:
            set_global_pacer_enabled(None)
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
        test_understanding_reference_and_styles,
        test_collab_pipeline_and_simulation,
        test_cocreation_workflow,
        test_adversary_clocks_and_coupled_simulation,
        test_studio_trajectory_live_sync_and_toggle,
        test_studio_phase_pacer_live_eval_manual_and_toggle,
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
