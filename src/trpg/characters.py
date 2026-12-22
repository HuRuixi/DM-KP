"""统一角色库与多格式角色导入器。

统一管理跑团主角（PC Persona）、AI 同伴 / NPC（CharacterCard）、规则集数值表（CharacterSheet）
以及写作工坊 / 世界 Wiki 角色（writing_assistant.Character / WikiPage），支持跨模块互转与多格式导入：
- SillyTavern V1 / V2 / V3 / Pygmalion JSON
- SillyTavern PNG 角色卡图片（解析 tEXt / zTXt / iTXt 中的 chara / ccv3 Base64 块）
- 平台原生角色卡 / Persona / CharacterSheet / 批量角色数组 JSON
- 国内跑团常用骰娘 `.st` / `。st` 录卡属性串（自动推断 CoC7 / D&D5e / Cyberpunk RED 并建表）
- 世界 Wiki 角色页（JSON 或 <!--wiki--> 可逆 Markdown，支持整本批量提取角色页）
- 结构化 Markdown 人物设定卡
- 自由文本 LLM 设定直出锻造（可选自动生成对应规则集角色表）
"""

import base64
import json
import re
import struct
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from writing_assistant import Character as StoryCharacter
from writing_assistant import WikiPage, WorldWiki

from .card_smith import forge_card
from .cards import parse_card_json
from .models import CharacterCard, CharacterKind, CharacterSheet, Persona, Resource
from .rules import RULESETS, get_ruleset


def _slug_id(name: str) -> str:
    """由角色名生成安全稳定的角色 ID。"""
    cleaned = re.sub(r'[<>:"/\\|?*\s]+', "_", (name or "").strip()).strip("_")
    return cleaned or "unnamed"


def _now_iso() -> str:
    return datetime.now().isoformat()


