"""世界wiki：维基百科式的世界设定知识库，替代旧版世界书。

每个设定条目是一个 WikiPage（信息框 + Markdown 正文 + 交叉链接），
按类别组织（概况/角色/地点/规则/科技/组织/事件/概念）。
LLM 负责维护页面（ingest/refine/lint/update），结构化信息框继续驱动符号校验与世界推演。

页面格式规范（normalize_content_format 在构造与 upsert 时强制归一）：
首段无标题导语；小节一律使用 ### 三级标题，不使用其他级别。

支持两种序列化：
- to_dict/from_dict：JSON 持久化（memory 导出）
- to_markdown_editable/from_markdown_editable：可逆 Markdown，供人工浏览与整本编辑
"""

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from .knowledge_graph import StoryKnowledgeGraph
from .models import Character, Location, WorldRule


WIKI_CATEGORIES = ["概况", "角色", "地点", "规则", "科技", "组织", "事件", "概念"]

# Markdown 元信息注释块标记：<!--wiki {...}-->
_WIKI_META_PATTERN = re.compile(r"<!--wiki\s*(\{.*?\})\s*-->", re.S)

# 文件名非法字符（Windows 规则 + 控制字符）
_FILENAME_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _new_page_id(category: str, title: str) -> str:
    """由类别与标题生成稳定 page_id。"""
    slug = re.sub(r"\s+", "_", title.strip())
    return f"{category}_{slug}"


def _str_list(value) -> List[str]:
    """把信息框取值兼容为字符串列表（str 按逗号切分，None 为空列表）。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.replace("，", ",").split(",") if v.strip()]
    return [str(v) for v in value]


_HEADING_LINE = re.compile(r"^#{1,6}\s+(.*\S)\s*$")
# 独占一行的伪标题（**短文本**，≤30 字且不以句读结尾）
_PSEUDO_HEADING = re.compile(r"^\*\*([^*]{1,30})\*\*\s*$")
_PSEUDO_ENDING = tuple("。！？：；.!?…")


def normalize_content_format(content: str) -> str:
    """统一维基页面正文格式（确定性，逐行处理）。

    - 任意级别标题行（#{1,6} xxx）→ 统一改写为 `### xxx`；
      顺带修复正文 `#` 一级标题会被 Markdown 解析器误判为页面标题的隐患。
    - 独占一行的伪标题（`**短文本**`）→ `### 短文本`。
    - 其余行（含行内加粗、列表、表格）原样保留。
    """
    if not content:
        return content or ""
    lines = []
    for line in content.splitlines():
        m = _HEADING_LINE.match(line.strip())
        if m:
            lines.append(f"### {m.group(1).strip()}")
            continue
        m2 = _PSEUDO_HEADING.match(line.strip())
        if m2 and not m2.group(1).rstrip().endswith(_PSEUDO_ENDING):
            lines.append(f"### {m2.group(1).strip()}")
            continue
        lines.append(line)
    return "\n".join(lines)


class WikiPage(BaseModel):
    """维基页面：信息框（结构化字段）+ Markdown 正文 + 交叉链接。"""

    page_id: str = Field(default="", description="页面唯一标识（留空则由类别+标题生成）")
    title: str = Field(..., description="页面标题")
    category: str = Field(default="概念", description="页面类别：" + "/".join(WIKI_CATEGORIES))
    infobox: Dict[str, Any] = Field(default_factory=dict, description="结构化信息框（角色：species/status/abilities/goals/aliases/affiliations；规则：description/scope/exceptions；地点：properties）")
    content: str = Field(default="", description="Markdown 正文（导语 + ### 小标题分节）")
    links: List[str] = Field(default_factory=list, description="交叉引用的页面标题")
    updated_at: str = Field(default="", description="最近更新时间")

    @field_validator("content")
    @classmethod
    def _normalize_content(cls, v: str) -> str:
        """构造时强制归一正文格式（### 小标题）。"""
        return normalize_content_format(v)

    def normalized_id(self) -> str:
        """返回规范 page_id（缺省时由类别+标题生成）。"""
        return self.page_id.strip() or _new_page_id(self.category, self.title)

    def one_liner(self, max_len: int = 60) -> str:
        """正文首行摘要，供目录页使用。"""
        for line in self.content.strip().splitlines():
            line = line.strip().lstrip("#").strip()
            if line:
                return line[:max_len]
        return "（暂无内容）"


