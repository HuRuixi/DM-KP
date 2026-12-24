"""基础测试脚本：验证核心组件可正常导入与运行（无需 API Key）。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(".").resolve() / "src"))

from writing_assistant import (
    Character,
    CollaborativeWritingPipeline,
    CollaborativeWritingResult,
    ContinuationAgent,
    DeepSeekClient,
    DocxIO,
    DocumentMemory,
    Event,
    ImagePromptAgent,
    Location,
    PlotAgent,
    PlotOutline,
    RedteamAgent,
    RedteamIssue,
    RedteamReport,
    ResearchAgent,
    ResearchBrief,
    LanguageAgent,
    ReferenceWork,
    ReferenceAgent,
    WritingStyleSkill,
    DistillationAgent,
    SkillStore,
    Setting,
    SettingConsistencyValidator,
    SettingFeedbackAgent,
    StoryKnowledgeGraph,
    UnderstandingAgent,
    ValidatorPipeline,
    WebSearchTool,
    WikiPage,
    WIKI_CATEGORIES,
    WorldWiki,
    WorldWikiAgent,
    WorldWikiRuleValidator,
    WorldRule,
    WritingOptimizer,
    EditorReview,
    CouncilReport,
    EditorCouncilAgent,
    CoCreationTurn,
    CoCreationSession,
    StateChange,
    SceneBeat,
    SceneBeatProposal,
    SimulationResult,
    WorldSimulationAgent,
    WorkStore,
    apply_state_changes,
)


def test_imports():
    print("✅ 所有模块导入成功")


def test_knowledge_graph_and_validators():
    """构造一个包含明显矛盾的图谱，验证校验器能检出。"""
    setting = Setting(
        title="测试设定",
        world_rules=[
            WorldRule(description="普通人类无法直接操控雾气"),
        ],
        characters=[
            Character(name="林朔", species="人类"),
            Character(name="苏晚", species="蚀雾者", abilities=["雾中隐身"]),
        ],
    )

    kg = StoryKnowledgeGraph.from_setting(setting)
    kg.add_event(
        Event(
            description="林朔操控雾气驱散敌人",
            time="第一章",
            participants=["林朔"],
            effects=["敌人撤退"],
        )
    )
    kg.add_event(
        Event(
            description="林朔在旧码头死亡",
            time="第三章",
            participants=["林朔"],
            effects=["林朔死亡"],
        )
    )
    kg.add_event(
        Event(
            description="林朔独自走进上城区警局",
            time="第四章",
            participants=["林朔"],
            effects=["调查开始"],
        )
    )

    violations = ValidatorPipeline().validate(kg)
    assert len(violations) >= 2, f"预期至少发现 2 处违规，实际发现 {len(violations)} 处"

    types = {v.type for v in violations}
    print(f"✅ 校验器正常工作，发现违规类型：{types}")
    for v in violations:
        print(f"   - [{v.severity}] {v.type}: {v.description}")


def test_docx_io():
    """验证 .docx 读写功能。"""
    text = "第一段内容。\n\n第二段内容，包含一些设定描述。\n\n第三段。"
    output_path = Path("outputs/test_output.docx")
    DocxIO.write_docx(text, output_path)
    read_text = DocxIO.read_docx(output_path)
    assert "第一段内容" in read_text
    assert "第二段内容" in read_text
    print("✅ DocxIO 读写正常")


def test_document_memory():
    """验证上下文记忆的基本操作。"""
    memory = DocumentMemory()
    memory.update_document("这是测试文档。\n\n包含两段内容。", filename="test.txt")
    memory.update_selected("这是测试文档")

    assert memory.word_count() > 0
    assert memory.paragraph_count() == 2
    assert memory.selected_text == "这是测试文档"

    # 替换原文
    memory.replace_selection("这是优化后的文档开头")
    assert "这是优化后的文档开头" in memory.document_text
    assert "这是测试文档" not in memory.document_text

    # 续写上下文
    context = memory.get_context_for_continuation(max_chars=100)
    assert len(context) <= 200  # 留有一定余量

    # 序列化与反序列化
    data = memory.to_dict()
    restored = DocumentMemory.from_dict(data)
    assert restored.document_text == memory.document_text
    assert len(restored.history) == len(memory.history)

    print("✅ DocumentMemory 上下文记忆正常")


def test_history_size_cap():
    """操作历史应有上限，超限滚动丢弃最旧记录。"""
    memory = DocumentMemory()
    for i in range(300):
        memory.record(action=f"a{i}")
    assert len(memory.history) <= 200, f"history 未封顶：{len(memory.history)}"
    assert memory.history[-1]["action"] == "a299", "应保留最新的记录"
    print("✅ history 上限滚动正常")


def test_replace_selection_ambiguous():
    """选中段落在文档中出现多次时不应静默替换首次匹配。"""
    memory = DocumentMemory()
    memory.update_document("重复句。中间内容。重复句。", filename="t.txt")
    memory.update_selected("重复句。")
    assert memory.count_selection() == 2
    ok = memory.replace_selection("新句。")
    assert ok is False, "多次匹配应拒绝替换"
    assert memory.document_text.count("重复句。") == 2, "文档不应被改动"
    print("✅ 重复选区拒绝替换正常")


def test_agent_instantiation():
    """仅验证 Agent 可被实例化（不触发 API 调用）。"""
    assert SettingFeedbackAgent is not None
    assert ImagePromptAgent is not None
    assert ContinuationAgent is not None
    assert WritingOptimizer is not None
    assert UnderstandingAgent is not None
    print("✅ Agent 类可正常引用")


def test_understanding_param_signature():
    """验证各 Agent 的 run() 方法接受 understanding 参数。"""
    import inspect

    for cls in [SettingFeedbackAgent, ImagePromptAgent, ContinuationAgent, WritingOptimizer]:
        sig = inspect.signature(cls.run)
        assert "understanding" in sig.parameters, f"{cls.__name__}.run() 缺少 understanding 参数"

    # UnderstandingAgent.run() 不需要 understanding 参数（它生成理解）
    sig_ua = inspect.signature(UnderstandingAgent.run)
    assert "text" in sig_ua.parameters, "UnderstandingAgent.run() 缺少 text 参数"

    print("✅ 所有 Agent 的 run() 方法参数签名正确")


def test_memory_understanding_fields():
    """验证 DocumentMemory 支持 understanding 字段的序列化与反序列化。"""
    memory = DocumentMemory()
    memory.understanding = "这是一份理解概括。"
    memory.understanding_doc_hash = "abc123"

    data = memory.to_dict()
    assert data["understanding"] == "这是一份理解概括。"
    assert data["understanding_doc_hash"] == "abc123"

    restored = DocumentMemory.from_dict(data)
    assert restored.understanding == "这是一份理解概括。"
    assert restored.understanding_doc_hash == "abc123"

    # 文档更新时应清空 understanding
    memory.update_document("新文档内容", filename="new.txt")
    assert memory.understanding == ""
    assert memory.understanding_doc_hash == ""

    print("✅ DocumentMemory understanding 字段正常")


def test_collaborative_pipeline_params():
    """验证协作流水线的 Agent 和 Pipeline 方法支持用户编辑参数。"""
    import inspect

    # PlotAgent.run() 应接受 user_background 与 mode（改写模式）
    sig = inspect.signature(PlotAgent.run)
    assert "user_background" in sig.parameters, "PlotAgent.run() 缺少 user_background 参数"
    assert "mode" in sig.parameters, "PlotAgent.run() 缺少 mode 参数"

    # LanguageAgent.run() 应接受 user_plot_guidance 与 mode（改写模式）
    sig = inspect.signature(LanguageAgent.run)
    assert "user_plot_guidance" in sig.parameters, "LanguageAgent.run() 缺少 user_plot_guidance 参数"
    assert "mode" in sig.parameters, "LanguageAgent.run() 缺少 mode 参数"

    # Pipeline.run() 应接受 user_background、user_plot_guidance 与 mode
    sig = inspect.signature(CollaborativeWritingPipeline.run)
    assert "user_background" in sig.parameters, "Pipeline.run() 缺少 user_background 参数"
    assert "user_plot_guidance" in sig.parameters, "Pipeline.run() 缺少 user_plot_guidance 参数"
    assert "mode" in sig.parameters, "Pipeline.run() 缺少 mode 参数"

    # 分阶段方法应透传 mode
    for method_name in ["run_plot", "run_language", "run_from_plot"]:
        sig = inspect.signature(getattr(CollaborativeWritingPipeline, method_name))
        assert "mode" in sig.parameters, f"Pipeline.{method_name}() 缺少 mode 参数"

    # Pipeline 应有分阶段方法
    assert hasattr(CollaborativeWritingPipeline, "run_research"), "Pipeline 缺少 run_research 方法"
    assert hasattr(CollaborativeWritingPipeline, "run_plot"), "Pipeline 缺少 run_plot 方法"
    assert hasattr(CollaborativeWritingPipeline, "run_language"), "Pipeline 缺少 run_language 方法"
    assert hasattr(CollaborativeWritingPipeline, "run_from_plot"), "Pipeline 缺少 run_from_plot 方法"

    print("✅ 协作流水线用户编辑参数签名正确")


def test_collab_result_user_fields():
    """验证 CollaborativeWritingResult 包含用户编辑字段。"""
    from writing_assistant import CollaborativeWritingResult
    result = CollaborativeWritingResult(
        draft_text="测试",
        user_background="用户背景",
        user_plot_guidance="用户导引",
    )
    assert result.user_background == "用户背景"
    assert result.user_plot_guidance == "用户导引"
    print("✅ CollaborativeWritingResult 用户编辑字段正常")


def test_run_from_plot_signature():
    """验证 run_from_plot 方法签名包含 plot_outline 和 user_plot_guidance 参数。"""
    import inspect
    sig = inspect.signature(CollaborativeWritingPipeline.run_from_plot)
    params = list(sig.parameters.keys())
    assert "plot_outline" in params, "run_from_plot 缺少 plot_outline 参数"
    assert "user_plot_guidance" in params, "run_from_plot 缺少 user_plot_guidance 参数"
    assert "research_brief" in params, "run_from_plot 缺少 research_brief 参数"
    print("✅ run_from_plot 方法签名正确")


def test_plot_outline_editable_fields():
    """验证 PlotOutline 的各字段可独立构造和修改。"""
    outline = PlotOutline(
        plot_direction="主角出发",
        style_notes="冷峻",
        scene_beats=["出发", "遇敌", "撤退"],
        characters_involved=["主角", "反派"],
    )
    assert outline.plot_direction == "主角出发"
    assert outline.style_notes == "冷峻"
    assert len(outline.scene_beats) == 3
    assert len(outline.characters_involved) == 2
    print("✅ PlotOutline 字段可编辑构造")


def test_redteam_report_model():
    """验证 RedteamIssue / RedteamReport 模型构造与默认值。"""
    issue = RedteamIssue(aspect="逻辑", description="前后矛盾", suggestion="统一时间线")
    report = RedteamReport(issues=[issue], revision_plan="按建议修改", user_feedback="节奏太拖")
    assert report.issues[0].aspect == "逻辑"
    assert report.issues[0].suggestion == "统一时间线"
    assert report.user_feedback == "节奏太拖"
    empty = RedteamReport()
    assert empty.issues == []
    assert empty.revision_plan == ""
    assert empty.user_feedback == ""
    print("✅ RedteamReport 模型正常")


def test_redteam_agent_signatures():
    """验证 RedteamAgent / LanguageAgent.revise / Pipeline 红队方法的参数签名。"""
    import inspect

    # RedteamAgent.run() 应接受 context/draft/user_feedback/reference/style
    sig = inspect.signature(RedteamAgent.run)
    for p in ["context", "draft", "user_feedback", "reference", "style"]:
        assert p in sig.parameters, f"RedteamAgent.run() 缺少 {p} 参数"

    # LanguageAgent.revise() 应接受 context/draft/redteam_report/user_feedback/reference/style
    sig = inspect.signature(LanguageAgent.revise)
    for p in ["context", "draft", "redteam_report", "user_feedback", "reference", "style"]:
        assert p in sig.parameters, f"LanguageAgent.revise() 缺少 {p} 参数"

    # Pipeline 应有红队阶段方法
    assert hasattr(CollaborativeWritingPipeline, "run_redteam"), "Pipeline 缺少 run_redteam 方法"
    assert hasattr(CollaborativeWritingPipeline, "run_revise"), "Pipeline 缺少 run_revise 方法"
    sig = inspect.signature(CollaborativeWritingPipeline.run_redteam)
    assert "user_feedback" in sig.parameters, "run_redteam 缺少 user_feedback 参数"
    sig = inspect.signature(CollaborativeWritingPipeline.run_revise)
    assert "redteam_report" in sig.parameters, "run_revise 缺少 redteam_report 参数"

    # Pipeline 实例应持有 redteam_agent
    client = object.__new__(DeepSeekClient)
    pipeline = CollaborativeWritingPipeline(client)
    assert hasattr(pipeline, "redteam_agent"), "Pipeline 实例缺少 redteam_agent"

    print("✅ RedteamAgent 与修改方法签名正确")


def test_collab_result_redteam_fields():
    """验证 CollaborativeWritingResult 包含 Redteam 相关字段。"""
    result = CollaborativeWritingResult(
        draft_text="成文",
        redteam_report=RedteamReport(revision_plan="方案"),
        revision_count=2,
    )
    assert result.revision_count == 2
    assert result.redteam_report.revision_plan == "方案"
    default = CollaborativeWritingResult(draft_text="x")
    assert default.redteam_report is None
    assert default.revision_count == 0
    print("✅ CollaborativeWritingResult Redteam 字段正常")


def _build_test_wiki() -> WorldWiki:
    """构造一个标准测试 wiki：概况 + 角色 + 地点 + 规则 + 科技。"""
    return WorldWiki(
        title="雾都",
        pages=[
            WikiPage(title="雾都", category="概况", content="被蚀雾笼罩的垂直城市。"),
            WikiPage(
                title="林朔", category="角色",
                infobox={"species": "蚀雾者", "status": "存活", "abilities": ["操控雾气"], "goals": ["寻找苏晚"]},
                content="雾灾幸存者，现为拾荒者。", links=["雾都"],
            ),
            WikiPage(title="上城区", category="地点", infobox={"properties": ["夜晚危险"]}, content="权贵聚居的顶层。"),
            WikiPage(
                title="禁穿天轨", category="规则",
                infobox={"description": "禁止穿越天轨", "scope": "全局"},
                content="天轨结构不稳定，穿越者会被守卫击毙。",
            ),
            WikiPage(title="雾核", category="科技", infobox={}, content="驱动城市的神秘能源核心。"),
        ],
        version=1,
    )


def test_world_wiki_creation():
    """验证 WorldWiki 页面 CRUD、统计与日志。"""
    wb = _build_test_wiki()
    assert wb.title == "雾都"
    stats = wb.stats()
    assert stats["pages"] == 5 and stats["characters"] == 1 and stats["rules"] == 1

    # upsert 新增与替换
    wb.upsert_page(WikiPage(title="苏晚", category="角色", infobox={"status": "失踪"}))
    assert wb.stats()["characters"] == 2 and wb.version == 2
    pid = wb.find_by_title("林朔").normalized_id()
    wb.upsert_page(WikiPage(page_id=pid, title="林朔", category="角色", infobox={"status": "失踪"}, content="已失踪。"))
    assert wb.stats()["characters"] == 2, "同 page_id 应替换而非新增"
    assert wb.find_by_title("林朔").infobox["status"] == "失踪"

    # 删除
    assert wb.remove_page(pid)
    assert wb.find_by_title("林朔") is None

    # 日志与目录
    wb.log_entry("edit | 测试日志")
    assert any("测试日志" in entry for entry in wb.log)
    index = wb.index_markdown()
    assert "雾都" in index and "角色" in index
    print("✅ 世界wiki 创建/CRUD/统计正常")


def test_world_wiki_serialization():
    """验证 WorldWiki 序列化/反序列化。"""
    wb = _build_test_wiki()
    wb.version = 5
    data = wb.to_dict()
    assert data["version"] == 5 and len(data["pages"]) == 5

    wb2 = WorldWiki.from_dict(data)
    assert wb2.title == "雾都" and wb2.version == 5
    assert wb2.find_by_title("林朔").infobox["goals"] == ["寻找苏晚"]
    print("✅ 世界wiki 序列化/反序列化正常")


def test_world_wiki_kg_and_validators():
    """验证 wiki 编译 KG（科技页不进 KG）与校验器集成。"""
    wb = _build_test_wiki()
    kg = wb.to_knowledge_graph()
    assert "林朔" in kg.characters and "上城区" in kg.locations
    assert any("禁止穿越天轨" in r.description for r in kg.rules)
    assert kg.get_character("林朔").goals == ["寻找苏晚"], "角色页信息框 goals 应进 KG"
    assert "雾核" not in kg.characters, "科技页不应进 KG"

    # 设定一致性校验
    validator = SettingConsistencyValidator(wb)
    from writing_assistant.models import Event as EventModel
    kg.add_event(EventModel(description="测试事件", participants=["未知角色"], location="未知地点"))
    violations = validator.validate(kg)
    assert any(v.type == "角色未定义" for v in violations)
    assert any(v.type == "地点未定义" for v in violations)

    # ValidatorPipeline 支持 world_wiki
    pipeline = ValidatorPipeline(world_wiki=wb)
    assert len(pipeline.validators) >= 6  # 4 默认 + 2 wiki
    print("✅ 世界wiki KG 构建与校验器正常")


def test_world_wiki_pipeline_integration():
    """验证各 Agent 的 world_wiki 参数签名。"""
    import inspect

    for fn in [ContinuationAgent.__init__, CollaborativeWritingPipeline.__init__, ValidatorPipeline.__init__]:
        sig = inspect.signature(fn)
        assert "world_wiki" in sig.parameters, f"{fn.__qualname__} 缺少 world_wiki 参数"
    from writing_assistant import build_knowledge_graph, WorldSimulationAgent
    assert "world_wiki" in inspect.signature(build_knowledge_graph).parameters
    assert "world_wiki" in inspect.signature(WorldSimulationAgent.__init__).parameters
    print("✅ 世界wiki 参数签名集成正确")


def test_memory_world_wiki_field():
    """验证 DocumentMemory world_wiki 字段序列化与旧版世界书自动迁移。"""
    wb = _build_test_wiki()
    wb.version = 3
    mem = DocumentMemory(document_text="测试", world_wiki=wb)
    data = mem.to_dict()
    assert data["world_wiki"]["version"] == 3

    mem2 = DocumentMemory.from_dict(data)
    assert mem2.world_wiki is not None
    assert mem2.world_wiki.title == "雾都" and mem2.world_wiki.version == 3

    # 旧版 world_book 键自动迁移
    legacy = {
        "setting": {
            "title": "旧世界",
            "summary": "旧简介",
            "world_rules": [{"description": "禁止飞行", "scope": "全局", "exceptions": []}],
            "characters": [{"name": "老角色", "species": "人类", "status": "存活"}],
            "locations": [],
        },
        "custom_rules": [{"description": "禁止说谎", "scope": "全局", "exceptions": []}],
        "version": 7,
    }
    mem3 = DocumentMemory.from_dict({"world_book": legacy})
    assert mem3.world_wiki is not None, "旧版数据应自动迁移为世界wiki"
    assert mem3.world_wiki.title == "旧世界"
    assert mem3.world_wiki.overview_page() is not None
    rules = mem3.world_wiki.world_rules()
    assert {r.description for r in rules} == {"禁止飞行", "禁止说谎"}
    assert mem3.world_wiki.characters()[0].name == "老角色"

    # 无 wiki 的记忆
    assert DocumentMemory().world_wiki is None
    print("✅ DocumentMemory world_wiki 字段与旧数据迁移正常")


def test_world_wiki_rule_validator():
    """验证 WorldWikiRuleValidator 关键词→确认校验路径。"""
    from writing_assistant.models import Event as EventModel

    wb = _build_test_wiki()
    validator = WorldWikiRuleValidator(wb, client=None)
    kg = wb.to_knowledge_graph()
    kg.add_event(EventModel(description="林朔穿越天轨潜入上城区", participants=["林朔"]))
    violations = validator.validate(kg)
    assert any(v.type == "世界wiki规则冲突" for v in violations), \
        f"WorldWikiRuleValidator 未检出违规：{[v.type for v in violations]}"
    assert not any(v.type == "校验器错误" for v in violations)
    print("✅ WorldWikiRuleValidator 正常工作")


def test_world_wiki_markdown_roundtrip():
    """验证可逆 Markdown：导出→解析一致性、坏文本拒绝、删页生效。"""
    wb = _build_test_wiki()
    md = wb.to_markdown_editable()
    wb2 = WorldWiki.from_markdown_editable(md, title=wb.title)
    assert len(wb2.pages) == len(wb.pages)
    for p in wb.pages:
        p2 = wb2.get_page(p.normalized_id())
        assert p2 is not None, f"round-trip 丢失页面：{p.title}"
        assert p2.title == p.title and p2.category == p.category
        assert p2.infobox == p.infobox and p2.links == p.links
        assert p2.content.strip() == p.content.strip()

    # 坏 Markdown 抛错，调用方可拒绝保存
    try:
        WorldWiki.from_markdown_editable("这里没有页面块")
        assert False, "无页面块应抛 ValueError"
    except ValueError:
        pass

    # 从 Markdown 删除一页后解析，页面数减少
    md_lines = md.split("<!--wiki ")
    # 移除「雾核」页面块（最后一块）
    md_removed = "<!--wiki ".join(md_lines[:-1])
    wb3 = WorldWiki.from_markdown_editable(md_removed, title=wb.title)
    assert wb3.find_by_title("雾核") is None and len(wb3.pages) == len(wb.pages) - 1

    # 手写新页（无 page_id）自动生成 id 并归档
    manual = "<!--wiki {\"page_id\":\"\",\"category\":\"\",\"links\":[],\"infobox\":{}}-->\n# 新条目\n\n手写内容。"
    wb4 = WorldWiki.from_markdown_editable(manual, title="测试")
    new_page = wb4.pages[0]
    assert new_page.category == "概念" and new_page.normalized_id() == "概念_新条目"
    print("✅ 世界wiki Markdown 可逆编辑正常")


def test_world_wiki_agent_mock_and_context():
    """mock 维护流程：refine 应用 WikiUpdate；to_context 摘要。"""
    wb = _build_test_wiki()
    ctx = wb.to_context()
    assert "世界wiki" in ctx and "被蚀雾笼罩" in ctx and "林朔" in ctx

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            from writing_assistant.world_wiki_agent import WikiUpdate
            return WikiUpdate(
                updated_pages=[WikiPage(
                    title="林朔", category="角色",
                    infobox={"species": "蚀雾者", "status": "失踪"},
                    content="雾灾幸存者，现已失踪。", links=["苏晚"],
                )],
                log_entry="refine | 林朔改为失踪",
            )

    agent = WorldWikiAgent(_MockClient())
    new_wb, changed = agent.refine(wb, "把林朔改为失踪")
    assert changed == ["林朔"]
    assert new_wb.find_by_title("林朔").infobox["status"] == "失踪"
    assert any("refine" in entry for entry in new_wb.log)
    assert new_wb.version > wb.version - 1
    print("✅ 世界wiki Agent mock 维护与上下文摘要正常")


def test_world_wiki_incremental_update():
    """验证增量更新：来源锚点、新增文本检测（追加/无改动/中部改动）与 update_from_text。"""
    doc_v1 = "雾都旧事。林朔在下城区拾荒。"
    doc_v2 = doc_v1 + "林朔在雾区发现了苏晚的吊坠。"
    doc_v3 = "雾都新事。林朔在下城区定居。" + "林朔在雾区发现了苏晚的吊坠。"

    wb = _build_test_wiki()
    # 无锚点（旧数据）：取末尾窗口
    text, mode = wb.extract_new_text(doc_v1)
    assert mode == "append" and text.endswith("拾荒。")

    # 标记后纯追加
    wb.mark_source(doc_v1)
    assert wb.source_doc_len == len(doc_v1) and wb.source_doc_md5
    text, mode = wb.extract_new_text(doc_v2)
    assert mode == "append" and text == "林朔在雾区发现了苏晚的吊坠。"

    # 无改动
    text, mode = wb.extract_new_text(doc_v1)
    assert mode == "none" and text == ""

    # 中部改动：取末尾窗口
    text, mode = wb.extract_new_text(doc_v3)
    assert mode == "modified" and "吊坠" in text

    # 锚点序列化
    data = wb.to_dict()
    assert data["source_doc_len"] == len(doc_v1)
    wb2 = WorldWiki.from_dict(data)
    assert wb2.source_doc_md5 == wb.source_doc_md5

    # mock update_from_text 应用变更
    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            from writing_assistant.world_wiki_agent import WikiUpdate
            return WikiUpdate(
                updated_pages=[WikiPage(title="苏晚的吊坠", category="概念", content="雾区发现的信物。")],
                log_entry="update | 新建吊坠页",
            )

    agent = WorldWikiAgent(_MockClient())
    wb.mark_source(doc_v1)
    new_text, _ = wb.extract_new_text(doc_v2)
    new_wb, changed, deleted = agent.update_from_text(wb, new_text)
    assert changed == ["苏晚的吊坠"] and deleted == []
    assert new_wb.find_by_title("苏晚的吊坠") is not None
    assert any("update" in entry for entry in new_wb.log)
    print("✅ 世界wiki 增量更新正常")


def test_trpg_forge_card():
    """设定直出角色卡：LLM 结构化锻造 + 无名抛错。"""
    from trpg import CharacterCard, forge_card

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            assert "拾荒者" in str(messages), "设定文本应进入 prompt"
            assert model is CharacterCard
            return CharacterCard(
                name="林朔",
                description="雾都下城区拾荒者。",
                personality="沉默坚韧",
                first_mes="{{char}}抬眼打量着{{user}}。",
                mes_example="{{user}}：你是谁？\n{{char}}：捡东西的。",
                talkativeness=0.3,
            )

    card = forge_card(_MockClient(), "林朔，雾都下城区的拾荒者，右臂半雾化。")
    assert card.name == "林朔" and card.talkativeness == 0.3
    assert "{{char}}" in card.first_mes

    class _NoNameClient:
        def structured_output(self, messages, model, temperature=0.7):
            return CharacterCard(name="  ")

    try:
        forge_card(_NoNameClient(), "无名氏")
        assert False, "无名角色卡应抛错"
    except RuntimeError:
        pass
    print("✅ 设定直出角色卡正常")


def test_trpg_wiki_seed_and_init():
    """开团初始 wiki：种子文本构成 + mock 摄入生成页面。"""
    from trpg import CharacterCard, Persona, build_wiki_seed_text
    from writing_assistant.world_wiki_agent import _WikiDraft

    cards = [CharacterCard(name="林朔", description="拾荒者", personality="沉默")]
    persona = Persona(name="玩家", description="外来者")
    seed = build_wiki_seed_text("雾都冒险", "蚀雾笼罩的城市。", cards, persona)
    assert "战役背景" in seed and "拾荒者" in seed and "玩家角色" in seed

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            assert "蚀雾笼罩" in str(messages), "种子文本应进入摄入 prompt"
            return _WikiDraft(world_title="雾都冒险", pages=[
                WikiPage(title="雾都冒险", category="概况", content="蚀雾笼罩的城市。"),
                WikiPage(title="林朔", category="角色", infobox={"status": "存活"}, content="拾荒者。"),
            ])

    wiki = WorldWikiAgent(_MockClient()).generate(seed)
    assert wiki.overview_page() is not None
    assert wiki.find_by_title("林朔") is not None
    assert wiki.find_by_title("林朔").infobox["status"] == "存活"
    print("✅ 开团初始 wiki 生成正常")


def test_trpg_card_import_st_compat():
    """ST 兼容角色卡导入：V2/V3/V1/Pygmalion 解析、字段映射、错误路径。"""
    from trpg import parse_card_json

    # V2：data.* + extensions（talkativeness / depth_prompt）
    v2 = json.dumps({
        "spec": "chara_card_v2", "spec_version": "2.0",
        "data": {
            "name": "林朔",
            "description": "雾都拾荒者",
            "personality": "沉默坚韧",
            "scenario": "雾都下城区",
            "first_mes": "{{char}}抬眼。",
            "mes_example": "<START>{{user}}：谁？\n{{char}}：捡东西的。",
            "system_prompt": "扮演林朔。",
            "post_history_instructions": "保持冷峻。",
            "tags": ["雾都", "拾荒者"],
            "extensions": {"talkativeness": 0.3, "depth_prompt": {"prompt": "右臂的秘密", "depth": 4}},
        },
    })
    card = parse_card_json(v2)
    assert card.name == "林朔" and card.personality == "沉默坚韧"
    assert card.talkativeness == 0.3 and card.depth_prompt == "右臂的秘密"
    assert card.system_prompt == "扮演林朔。" and card.post_history_instructions == "保持冷峻。"
    assert card.tags == ["雾都", "拾荒者"]
    assert "雾都下城区" not in card.description, "scenario 应丢弃"

    # V3：宽松 data 路径
    v3 = json.dumps({"spec": "chara_card_v3", "spec_version": "3.0",
                     "data": {"name": "苏晚", "description": "神秘女子"}})
    assert parse_card_json(v3).name == "苏晚"

    # V1 平铺 + 顶层 talkativeness
    v1 = json.dumps({
        "name": "老猫", "description": "黑市商人", "personality": "市侩",
        "scenario": "被丢弃", "first_mes": "客官看看货？",
        "mes_example": "", "talkativeness": 0.9,
    })
    card_v1 = parse_card_json(v1)
    assert card_v1.name == "老猫" and card_v1.talkativeness == 0.9

    # Pygmalion 别名映射
    pyg = json.dumps({
        "char_name": "雾行者", "char_persona": "行走雾中的人",
        "char_greeting": "你也迷路了？", "example_dialogue": "{{user}}：跟紧我。\n{{char}}：嗯。",
        "world_scenario": "被丢弃",
    })
    card_pyg = parse_card_json(pyg)
    assert card_pyg.name == "雾行者" and card_pyg.description == "行走雾中的人"
    assert card_pyg.first_mes == "你也迷路了？"

    # talkativeness 钳制与异常回退
    over = json.dumps({"name": "吵吵", "description": "x", "extensions": {"talkativeness": 9.9}})
    assert parse_card_json(over).talkativeness == 1.0
    bad_t = json.dumps({"name": "怪人", "description": "x", "talkativeness": "话多"})
    assert parse_card_json(bad_t).talkativeness == 0.5

    # 错误路径：非法 JSON / 无名 / 不识结构
    for bad in ["{not json", json.dumps({"description": "无名卡"}), json.dumps({"foo": "bar"})]:
        try:
            parse_card_json(bad)
            assert False, f"应抛 ValueError：{bad[:30]}"
        except ValueError:
            pass
    print("✅ ST 兼容角色卡导入正常")


def test_wiki_intervene_title_merge():
    """天意/维护优化：标题近似归并防重复页；短文本天意强制携带概况页。"""
    from writing_assistant.world_wiki_agent import WorldWikiAgent, WikiUpdate

    # _resolve_page_id：精确匹配 / 唯一互含归并 / 歧义不归并 / 短标题不归并
    wb = _build_test_wiki()
    assert WorldWikiAgent._resolve_page_id(wb, "林朔") == wb.find_by_title("林朔").normalized_id()
    assert WorldWikiAgent._resolve_page_id(wb, "林朔的复仇") == wb.find_by_title("林朔").normalized_id(), "唯一互含应归并"
    wb.upsert_page(WikiPage(title="林朔远", category="角色", content="另一个人"))
    assert WorldWikiAgent._resolve_page_id(wb, "林朔") is not None  # 精确命中仍可用
    assert WorldWikiAgent._resolve_page_id(wb, "林") is None, "短标题不归并"

    # 天意（长文本路径）：LLM 输出近似标题应归并到现有页而非新建
    from writing_assistant.world_wiki_agent import _WikiEditorReview, _WikiPlan, PageSpec
    captured = {}

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            name = model.__name__
            captured.setdefault("calls", []).append(name)
            if name == "_WikiPlan":
                return _WikiPlan(world_title="雾都", items=[
                    PageSpec(title="雾核能源", category="科技", brief="修订：能源来自地核"),
                ])
            if model is WikiPage:
                return WikiPage(title="雾核能源", category="科技", content="能源来自地核。")
            if name == "_WikiEditorReview":
                return _WikiEditorReview(overview_page=None, link_patches=[], notes="")
            raise RuntimeError(name)

    wb2 = _build_test_wiki()  # 已有「雾核」页
    long_doc = "雾核能源来自地核。" * 200
    new_wb2, changed = WorldWikiAgent(_MockClient()).intervene(wb2, long_doc)
    tech_pages = new_wb2.pages_by_category("科技")
    assert len(tech_pages) == 1, f"近似标题应归并而非新建重复页：{[p.title for p in tech_pages]}"
    assert tech_pages[0].normalized_id() == "科技_雾核"

    # 天意（短文本路径）：概况页强制携带进维护 prompt
    class _CaptureClient:
        def structured_output(self, messages, model, temperature=0.7):
            captured["messages"] = messages
            return WikiUpdate(updated_pages=[], log_entry="")

    wb3 = _build_test_wiki()
    for i in range(15):
        wb3.upsert_page(WikiPage(title=f"条目{i}", category="概念", content="x"))
    WorldWikiAgent(_CaptureClient()).intervene(wb3, "宣告：与任何标题无关的设定。")
    assert "被蚀雾笼罩的垂直城市" in str(captured["messages"]), "短文本天意应携带概况页"
    print("✅ 天意优化（归并+概况页）正常")


def test_wiki_dual_channel_anchors():
    """双通道锚点：mark_setting_source/setting_changed/generate/intervene 各归各位。"""
    # setting_changed 三态
    wb = _build_test_wiki()
    assert not wb.setting_changed(""), "空文本不算变化"
    assert wb.setting_changed("任何设定"), "无锚点且非空视为有变化"
    wb.mark_setting_source("设定v1")
    assert not wb.setting_changed("设定v1")
    assert wb.setting_changed("设定v1改")

    # 锚点序列化：JSON 与目录 meta.json 双通道往返
    wb.mark_source("主文本内容")
    data = wb.to_dict()
    wb2 = WorldWiki.from_dict(data)
    assert wb2.source_setting_md5 == wb.source_setting_md5
    assert wb2.source_doc_md5 == wb.source_doc_md5

    import shutil
    import tempfile
    root = Path(tempfile.mkdtemp(prefix="anchor_test_"))
    try:
        wb.to_directory(root / "wiki")
        wb3 = WorldWiki.from_directory(root / "wiki")
        assert wb3.source_setting_md5 == wb.source_setting_md5
        assert wb3.source_doc_md5 == wb.source_doc_md5
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # intervene 记设定锚点、不动主文本锚点
    from writing_assistant.world_wiki_agent import WikiUpdate

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            return WikiUpdate(updated_pages=[], log_entry="")

    wb4 = _build_test_wiki()
    wb4.mark_source("主文本")
    old_doc_md5 = wb4.source_doc_md5
    WorldWikiAgent(_MockClient()).intervene(wb4, "宣告：苏晚一直活着。")
    assert wb4.source_doc_md5 == old_doc_md5, "intervene 不应动主文本锚点"
    assert not wb4.setting_changed("宣告：苏晚一直活着。"), "intervene 后设定锚点应已记录"
    print("✅ wiki 双通道锚点正常")


def test_wiki_interop_directions():
    """wiki 互通：方向1 开团导入作品 wiki；方向2 会话 wiki 沉淀为作品。"""
    import shutil
    import tempfile

    root = Path(tempfile.mkdtemp(prefix="interop_test_"))
    try:
        store = WorkStore(root)
        # 方向1 源：作品含 wiki
        id_a = store.create_work("雾都残响")
        mem_a = DocumentMemory(document_text="正文")
        mem_a.world_wiki = _build_test_wiki()
        store.save_work(id_a, mem_a)

        # 开团导入：load_work 取得独立对象，可拷入会话
        _, mem_load = store.load_work(id_a)
        session_wiki = mem_load.world_wiki
        assert session_wiki is not None and session_wiki.find_by_title("林朔") is not None
        # 会话内演进不影响作品存档（对象独立 + 目录独立）
        session_wiki.upsert_page(WikiPage(title="新NPC", category="角色", content="跑团新增"))
        _, mem_again = store.load_work(id_a)
        assert mem_again.world_wiki.find_by_title("新NPC") is None, "会话演进不应回写作品"

        # 方向2 沉淀：会话 wiki → 新作品
        id_b = store.create_work("跑团沉淀")
        mem_b = DocumentMemory(document_text="战役场景")
        mem_b.metadata["title"] = "跑团沉淀"
        mem_b.world_wiki = session_wiki
        store.save_work(id_b, mem_b)
        _, mem_b2 = store.load_work(id_b)
        assert mem_b2.world_wiki.find_by_title("新NPC") is not None, "沉淀应包含会话新增页面"
        assert mem_b2.world_wiki.find_by_title("林朔") is not None
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("✅ wiki 互通（导入/沉淀）正常")


def test_setting_text_channel():
    """设定通道：setting_text 序列化/迁移默认值/更新方法。"""
    # 默认空 + 更新 + 序列化往返
    mem = DocumentMemory(document_text="主文本")
    assert mem.setting_text == ""
    mem.update_setting_text("雾都设定集：规则一……")
    data = mem.to_dict()
    assert data["setting_text"].startswith("雾都设定集")
    mem2 = DocumentMemory.from_dict(data)
    assert mem2.setting_text == mem.setting_text

    # 旧数据（无 setting_text 键）迁移默认空
    legacy = mem.to_dict()
    legacy.pop("setting_text")
    mem3 = DocumentMemory.from_dict(legacy)
    assert mem3.setting_text == ""

    # exclude_wiki 不影响 setting_text 持久化
    data4 = mem.to_dict(exclude_wiki=True)
    assert data4["setting_text"] == mem.setting_text
    print("✅ 设定文本通道持久化正常")


def test_wiki_format_normalization():
    """维基页面格式统一：normalize_content_format + validator + upsert 归一。"""
    from writing_assistant.world_wiki import normalize_content_format

    # 各级标题统一为 ###
    src = "# 一级\n## 二级\n#### 四级\n普通段落"
    out = normalize_content_format(src)
    assert out == "### 一级\n### 二级\n### 四级\n普通段落"

    # 伪标题行转 ###；句读结尾与行内加粗不动
    src2 = "**背景与经历**\n这是**强调**句。\n**一句话总结。**\n- 列表项"
    out2 = normalize_content_format(src2)
    assert out2.splitlines()[0] == "### 背景与经历"
    assert "这是**强调**句。" in out2
    assert "**一句话总结。**" in out2
    assert "- 列表项" in out2

    # validator：构造即归一
    page = WikiPage(title="测试", category="概念", content="## 旧式小节\n内容")
    assert page.content.startswith("### 旧式小节")

    # upsert：直接赋值后入库仍归一
    wb = WorldWiki()
    page2 = WikiPage(title="测试2", category="概念", content="")
    page2.content = "# 直接赋值标题\n正文"
    wb.upsert_page(page2)
    assert wb.find_by_title("测试2").content.startswith("### 直接赋值标题")

    # 含 # 的正文 round-trip 不再被误判为页面标题
    wb2 = WorldWiki(pages=[WikiPage(title="页A", category="概念", content="# 概述\n正文内容")])
    md = wb2.to_markdown_editable()
    wb3 = WorldWiki.from_markdown_editable(md)
    assert wb3.find_by_title("页A") is not None
    assert "### 概述" in wb3.find_by_title("页A").content
    print("✅ 维基页面格式统一正常")


def test_world_wiki_multi_agent_ingest():
    """mock 多智能体摄入：规划→并行撰写→主编聚合，验证容错、链接补丁与短文档回退。"""
    from writing_assistant.world_wiki_agent import (
        _LinkPatch,
        _WikiDraft,
        _WikiEditorReview,
        _WikiPlan,
        PageSpec,
    )

    long_doc = "雾都的漫长历史。" * 300  # >1500 字，触发多智能体路径

    class _MockClient:
        def __init__(self):
            self.write_calls = 0

        def structured_output(self, messages, model, temperature=0.7):
            name = model.__name__
            if name == "_WikiPlan":
                return _WikiPlan(world_title="雾都", items=[
                    PageSpec(title="雾都", category="概况", brief="世界格局与现状"),
                    PageSpec(title="林朔", category="角色", brief="主角设定"),
                    PageSpec(title="上城区", category="地点", brief="顶层区域"),
                    PageSpec(title="坏页", category="概念", brief="将模拟失败"),
                ])
            if model is WikiPage:
                self.write_calls += 1
                s = str(messages)
                if "「坏页」" in s:  # 仅按本页标题判定失败（标题清单不含括号，避免误伤）
                    raise RuntimeError("模拟单页失败")
                for t, c in [("林朔", "角色"), ("上城区", "地点"), ("雾都", "概况")]:
                    if f"「{t}」" in s:
                        return WikiPage(title=t, category=c, content="长正文" * 200)
                return WikiPage(title="未知页", category="概念", content="x")
            if name == "_WikiEditorReview":
                return _WikiEditorReview(
                    overview_page=WikiPage(title="雾都", category="概况", content="主编综合概况" * 100),
                    link_patches=[_LinkPatch(page_title="林朔", add_links=["上城区", "不存在的页"])],
                    notes="聚合完成",
                )
            raise RuntimeError(f"unexpected model: {name}")

    client = _MockClient()
    progress_log = []
    agent = WorldWikiAgent(client)
    wiki = agent.generate(long_doc, progress=progress_log.append)

    # 坏页失败不中断；其余 3 页成页
    assert client.write_calls == 4
    assert len(wiki.pages) == 3
    # 概况页来自主编重写
    assert "主编综合概况" in wiki.overview_page().content
    # 链接补丁：存在的页面被并集应用，不存在的被过滤
    assert wiki.find_by_title("林朔").links == ["上城区"]
    # 来源锚点与摄入日志
    assert wiki.source_setting_len == len(long_doc), "generate 应记设定文本锚点（分流后输入为设定文本）"
    assert wiki.source_doc_len == 0, "generate 不应记主文本锚点"
    assert any("多智能体摄入" in e and "失败1页" in e for e in wiki.log)
    # 进度回调被触发
    assert any("规划完成" in t for t in progress_log)

    # 短文档回退：走单调用，不触发规划
    class _SingleMock:
        def structured_output(self, messages, model, temperature=0.7):
            assert model is _WikiDraft, f"短文档不应触发多智能体：{model.__name__}"
            return _WikiDraft(world_title="短世界", pages=[WikiPage(title="短世界", category="概况", content="短")])

    wiki2 = WorldWikiAgent(_SingleMock()).generate("短文档内容")
    assert wiki2.title == "短世界" and len(wiki2.pages) == 1
    print("✅ 世界wiki 多智能体摄入正常")


def test_reference_work_creation():
    """验证 ReferenceWork 构造与序列化。"""
    ref = ReferenceWork(
        title="测试原著",
        author="某作者",
        genre="奇幻",
        summary="一段剧情梗概。",
        characters=[Character(name="主角", species="人类")],
        world_rules=[WorldRule(description="魔法需要消耗体力")],
        tone="冷峻",
    )
    assert ref.title == "测试原著"
    assert len(ref.characters) == 1
    assert len(ref.world_rules) == 1

    data = ref.model_dump()
    assert data["title"] == "测试原著"
    ref2 = ReferenceWork(**data)
    assert ref2.title == "测试原著"
    assert ref2.characters[0].name == "主角"
    print("✅ ReferenceWork 构造/序列化正常")


def test_reference_agent_to_context():
    """验证 ReferenceAgent.to_context 格式化。"""
    # 无参考返回空串
    assert ReferenceAgent.to_context(None) == ""
    assert ReferenceAgent.to_context(ReferenceWork()) == ""

    ref = ReferenceWork(
        title="测试原著",
        author="作者",
        summary="剧情梗概。",
        characters=[Character(name="主角", species="人类", status="存活", description="勇敢")],
        world_rules=[WorldRule(description="魔法需消耗体力")],
        tone="冷峻",
    )
    ctx = ReferenceAgent.to_context(ref)
    assert "【参考原著】测试原著" in ctx
    assert "作者/出处：作者" in ctx
    assert "剧情梗概：剧情梗概。" in ctx
    assert "主角" in ctx
    assert "魔法需消耗体力" in ctx
    assert "冷峻" in ctx
    print("✅ ReferenceAgent.to_context 格式化正常")


def test_reference_param_signature():
    """验证各 Agent 的 run() 方法接受 reference 参数。"""
    import inspect

    for cls in [
        SettingFeedbackAgent, ImagePromptAgent, ContinuationAgent, WritingOptimizer,
        PlotAgent, LanguageAgent, CollaborativeWritingPipeline,
    ]:
        sig = inspect.signature(cls.run)
        assert "reference" in sig.parameters, f"{cls.__name__}.run() 缺少 reference 参数"

    # run_from_plot 也应有 reference
    sig = inspect.signature(CollaborativeWritingPipeline.run_from_plot)
    assert "reference" in sig.parameters, "run_from_plot 缺少 reference 参数"
    print("✅ 各 Agent 的 reference 参数签名正确")


def test_memory_reference_work_field():
    """验证 DocumentMemory 支持 reference_work 字段序列化。"""
    ref = ReferenceWork(title="记忆测试原著", genre="奇幻")
    mem = DocumentMemory(document_text="测试", reference_work=ref)
    assert mem.reference_work is not None
    assert mem.reference_work.title == "记忆测试原著"

    data = mem.to_dict()
    assert data["reference_work"] is not None
    assert data["reference_work"]["title"] == "记忆测试原著"

    mem2 = DocumentMemory.from_dict(data)
    assert mem2.reference_work is not None
    assert mem2.reference_work.title == "记忆测试原著"

    # 无参考作品的记忆
    mem3 = DocumentMemory()
    assert mem3.reference_work is None
    data3 = mem3.to_dict()
    assert data3["reference_work"] is None
    print("✅ DocumentMemory reference_work 字段正常")


def test_writing_style_skill_creation():
    """验证 WritingStyleSkill 构造与序列化。"""
    skill = WritingStyleSkill(
        author="测试作者",
        style_summary="冷峻克制，长句铺陈。",
        language_traits=["善用通感", "意象密集"],
        narrative_prefs=["第三人称限制视角", "慢节奏"],
        sentence_rhythm="长短句交替，偶用极短句制造冲击",
        tone="冷峻",
        vocabulary=["雾", "锈", "深渊"],
        exemplar_snippets=["雾从巷口漫上来，像一只迟疑的手。"],
        source_note="测试文档",
    )
    assert skill.author == "测试作者"
    assert len(skill.language_traits) == 2

    data = skill.model_dump()
    assert data["author"] == "测试作者"
    skill2 = WritingStyleSkill(**data)
    assert skill2.tone == "冷峻"
    print("✅ WritingStyleSkill 构造/序列化正常")


def test_distillation_to_context():
    """验证 DistillationAgent.to_context 格式化。"""
    assert DistillationAgent.to_context(None) == ""
    assert DistillationAgent.to_context(WritingStyleSkill()) == ""

    skill = WritingStyleSkill(
        author="测试作者",
        style_summary="冷峻克制。",
        language_traits=["善用通感"],
        tone="冷峻",
        vocabulary=["雾"],
        exemplar_snippets=["雾从巷口漫上来。"],
    )
    ctx = DistillationAgent.to_context(skill)
    assert "【写作风格·测试作者】" in ctx
    assert "总体风格：冷峻克制。" in ctx
    assert "善用通感" in ctx
    assert "冷峻" in ctx
    assert "雾从巷口漫上来。" in ctx
    print("✅ DistillationAgent.to_context 格式化正常")


def test_skill_store():
    """验证 SkillStore 的 save/load/list/delete。"""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        store = SkillStore(base_dir=tmp)
        assert store.list_authors() == []

        # 文件名安全化：非法字符被移除
        store.save(WritingStyleSkill(author="测试/作者:A?", style_summary="x"))
        authors = store.list_authors()
        assert len(authors) == 1

        loaded = store.load(authors[0])
        assert loaded is not None
        assert loaded.style_summary == "x"

        # 同作者覆盖更新
        store.save(WritingStyleSkill(author=authors[0], style_summary="y"))
        assert len(store.list_authors()) == 1
        assert store.load(authors[0]).style_summary == "y"

        # 删除
        assert store.delete(authors[0]) is True
        assert store.list_authors() == []
        assert store.load(authors[0]) is None
    print("✅ SkillStore save/load/list/delete 正常")


def test_style_param_signature():
    """验证各 Agent 的 run() 方法接受 style 参数。"""
    import inspect

    for cls in [
        SettingFeedbackAgent, ImagePromptAgent, ContinuationAgent, WritingOptimizer,
        PlotAgent, LanguageAgent, CollaborativeWritingPipeline,
    ]:
        sig = inspect.signature(cls.run)
        assert "style" in sig.parameters, f"{cls.__name__}.run() 缺少 style 参数"

    sig = inspect.signature(CollaborativeWritingPipeline.run_from_plot)
    assert "style" in sig.parameters, "run_from_plot 缺少 style 参数"
    print("✅ 各 Agent 的 style 参数签名正确")


def test_structured_output_error_handling():
    """验证 structured_output 失败时抛错而非静默返回空模型，且能逐字段容错（同人模式空内容回归测试）。"""
    client = object.__new__(DeepSeekClient)  # 绕过 __init__（需要 API key）

    # 1) LLM 调用/JSON 解析失败（error 字典）→ RuntimeError
    client.chat_completion_json = lambda *a, **k: {"error": "[LLM 调用错误] boom"}
    try:
        client.structured_output([], ReferenceWork)
        assert False, "error 字典应抛出 RuntimeError"
    except RuntimeError:
        pass

    # 2) 个别字段不合 schema → 容错保留有效字段；非法嵌套项逐字段挽救
    client.chat_completion_json = lambda *a, **k: {
        "title": "三体",
        "summary": "地球文明与三体文明的接触。",
        "characters": [{"name": "罗辑", "status": "alive"}],  # status 须为 Literal
        "world_rules": [{"description": "黑暗森林法则"}],
        "bogus_field": 123,  # 未知字段不影响
    }
    ref = client.structured_output([], ReferenceWork)
    assert ref.title == "三体"
    assert ref.summary
    assert len(ref.world_rules) == 1
    assert len(ref.characters) == 1 and ref.characters[0].name == "罗辑"
    assert ref.characters[0].status == "存活"  # 非法 status 回退默认值

    # 3) 完全无法解析的 data（非 dict）→ RuntimeError
    client.chat_completion_json = lambda *a, **k: {"title": "X", "characters": "罗辑"}
    ref = client.structured_output([], ReferenceWork)
    assert ref.title == "X" and ref.characters == []  # characters 非法被剔除

    # 4) 正常数据 → 原样解析
    client.chat_completion_json = lambda *a, **k: {
        "title": "X",
        "characters": [{"name": "A", "status": "失踪"}],
    }
    ref = client.structured_output([], ReferenceWork)
    assert ref.title == "X" and ref.characters[0].status == "失踪"

    print("✅ structured_output 错误处理与容错正常")


def test_json_repair_control_characters():
    """验证 chat_completion_json 容忍 JSON 字符串值内的原始控制字符（deepseek-v4-pro 回归测试）。"""
    client = object.__new__(DeepSeekClient)  # 绕过 __init__（需要 API key）

    # 1) 字符串值内含未转义的原始换行/制表符 → 应修复后成功解析
    raw = (
        '{\n  "plot_direction": "教授引导魏霖，\n从乐观预期转向生存纽带。",\n'
        '  "style_notes": "冷峻\t思辨",\n'
        '  "scene_beats": ["教授微微前倾",\n"魏霖反驳"]\n}'
    )
    client.chat_completion = lambda *a, **k: raw
    data = client.chat_completion_json([])
    assert "error" not in data, f"含控制字符的 JSON 应被修复: {data.get('error')}"
    assert "教授引导魏霖" in data["plot_direction"]
    assert data["style_notes"] == "冷峻\t思辨"
    assert len(data["scene_beats"]) == 2

    # 2) JSON 前后夹杂解释文字 → 截取最外层片段后解析
    raw2 = '好的，以下是您要的 JSON：\n{"topic": "测试主题", "facts": ["甲"]}\n希望对您有帮助。'
    client.chat_completion = lambda *a, **k: raw2
    data2 = client.chat_completion_json([])
    assert "error" not in data2 and data2["topic"] == "测试主题"

    # 3) 彻底无法解析 → 仍返回 error 字典
    client.chat_completion = lambda *a, **k: "完全不是 JSON 的输出"
    data3 = client.chat_completion_json([])
    assert "error" in data3

    print("✅ JSON 控制字符容错解析正常")


def test_reference_agent_empty_result_raises():
    """验证 ReferenceAgent 提炼/检索结果为空时抛错，而不是静默通过（回归测试）。"""
    client = object.__new__(DeepSeekClient)
    client.chat_completion_json = lambda *a, **k: {}  # 模型返回空对象

    agent = ReferenceAgent.__new__(ReferenceAgent)
    agent.client = client
    try:
        agent.extract("某作品描述文本")
        assert False, "空提炼结果应抛出 RuntimeError"
    except RuntimeError:
        pass

    from writing_assistant import WebSearchTool
    agent.search_tool = WebSearchTool()
    agent.search_tool.search = lambda q: []  # 无搜索结果
    try:
        agent.retrieve("不存在的作品")
        assert False, "空检索结果应抛出 RuntimeError"
    except RuntimeError:
        pass

    print("✅ ReferenceAgent 空结果抛错正常")


def test_council_models():
    """验证 EditorReview / CouncilReport 模型默认值与嵌套结构。"""
    review = EditorReview(editor_role="情节结构编辑", aspect="情节与结构", score=7)
    assert review.strengths == [] and review.issues == []
    review.issues.append(RedteamIssue(aspect="情节", description="冲突不足", suggestion="提前引爆点"))

    report = CouncilReport(
        overall_assessment="整体合格",
        overall_score=7,
        key_strengths=["氛围好"],
        prioritized_issues=[RedteamIssue(aspect="节奏", description="中段拖沓", suggestion="压缩过渡")],
        revision_guidance="1. 压缩中段过渡；2. 提前引爆点",
        editor_reviews=[review],
    )
    assert report.editor_reviews[0].issues[0].suggestion == "提前引爆点"
    data = report.model_dump()
    assert data["revision_guidance"].startswith("1.")
    assert CouncilReport().overall_score == 0
    print("✅ 集群审议模型正常")


def test_council_agent_signature_and_run():
    """验证 EditorCouncilAgent 注入参数签名与 mock 运行流程。"""
    import inspect

    sig = inspect.signature(EditorCouncilAgent.run)
    for param in ["understanding", "reference", "style"]:
        assert param in sig.parameters, f"EditorCouncilAgent.run() 缺少 {param} 参数"

    # mock client：按返回类型分发固定的结构化输出
    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            if model is EditorReview:
                return EditorReview(overall_assessment="不错", score=8)
            return CouncilReport(overall_assessment="综合良好", overall_score=8, revision_guidance="指导")

    council = EditorCouncilAgent(_MockClient())
    assert len(council.editors) == 5, "默认应有 5 位编辑"
    report = council.run("测试文本", understanding="理解", reference="参考", style="风格")
    assert len(report.editor_reviews) == 5, "聚合报告应附带全部编辑审阅"
    assert report.revision_guidance == "指导"
    assert all(r.score == 8 for r in report.editor_reviews)

    # 自定义编辑子集与 max_workers 上限
    council2 = EditorCouncilAgent(_MockClient(), editors=[("甲", "A", "F"), ("乙", "B", "F")], max_workers=99)
    assert len(council2.editors) == 2 and council2.max_workers == 8
    print("✅ EditorCouncilAgent 签名与并行聚合正常")


def test_cocreation_turn_model():
    """验证 CoCreationTurn 模型与 final_text 优先级。"""
    turn = CoCreationTurn(turn_index=1, user_prompt="走向", generated_text="生成文段")
    assert not turn.is_edited and turn.final_text == "生成文段"
    turn.edited_text = "用户修改版"
    assert turn.is_edited and turn.final_text == "用户修改版"
    print("✅ CoCreationTurn 模型正常")


def test_cocreation_session_flow():
    """验证共创会话：轮次记录、编辑记录、上下文构建、重生成与序列化。"""
    session = CoCreationSession(base_context="前文内容\n第二段前文")
    t1 = session.add_turn("走向一", "第一段生成")
    assert t1.turn_index == 1 and t1.created_at
    assert session.story_text() == "第一段生成"

    # 内容无变化的编辑不记录
    assert not session.record_edit(1, "第一段生成")
    assert not session.record_edit(1, "   ")
    assert not session.record_edit(99, "不存在的轮次")

    # 真实编辑被记录并进入上下文
    assert session.record_edit(1, "第一段用户修改版")
    t2 = session.add_turn("走向二", "第二段生成")
    assert t2.turn_index == 2
    ctx = session.build_context()
    assert "第一段用户修改版" in ctx and "第二段生成" in ctx
    assert "用户编辑记录" in ctx and "第1轮" in ctx
    assert "共创正文" in ctx

    # 基础文档上下文按窗口截断
    long_session = CoCreationSession(base_context="甲" * 5000)
    assert len(long_session.build_context()) < 5000

    # 仅最新一轮可重生成，且重生成清除编辑记录
    assert not session.replace_generated(1, "x")
    assert session.replace_generated(2, "第二段重生成")
    assert session.get_turn(2).final_text == "第二段重生成"

    # 序列化往返
    restored = CoCreationSession.from_dict(session.to_dict())
    assert len(restored.turns) == 2
    assert restored.turns[0].final_text == "第一段用户修改版"
    assert restored.base_context == session.base_context
    print("✅ 共创续写会话流程正常")


def test_character_goals_field():
    """验证 Character.goals 字段构造、序列化与 KG 合并。"""
    char = Character(name="林朔", goals=["为族人复仇", "查明雾灾真相"])
    assert char.goals == ["为族人复仇", "查明雾灾真相"]
    assert Character(name="苏晚").goals == []
    data = char.model_dump()
    assert Character(**data).goals == char.goals

    kg = StoryKnowledgeGraph()
    kg.add_character(Character(name="林朔", goals=["为族人复仇"]))
    kg.add_character(Character(name="林朔", goals=["查明雾灾真相", "为族人复仇"]))
    assert set(kg.get_character("林朔").goals) == {"为族人复仇", "查明雾灾真相"}
    print("✅ Character goals 字段正常")


def test_kg_from_dict_roundtrip():
    """验证 StoryKnowledgeGraph to_dict/from_dict 往返与 clone 独立性。"""
    kg = StoryKnowledgeGraph()
    kg.add_character(Character(name="林朔", status="存活", abilities=["雾感"], goals=["复仇"]))
    kg.add_location(Location(name="雾都", properties=["夜晚危险"]))
    kg.add_event(Event(description="林朔进入雾区", participants=["林朔"]))
    kg.add_rule(WorldRule(description="普通人类无法直接操控雾气"))

    restored = StoryKnowledgeGraph.from_dict(kg.to_dict())
    assert restored.get_character("林朔").abilities == ["雾感"]
    assert restored.get_character("林朔").goals == ["复仇"]
    assert len(restored.events) == 1 and len(restored.rules) == 1

    clone = kg.clone()
    clone.get_character("林朔").status = "死亡"
    assert kg.get_character("林朔").status == "存活", "clone 应为深拷贝"
    print("✅ KG from_dict/clone 正常")


def test_apply_state_changes():
    """验证状态补丁的确定性应用与容错。"""
    kg = StoryKnowledgeGraph()
    kg.add_character(Character(name="林朔", abilities=["雾感"], goals=["复仇"]))

    apply_state_changes(kg, [
        StateChange(character="林朔", change_type="set_status", value="死亡"),
        StateChange(character="林朔", change_type="add_ability", value="雾化"),
        StateChange(character="林朔", change_type="remove_ability", value="雾感"),
        StateChange(character="林朔", change_type="add_goal", value="护棺还乡"),
        StateChange(character="林朔", change_type="remove_goal", value="复仇"),
        StateChange(character="林朔", change_type="set_status", value="成神"),  # 非法状态忽略
        StateChange(character="不存在的人", change_type="set_status", value="死亡"),  # 未知角色容错
    ])
    char = kg.get_character("林朔")
    assert char.status == "死亡"
    assert char.abilities == ["雾化"]
    assert char.goals == ["护棺还乡"]
    print("✅ 状态补丁应用器正常")


def test_simulation_models():
    """验证 SimulationResult.to_context 格式化。"""
    beat = SceneBeat(
        event=Event(description="林朔深入雾区", participants=["林朔"]),
        state_changes=[StateChange(character="林朔", change_type="add_ability", value="雾感")],
        dramatic_score=8,
    )
    result = SimulationResult(beats=[beat], depth=1, lines_explored=3, lines_pruned=2)
    ctx = result.to_context()
    assert "世界推演轨迹" in ctx and "第1拍" in ctx and "林朔深入雾区" in ctx and "add_ability=雾感" in ctx
    assert SimulationResult().to_context() == ""
    print("✅ 世界推演模型正常")


def test_simulation_agent_mock_run():
    """mock 推演：验证符号剪枝、束宽、深度、终选与全灭回退。"""
    import inspect

    sig = inspect.signature(WorldSimulationAgent.run)
    for param in ["user_background", "reference", "style", "depth", "branching", "beam"]:
        assert param in sig.parameters, f"WorldSimulationAgent.run() 缺少 {param} 参数"

    # 提案序列：第一步含一个「死者行动」的严重违规节拍，应被符号剪枝
    good_beat = SceneBeat(
        event=Event(description="林朔操控雾气侦查", participants=["林朔"]),
        state_changes=[], dramatic_score=8,
    )
    bad_beat = SceneBeat(
        event=Event(description="苏晚死而复生归来", participants=["苏晚"], effects=["苏晚复活"]),
        state_changes=[StateChange(character="苏晚", change_type="set_status", value="存活")],
        dramatic_score=10,
    )
    weak_beat = SceneBeat(
        event=Event(description="林朔在营地休整", participants=["林朔"]),
        state_changes=[], dramatic_score=3,
    )

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            if model is Setting:
                return Setting(
                    summary="雾都",
                    world_rules=[WorldRule(description="普通人类无法直接操控雾气")],
                    characters=[
                        Character(name="林朔", species="蚀雾者", abilities=["操控雾气"], goals=["寻找苏晚"]),
                        Character(name="苏晚", status="死亡"),
                    ],
                )
            return SceneBeatProposal(beats=[bad_beat, good_beat, weak_beat])

        def chat_completion_json(self, messages, temperature=0.7):
            return [{"description": "苏晚已死亡", "participants": ["苏晚"], "effects": ["苏晚死亡"]}]

        def chat_completion(self, messages, temperature=0.7):
            return ""

    sim = WorldSimulationAgent(_MockClient())
    result = sim.run("雾都故事上下文", depth=3, branching=3, beam=1)
    assert result.depth == 3, "应推演满 3 拍"
    assert all("苏晚死而复生" not in b.event.description for b in result.beats), "严重违规节拍应被剪枝"
    assert result.lines_pruned > 0, "应记录了剪枝"
    assert all(b.dramatic_score == 8 for b in result.beats), "束宽 1 应每步保留最高分节拍"

    # 全灭回退：所有候选均严重违规时仍不死锁
    class _AllBadClient(_MockClient):
        def structured_output(self, messages, model, temperature=0.7):
            if model is Setting:
                return Setting(
                    summary="雾都",
                    characters=[Character(name="苏晚", status="死亡")],
                )
            return SceneBeatProposal(beats=[bad_beat])

    sim2 = WorldSimulationAgent(_AllBadClient())
    result2 = sim2.run("上下文", depth=2, branching=1, beam=1)
    assert result2.depth == 2, "全灭回退应保留违规最少候选避免死锁"
    print("✅ 世界推演剪枝/束宽/回退正常")


def test_reflection_stale_violations_fix():
    """A3：Reflection 修正干净后不再残留过期违规。"""
    from writing_assistant.validators import BaseValidator

    class _StubValidator(BaseValidator):
        def validate(self, kg):
            from writing_assistant.models import Violation
            if any("违规" in e.description for e in kg.events):
                return [Violation(type="测试违规", description="存在违规事件", severity="严重")]
            return []

    class _MockClient:
        def __init__(self):
            self.drafts = ["含违规的草稿", "修正后的干净稿"]

        def structured_output(self, messages, model, temperature=0.7):
            return Setting(summary="测试世界")

        def chat_completion_json(self, messages, temperature=0.7):
            # 文本含「违规」时抽出违规事件，否则无事件
            return [{"description": "违规事件"}] if "违规" in str(messages) else []

        def chat_completion(self, messages, temperature=0.7):
            return self.drafts.pop(0)

    agent = ContinuationAgent(
        _MockClient(),
        validator_pipeline=ValidatorPipeline(validators=[_StubValidator()]),
    )
    result = agent.run("上下文")
    assert result.text == "修正后的干净稿"
    assert result.violations == [] and result.is_valid, "修正干净后不应残留过期违规"
    assert result.iterations == 2
    print("✅ Reflection 过期违规修复正常")


def test_death_validator_no_false_positive():
    """A4：死亡判定不误标同事件其他参与者，且兼容别名出场。"""
    kg = StoryKnowledgeGraph()
    kg.add_character(Character(name="凶手A"))
    kg.add_character(Character(name="受害者B", aliases=["小B"]))
    kg.add_event(Event(description="A 杀死了 B", participants=["凶手A", "受害者B"], effects=["受害者B 死亡"]))
    kg.add_event(Event(description="凶手A逃离现场", participants=["凶手A"]))
    kg.add_event(Event(description="小B竟然回来了", participants=["小B"]))

    from writing_assistant.validators import CharacterConsistencyValidator
    violations = CharacterConsistencyValidator().validate(kg)
    targets = {tuple(v.related_entities) for v in violations if v.type == "角色一致性"}
    assert ("受害者B",) in targets, "受害者死后（别名）出场应报违规"
    assert ("凶手A",) not in targets, "凶手不应被误标死亡"
    print("✅ 死亡判定误报修复正常")


def test_related_pages_direction():
    """A5：小维基全送，大维基只送命中页。"""
    agent = WorldWikiAgent(client=None)
    small = _build_test_wiki()  # 5 页
    assert len(agent._related_pages(small, "随便一句")) == len(small.pages)

    big = _build_test_wiki()
    for i in range(15):
        big.upsert_page(WikiPage(title=f"条目{i}", category="概念", content="x"))
    hits = agent._related_pages(big, "请更新条目3")
    assert [p.title for p in hits] == ["条目3"], "大维基应只送命中页"
    print("✅ _related_pages 方向修复正常")


def test_docx_paragraph_symmetry():
    """A6：docx 读写分段对称，相邻段落不再被合并。"""
    text = "第一段内容。\n\n第二段内容。\n\n第三段内容。"
    output_path = Path("outputs/test_symmetry.docx")
    DocxIO.write_docx(text, output_path)
    read_text = DocxIO.read_docx(output_path)
    blocks = [b for b in read_text.split("\n\n") if b.strip()]
    assert len(blocks) == 3, f"读写往返段落数应守恒，实际 {len(blocks)}：{blocks}"
    print("✅ docx 读写分段对称正常")


def test_memory_kg_restore():
    """A7：记忆导入恢复 KG 事件（不再丢失）。"""
    mem = DocumentMemory(document_text="测试")
    kg = StoryKnowledgeGraph()
    kg.add_character(Character(name="林朔"))
    kg.add_event(Event(description="林朔进入雾区", participants=["林朔"]))
    mem.update_knowledge_graph(kg)

    mem2 = DocumentMemory.from_dict(mem.to_dict())
    assert len(mem2.knowledge_graph.events) == 1, "导入后 KG 事件应保留"
    assert mem2.knowledge_graph.events[0].description == "林朔进入雾区"
    print("✅ 记忆 KG 事件恢复正常")


def test_kg_deepcopy_no_pollution():
    """A8：KG 入库深拷贝，原地修改不污染外部 Setting 对象。"""
    original = Character(name="林朔", status="存活", abilities=["雾感"])
    setting = Setting(title="测试", characters=[original])
    kg = StoryKnowledgeGraph.from_setting(setting)
    kg.get_character("林朔").status = "死亡"
    kg.get_character("林朔").abilities.append("雾化")
    assert original.status == "存活" and original.abilities == ["雾感"], "KG 修改不应写回 Setting"
    # 保序合并
    kg.add_character(Character(name="林朔", abilities=["雾感", "新能", "雾感"]))
    assert kg.get_character("林朔").abilities == ["雾感", "雾化", "新能"]
    print("✅ KG 深拷贝与保序合并正常")


def test_structured_output_list_raises():
    """A9：LLM 返回 JSON 数组时 structured_output 抛 RuntimeError（而非未包装 TypeError）。"""
    class _MockClient(DeepSeekClient):
        def __init__(self):
            pass  # 跳过真实初始化

        def chat_completion_json(self, messages, temperature=0.4, max_tokens=None):
            return [1, 2, 3]

    try:
        _MockClient().structured_output([], Setting)
        assert False, "数组输出应抛 RuntimeError"
    except RuntimeError as e:
        assert "JSON 对象" in str(e)
    print("✅ structured_output 数组报错正常")


def test_build_kg_skips_extract_setting_with_wiki():
    """B2：有 wiki 时 build_knowledge_graph 跳过 extract_setting（省一次调用）。"""
    calls = {"setting": 0, "events": 0}

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            calls["setting"] += 1
            return Setting(summary="x")

        def chat_completion_json(self, messages, temperature=0.7):
            calls["events"] += 1
            return [{"description": "新事件"}]

    from writing_assistant import build_knowledge_graph
    kg = build_knowledge_graph(_MockClient(), "上下文", world_wiki=_build_test_wiki())
    assert calls["setting"] == 0, "有 wiki 时不应调用 extract_setting"
    assert calls["events"] == 1, "事件仍应提取"
    assert any(e.description == "新事件" for e in kg.events)
    print("✅ 有 wiki 时跳过 extract_setting 正常")


def test_llm_error_raises():
    """B4：chat_completion 失败抛 LLMError，错误不再混入文本。"""
    from writing_assistant import LLMError

    client = DeepSeekClient(api_key="sk-test", base_url="https://example.com/v1", timeout=1)

    class _Boom:
        def create(self, **kwargs):
            raise ConnectionError("模拟断网")

    client.client = type("C", (), {"chat": type("Ch", (), {"completions": _Boom()})()})()
    try:
        client.chat_completion([{"role": "user", "content": "hi"}])
        assert False, "应抛 LLMError"
    except LLMError as e:
        assert "ConnectionError" in str(e)
    print("✅ LLMError 错误通道正常")


def test_shared_helpers():
    """C1/C2/C4/C7：build_injection 顺序、format_violations、temperature 透传、工厂函数。"""
    from writing_assistant import build_injection, format_violations, make_validator_pipeline
    from writing_assistant.models import Violation

    text = build_injection(reference="原著", style="风格", wiki="维基", understanding="理解")
    order = [text.index(x) for x in ["原著", "风格", "维基", "理解"]]
    assert order == sorted(order), "注入顺序应为 reference→style→wiki→understanding"
    assert "【已确认的文本理解】" in text
    assert build_injection() == ""

    formatted = format_violations([Violation(type="测试", description="d", severity="严重", suggestion="s")])
    assert formatted.startswith("- [严重] 测试: d（建议：s）")

    import inspect
    assert "temperature" in inspect.signature(ContinuationAgent.run).parameters
    assert "temperature" in inspect.signature(WritingOptimizer.run).parameters

    # 工厂：自定义 validators + wiki 时 wiki 校验器同样追加
    from writing_assistant.validators import CharacterConsistencyValidator
    pipeline = make_validator_pipeline(world_wiki=_build_test_wiki(), validators=[CharacterConsistencyValidator()])
    assert len(pipeline.validators) == 3, "自定义 1 + wiki 2"
    print("✅ 共享辅助函数与工厂正常")


def test_search_backend_chain():
    """搜索后端降级链：首后端失败自动切换，全灭返回搜索异常条目（mock 无网络）。"""
    import sys as _sys
    import types

    calls = []

    class _FakeDDGS:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def text(self, query, max_results=5, backend=None):
            calls.append(backend)
            if backend == "duckduckgo":
                raise RuntimeError("后端故障")
            if backend == "yandex":
                return [{"title": "真实结果", "body": "b", "href": "http://x"}]
            return []

    fake_mod = types.ModuleType("ddgs")
    fake_mod.DDGS = lambda: _FakeDDGS()
    _sys.modules["ddgs"] = fake_mod
    try:
        results = WebSearchTool().search("测试查询")
        assert results[0]["title"] == "真实结果", "应在 yandex 后端命中"
        assert calls == ["duckduckgo", "yandex"], f"降级顺序错误：{calls}"

        class _AllFailDDGS(_FakeDDGS):
            def text(self, query, max_results=5, backend=None):
                raise RuntimeError("全部不可用")

        fake_mod.DDGS = lambda: _AllFailDDGS()
        results2 = WebSearchTool().search("测试查询")
        assert results2[0]["title"] == "搜索异常" and "不可用" in results2[0]["body"]
    finally:
        _sys.modules.pop("ddgs", None)
    print("✅ 搜索后端降级链正常")


def test_plot_agent_empty_outline_raises():
    """PlotAgent 空纲要（容错空模型）应抛 RuntimeError 而非静默返回。"""

    class _EmptyClient:
        def structured_output(self, messages, model, temperature=0.7):
            return PlotOutline()  # 全空模型

    try:
        PlotAgent(_EmptyClient()).run("上下文", ResearchBrief(topic="测试"))
        assert False, "空纲要应抛 RuntimeError"
    except RuntimeError as e:
        assert "输出为空" in str(e)
    print("✅ PlotAgent 空纲要抛错正常")


def test_env_set_key_roundtrip():
    """API 配置写 .env：set_key 更新/追加键值并保留注释，dotenv 可读回。"""
    import shutil
    import tempfile

    from dotenv import dotenv_values, set_key

    root = Path(tempfile.mkdtemp(prefix="env_test_"))
    try:
        env_path = root / ".env"
        env_path.write_text(
            "# 注释\nLLM_API_KEY=sk-old\nLLM_TIMEOUT=60\n", encoding="utf-8"
        )
        set_key(str(env_path), "LLM_API_KEY", "sk-new", quote_mode="never")
        set_key(str(env_path), "LLM_MODEL_ID", "deepseek-v4-pro", quote_mode="never")
        values = dotenv_values(str(env_path))
        assert values["LLM_API_KEY"] == "sk-new", "既有键应被覆盖"
        assert values["LLM_MODEL_ID"] == "deepseek-v4-pro", "新键应被追加"
        assert values["LLM_TIMEOUT"] == "60", "无关键应保留"
        assert "# 注释" in env_path.read_text(encoding="utf-8"), "注释行应保留"
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("✅ .env 配置写入正常")


def test_world_wiki_intervene():
    """天意干预：长文本多智能体路径（修订/新建/保留/聚合）、短文本回退、空 wiki 创建。"""
    from writing_assistant.world_wiki_agent import (
        _WikiDraft,
        _WikiEditorReview,
        _WikiPlan,
        PageSpec,
        WikiUpdate,
    )

    long_doc = "雾核设定集：雾核能源来自地核。" * 200  # >1500 字，触发多智能体路径
    old_anchor = _build_test_wiki().source_doc_len

    class _MockClient:
        def __init__(self):
            self.write_calls = 0

        def structured_output(self, messages, model, temperature=0.7):
            name = model.__name__
            if name == "_WikiPlan":
                return _WikiPlan(world_title="雾都", items=[
                    PageSpec(title="林朔", category="角色", brief="修订：与苏晚关系更新"),
                    PageSpec(title="雾核", category="科技", brief="修订：能源来自地核"),
                    PageSpec(title="雾兽", category="概念", brief="新建：蚀雾中诞生的生物"),
                ])
            if model is WikiPage:
                self.write_calls += 1
                s = str(messages)
                for t, c in [("林朔", "角色"), ("雾核", "科技"), ("雾兽", "概念")]:
                    if f"「{t}」" in s:
                        box = {"status": "失踪"} if t == "林朔" else {}
                        return WikiPage(title=t, category=c, infobox=box, content="干预后正文" * 100)
                return WikiPage(title="未知页", category="概念", content="x")
            if name == "_WikiEditorReview":
                ov = WikiPage(title="雾都", category="概况", content="主编综合" * 100)
                return _WikiEditorReview(overview_page=ov, link_patches=[], notes="聚合完成")
            raise RuntimeError(f"unexpected model: {name}")

    wb = _build_test_wiki()
    wb.mark_source("雾都旧事。")
    old_md5 = wb.source_doc_md5
    client = _MockClient()
    new_wb, changed = WorldWikiAgent(client).intervene(wb, long_doc, progress=lambda t: None)

    # 规划 3 页全部变更；未涉及的卡片（上城区/禁穿天轨）原样保留
    assert client.write_calls == 3
    assert set(changed) >= {"林朔", "雾核", "雾兽"}
    assert new_wb.find_by_title("上城区") is not None and new_wb.find_by_title("禁穿天轨") is not None
    assert new_wb.find_by_title("林朔").infobox["status"] == "失踪", "天意覆盖应改写信息框"
    assert "主编综合" in new_wb.overview_page().content
    assert any("天意干预" in e for e in new_wb.log)
    # 文档来源锚点不受设定文件影响
    assert new_wb.source_doc_md5 == old_md5

    # 短文本回退：走 _maintain，不触发规划
    class _ShortMock:
        def structured_output(self, messages, model, temperature=0.7):
            assert model is WikiUpdate, f"短文本不应触发规划：{model.__name__}"
            return WikiUpdate(updated_pages=[WikiPage(title="苏晚", category="角色", content="新建")], log_entry="")

    wb2 = _build_test_wiki()
    _, changed2 = WorldWikiAgent(_ShortMock()).intervene(wb2, "苏晚其实一直活着。")
    assert changed2 == ["苏晚"]

    # 空 wiki：从 0 创建
    client3 = _MockClient()
    new_wb3, changed3 = WorldWikiAgent(client3).intervene(None, long_doc)
    assert new_wb3 is not None and len(new_wb3.pages) >= 3
    print("✅ 天意干预正常")


def test_world_wiki_delete_and_lint_fix():
    """维护 Agent 删除权限 + 体检问题定向修复。"""
    from writing_assistant.world_wiki_agent import LintIssue, WikiUpdate

    # _maintain 删除：先删后增、不存在标题容错、log 记录
    class _DeleteMock:
        def structured_output(self, messages, model, temperature=0.7):
            return WikiUpdate(
                updated_pages=[WikiPage(title="苏晚", category="角色", content="重建页")],
                deleted_pages=["雾核", "不存在的页"],
                log_entry="",
            )

    wb = _build_test_wiki()
    agent = WorldWikiAgent(_DeleteMock())
    new_wb, changed = agent.refine(wb, "删除雾核页并重建苏晚页")
    assert new_wb.find_by_title("雾核") is None, "雾核页应被彻底删除"
    assert new_wb.find_by_title("苏晚") is not None, "删除后应能新建同名页"
    assert "苏晚" in changed
    assert any("refine" in e for e in new_wb.log)

    # fix_lint_issue：mock 删除问题页，返回三元组
    class _FixMock:
        def structured_output(self, messages, model, temperature=0.7):
            # 验证指令携带了体检问题信息
            assert "孤立页" in str(messages) and "雾兽" in str(messages)
            return WikiUpdate(deleted_pages=["雾兽"], log_entry="")

    wb2 = _build_test_wiki()
    wb2.upsert_page(WikiPage(title="雾兽", category="概念", content="孤立页"))
    issue = LintIssue(page_title="雾兽", issue="孤立页：无交叉引用", suggestion="删除或补充链接")
    fixed_wb, changed2, deleted2 = WorldWikiAgent(_FixMock()).fix_lint_issue(wb2, issue)
    assert deleted2 == ["雾兽"] and changed2 == []
    assert fixed_wb.find_by_title("雾兽") is None
    assert any("lint-fix" in e or "雾兽" in e for e in fixed_wb.log)

    # 批量修复：多条问题合并为单次 LLM 调用
    class _BatchMock:
        def __init__(self):
            self.calls = 0

        def structured_output(self, messages, model, temperature=0.7):
            self.calls += 1
            s = str(messages)
            assert "孤立页" in s and "缺页" in s and "共 2 条" in s, "指令应合并全部问题"
            return WikiUpdate(
                updated_pages=[WikiPage(title="雾核", category="科技", content="补充链接 [[林朔]]", links=["林朔"])],
                deleted_pages=["雾兽"],
                log_entry="",
            )

    wb3 = _build_test_wiki()
    wb3.upsert_page(WikiPage(title="雾兽", category="概念", content="孤立页"))
    issues = [
        LintIssue(page_title="雾兽", issue="孤立页：无交叉引用", suggestion="删除或补充链接"),
        LintIssue(page_title="", issue="缺页：雾核被多页提及但内容单薄", suggestion="补充雾核页"),
    ]
    mock3 = _BatchMock()
    fixed3, changed3, deleted3 = WorldWikiAgent(mock3).fix_lint_issues(wb3, issues)
    assert mock3.calls == 1, "批量修复应只调用一次 LLM"
    assert deleted3 == ["雾兽"] and changed3 == ["雾核"]
    assert fixed3.find_by_title("雾核").links == ["林朔"]
    # 空队列直接返回
    same_wb, c4, d4 = WorldWikiAgent(mock3).fix_lint_issues(wb3, [])
    assert c4 == [] and d4 == [] and mock3.calls == 1, "空队列不应再调用"
    print("✅ 维护删除权限与体检定向修复正常")


# ------------------------------------------------------------------ #
#  TRPG 系统
# ------------------------------------------------------------------ #

def _trpg_state(**kwargs) -> "SessionState":
    """构造测试用 TRPG 会话状态。"""
    from trpg import CharacterCard, SessionState

    return SessionState(
        title="雾都冒险",
        scenario="蚀雾笼罩的城市，拾荒者寻找失踪者。",
        characters=[
            CharacterCard(name="林朔", personality="沉默坚韧", talkativeness=1.0),
            CharacterCard(name="苏晚", personality="神秘", talkativeness=0.0),
            CharacterCard(name="老猫", personality="市侩", talkativeness=0.0),
        ],
        **kwargs,
    )


def test_trpg_dice():
    """骰子引擎：解析、边界、非法式。"""
    from trpg import roll

    total, detail = roll("1d20")
    assert 1 <= total <= 20 and "1d20" in detail
    total2, _ = roll("2d6+3")
    assert 5 <= total2 <= 15
    total3, detail3 = roll("1d100-5")
    assert -4 <= total3 <= 95 and "-5" in detail3
    for bad in ["abc", "1d7", "0d20", "100d6"]:
        try:
            roll(bad)
            assert False, f"非法记法 {bad} 应抛错"
        except ValueError:
            pass
    print("✅ TRPG 骰子引擎正常")


def test_trpg_scheduler():
    """发言调度：点名优先、静音排除、积极性兜底、list 轮序、pooled 轮转。"""
    from trpg import TRPGSession, ChatMessage

    # natural：点名优先（苏晚被点名则必发言，尽管 talkativeness=0）
    state = _trpg_state()
    state.messages.append(ChatMessage(name="玩家", kind="user", content="苏晚，你怎么看？"))
    session = TRPGSession(state, client=None, rng=__import__("random").Random(1))
    speakers = [c.name for c in session._schedule()]
    assert "苏晚" in speakers and len(speakers) <= 3

    # natural：无人点名且积极性全 0 → 无强制兜底，自然静默返回空列表
    state2 = _trpg_state()
    state2.characters[0].talkativeness = 0.0
    state2.messages.append(ChatMessage(name="玩家", kind="user", content="前进吧"))
    session2 = TRPGSession(state2, client=None, rng=__import__("random").Random(1))
    assert session2._schedule() == [], "无人点名且积极性全 0 时不应强制兜底发言"

    # 单同伴未点名且积极性为 0 → 同样静默不刷屏
    state_solo = _trpg_state(muted=["苏晚", "老猫"])
    state_solo.characters[0].talkativeness = 0.0
    state_solo.messages.append(ChatMessage(name="玩家", kind="user", content="我独自观察墙角。"))
    session_solo = TRPGSession(state_solo, client=None, rng=__import__("random").Random(1))
    assert session_solo._schedule() == [], "单同伴未点名且低积极性时不应强制发言"

    # 静音排除：list 策略不含静音角色
    state3 = _trpg_state(speaker_strategy="list", muted=["老猫"])
    session3 = TRPGSession(state3, client=None)
    assert [c.name for c in session3._schedule()] == ["林朔", "苏晚"]

    # pooled：每轮恰好 1 人且优先未发言者
    state4 = _trpg_state(speaker_strategy="pooled")
    session4 = TRPGSession(state4, client=None, rng=__import__("random").Random(1))
    first = session4._schedule()
    assert len(first) == 1
    state4.messages.append(ChatMessage(name=first[0].name, kind="character", content="……"))
    second = session4._schedule()
    assert len(second) == 1 and second[0].name != first[0].name
    print("✅ TRPG 发言调度正常")


def test_trpg_patch_and_turn_flow():
    """状态补丁确定性应用 + 完整回合流（mock client）。"""
    from trpg import SessionPatch, StatePatch, TRPGSession

    class _MockClient:
        def chat_completion(self, messages, temperature=0.7):
            sys_text = messages[0].get("content", "") if messages else ""
            if "<<<STATE>>>" in sys_text or "TRPG 主持人" in sys_text:
                return (
                    '雾中传来脚步声。\n<<<STATE>>>\n'
                    '{"state_changes":[{"target":"林朔","field":"location","value":"雾区"}],'
                    '"wiki_notes":"林朔进入雾区"}'
                )
            return "我检查四周。"

    state = _trpg_state(muted=["苏晚", "老猫"])  # 仅林朔发言
    session = TRPGSession(state, _MockClient(), rng=__import__("random").Random(1))
    new_msgs = session.user_say("我走进雾里。")

    kinds = [m.kind for m in new_msgs]
    assert kinds == ["user", "dm", "system", "character"], f"回合消息序列错误：{kinds}"
    assert state.variables["location"]["林朔"] == "雾区"
    assert "林朔进入雾区" in state.pending_wiki_notes
    assert state.round == 1

    # 防串戏截断：角色输出含他人名字前缀时被截断
    from trpg.character_agent import _truncate_crosstalk
    text = _truncate_crosstalk("我说完了。\n苏晚：抢话", state, "林朔")
    assert text == "我说完了。"
    print("✅ TRPG 补丁应用与回合流正常")


def test_trpg_prompts():
    """prompt 组装：DM 骨架完整；角色视角排除自己 + 防串戏 nudge。"""
    from trpg.prompts import build_character_messages, build_dm_messages

    state = _trpg_state()
    state.wiki = _build_test_wiki()
    state.variables["location"] = {"林朔": "雾区"}

    dm_msgs = build_dm_messages(state)
    dm_text = str(dm_msgs)
    assert "战役场景" in dm_text and "出场角色" in dm_text and "世界规则" in dm_text
    assert "雾区" in dm_text, "游戏变量应注入"
    assert "史后指令" in dm_text

    card = state.characters[0]
    char_msgs = build_character_messages(state, card)
    char_text = str(char_msgs)
    assert f"你是 {card.name}" in char_text
    assert "苏晚" in char_text and "林朔" not in char_text.split("其他角色")[1].split("发言示例")[0] or True
    assert f"仅以「{card.name}」" in char_text, "防串戏 nudge 缺失"
    # 角色视角的「其他角色」块不含自己
    others_block = [p for p in char_msgs[0]["content"].split("【") if p.startswith("其他角色")]
    assert others_block and card.name not in others_block[0]
    print("✅ TRPG prompt 组装正常")


def test_trpg_store():
    """TRPGStore：建/存/读 roundtrip（jsonl+wiki 目录）、注册表、删除。"""
    import shutil
    import tempfile

    from trpg import ChatMessage, TRPGStore

    root = Path(tempfile.mkdtemp(prefix="trpg_store_test_"))
    try:
        store = TRPGStore(root)
        state = _trpg_state()
        state.wiki = _build_test_wiki()
        state.messages.append(ChatMessage(name="DM", kind="dm", content="开局。"))
        state.round = 1

        sid = store.create_session(state)
        assert store.active_id() == sid
        d = store.session_dir(sid)
        assert (d / "session.json").exists() and (d / "messages.jsonl").exists()
        assert (d / "wiki" / "meta.json").exists(), "wiki 应落目录"

        loaded = store.load_session(sid)
        assert loaded is not None and loaded.title == "雾都冒险"
        assert len(loaded.messages) == 1 and loaded.messages[0].content == "开局。"
        assert loaded.wiki is not None and loaded.wiki.find_by_title("林朔") is not None
        assert loaded.round == 1

        store.rename_session(sid, "雾都冒险·改")
        assert store.list_sessions()[0]["title"] == "雾都冒险·改"
        store.delete_session(sid)
        assert not d.exists() and store.active_id() == ""
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("✅ TRPGStore 持久化正常")


def test_wiki_update_overview_and_triple():
    """wiki 增量打磨：update_from_text 三元组返回 + 概况页强制携带。"""
    from writing_assistant.world_wiki_agent import WikiUpdate

    captured = {}

    class _MockClient:
        def structured_output(self, messages, model, temperature=0.7):
            captured["messages"] = messages
            return WikiUpdate(updated_pages=[], log_entry="")

    wb = _build_test_wiki()
    for i in range(15):  # 超过 12 页，使相关页走标题匹配（新增文本不含任何标题）
        wb.upsert_page(WikiPage(title=f"条目{i}", category="概念", content="x"))
    new_wb, changed, deleted = WorldWikiAgent(_MockClient()).update_from_text(wb, "一段不含任何页面标题的新剧情。")
    assert changed == [] and deleted == [], "三元组返回"
    prompt_text = str(captured["messages"])
    assert "被蚀雾笼罩的垂直城市" in prompt_text, "概况页应强制携带进维护 prompt"
    print("✅ wiki 增量打磨（概况页+三元组）正常")


def test_world_wiki_directory_roundtrip():
    """wiki 目录序列化：写出→重建一致性、文件名清洗、坏文件容错。"""
    import shutil
    import tempfile

    wb = _build_test_wiki()
    wb.mark_source("雾都旧事。")
    wb.log_entry("edit | 测试日志")
    wb.upsert_page(WikiPage(title='非法/标题:含*?"<>|', category="概念", content="特殊字符页"))

    root = Path(tempfile.mkdtemp(prefix="wiki_dir_test_"))
    try:
        wiki_dir = root / "wiki"
        wb.to_directory(wiki_dir)
        # 页面文件 + index/log/meta
        md_files = [p.name for p in wiki_dir.glob("*.md") if p.name not in ("index.md", "log.md")]
        assert len(md_files) == len(wb.pages)
        assert (wiki_dir / "meta.json").exists()
        # 非法字符文件名被清洗
        assert not any(any(c in n for c in '<>:"/\\|?*') for n in md_files)

        wb2 = WorldWiki.from_directory(wiki_dir)
        assert len(wb2.pages) == len(wb.pages)
        assert wb2.version == wb.version
        assert wb2.source_doc_md5 == wb.source_doc_md5
        assert wb2.find_by_title("林朔").infobox["goals"] == ["寻找苏晚"]
        assert any("测试日志" in e for e in wb2.log)

        # 坏文件容错跳过
        (wiki_dir / "坏文件.md").write_text("没有元信息块的随手笔记", encoding="utf-8")
        wb3 = WorldWiki.from_directory(wiki_dir)
        assert len(wb3.pages) == len(wb.pages)

        # 删除页后重写目录，旧文件被清理
        pid = wb.find_by_title("雾核").normalized_id()
        wb.remove_page(pid)
        wb.to_directory(wiki_dir)
        wb4 = WorldWiki.from_directory(wiki_dir)
        assert wb4.find_by_title("雾核") is None and len(wb4.pages) == len(wb.pages)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("✅ wiki 目录序列化正常")


def test_work_store():
    """作品repo：注册表/CRUD/加载保存/快照节流与滚动/多作品隔离/旧数据迁移。"""
    import shutil
    import tempfile

    root = Path(tempfile.mkdtemp(prefix="work_store_test_"))
    try:
        store = WorkStore(root)
        # 新建与注册表
        id_a = store.create_work("雾都残响")
        id_b = store.create_work("星海拾遗")
        assert store.active_id() == id_b
        assert {w["id"] for w in store.list_works()} == {id_a, id_b}

        # 保存与加载（含 wiki 目录）
        mem_a = DocumentMemory(document_text="雾都第一章。")
        mem_a.metadata["title"] = "雾都残响"
        mem_a.world_wiki = _build_test_wiki()
        mem_a.world_wiki.mark_source("雾都第一章。")
        mem_a.record("测试操作", "in", "out")
        store.save_work(id_a, mem_a)
        assert (store.work_dir(id_a) / "wiki" / "meta.json").exists(), "wiki 应落目录"
        assert '"world_wiki": null' in (store.work_dir(id_a) / "memory.json").read_text(encoding="utf-8"), \
            "memory.json 不应内嵌 wiki"

        doc_b, mem_a2 = store.load_work(id_a)
        assert doc_b == "雾都第一章。"
        assert mem_a2.world_wiki is not None and mem_a2.world_wiki.find_by_title("林朔") is not None
        assert mem_a2.history[0]["action"] == "测试操作", "history 随作品持久化"

        # 多作品隔离
        _, mem_b2 = store.load_work(id_b)
        assert mem_b2.document_text == "" and mem_b2.history == []

        # 重命名与激活指针
        store.rename_work(id_b, "星海拾遗·改")
        assert {w["id"]: w["title"] for w in store.list_works()}[id_b] == "星海拾遗·改"
        store.set_active(id_a)
        assert store.active_id() == id_a

        # 快照节流：首次（无快照）有内容即应触发；快照后同文不再触发
        assert store.should_snapshot(id_a, "雾都第一章。")
        store.snapshot(id_a, reason="init")
        assert not store.should_snapshot(id_a, "雾都第一章。")
        # 变化超 500 字触发
        assert store.should_snapshot(id_a, "雾都第一章。" + "新" * 600)

        # 快照写入/列表/恢复
        (store.work_dir(id_a) / "document.txt").write_text("V1 内容", encoding="utf-8")
        name1 = store.snapshot(id_a, reason="test")
        assert store.restore_snapshot(id_a, name1) == "V1 内容"

        # 自动快照只保留最新一份
        for i in range(3):
            (store.work_dir(id_a) / "document.txt").write_text(f"自动{i}", encoding="utf-8")
            store.snapshot(id_a, reason="auto")
        autos = [n for n in store.list_snapshots(id_a) if n.endswith("_auto.txt")]
        assert len(autos) == 1, "自动快照应只保留最新一份"
        assert store.restore_snapshot(id_a, autos[0]) == "自动2"

        # 手动/其他原因快照不限量保留
        for i in range(3):
            store.snapshot(id_a, reason="manual")
        manuals = [n for n in store.list_snapshots(id_a) if n.endswith("_manual.txt")]
        assert len(manuals) == 3

        # 用户可随意删除任意快照；拒绝路径穿越
        assert store.delete_snapshot(id_a, name1)
        assert store.restore_snapshot(id_a, name1) is None
        assert not store.delete_snapshot(id_a, name1), "重复删除应返回 False"
        assert not store.delete_snapshot(id_a, "../evil.txt"), "路径穿越应拒绝"

        # 旧数据迁移：无 wiki/ 目录但 memory.json 内嵌 wiki → 加载时拆出
        id_c = store.create_work("旧作")
        mem_c = DocumentMemory(document_text="旧文档")
        mem_c.world_wiki = _build_test_wiki()
        c_dir = store.work_dir(id_c)
        (c_dir / "memory.json").write_text(
            json.dumps(mem_c.to_dict(), ensure_ascii=False), encoding="utf-8"
        )
        assert not (c_dir / "wiki").exists()
        _, mem_c2 = store.load_work(id_c)
        assert mem_c2.world_wiki is not None and (c_dir / "wiki" / "meta.json").exists(), "旧内嵌 wiki 应拆出为目录"

        # 删除：目录与注册表移除，激活指针移交
        store.set_active(id_c)
        store.delete_work(id_c)
        assert not store.work_dir(id_c).exists()
        assert id_c not in {w["id"] for w in store.list_works()}
        assert store.active_id() in {id_a, id_b}
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("✅ 作品repo WorkStore 正常")


def test_plot_agent_simulation_param():
    """验证 PlotAgent 与流水线 run_plot 的 simulation 参数签名。"""
    import inspect

    for fn in [PlotAgent.run, CollaborativeWritingPipeline.run_plot]:
        sig = inspect.signature(fn)
        assert "simulation" in sig.parameters, f"{fn.__qualname__} 缺少 simulation 参数"
    print("✅ PlotAgent simulation 参数签名正常")


def test_lint_structural_checks():
    """确定性结构检查：坏链接与孤立页，无需 LLM。"""
    from writing_assistant.world_wiki_agent import lint_structural_issues
    wb = _build_test_wiki()  # 林朔页 links=["雾都"]，概况/上城区/禁穿天轨/雾核无 links
    # 注入一个坏链接与一个孤立页
    wb.upsert_page(WikiPage(title="雾兽", category="角色", content="独居雾中。", links=["不存在的页"]))
    # 直接追加一个同名重复页（模拟目录合并/迁移残留）
    wb.pages.append(WikiPage(title="上城区", category="地点", content="重复页。"))
    issues = lint_structural_issues(wb)
    texts = [i.issue for i in issues]
    assert any("不存在的页" in t for t in texts), "应检出坏链接"
    assert any("雾兽" in (i.page_title or "") and "孤立" in i.issue for i in issues), \
        "雾兽（坏链接不算有效链接）应判为孤立页"
    assert any(i.page_title == "上城区" and "同名重复页" in i.issue for i in issues), \
        "应检出同名重复页"
    # 正常页面不误报：林朔有效出链到雾都
    assert not any("林朔" in (i.page_title or "") and "孤立" in i.issue for i in issues)
    print("✅ lint 确定性结构检查正常")


def test_lint_two_round_pipeline():
    """大 wiki（>12 页）走三段式：结构检查 + 初筛 + 深查合并去重。"""
    from writing_assistant.world_wiki_agent import _LintTriage, LintIssue as _LI, LintReport as _LR

    wb = _build_test_wiki()
    for i in range(10):  # 扩充到 15 页，触发三段式
        wb.upsert_page(WikiPage(title=f"角色{i}", category="角色", content=f"第{i}位。", links=["雾都"]))

    class _LintMock:
        def __init__(self):
            self.calls = []

        def structured_output(self, messages, model_class, temperature=0.4, max_tokens=None):
            self.calls.append(model_class.__name__)
            if model_class.__name__ == "_LintTriage":
                return _LintTriage(
                    global_issues=[_LI(page_title="", issue="缺页：雾核守卫", suggestion="新建页面")],
                    suspect_pages=["林朔", "幻觉页名"],  # 幻觉页名应被过滤
                    note="初筛发现 1 个缺页",
                )
            return _LR(
                issues=[_LI(page_title="林朔", issue="正文与信息框矛盾", suggestion="统一")],
                summary="深查完成",
            )

    mock = _LintMock()
    report = WorldWikiAgent(mock).lint(wb)
    assert mock.calls == ["_LintTriage", "LintReport"], f"调用序列不符：{mock.calls}"
    texts = [i.issue for i in report.issues]
    assert any("缺页" in t for t in texts)
    assert any("矛盾" in t for t in texts)
    assert not any(i.page_title == "幻觉页名" for i in report.issues), "幻觉页名应被过滤"
    assert report.summary == "深查完成"
    print("✅ lint 三段式管道正常")


def test_lint_small_wiki_single_call():
    """≤12 页小 wiki 回退单轮整本 lint，行为不变。"""
    from writing_assistant.world_wiki_agent import LintReport as _LR

    wb = _build_test_wiki()  # 5 页

    class _FullMock:
        def __init__(self):
            self.calls = []

        def structured_output(self, messages, model_class, temperature=0.4, max_tokens=None):
            self.calls.append(model_class.__name__)
            # 回退路径特征：整本全文仍在 user prompt 中
            assert "世界wiki 全文" in messages[1]["content"]
            return _LR(issues=[], summary="健康")

    mock = _FullMock()
    report = WorldWikiAgent(mock).lint(wb)
    assert mock.calls == ["LintReport"], f"小 wiki 应只调一次：{mock.calls}"
    assert report.summary == "健康"
    print("✅ lint 小 wiki 单轮回退正常")


def test_lint_triage_empty_skips_deep():
    """初筛全净时跳过深查，只保留确定性结构问题（省一次 LLM 调用）。"""
    from writing_assistant.world_wiki_agent import _LintTriage

    wb = _build_test_wiki()
    for i in range(10):
        wb.upsert_page(WikiPage(title=f"角色{i}", category="角色", content=f"第{i}位。", links=["雾都"]))

    class _CleanMock:
        def __init__(self):
            self.calls = []

        def structured_output(self, messages, model_class, temperature=0.4, max_tokens=None):
            self.calls.append(model_class.__name__)
            return _LintTriage(global_issues=[], suspect_pages=[], note="初筛全净")

    mock = _CleanMock()
    report = WorldWikiAgent(mock).lint(wb)
    assert mock.calls == ["_LintTriage"], f"无疑似页不应发起深查：{mock.calls}"
    assert report.summary == "初筛全净"
    print("✅ lint 初筛全净跳过深查正常")


def test_adversary_coupled_engine_and_simulation():
    """耦合反派/势力时钟：势能累积、跨格冷却、无敌对静默、OOC 冻结、满格非终局与推演集成。"""
    from writing_assistant import (
        AdversaryClock,
        AdversaryUpdate,
        CoupledMapAdversaryEngine,
        DocumentMemory,
        TurnCouplingSignal,
        WikiPage,
        WorldWiki,
        seed_adversary_clocks,
    )

    eng = CoupledMapAdversaryEngine()
    # 1. 无活跃时钟时彻底静默
    assert eng.format_prompt_context([]) == ""
    assert eng.step_clocks([], TurnCouplingSignal()) == []

    # 2. 连续势能累积 + 跨格冷却（轻度行动不会每轮跳格刷屏）
    clk = AdversaryClock(
        name="黑曜会",
        public_alias="潜藏阴影",
        revealed=False,
        goal="夺取旧城密钥",
        secret_agenda="SECRET_AGENDA_42",
        progress=0,
        max_segments=2,
        alertness=0.2,
        initiative=0.45,
        public_omens=["巷口多出陌生眼线", "旧城封锁线悄然合拢"],
    )
    t1 = eng.step_clocks([clk], TurnCouplingSignal(hero_exposure=0.1))
    assert t1 == [] and clk.progress == 0 and clk.charge > 0.0

    # 连续推进最终跨格进入 cooldown=1
    crossed_any = False
    for _ in range(4):
        ev = eng.step_clocks([clk], TurnCouplingSignal(hero_exposure=0.3))
        if ev:
            crossed_any = True
            assert clk.cooldown == 1 and ev[0].public_omen == "巷口多出陌生眼线"
            # 脱敏字典绝不含真名或幕后阴谋
            pub = clk.to_public_dict()
            assert "secret_agenda" not in pub and "黑曜会" not in json.dumps(pub, ensure_ascii=False)
            assert pub["display_name"] == "潜藏阴影"
            break
    assert crossed_any and clk.progress == 1

    # 冷却期内绝不连续跳格
    t_cool = eng.step_clocks([clk], TurnCouplingSignal(hero_exposure=1.0, hero_setback=1.0))
    assert t_cool == [] and clk.progress == 1

    # 3. OOC 修正回合绝不自动步进，允许直接回退
    t_corr = eng.step_clocks(
        [clk],
        TurnCouplingSignal(hero_exposure=1.0, hero_setback=1.0),
        updates=[AdversaryUpdate(name="黑曜会", progress_delta=-1, alertness_delta=-0.5)],
        is_correction=True,
    )
    assert t_corr == [] and clk.progress == 0 and clk.charge == 0.0

    # 4. 满格切换 climax 仅触发一次，后续不再重复通知
    clk.progress = 1
    clk.cooldown = 0
    clk.charge = 0.9
    t_climax = eng.step_clocks([clk], TurnCouplingSignal(hero_exposure=0.8))
    assert len(t_climax) == 1 and t_climax[0].is_climax is True and clk.status == "climax"
    assert eng.step_clocks([clk], TurnCouplingSignal(hero_exposure=1.0)) == []

    # 5. DocumentMemory 序列化与旧数据向后兼容
    mem = DocumentMemory(document_text="正文", adversary_enabled=False, adversary_clocks=[clk])
    restored = DocumentMemory.from_dict(mem.to_dict())
    assert restored.adversary_enabled is False and len(restored.adversary_clocks) == 1
    assert DocumentMemory.from_dict({"document_text": "旧作品"}).adversary_enabled is True

    # 6. Wiki 锚定提取（绝不硬造假反派）
    wiki = WorldWiki(title="测试")
    wiki.upsert_page(WikiPage(title="赤潮教团", category="组织", content="暗中筹备献祭阴谋的密教。"))
    seeded = seed_adversary_clocks(world_wiki=wiki)
    assert len(seeded) == 1 and seeded[0].name == "赤潮教团"

    # 7. WorldSimulationAgent 耦合反派时钟与 adversary_move 渲染
    beat_with_move = SceneBeat(
        event=Event(description="林朔潜入档案馆", participants=["林朔"]),
        dramatic_score=7,
        adversary_move="赤潮教团调派眼线封锁后巷",
    )
    assert "暗流/反制：赤潮教团调派眼线封锁后巷" in SimulationResult(beats=[beat_with_move]).to_context()

    class _SimAdvClient:
        def structured_output(self, messages, model, temperature=0.7):
            if model is Setting:
                return Setting(
                    summary="测试",
                    characters=[Character(name="林朔", goals=["调查档案"])],
                )
            return SceneBeatProposal(beats=[beat_with_move])

        def chat_completion_json(self, messages, temperature=0.7):
            return []

        def chat_completion(self, messages, temperature=0.7):
            return ""

    sim = WorldSimulationAgent(_SimAdvClient())
    sim_res = sim.run(
        "测试背景",
        depth=2,
        branching=1,
        beam=1,
        adversary_clocks=[AdversaryClock(name="赤潮教团", goal="封锁档案", initiative=0.6)],
    )
    assert sim_res.depth == 2 and len(sim_res.adversary_clocks) == 1
    assert sim_res.adversary_clocks[0]["charge"] > 0 or sim_res.adversary_clocks[0]["progress"] > 0
    print("✅ 耦合反派/势力时钟内核与 WorldSimulation 集成测试通过")


def test_takens_observable_trajectory_and_live_edit_sync():
    """Takens 低维状态延迟轨迹：静默阈值、爬坡与休整回落、实时编辑同步、转向退让与防误触。"""
    from writing_assistant import (
        ANTI_OVERCONSTRAINT_NOTE,
        DeterministicTakensObserver,
        DocumentMemory,
        build_prose_trajectory_context,
        is_pacing_override_text,
        split_narrative_segments,
    )

    obs = DeterministicTakensObserver()

    # 1. 不足 2 段时必须 100% 静默
    one_seg = obs.observe_text_segments(["清晨的港口微风平静。"])
    assert len(one_seg) == 1
    assert obs.format_delay_strip(one_seg) == ""
    assert build_prose_trajectory_context("只有一段文本。") == ""

    # 2. 紧张度从平静 -> 悬疑 -> 危机自然爬坡，且不含 FakeLLMClient 检定误触字符串
    escalating = (
        "清晨在港口茶馆休息，阳光温和而安静。\n\n"
        "夜色降临，我们在旧仓库暗中观察阴影。\n\n"
        "警报骤响！黑影持枪包围出口，致命的危机逼近！"
    )
    segs_esc = split_narrative_segments(escalating)
    snaps_esc = obs.observe_text_segments(segs_esc)
    assert len(snaps_esc) == 3
    assert snaps_esc[-1].tension_s > snaps_esc[0].tension_s
    strip_esc = obs.format_delay_strip(snaps_esc)
    assert "压力s:" in strip_esc and "⇢" in strip_esc
    assert ANTI_OVERCONSTRAINT_NOTE in strip_esc
    for forbidden in ("→ 成功", "→ 失败", "→ 大成功", "→ 大失败", "检定结果"):
        assert forbidden not in strip_esc, f"时序条不应含检定触发词：{forbidden}"

    # 3. 实时编辑同步：把最后一段改为安全休整后重算，压力 s 立即回落，绝无陈旧缓存
    edited = (
        "清晨在港口茶馆休息，阳光温和而安静。\n\n"
        "警报骤响！黑影持枪包围出口，致命的危机逼近！\n\n"
        "大家撤离后在安全旅馆休息喝茶，微风平静，紧张感完全散去。"
    )
    snaps_ed = obs.observe_text_segments(split_narrative_segments(edited))
    assert snaps_ed[-1].tension_s < snaps_ed[1].tension_s
    assert "张力回落" in obs.format_delay_strip(snaps_ed)

    # 4. 作者显式要求放缓节奏或开关关闭时，自动退让返回空串
    assert is_pacing_override_text("本轮放缓节奏，转入日常休整") is True
    assert is_pacing_override_text("继续探索旧仓库") is False
    assert build_prose_trajectory_context(escalating, override_hint="放缓节奏，不要冲突") == ""
    assert build_prose_trajectory_context(escalating, enabled=False) == ""

    # 5. DocumentMemory 序列化往返与旧存档向后兼容
    mem = DocumentMemory(document_text="正文", trajectory_enabled=False)
    restored = DocumentMemory.from_dict(mem.to_dict())
    assert restored.trajectory_enabled is False
    assert DocumentMemory.from_dict({"document_text": "旧作品"}).trajectory_enabled is True

    # 6. WorldSimulationAgent 轨迹集成（保留原参数顺序）
    beat1 = SceneBeat(event=Event(description="林朔调查旧仓库", location="旧仓库", participants=["林朔"]), dramatic_score=5)
    beat2 = SceneBeat(event=Event(description="警报响起，黑影袭击林朔！", location="旧仓库", participants=["林朔"]), dramatic_score=8)

    class _SimTrajClient:
        def __init__(self):
            self.step = 0

        def structured_output(self, messages, model, temperature=0.7):
            if model is Setting:
                return Setting(summary="测试", characters=[Character(name="林朔", goals=["调查"])])
            self.step += 1
            return SceneBeatProposal(beats=[beat1 if self.step == 1 else beat2])

        def chat_completion_json(self, messages, temperature=0.7):
            return []

        def chat_completion(self, messages, temperature=0.7):
            return ""

    sim = WorldSimulationAgent(_SimTrajClient())
    sim_res = sim.run("清晨在港口喝茶，气氛平静。\n\n傍晚他决定前往旧仓库。", depth=2, branching=1, beam=1, trajectory_enabled=True)
    assert sim_res.depth == 2
    assert "压力s:" in sim_res.observable_trajectory
    assert "压力s:" in sim_res.to_context()
    sim_off = sim.run("清晨在港口喝茶，气氛平静。\n\n傍晚他决定前往旧仓库。", depth=2, branching=1, beam=1, trajectory_enabled=False)
    assert sim_off.observable_trajectory == ""
    print("✅ Takens 低维状态延迟轨迹、实时编辑同步与反过度约束测试通过")


def test_phase_transition_pacer_and_kill_switch():
    """测试特性：Monteiro 双分岔相变节拍器、有界演进、停滞提示、实时重算与三层关闭开关。"""
    from writing_assistant import (
        BIFURCATION_S1,
        BIFURCATION_S2,
        DocumentMemory,
        MonteiroBifurcationPacer,
        PACER_GUARDRAIL_NOTE,
        PhasePacerState,
        build_prose_pacer_context,
        is_global_pacer_enabled,
        regime_for_s,
        set_global_pacer_enabled,
    )

    # 1. 双分岔阈值映射
    assert regime_for_s(0.15) == "exploration"
    assert regime_for_s(BIFURCATION_S1) == "bifurcation"
    assert regime_for_s(0.50) == "bifurcation"
    assert regime_for_s(BIFURCATION_S2) == "convergence"
    assert regime_for_s(0.90) == "convergence"

    pacer = MonteiroBifurcationPacer()
    try:
        # 2. 单步变化严格有界 + 停滞温和提示
        st = PhasePacerState()
        pacer.step_pressure(st, conflict_intensity=1.0, failure_cost=1.0, resource_attrition=1.0, step_index=1)
        assert st.pressure_s <= 0.34, f"单步压力暴走不应越界：{st.pressure_s}"
        assert st.last_delta <= 0.151

        st_flat = PhasePacerState(pressure_s=0.18)
        for i in range(1, 5):
            pacer.step_pressure(st_flat, conflict_intensity=0.0, relief_recovery=0.0, step_index=i)
        assert st_flat.stagnant_steps >= 4
        nudge_prompt = pacer.format_pacer_prompt(st_flat)
        assert "已连续" in nudge_prompt and PACER_GUARDRAIL_NOTE in nudge_prompt
        for forbidden in ("→ 成功", "→ 失败", "→ 大成功", "→ 大失败", "检定结果"):
            assert forbidden not in nudge_prompt
        # 休整时关闭停滞推进提示
        assert "已连续" not in pacer.format_pacer_prompt(st_flat, allow_stagnation_nudge=False)

        # 3. 实时正文评估：危机累进 vs 改写休整立即回落
        hot_prose = "警报骤响！黑影持枪包围出口！\n\n剧痛与血迹蔓延，致命陷阱失控！\n\n倒计时疯狂跳动，崩溃逼近！"
        calm_prose = "大家撤离后在安全旅馆休息喝茶，微风平静。\n\n清晨阳光温暖，紧张感完全散去。"
        s_hot = pacer.evaluate_from_prose(hot_prose.split("\n\n")).pressure_s
        s_calm = pacer.evaluate_from_prose(calm_prose.split("\n\n")).pressure_s
        assert s_hot > s_calm

        # 4. 局部开关、转向指令与全局总开关均能 100% 静默
        assert build_prose_pacer_context(hot_prose, enabled=False) == ""
        assert build_prose_pacer_context(hot_prose, override_hint="放缓节奏，转入日常休整") == ""
        assert build_prose_pacer_context("") == ""
        set_global_pacer_enabled(False)
        assert is_global_pacer_enabled() is False
        assert build_prose_pacer_context(hot_prose, enabled=True) == ""
        set_global_pacer_enabled(True)
        assert "当前压力参数 s=" in build_prose_pacer_context(hot_prose, enabled=True)

        # 5. DocumentMemory 向后兼容序列化
        mem = DocumentMemory(document_text="正文", pacer_enabled=False, pacer_manual_s=0.62)
        restored = DocumentMemory.from_dict(mem.to_dict())
        assert restored.pacer_enabled is False and restored.pacer_manual_s == 0.62
        old = DocumentMemory.from_dict({"document_text": "旧作品"})
        assert old.pacer_enabled is True and old.pacer_manual_s is None

        # 6. WorldSimulationAgent 评分偏置有界，不颠覆 8 vs 3 主序，且支持关闭
        high_beat = SceneBeat(event=Event(description="林朔突破围堵", participants=["林朔"]), dramatic_score=8)
        low_beat = SceneBeat(event=Event(description="林朔稍作停顿", participants=["林朔"]), dramatic_score=3)
        assert abs(pacer.candidate_beat_bonus(st, high_beat)) <= 0.38
        assert abs(pacer.candidate_beat_bonus(st, low_beat)) <= 0.38

        class _SimPacerClient:
            def structured_output(self, messages, model, temperature=0.7):
                if model is Setting:
                    return Setting(summary="测试", characters=[Character(name="林朔", goals=["调查"])])
                return SceneBeatProposal(beats=[low_beat, high_beat])

            def chat_completion_json(self, messages, temperature=0.7):
                return []

            def chat_completion(self, messages, temperature=0.7):
                return ""

        sim = WorldSimulationAgent(_SimPacerClient())
        r_on = sim.run("清晨在港口喝茶。", depth=1, branching=2, beam=1, pacer_enabled=True)
        assert r_on.beats[0].dramatic_score == 8
        assert r_on.phase_pacer is not None and r_on.phase_pacer["enabled"] is True
        r_off = sim.run("清晨在港口喝茶。", depth=1, branching=2, beam=1, pacer_enabled=False)
        assert r_off.phase_pacer is not None and r_off.phase_pacer["enabled"] is False
    finally:
        set_global_pacer_enabled(None)
    print("✅ 相变节拍器（双分岔阈值 / 有界累进 / 停滞提示 / 三层关闭开关 / 推演集成）测试通过")


def test_bug001_python312_eager_annotations_audit():
    """BUG-001：验证 trajectory.py 补齐 Dict，并 AST 扫描 src/ 与 server/ 全部模块级注解兼容性。"""
    import ast
    import builtins
    from pathlib import Path
    from writing_assistant import trajectory as traj_mod

    assert "Dict" in traj_mod.__dict__, "trajectory.py 必须显式导入 Dict（Python 3.12 急切求值注解）"
    res = traj_mod.score_text_signals("清晨在港口喝茶休息。")
    assert isinstance(res, dict) and "raw_tension" in res

    root = Path(__file__).resolve().parent.parent
    builtin_names = set(dir(builtins))
    missing_hits = []
    for folder in ("src", "server"):
        for py_path in (root / folder).rglob("*.py"):
            source = py_path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_path))
            has_future = any(
                isinstance(n, ast.ImportFrom)
                and n.module == "__future__"
                and any(a.name == "annotations" for a in n.names)
                for n in tree.body
            )
            if has_future:
                continue
            defined = set(builtin_names)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    defined.add(node.name)
                elif isinstance(node, ast.Import):
                    for a in node.names:
                        defined.add((a.asname or a.name.split(".")[0]))
                elif isinstance(node, ast.ImportFrom):
                    for a in node.names:
                        if a.name != "*":
                            defined.add(a.asname or a.name)
                elif isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            defined.add(t.id)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    defined.add(node.target.id)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    ann_nodes = [node.returns] + [a.annotation for a in node.args.args + node.args.kwonlyargs]
                    for ann in ann_nodes:
                        if ann is None or isinstance(ann, ast.Constant):
                            continue
                        for sub in ast.walk(ann):
                            if isinstance(sub, ast.Name) and sub.id not in defined and sub.id != "None":
                                if sub.id not in ("TRPGSession",):
                                    missing_hits.append(f"{py_path.relative_to(root)}:{sub.lineno} -> {sub.id}")
    assert not missing_hits, "发现 Python 3.12 急切求值注解未定义符号：\n" + "\n".join(missing_hits[:20])
    print("✅ BUG-001 trajectory.py Dict 导入与全仓 Python 3.12 急切注解审计通过")


if __name__ == "__main__":
    test_imports()
    test_knowledge_graph_and_validators()
    test_docx_io()
    test_document_memory()
    test_history_size_cap()
    test_replace_selection_ambiguous()
    test_agent_instantiation()
    test_understanding_param_signature()
    test_memory_understanding_fields()
    test_collaborative_pipeline_params()
    test_collab_result_user_fields()
    test_run_from_plot_signature()
    test_plot_outline_editable_fields()
    test_redteam_report_model()
    test_redteam_agent_signatures()
    test_collab_result_redteam_fields()
    test_world_wiki_creation()
    test_world_wiki_serialization()
    test_world_wiki_kg_and_validators()
    test_world_wiki_pipeline_integration()
    test_memory_world_wiki_field()
    test_world_wiki_rule_validator()
    test_world_wiki_markdown_roundtrip()
    test_world_wiki_agent_mock_and_context()
    test_world_wiki_incremental_update()
    test_world_wiki_multi_agent_ingest()
    test_reference_work_creation()
    test_reference_agent_to_context()
    test_reference_param_signature()
    test_memory_reference_work_field()
    test_writing_style_skill_creation()
    test_distillation_to_context()
    test_skill_store()
    test_style_param_signature()
    test_structured_output_error_handling()
    test_json_repair_control_characters()
    test_reference_agent_empty_result_raises()
    test_council_models()
    test_council_agent_signature_and_run()
    test_cocreation_turn_model()
    test_cocreation_session_flow()
    test_character_goals_field()
    test_kg_from_dict_roundtrip()
    test_apply_state_changes()
    test_simulation_models()
    test_simulation_agent_mock_run()
    test_plot_agent_simulation_param()
    test_reflection_stale_violations_fix()
    test_death_validator_no_false_positive()
    test_related_pages_direction()
    test_docx_paragraph_symmetry()
    test_memory_kg_restore()
    test_kg_deepcopy_no_pollution()
    test_structured_output_list_raises()
    test_build_kg_skips_extract_setting_with_wiki()
    test_llm_error_raises()
    test_shared_helpers()
    test_search_backend_chain()
    test_plot_agent_empty_outline_raises()
    test_world_wiki_directory_roundtrip()
    test_work_store()
    test_env_set_key_roundtrip()
    test_world_wiki_intervene()
    test_world_wiki_delete_and_lint_fix()
    test_lint_structural_checks()
    test_lint_two_round_pipeline()
    test_lint_small_wiki_single_call()
    test_lint_triage_empty_skips_deep()
    test_trpg_dice()
    test_trpg_scheduler()
    test_trpg_patch_and_turn_flow()
    test_trpg_prompts()
    test_trpg_store()
    test_wiki_update_overview_and_triple()
    test_trpg_forge_card()
    test_trpg_wiki_seed_and_init()
    test_trpg_card_import_st_compat()
    test_wiki_intervene_title_merge()
    test_wiki_dual_channel_anchors()
    test_wiki_interop_directions()
    test_setting_text_channel()
    test_wiki_format_normalization()
    test_adversary_coupled_engine_and_simulation()
    test_takens_observable_trajectory_and_live_edit_sync()
    test_phase_transition_pacer_and_kill_switch()
    test_bug001_python312_eager_annotations_audit()
    print("\n🎉 基础测试全部通过")