def _normalize_str_list(val: Any) -> List[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [x.strip() for x in re.split(r"[,，、;/|\n]+", val) if x.strip()]
    return []


class CharacterImportResult(BaseModel):
    """统一角色导入结果。"""

    characters: List[CharacterCard] = Field(default_factory=list, description="解析出的统一角色列表")
    detected_format: str = Field(default="unknown", description="识别到的输入格式")
    warnings: List[str] = Field(default_factory=list, description="非致命提示信息")


# -------------------- 跨模块角色互转 --------------------


def normalize_character(
    card: CharacterCard,
    kind_hint: Optional[str] = None,
    ruleset_hint: Optional[str] = None,
    source_format: Optional[str] = None,
) -> CharacterCard:
    """补齐统一角色元数据字段（id / kind / ruleset / updated_at）。"""
    name = card.name.strip()
    if not name:
        raise ValueError("角色名不能为空")
    cid = (card.id or "").strip() or _slug_id(name)
    kind: CharacterKind = card.kind
    if kind_hint in ("pc", "companion", "npc", "any"):
        kind = kind_hint  # type: ignore[assignment]
    ruleset = (ruleset_hint or card.ruleset or "").strip().lower()
    if not ruleset and card.sheet is not None:
        ruleset = card.sheet.ruleset
    if card.sheet is not None and card.sheet.name != name:
        card.sheet = card.sheet.model_copy(update={"name": name})
    fmt = (source_format or card.source_format or "manual").strip()
    return card.model_copy(
        update={
            "id": cid,
            "name": name,
            "kind": kind,
            "ruleset": ruleset,
            "source_format": fmt,
            "updated_at": card.updated_at or _now_iso(),
        }
    )


def character_to_persona(card: CharacterCard, target_ruleset: Optional[str] = None) -> Persona:
    """将统一角色转换为开团玩家主角 Persona（若需角色表且当前无表，可按规则集补默认表）。"""
    desc_parts = []
    if card.description.strip():
        desc_parts.append(card.description.strip())
    if card.personality.strip() and card.personality.strip() not in card.description:
        desc_parts.append(f"性格：{card.personality.strip()}")
    sheet = CharacterSheet(**card.sheet.model_dump()) if card.sheet is not None else None
    if sheet is None and target_ruleset and target_ruleset in RULESETS and target_ruleset != "freeform":
        sheet = get_ruleset(target_ruleset).default_sheet(card.name)
    return Persona(
        name=card.name,
        description="\n".join(desc_parts).strip(),
        sheet=sheet,
    )


def character_from_persona(
    persona: Persona,
    kind: CharacterKind = "pc",
    tags: Optional[List[str]] = None,
    source_format: str = "persona",
) -> CharacterCard:
    """由玩家主角 Persona 构造统一角色记录。"""
    rs = persona.sheet.ruleset if persona.sheet is not None else ""
    card = CharacterCard(
        id=_slug_id(persona.name),
        name=persona.name.strip() or "主角",
        kind=kind,
        ruleset=rs,
        description=persona.description.strip(),
        tags=list(tags or []),
        sheet=CharacterSheet(**persona.sheet.model_dump()) if persona.sheet else None,
        source_format=source_format,
        updated_at=_now_iso(),
    )
    return normalize_character(card)


def character_to_story_character(card: CharacterCard) -> StoryCharacter:
    """转换为写作引擎知识图谱用的 StoryCharacter。"""
    status = card.status if card.status in ("存活", "死亡", "失踪", "未知") else "存活"
    return StoryCharacter(
        name=card.name,
        aliases=list(card.aliases),
        species=card.species or "人类",
        status=status,  # type: ignore[arg-type]
        abilities=list(card.abilities),
        goals=list(card.goals),
        affiliations=list(card.affiliations),
        description=card.description or card.personality,
    )


def character_from_story_character(
    char: StoryCharacter,
    kind: CharacterKind = "npc",
    source_format: str = "story_character",
) -> CharacterCard:
    """由写作引擎 StoryCharacter 构造统一角色记录。"""
    return normalize_character(
        CharacterCard(
            id=_slug_id(char.name),
            name=char.name,
            kind=kind,
            aliases=list(char.aliases),
            species=char.species or "人类",
            status=char.status or "存活",
            abilities=list(char.abilities),
            goals=list(char.goals),
            affiliations=list(char.affiliations),
            description=char.description,
            source_format=source_format,
            updated_at=_now_iso(),
        )
    )


def character_to_wiki_page(card: CharacterCard) -> WikiPage:
    """导出为标准世界 Wiki「角色」页面（含结构化 infobox）。"""
    infobox: Dict[str, Any] = {
        "species": card.species or "人类",
        "status": card.status or "存活",
    }
    if card.aliases:
        infobox["aliases"] = list(card.aliases)
    if card.abilities:
        infobox["abilities"] = list(card.abilities)
    if card.goals:
        infobox["goals"] = list(card.goals)
    if card.affiliations:
        infobox["affiliations"] = list(card.affiliations)

    lead = card.description.strip() or f"{card.name}是登场角色之一。"
    sections = [lead]
    if card.personality.strip():
        sections.append(f"### 性格与作风\n{card.personality.strip()}")
    if card.sheet is not None:
        rs = get_ruleset(card.sheet.ruleset)
        sections.append(f"### 能力与数值摘要\n{rs.sheet_summary(card.sheet)}")
    return WikiPage(
        title=card.name,
        category="角色",
        infobox=infobox,
        content="\n\n".join(sections),
        links=list(card.affiliations[:5]),
    )


def character_from_wiki_page(
    page: WikiPage,
    kind: CharacterKind = "npc",
    source_format: str = "wiki_page",
) -> CharacterCard:
    """从世界 Wiki「角色」页面提取统一角色记录。"""
    box = page.infobox or {}
    return normalize_character(
        CharacterCard(
            id=_slug_id(page.title),
            name=page.title,
            kind=kind,
            aliases=_normalize_str_list(box.get("aliases")),
            species=str(box.get("species") or "人类"),
            status=str(box.get("status") or "存活"),
            abilities=_normalize_str_list(box.get("abilities")),
            goals=_normalize_str_list(box.get("goals")),
            affiliations=_normalize_str_list(box.get("affiliations")),
            description=page.content.strip(),
            personality=str(box.get("personality") or ""),
            tags=["Wiki导入"],
            source_format=source_format,
            updated_at=_now_iso(),
        )
    )


# -------------------- 统一角色持久库 CharacterLibrary --------------------


class CharacterLibrary:
    """统一角色库：与 CardStore 共用底层 JSON 目录（100% 向后兼容 /api/cards 与旧存档）。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path_for_name(self, name: str) -> Path:
        safe = re.sub(r'[<>:"/\\|?*]', "_", name.strip()) or "unnamed"
        return self.root / f"{safe}.json"

    def list_all(
        self,
        kind: Optional[str] = None,
        ruleset: Optional[str] = None,
        query: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> List[CharacterCard]:
        """列出库中全部角色，支持按定位（kind）、规则集（ruleset）、关键词（query）和标签过滤。"""
        wanted_kind = (kind or "").strip().lower()
        wanted_rs = (ruleset or "").strip().lower()
        q = (query or "").strip().lower()
        wanted_tag = (tag or "").strip().lower()

        items: List[CharacterCard] = []
        for path in sorted(self.root.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                card = normalize_character(CharacterCard(**raw))
            except Exception:
                continue

            if wanted_kind and wanted_kind != "all":
                # kind=='any' 的通用角色在筛选 pc 或 companion 时同样匹配
                if card.kind != wanted_kind and card.kind != "any":
                    continue
            if wanted_rs and wanted_rs != "all":
                card_rs = (card.ruleset or (card.sheet.ruleset if card.sheet else "")).lower()
                if card_rs != wanted_rs:
                    continue
            if wanted_tag:
                if not any(t.lower() == wanted_tag for t in card.tags):
                    continue
            if q:
                haystack = " ".join(
                    [
                        card.name,
                        card.description,
                        card.personality,
                        " ".join(card.aliases),
                        " ".join(card.tags),
                    ]
                ).lower()
                if q not in haystack:
                    continue
            items.append(card)
        return items

    def get(self, id_or_name: str) -> Optional[CharacterCard]:
        """按角色 ID 或角色名精确加载角色。"""
        target = (id_or_name or "").strip()
        if not target:
            return None
        direct = self._path_for_name(target)
        if direct.is_file():
            try:
                return normalize_character(CharacterCard(**json.loads(direct.read_text(encoding="utf-8"))))
            except Exception:
                pass
        slug = _slug_id(target)
        for path in sorted(self.root.glob("*.json")):
            try:
                card = normalize_character(CharacterCard(**json.loads(path.read_text(encoding="utf-8"))))
                if card.id == target or card.id == slug or card.name == target:
                    return card
            except Exception:
                continue
        return None

    def save(self, card: CharacterCard) -> CharacterCard:
        """保存或覆盖角色（自动补齐 id 与 updated_at）。"""
        normalized = normalize_character(card.model_copy(update={"updated_at": _now_iso()}))
        # 若旧文件存在但改名，按新名称落盘
        self._path_for_name(normalized.name).write_text(
            normalized.model_dump_json(indent=2), encoding="utf-8"
        )
        return normalized

    def delete(self, id_or_name: str) -> bool:
        """按 ID 或名称删除角色。"""
        found = self.get(id_or_name)
        if found is None:
            return False
        path = self._path_for_name(found.name)
        if path.is_file():
            path.unlink()
            return True
        for p in self.root.glob("*.json"):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("name") == found.name or data.get("id") == found.id:
                    p.unlink()
                    return True
            except Exception:
                continue
        return False


# -------------------- 多格式解析器实现 --------------------

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# 骰娘 .st 属性串别名与规则集特征词
_COC_ATTRS = {"STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU"}
_CPRED_ATTRS = {"INT", "REF", "DEX", "TECH", "COOL", "WILL", "LUCK", "MOVE", "BODY", "EMP"}
_DND_ATTRS = {"STR", "DEX", "CON", "INT", "WIS", "CHA"}

_CN_STAT_MAP = {
    "力量": "STR",
    "体质": "CON",
    "体型": "SIZ",
    "敏捷": "DEX",
    "外貌": "APP",
    "智力": "INT",
    "灵感": "INT",
    "意志": "POW",
    "教育": "EDU",
    "感知": "WIS",
    "魅力": "CHA",
    "反应": "REF",
    "技术": "TECH",
    "冷静": "COOL",
    "移动": "MOVE",
    "体格": "BODY",
    "共情": "EMP",
    "生命": "HP",
    "体力": "HP",
    "魔法": "MP",
    "理智": "SAN",
    "san值": "SAN",
    "人性": "HUM",
    "幸运": "LUCK",
    "运势": "LUCK",
    "护甲": "AC",
    "先攻": "先攻",
}


def extract_png_chara_json(raw_bytes: bytes) -> str:
    """从 SillyTavern PNG 角色卡图片中提取嵌入的 JSON 字符串（支持 tEXt / zTXt / iTXt 的 chara / ccv3）。"""
    if not raw_bytes.startswith(_PNG_SIGNATURE):
        raise ValueError("不是有效的 PNG 图片文件")

    pos = len(_PNG_SIGNATURE)
    candidates: Dict[str, str] = {}
    while pos + 8 <= len(raw_bytes):
        length, chunk_type = struct.unpack(">I4s", raw_bytes[pos : pos + 8])
        pos += 8
        if pos + length + 4 > len(raw_bytes):
            break
        chunk_data = raw_bytes[pos : pos + length]
        pos += length + 4  # 跳过 CRC
        ctype = chunk_type.decode("ascii", errors="ignore")

        keyword = ""
        payload = ""
        if ctype == "tEXt" and b"\x00" in chunk_data:
            k_bytes, val_bytes = chunk_data.split(b"\x00", 1)
            keyword = k_bytes.decode("latin1", errors="ignore").strip().lower()
            payload = val_bytes.decode("latin1", errors="ignore").strip()
        elif ctype == "zTXt" and b"\x00" in chunk_data:
            k_bytes, rest = chunk_data.split(b"\x00", 1)
            keyword = k_bytes.decode("latin1", errors="ignore").strip().lower()
            if len(rest) >= 2 and rest[0] == 0:
                try:
                    payload = zlib.decompress(rest[1:]).decode("utf-8", errors="ignore").strip()
                except Exception:
                    payload = ""
        elif ctype == "iTXt" and b"\x00" in chunk_data:
            k_bytes, rest = chunk_data.split(b"\x00", 1)
            keyword = k_bytes.decode("latin1", errors="ignore").strip().lower()
            if len(rest) >= 2:
                comp_flag = rest[0]
                # 跳过 comp_method(1) + language_tag\0 + translated_keyword\0
                after_flags = rest[2:]
                parts = after_flags.split(b"\x00", 2)
                text_bytes = parts[-1]
                if comp_flag == 1:
                    try:
                        text_bytes = zlib.decompress(text_bytes)
                    except Exception:
                        text_bytes = b""
                payload = text_bytes.decode("utf-8", errors="ignore").strip()

        if keyword in ("ccv3", "chara") and payload:
            candidates[keyword] = payload
        if ctype == "IEND":
            break

    encoded = candidates.get("ccv3") or candidates.get("chara")
    if not encoded:
        raise ValueError("PNG 图片中未找到 SillyTavern 角色卡元数据（chara / ccv3）")

    # payload 可能是 Base64，也可能是直接的 JSON 文本
    if encoded.lstrip().startswith("{"):
        return encoded
    padded = encoded + "=" * (-len(encoded) % 4)
    try:
        return base64.b64decode(padded).decode("utf-8")
    except Exception as exc:
        raise ValueError(f"解码 PNG 角色卡 Base64 数据失败：{exc}") from exc


def _looks_like_st_dice(text: str) -> bool:
    stripped = text.strip()
    if re.search(r"(?:^|\n)\s*[.。]st\b", stripped, flags=re.I):
        return True
    return False


def parse_st_dice_character(
    text: str,
    default_name: str = "导入调查员",
    ruleset_hint: str = "",
    kind_hint: str = "pc",
) -> CharacterCard:
    """解析跑团骰娘 `.st` / `。st` 录卡指令串为带 CharacterSheet 的统一角色。

    支持示例：
      `.st 周明远 STR50 CON55 SIZ60 DEX60 POW60 HP11/11 SAN60/99 侦查65 聆听50`
      或配合前缀行：`姓名：陈烬\\n规则：cpred\\n简介：独行佣兵\\n.st INT6 REF7 DEX6 BODY7 EMP7 HP45/45 HUM70/70 手枪4`
    """
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    name = ""
    desc_lines: List[str] = []
    detected_rs = (ruleset_hint or "").strip().lower()
    st_body_parts: List[str] = []

    for ln in lines:
        m_name = re.match(r"^(?:姓名|角色名|名字|name)\s*[:：]\s*(.+)$", ln, flags=re.I)
        if m_name:
            name = m_name.group(1).strip()
            continue
        m_rs = re.match(r"^(?:规则|规则集|ruleset)\s*[:：]\s*(.+)$", ln, flags=re.I)
        if m_rs:
            raw_rs = m_rs.group(1).strip().lower()
            if "coc" in raw_rs or "克苏鲁" in raw_rs:
                detected_rs = "coc7"
            elif "dnd" in raw_rs or "5e" in raw_rs or "地下城" in raw_rs:
                detected_rs = "dnd5e"
            elif "red" in raw_rs or "cpred" in raw_rs or "赛博" in raw_rs:
                detected_rs = "cpred"
            continue
        m_st = re.match(r"^[.。]st\s*(.*)$", ln, flags=re.I)
        if m_st:
            rest = m_st.group(1).strip()
            # 若第一个词不是“属性+数字”，则视为角色名（如 `.st 周明远 STR50 ...`）
            first_match = re.match(r"^([^\d\s:：=+-]+)\s+(.*)$", rest)
            if first_match and not re.search(r"\d", first_match.group(1)):
                cand = first_match.group(1).strip()
                if cand.upper() not in (_COC_ATTRS | _CPRED_ATTRS | _DND_ATTRS) and cand not in _CN_STAT_MAP:
                    if not name:
                        name = cand
                    rest = first_match.group(2).strip()
            st_body_parts.append(rest)
        else:
            desc_lines.append(ln)

    st_blob = " ".join(st_body_parts)
    # 抽取形如 KEY12/15 或 KEY:65 或 KEY65（支持中英文键名）
    pairs = re.findall(
        r"([A-Za-z_]+|[\u4e00-\u9fa5]{1,8})\s*[:：=]?\s*(-?\d+)(?:\s*/\s*(\d+))?",
        st_blob,
    )
    if not pairs:
        raise ValueError("未在 .st 指令中解析到任何属性或技能数值")

    norm_entries: List[Tuple[str, int, Optional[int]]] = []
    upper_keys = set()
    max_num = 0
    for raw_k, cur_s, max_s in pairs:
        k_clean = raw_k.strip()
        mapped = _CN_STAT_MAP.get(k_clean, _CN_STAT_MAP.get(k_clean.lower(), k_clean))
        cur_v = int(cur_s)
        max_v = int(max_s) if max_s else None
        norm_entries.append((mapped, cur_v, max_v))
        upper_keys.add(mapped.upper())
        max_num = max(max_num, cur_v)

    if not detected_rs or detected_rs not in RULESETS:
        if upper_keys & {"REF", "TECH", "COOL", "EMP", "HUM"}:
            detected_rs = "cpred"
        elif upper_keys & {"SAN", "SIZ", "EDU", "POW", "APP"} or max_num > 25:
            detected_rs = "coc7"
        elif upper_keys & {"WIS", "CHA", "AC"}:
            detected_rs = "dnd5e"
        else:
            detected_rs = "coc7"

    final_name = name or default_name
    sheet = get_ruleset(detected_rs).default_sheet(final_name)

    for key, cur_v, max_v in norm_entries:
        u = key.upper()
        if u in ("HP", "MP", "SAN", "HUM", "LUCK") and (
            u in sheet.resources or max_v is not None or detected_rs in ("coc7", "cpred")
        ):
            # 在 cpred 中若单独给 LUCK6 无斜杠，同步更新属性与资源
            if detected_rs == "cpred" and u == "LUCK" and max_v is None:
                sheet.attributes["LUCK"] = cur_v
                sheet.resources["LUCK"] = Resource(current=cur_v, max=cur_v)
                continue
            existing = sheet.resources.get(u)
            m_val = max_v if max_v is not None else (existing.max if existing and existing.max >= cur_v else cur_v)
            if u in ("SAN", "LUCK") and detected_rs == "coc7" and max_v is None:
                m_val = 99
            sheet.resources[u] = Resource(current=cur_v, max=m_val)
        elif u in sheet.attributes:
            sheet.attributes[u] = cur_v
            if detected_rs == "cpred" and u == "EMP" and "HUM" not in upper_keys:
                sheet.resources["HUM"] = Resource(current=cur_v * 10, max=cur_v * 10)
        elif key in sheet.derived or u in sheet.derived:
            dkey = key if key in sheet.derived else u
            sheet.derived[dkey] = cur_v
        else:
            sheet.skills[key] = cur_v

    return normalize_character(
        CharacterCard(
            id=_slug_id(final_name),
            name=final_name,
            kind=kind_hint if kind_hint in ("pc", "companion", "npc", "any") else "pc",  # type: ignore[arg-type]
            ruleset=detected_rs,
            description="\n".join(desc_lines).strip(),
            tags=[detected_rs.upper(), "骰娘录卡"],
            sheet=sheet,
            source_format="st_dice",
            updated_at=_now_iso(),
        )
    )


def parse_markdown_character(
    text: str,
    ruleset_hint: str = "",
    kind_hint: str = "any",
) -> CharacterCard:
    """解析结构化 Markdown 人物卡（支持 `# 角色名` + `- 字段：值` + 正文描述，可混排 `.st` 行）。"""
    raw = text.strip()
    name = ""
    fields: Dict[str, str] = {}
    body_lines: List[str] = []
    st_lines: List[str] = []

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            body_lines.append("")
            continue
        if re.match(r"^[.。]st\b", stripped, flags=re.I):
            st_lines.append(stripped)
            continue
        m_h = re.match(r"^#{1,3}\s+(.+)$", stripped)
        if m_h and not name:
            name = m_h.group(1).strip()
            continue
        m_kv = re.match(r"^(?:[-*•]\s*)?\*{0,2}([\u4e00-\u9fa5A-Za-z_]{2,12})\*{0,2}\s*[:：]\s*(.+)$", stripped)
        if m_kv:
            k = m_kv.group(1).strip().lower()
            v = m_kv.group(2).strip()
            if k in ("姓名", "名字", "角色名", "名称", "name") and not name:
                name = v
                continue
            if k in (
                "性格", "personality", "种族", "物种", "species", "状态", "status",
                "别名", "称号", "aliases", "阵营", "组织", "affiliations",
                "目标", "动机", "goals", "能力", "特长", "abilities",
                "开场白", "first_mes", "标签", "tags", "定位", "kind", "规则", "规则集", "ruleset",
            ):
                fields[k] = v
                continue
        body_lines.append(line)

    if not name:
        raise ValueError("Markdown 角色卡缺少标题或 `姓名：xxx` 字段")

    rs = (fields.get("规则") or fields.get("规则集") or fields.get("ruleset") or ruleset_hint or "").strip().lower()
    raw_kind = (fields.get("定位") or fields.get("kind") or kind_hint or "any").strip().lower()
    if raw_kind in ("主角", "玩家", "调查员", "pc"):
        kind: CharacterKind = "pc"
    elif raw_kind in ("同伴", "队友", "companion"):
        kind = "companion"
    elif raw_kind in ("npc", "配角"):
        kind = "npc"
    else:
        kind = "any"

    sheet = None
    if st_lines:
        st_card = parse_st_dice_character(
            f"姓名：{name}\n" + "\n".join(st_lines),
            default_name=name,
            ruleset_hint=rs,
            kind_hint=kind,
        )
        sheet = st_card.sheet
        rs = rs or st_card.ruleset

    desc = "\n".join(body_lines).strip()
    return normalize_character(
        CharacterCard(
            id=_slug_id(name),
            name=name,
            kind=kind,
            ruleset=rs,
            aliases=_normalize_str_list(fields.get("别名") or fields.get("称号") or fields.get("aliases")),
            species=fields.get("种族") or fields.get("物种") or fields.get("species") or "人类",
            status=fields.get("状态") or fields.get("status") or "存活",
            personality=fields.get("性格") or fields.get("personality") or "",
            abilities=_normalize_str_list(fields.get("能力") or fields.get("特长") or fields.get("abilities")),
            goals=_normalize_str_list(fields.get("目标") or fields.get("动机") or fields.get("goals")),
            affiliations=_normalize_str_list(fields.get("阵营") or fields.get("组织") or fields.get("affiliations")),
            first_mes=fields.get("开场白") or fields.get("first_mes") or "",
            tags=_normalize_str_list(fields.get("标签") or fields.get("tags")),
            description=desc,
            sheet=sheet,
            source_format="markdown",
            updated_at=_now_iso(),
        )
    )


def _parse_single_json_dict(
    data: Dict[str, Any],
    ruleset_hint: str = "",
    kind_hint: str = "",
) -> Tuple[CharacterCard, str]:
    """解析单个 JSON 对象为 (CharacterCard, 识别到的子格式)。"""
    # 1. SillyTavern V2/V3 或 Pygmalion
    if (
        (isinstance(data.get("data"), dict) and ("description" in data["data"] or str(data.get("spec", "")).startswith("chara_card")))
        or any(k in data for k in ("char_persona", "char_greeting", "example_dialogue"))
    ):
        st_card = parse_card_json(json.dumps(data, ensure_ascii=False))
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        ext = inner.get("extensions") if isinstance(inner, dict) and isinstance(inner.get("extensions"), dict) else {}
        raw_sheet = data.get("sheet") or (inner.get("sheet") if isinstance(inner, dict) else None) or (ext.get("sheet") if isinstance(ext, dict) else None)
        if isinstance(raw_sheet, dict):
            raw_sheet.setdefault("name", st_card.name)
            st_card.sheet = CharacterSheet(**raw_sheet)
        return (
            normalize_character(st_card, kind_hint=kind_hint or "companion", ruleset_hint=ruleset_hint, source_format="sillytavern"),
            "sillytavern",
        )

    # 2. 世界 Wiki 角色页 JSON
    if data.get("category") == "角色" and "title" in data and "content" in data:
        page = WikiPage(**data)
        return (
            character_from_wiki_page(
                page,
                kind=(kind_hint if kind_hint in ("pc", "companion", "npc", "any") else "npc"),  # type: ignore[arg-type]
            ),
            "wiki_page",
        )

    # 3. 纯 CharacterSheet JSON（含 attributes / skills / resources 且无 first_mes/personality）
    if (
        "name" in data
        and any(k in data for k in ("attributes", "skills", "resources"))
        and not any(k in data for k in ("first_mes", "personality", "talkativeness"))
    ):
        sheet_data = dict(data)
        if ruleset_hint and not sheet_data.get("ruleset"):
            sheet_data["ruleset"] = ruleset_hint
        # 兼容扁平数值 resources（如 {"HP": 12} -> {"HP": {"current": 12, "max": 12}}）
        if isinstance(sheet_data.get("resources"), dict):
            norm_res = {}
            for rk, rv in sheet_data["resources"].items():
                if isinstance(rv, int):
                    norm_res[rk] = {"current": rv, "max": rv}
                elif isinstance(rv, dict):
                    norm_res[rk] = rv
            sheet_data["resources"] = norm_res
        sheet = CharacterSheet(**sheet_data)
        card = CharacterCard(
            name=sheet.name,
            kind=(kind_hint if kind_hint in ("pc", "companion", "npc", "any") else "pc"),  # type: ignore[arg-type]
            ruleset=sheet.ruleset,
            description=sheet.notes,
            sheet=sheet,
            source_format="trpg_sheet",
        )
        return normalize_character(card), "trpg_sheet"

    # 4. 写作引擎 StoryCharacter JSON（含 species / abilities / goals 且无 first_mes）
    if "name" in data and any(k in data for k in ("abilities", "goals", "affiliations", "species")) and "talkativeness" not in data and "first_mes" not in data and "kind" not in data:
        sc = StoryCharacter(**data)
        card = character_from_story_character(
            sc,
            kind=(kind_hint if kind_hint in ("pc", "companion", "npc", "any") else "npc"),  # type: ignore[arg-type]
        )
        return normalize_character(card, ruleset_hint=ruleset_hint), "story_character"

    # 5. 平台统一角色 / Persona / ST V1 平铺 JSON
    if "name" in data:
        payload = dict(data)
        if isinstance(payload.get("sheet"), dict):
            payload["sheet"].setdefault("name", payload["name"])
        fmt = "unified" if any(k in payload for k in ("kind", "id", "sheet")) else "sillytavern"
        card = CharacterCard(**payload)
        return (
            normalize_character(card, kind_hint=kind_hint or None, ruleset_hint=ruleset_hint, source_format=fmt),
            fmt,
        )

    raise ValueError("无法识别的角色 JSON 结构（缺少 name 或 title 字段）")


def import_characters_unified(
    content: str,
    format_hint: str = "auto",
    ruleset_hint: str = "",
    kind_hint: str = "",
    client: Any = None,
    use_llm: bool = False,
    generate_sheet: bool = False,
) -> CharacterImportResult:
    """统一角色导入入口：支持单条或批量解析多种角色卡/人物表/设定格式。"""
    raw = (content or "").strip()
    if not raw:
        raise ValueError("导入内容不能为空")

    fmt = (format_hint or "auto").strip().lower()
    warnings: List[str] = []

    def _maybe_attach_sheet(cards: List[CharacterCard]) -> List[CharacterCard]:
        if not generate_sheet:
            return cards
        rs_key = (ruleset_hint or "").strip().lower()
        if not rs_key or rs_key not in RULESETS or rs_key == "freeform":
            return cards
        rs = get_ruleset(rs_key)
        out: List[CharacterCard] = []
        for c in cards:
            if c.sheet is None:
                c = c.model_copy(update={"sheet": rs.random_sheet(c.name), "ruleset": rs_key})
            out.append(normalize_character(c))
        return out

    # 1. 显式 LLM 设定直出锻造
    if fmt == "forge":
        if client is None:
            raise ValueError("设定直出锻造需要可用的 LLM 客户端")
        forged = forge_card(client, raw)
        card = normalize_character(
            forged,
            kind_hint=kind_hint or "any",
            ruleset_hint=ruleset_hint,
            source_format="forge",
        )
        return CharacterImportResult(
            characters=_maybe_attach_sheet([card]),
            detected_format="forge",
            warnings=warnings,
        )

    # 2. 世界 Wiki 可逆 Markdown（可批量提取其中所有「角色」页）
    if fmt == "wiki" or (fmt == "auto" and "<!--wiki" in raw):
        wiki = WorldWiki.from_markdown_editable(raw, title="导入维基")
        role_pages = wiki.pages_by_category("角色")
        if not role_pages:
            raise ValueError("Wiki Markdown 中未找到任何类别为「角色」的页面")
        cards = [
            normalize_character(
                character_from_wiki_page(
                    p,
                    kind=(kind_hint if kind_hint in ("pc", "companion", "npc", "any") else "npc"),  # type: ignore[arg-type]
                ),
                ruleset_hint=ruleset_hint,
            )
            for p in role_pages
        ]
        return CharacterImportResult(
            characters=_maybe_attach_sheet(cards),
            detected_format="wiki_markdown",
            warnings=warnings,
        )

    # 3. 骰娘 .st 录卡串（仅当不是完整 Markdown 标题卡时直走 st_dice）
    if fmt == "st_dice" or (fmt == "auto" and _looks_like_st_dice(raw) and not raw.lstrip().startswith("#")):
        card = parse_st_dice_character(
            raw,
            ruleset_hint=ruleset_hint,
            kind_hint=kind_hint or "pc",
        )
        return CharacterImportResult(
            characters=[card],
            detected_format="st_dice",
            warnings=warnings,
        )

    # 4. JSON（单对象、数组或 {"characters": [...]} 批量包）
    if fmt in ("json", "sillytavern", "trpg_sheet", "unified") or (
        fmt == "auto" and raw[:1] in ("{", "[")
    ):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            if fmt != "auto":
                raise ValueError(f"JSON 解析失败：{exc}") from exc
            parsed = None

        if parsed is not None:
            items: List[Any]
            is_batch = False
            if isinstance(parsed, list):
                items = parsed
                is_batch = True
            elif isinstance(parsed, dict) and isinstance(parsed.get("characters"), list):
                items = parsed["characters"]
                is_batch = True
            elif isinstance(parsed, dict) and isinstance(parsed.get("cards"), list):
                items = parsed["cards"]
                is_batch = True
            elif isinstance(parsed, dict):
                items = [parsed]
            else:
                raise ValueError("角色 JSON 顶层必须是对象或数组")

            cards: List[CharacterCard] = []
            sub_fmt = "unified"
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    warnings.append(f"跳过第 {idx + 1} 项：不是 JSON 对象")
                    continue
                try:
                    c, detected = _parse_single_json_dict(item, ruleset_hint=ruleset_hint, kind_hint=kind_hint)
                    cards.append(c)
                    sub_fmt = detected
                except Exception as item_exc:
                    if not is_batch:
                        raise ValueError(str(item_exc)) from item_exc
                    warnings.append(f"跳过第 {idx + 1} 项：{item_exc}")

            if not cards:
                raise ValueError("未能从 JSON 中解析出任何有效角色")
            return CharacterImportResult(
                characters=_maybe_attach_sheet(cards),
                detected_format="batch_json" if is_batch and len(cards) > 1 else sub_fmt,
                warnings=warnings,
            )

    # 5. 结构化 Markdown 人物卡
    if fmt == "markdown" or fmt == "auto":
        try:
            md_card = parse_markdown_character(raw, ruleset_hint=ruleset_hint, kind_hint=kind_hint or "any")
            return CharacterImportResult(
                characters=_maybe_attach_sheet([md_card]),
                detected_format="markdown",
                warnings=warnings,
            )
        except ValueError as md_err:
            if fmt == "markdown":
                raise
            # 6. 若允许 LLM 兜底，自由文本自动走设定直出锻造
            if use_llm and client is not None:
                forged = forge_card(client, raw)
                card = normalize_character(
                    forged,
                    kind_hint=kind_hint or "any",
                    ruleset_hint=ruleset_hint,
                    source_format="forge",
                )
                return CharacterImportResult(
                    characters=_maybe_attach_sheet([card]),
                    detected_format="forge",
                    warnings=warnings,
                )
            raise ValueError(
                f"无法自动识别角色格式（{md_err}）。支持 ST JSON/PNG、跑团数值表 JSON、骰娘 .st 指令、Wiki 角色页、带 `# 角色名` 的 Markdown，或开启 LLM 设定直出。"
            ) from md_err

    raise ValueError(f"不支持的导入格式：{format_hint}")


def import_characters_from_bytes(
    raw_bytes: bytes,
    filename: str = "",
    format_hint: str = "auto",
    ruleset_hint: str = "",
    kind_hint: str = "",
    client: Any = None,
    use_llm: bool = False,
    generate_sheet: bool = False,
) -> CharacterImportResult:
    """支持二进制文件的统一导入入口（自动识别 SillyTavern PNG 角色卡图片或 UTF-8/GBK 文本文件）。"""
    lower_name = (filename or "").lower()
    if raw_bytes.startswith(_PNG_SIGNATURE) or lower_name.endswith(".png") or format_hint == "sillytavern_png":
        chara_json = extract_png_chara_json(raw_bytes)
        res = import_characters_unified(
            chara_json,
            format_hint="sillytavern",
            ruleset_hint=ruleset_hint,
            kind_hint=kind_hint or "companion",
            client=client,
            use_llm=use_llm,
            generate_sheet=generate_sheet,
        )
        updated = [c.model_copy(update={"source_format": "sillytavern_png"}) for c in res.characters]
        return CharacterImportResult(
            characters=updated,
            detected_format="sillytavern_png",
            warnings=res.warnings,
        )

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("gbk", errors="replace")

    return import_characters_unified(
        text,
        format_hint=format_hint,
        ruleset_hint=ruleset_hint,
        kind_hint=kind_hint,
        client=client,
        use_llm=use_llm,
        generate_sheet=generate_sheet,
    )