class WorldWiki(BaseModel):
    """世界wiki：维基百科式的世界设定知识库。

    Attributes:
        title: 世界名称。
        pages: 全部维基页面。
        log: 维护日志（append-only，带时间戳）。
        version: 版本号，每次变更递增。
    """

    title: str = Field(default="未命名世界", description="世界名称")
    pages: List[WikiPage] = Field(default_factory=list, description="全部维基页面")
    log: List[str] = Field(default_factory=list, description="维护日志（append-only）")
    version: int = Field(default=1, description="版本号")
    source_doc_len: int = Field(default=0, description="上次主文本摄入/更新时的文档长度锚点")
    source_doc_md5: str = Field(default="", description="上次主文本摄入/更新时文档前缀的 MD5")
    source_setting_len: int = Field(default=0, description="上次设定文本摄入/天意干预时的长度锚点")
    source_setting_md5: str = Field(default="", description="上次设定文本摄入/天意干预时的 MD5")

    # ------------------------------------------------------------------ #
    #  序列化（JSON）
    # ------------------------------------------------------------------ #
    def to_dict(self) -> Dict[str, Any]:
        """序列化为字典（用于持久化到 JSON）。"""
        return {
            "title": self.title,
            "pages": [p.model_dump() for p in self.pages],
            "log": list(self.log),
            "version": self.version,
            "source_doc_len": self.source_doc_len,
            "source_doc_md5": self.source_doc_md5,
            "source_setting_len": self.source_setting_len,
            "source_setting_md5": self.source_setting_md5,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorldWiki":
        """从字典反序列化。"""
        return cls(
            title=data.get("title", "未命名世界"),
            pages=[WikiPage(**p) for p in data.get("pages", [])],
            log=list(data.get("log", [])),
            version=data.get("version", 1),
            source_doc_len=data.get("source_doc_len", 0),
            source_doc_md5=data.get("source_doc_md5", ""),
            source_setting_len=data.get("source_setting_len", 0),
            source_setting_md5=data.get("source_setting_md5", ""),
        )

    # ------------------------------------------------------------------ #
    #  页面 CRUD
    # ------------------------------------------------------------------ #
    def get_page(self, page_id: str) -> Optional[WikiPage]:
        """按 page_id 取页面，不存在返回 None。"""
        for page in self.pages:
            if page.normalized_id() == page_id:
                return page
        return None

    def find_by_title(self, title: str) -> Optional[WikiPage]:
        """按标题取页面，不存在返回 None。"""
        for page in self.pages:
            if page.title == title:
                return page
        return None

    def upsert_page(self, page: WikiPage, touch: bool = True) -> None:
        """新增或替换页面（按 page_id 匹配），自增版本并记录时间。

        入库前强制归一正文格式（覆盖「直接赋值后 upsert」的绕过路径）。
        """
        page.content = normalize_content_format(page.content)
        if touch:
            page.updated_at = datetime.now().isoformat()
        pid = page.normalized_id()
        for i, existing in enumerate(self.pages):
            if existing.normalized_id() == pid:
                self.pages[i] = page
                self.version += 1
                return
        self.pages.append(page)
        self.version += 1

    def remove_page(self, page_id: str) -> bool:
        """按 page_id 删除页面，返回是否删除成功。"""
        for i, page in enumerate(self.pages):
            if page.normalized_id() == page_id:
                self.pages.pop(i)
                self.version += 1
                return True
        return False

    def log_entry(self, text: str) -> None:
        """追加一条维护日志。"""
        stamp = datetime.now().strftime("%Y-%m-%dT%H:%M")
        self.log.append(f"[{stamp}] {text}")

    # ------------------------------------------------------------------ #
    #  增量更新：来源锚点与新增文本检测
    # ------------------------------------------------------------------ #
    def mark_source(self, document_text: str) -> None:
        """记录主文本来源锚点（摄入/更新后调用），供下次增量检测使用。"""
        self.source_doc_len = len(document_text)
        self.source_doc_md5 = hashlib.md5(document_text.encode("utf-8")).hexdigest()

    def mark_setting_source(self, setting_text: str) -> None:
        """记录设定文本来源锚点（摄入/天意干预后调用）。"""
        self.source_setting_len = len(setting_text)
        self.source_setting_md5 = hashlib.md5(setting_text.encode("utf-8")).hexdigest()

    def setting_changed(self, setting_text: str) -> bool:
        """判定设定文本相对锚点是否有变化（无锚点且文本非空视为有变化）。"""
        if not setting_text.strip():
            return False
        if not self.source_setting_md5:
            return True
        return (
            len(setting_text) != self.source_setting_len
            or hashlib.md5(setting_text.encode("utf-8")).hexdigest() != self.source_setting_md5
        )

    def extract_new_text(
        self,
        document_text: str,
        max_chars: int = 3000,
    ) -> Tuple[str, str]:
        """检测自上次摄入/更新以来的新增文本。

        Returns:
            (新增文本, 模式)：模式为 "none"（无新增）/ "append"（纯追加）/
            "modified"（中部有改动，取末尾窗口兜底）。
        """
        if not document_text.strip():
            return "", "none"
        # 从未记录来源（旧数据迁移等场景）：取末尾窗口
        if not self.source_doc_md5 or self.source_doc_len == 0:
            return document_text[-max_chars:].strip(), "append"
        prefix = document_text[:self.source_doc_len]
        if hashlib.md5(prefix.encode("utf-8")).hexdigest() == self.source_doc_md5:
            new_text = document_text[self.source_doc_len:].strip()
            return (new_text, "append") if new_text else ("", "none")
        # 文档中部有改动（或变短）：无法精确定位，取末尾窗口交由 LLM 刷新相关页面
        return document_text[-max_chars:].strip(), "modified"

    # ------------------------------------------------------------------ #
    #  视图与访问器
    # ------------------------------------------------------------------ #
    def overview_page(self) -> Optional[WikiPage]:
        """返回概况主页（类别为「概况」的第一页）。"""
        for page in self.pages:
            if page.category == "概况":
                return page
        return None

    def pages_by_category(self, category: str) -> List[WikiPage]:
        """返回某类别的全部页面。"""
        return [p for p in self.pages if p.category == category]

    def stats(self) -> Dict[str, int]:
        """返回统计信息。"""
        return {
            "pages": len(self.pages),
            "rules": len(self.pages_by_category("规则")),
            "characters": len(self.pages_by_category("角色")),
            "locations": len(self.pages_by_category("地点")),
            "version": self.version,
        }

    def world_rules(self) -> List[WorldRule]:
        """规则页 → WorldRule 列表（符号校验的唯一规则来源）。"""
        rules = []
        for page in self.pages_by_category("规则"):
            description = str(page.infobox.get("description") or "").strip()
            if not description:
                fallback = page.one_liner(200)
                description = "" if fallback == "（暂无内容）" else fallback
            if not description:
                continue  # 无描述的规则页不产出垃圾规则
            scope = str(page.infobox.get("scope") or "全局")
            exceptions = _str_list(page.infobox.get("exceptions"))
            rules.append(WorldRule(description=description, scope=scope, exceptions=exceptions))
        return rules

    def characters(self) -> List[Character]:
        """角色页 → Character 列表。"""
        chars = []
        for page in self.pages_by_category("角色"):
            box = page.infobox
            status = str(box.get("status") or "存活")
            if status not in ("存活", "死亡", "失踪", "未知"):
                status = "存活"
            species = str(box.get("species") or "人类")
            chars.append(Character(
                name=page.title,
                aliases=_str_list(box.get("aliases")),
                species=species,
                status=status,
                abilities=_str_list(box.get("abilities")),
                goals=_str_list(box.get("goals")),
                affiliations=_str_list(box.get("affiliations")),
                description=page.one_liner(200),
            ))
        return chars

    def locations(self) -> List[Location]:
        """地点页 → Location 列表。"""
        locs = []
        for page in self.pages_by_category("地点"):
            locs.append(Location(
                name=page.title,
                description=page.one_liner(200),
                properties=_str_list(page.infobox.get("properties")),
            ))
        return locs

    def to_knowledge_graph(self) -> StoryKnowledgeGraph:
        """编译为知识图谱：规则/角色/地点页馈入，其余类别仅作展示与上下文。"""
        kg = StoryKnowledgeGraph()
        for rule in self.world_rules():
            kg.add_rule(rule)
        for char in self.characters():
            kg.add_character(char)
        for loc in self.locations():
            kg.add_location(loc)
        return kg

    def to_context(self, max_chars: int = 1500) -> str:
        """生成注入创作 Agent 的 wiki 摘要（概况页正文 + 各类别一行目）。"""
        parts = []
        overview = self.overview_page()
        if overview and overview.content.strip():
            parts.append(overview.content.strip())
        for category in WIKI_CATEGORIES:
            if category == "概况":
                continue
            pages = self.pages_by_category(category)
            if pages:
                lines = "\n".join(f"- {p.title}：{p.one_liner(40)}" for p in pages)
                parts.append(f"【{category}】\n{lines}")
        digest = "\n\n".join(parts)
        if len(digest) > max_chars:
            digest = digest[:max_chars].rstrip() + "……"
        return f"【世界wiki】\n{digest}" if digest.strip() else ""

    def index_markdown(self) -> str:
        """生成目录页 Markdown（按类别分组 + 一行摘要，无 LLM 调用）。"""
        lines = [f"# 🌐 {self.title} · 世界wiki 目录 v{self.version}", ""]
        for category in WIKI_CATEGORIES:
            pages = self.pages_by_category(category)
            if not pages:
                continue
            lines.append(f"## {category}（{len(pages)}）")
            for p in pages:
                lines.append(f"- **{p.title}** — {p.one_liner()}")
            lines.append("")
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    #  Markdown 导出与可逆编辑
    # ------------------------------------------------------------------ #
    @staticmethod
    def _page_to_md(page: WikiPage) -> str:
        """单页 → 可逆 Markdown（元信息注释块 + 标题 + 正文）。"""
        meta = json.dumps(
            {
                "page_id": page.normalized_id(),
                "category": page.category,
                "links": page.links,
                "infobox": page.infobox,
            },
            ensure_ascii=False,
        )
        body = page.content.strip() or "（暂无内容）"
        return f"<!--wiki {meta}-->\n# {page.title}\n\n{body}"

    def to_markdown_editable(self) -> str:
        """全量导出为可人工编辑的 Markdown（目录区 + 全部页面块）。"""
        parts = [
            "<!--wiki-index 本目录由系统生成，保存时会自动重建，手工修改无效 -->\n"
            + self.index_markdown(),
        ]
        parts.extend(self._page_to_md(page) for page in self._pages_ordered())
        return "\n\n---\n\n".join(parts) + "\n"

    def _pages_ordered(self) -> List[WikiPage]:
        """按类别顺序返回全部页面。"""
        return [p for category in WIKI_CATEGORIES for p in self.pages_by_category(category)]

    @classmethod
    def _md_to_page(cls, meta_text: str, body: str) -> WikiPage:
        """解析单个页面块；元信息非法时抛 ValueError。"""
        try:
            meta = json.loads(meta_text)
        except Exception as e:
            raise ValueError(f"元信息 JSON 解析失败：{e}")
        lines = body.strip().splitlines()
        title = ""
        content_lines = lines
        if lines and lines[0].strip().startswith("# "):
            title = lines[0].strip()[2:].strip()
            content_lines = lines[1:]
        if not title:
            raise ValueError("页面缺少「# 标题」行")
        content = "\n".join(content_lines).strip()
        if content == "（暂无内容）":
            content = ""
        return WikiPage(
            page_id=str(meta.get("page_id", "")),
            title=title,
            category=str(meta.get("category", "概念")),
            links=[str(x) for x in meta.get("links", [])],
            infobox=dict(meta.get("infobox", {})),
            content=content,
            updated_at=datetime.now().isoformat(),
        )

    @classmethod
    def from_markdown_editable(cls, text: str, title: str = "未命名世界") -> "WorldWiki":
        """从人工编辑的 Markdown 重建 wiki。

        解析失败抛 ValueError（调用方应拒绝保存，保留原 wiki）。
        页面块之外的文本（目录区、分隔线）被忽略并在导出时重建。
        """
        pages: List[WikiPage] = []
        matches = list(_WIKI_META_PATTERN.finditer(text))
        if not matches:
            raise ValueError("未找到任何页面块（<!--wiki {...}--> 标记）")
        for i, m in enumerate(matches):
            body_start = m.end()
            body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body = text[body_start:body_end].strip()
            # 去掉块尾部分隔线（只剥整行 ---，不吃正文字符）
            if body.endswith("---"):
                body = body[:-3].rstrip()
            pages.append(cls._md_to_page(m.group(1), body))
        wiki = cls(title=title, pages=[], version=1)
        # 按 page_id 去重（后者覆盖前者，与 upsert 语义一致），不逐页抬版本号
        seen: Dict[str, WikiPage] = {}
        for page in pages:
            if page.category not in WIKI_CATEGORIES:
                page.category = "概念"
            seen[page.normalized_id()] = page
        wiki.pages = list(seen.values())
        return wiki

    def to_markdown(self) -> str:
        """导出为可读 Markdown（目录 + 全部页面，供下载）。"""
        parts = [self.index_markdown(), "---"]
        parts.extend(self._page_to_md(page) for page in self._pages_ordered())
        return "\n\n".join(parts)

    # ------------------------------------------------------------------ #
    #  目录序列化：wiki/ Markdown 文档集合（每页一文件）
    # ------------------------------------------------------------------ #
    @classmethod
    def _sanitize_filename(cls, name: str, max_len: int = 60) -> str:
        """把 page_id 清洗为合法文件名：非法字符→_，去首尾点，超长截断。"""
        cleaned = _FILENAME_ILLEGAL.sub("_", name).strip().strip(".")
        return (cleaned or "untitled")[:max_len]

    def page_filenames(self) -> Dict[str, str]:
        """page_id → 文件名映射；sanitize 后重名时追加短哈希后缀。"""
        mapping: Dict[str, str] = {}
        used: set = set()
        for page in self.pages:
            pid = page.normalized_id()
            fname = self._sanitize_filename(pid)
            if fname in used:
                suffix = hashlib.md5(pid.encode("utf-8")).hexdigest()[:6]
                fname = f"{fname}_{suffix}"
            used.add(fname)
            mapping[pid] = fname
        return mapping

    def to_directory(self, path) -> None:
        """把 wiki 写出为目录：每页一个 .md + index.md + log.md + meta.json。

        同时清理已删除页面的旧文件。文件格式与 Markdown 可逆编辑一致
        （<!--wiki {json}--> 元信息块 + 标题 + 正文），可被外部编辑器直接修改。
        """
        dir_path = Path(path)
        dir_path.mkdir(parents=True, exist_ok=True)
        filenames = self.page_filenames()

        for page in self.pages:
            pid = page.normalized_id()
            (dir_path / f"{filenames[pid]}.md").write_text(
                self._page_to_md(page) + "\n", encoding="utf-8"
            )

        expected = {f"{n}.md" for n in filenames.values()}
        for old in dir_path.glob("*.md"):
            if old.name not in expected and old.name not in ("index.md", "log.md"):
                old.unlink()

        (dir_path / "index.md").write_text(self.index_markdown() + "\n", encoding="utf-8")
        (dir_path / "log.md").write_text("\n".join(self.log) + "\n", encoding="utf-8")
        meta = {
            "title": self.title,
            "version": self.version,
            "source_doc_len": self.source_doc_len,
            "source_doc_md5": self.source_doc_md5,
            "source_setting_len": self.source_setting_len,
            "source_setting_md5": self.source_setting_md5,
        }
        (dir_path / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @classmethod
    def from_directory(cls, path, title: str = "未命名世界") -> "WorldWiki":
        """从 wiki/ 目录重建 wiki：逐页解析（无元信息块/坏文件跳过），恢复版本与来源锚点。"""
        dir_path = Path(path)
        wiki = cls(title=title, pages=[], version=1)
        if not dir_path.is_dir():
            return wiki

        pages: List[WikiPage] = []
        for md_file in sorted(dir_path.glob("*.md")):
            if md_file.name in ("index.md", "log.md"):
                continue
            text = md_file.read_text(encoding="utf-8")
            m = _WIKI_META_PATTERN.search(text)
            if not m:
                continue
            body = text[m.end():].strip()
            try:
                pages.append(cls._md_to_page(m.group(1), body))
            except ValueError:
                continue  # 坏文件容错跳过

        seen: Dict[str, WikiPage] = {}
        for page in pages:
            if page.category not in WIKI_CATEGORIES:
                page.category = "概念"
            seen[page.normalized_id()] = page
        wiki.pages = list(seen.values())

        log_path = dir_path / "log.md"
        if log_path.exists():
            wiki.log = [l for l in log_path.read_text(encoding="utf-8").splitlines() if l.strip()]

        meta_path = dir_path / "meta.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                wiki.title = meta.get("title") or wiki.title
                wiki.version = meta.get("version", 1)
                wiki.source_doc_len = meta.get("source_doc_len", 0)
                wiki.source_doc_md5 = meta.get("source_doc_md5", "")
                wiki.source_setting_len = meta.get("source_setting_len", 0)
                wiki.source_setting_md5 = meta.get("source_setting_md5", "")
            except Exception:
                pass
        return wiki

    # ------------------------------------------------------------------ #
    #  旧版世界书迁移
    # ------------------------------------------------------------------ #
    @classmethod
    def from_legacy_world_book(cls, data: Dict[str, Any]) -> "WorldWiki":
        """把旧版 WorldBook 字典（setting/custom_rules/version）迁移为世界wiki。"""
        setting = data.get("setting", {})
        wiki = cls(title=setting.get("title") or "未命名世界", version=data.get("version", 1))

        overview_content = setting.get("summary", "")
        plot = [p for p in setting.get("plot_outline", []) if str(p).strip()]
        if plot:
            overview_content += "\n\n## 剧情梗概\n" + "\n".join(f"- {p}" for p in plot)
        wiki.upsert_page(WikiPage(
            title=wiki.title,
            category="概况",
            infobox={"genre": setting.get("genre", "")},
            content=overview_content.strip() or "（从旧版世界书迁移）",
        ), touch=False)

        for char in setting.get("characters", []):
            wiki.upsert_page(WikiPage(
                title=char.get("name", "未命名角色"),
                category="角色",
                infobox={
                    "species": char.get("species", "人类"),
                    "status": char.get("status", "存活"),
                    "aliases": char.get("aliases", []),
                    "abilities": char.get("abilities", []),
                    "goals": char.get("goals", []),
                    "affiliations": char.get("affiliations", []),
                },
                content=char.get("description", ""),
            ), touch=False)

        for loc in setting.get("locations", []):
            wiki.upsert_page(WikiPage(
                title=loc.get("name", "未命名地点"),
                category="地点",
                infobox={"properties": loc.get("properties", [])},
                content=loc.get("description", ""),
            ), touch=False)

        for rule in list(setting.get("world_rules", [])) + list(data.get("custom_rules", [])):
            desc = rule.get("description", "").strip()
            if not desc:
                continue
            wiki.upsert_page(WikiPage(
                title=desc[:20],
                category="规则",
                infobox={
                    "description": desc,
                    "scope": rule.get("scope", "全局"),
                    "exceptions": rule.get("exceptions", []),
                },
                content=desc,
            ), touch=False)

        wiki.log_entry(f"migrate | 从旧版世界书 v{data.get('version', 1)} 迁移，共 {len(wiki.pages)} 页")
        return wiki
