"""玩家输入规范化、引号保护人称改写与 BPE 尾部空白卫生。"""

import re
from typing import Callable, Dict, List, Literal, Tuple

# -------------------- 字符与引号辅助 --------------------

_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")

_QUOTE_CLOSERS: Dict[str, str] = {
    '"': '"',
    "'": "'",
    "“": "”",
    "‘": "’",
    "「": "」",
    "『": "』",
}

_SPEECH_PAIRS: Tuple[Tuple[str, str], ...] = (
    ('"', '"'),
    ("“", "”"),
    ("「", "」"),
    ("『", "』"),
)


def _has_cjk(text: str) -> bool:
    """判断文本是否包含中日韩表意字符。"""
    return bool(_CJK_RE.search(text))


def _is_ascii_alnum(ch: str) -> bool:
    """判断单个字符是否为 ASCII 字母或数字。"""
    return bool(ch) and ch.isascii() and ch.isalnum()


def rewrite_outside_quotes(text: str, fn: Callable[[str], str]) -> str:
    """仅对引号外部文本应用改写函数 `fn`，严格保留引号内台词原文。

    支持 ASCII 双引号 `"..."`、缩写安全的单引号 `'...'`（不误将 `don't` / `I'm`
    识别为开引号）以及中文引号 `“...”`、`‘...’`、`「...」`、`『...』`。
    遇到未闭合引号时，从开引号起直至串尾原样保留，不崩溃。
    """
    if not text:
        return text

    out: List[str] = []
    plain_buf: List[str] = []
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if ch in _QUOTE_CLOSERS:
            # 单引号缩写安全判定：前接 ASCII 字母/数字（如 don't、I'm、dogs'）不视为开引号
            if ch == "'" and i > 0 and _is_ascii_alnum(text[i - 1]):
                plain_buf.append(ch)
                i += 1
                continue

            # 冲刷引号前的纯旁白片段
            if plain_buf:
                out.append(fn("".join(plain_buf)))
                plain_buf.clear()

            opener = ch
            closer = _QUOTE_CLOSERS[opener]
            quote_start = i
            i += 1
            depth = 1

            while i < n and depth > 0:
                cur = text[i]
                # 处理 ASCII 引号内的反斜杠转义
                if opener in ('"', "'") and cur == "\\" and i + 1 < n:
                    i += 2
                    continue
                if opener == "'":
                    # 单引号内部词中撇号（如 'I'm fine'）不提前闭合引号
                    if cur == "'" and not (
                        i > quote_start + 1
                        and i + 1 < n
                        and _is_ascii_alnum(text[i - 1])
                        and _is_ascii_alnum(text[i + 1])
                    ):
                        depth -= 1
                    i += 1
                    continue
                if opener != closer and cur == opener:
                    depth += 1
                elif cur == closer:
                    depth -= 1
                i += 1

            # 引号片段原样保留（含未闭合情形）
            out.append(text[quote_start:i])
            continue

        plain_buf.append(ch)
        i += 1

    if plain_buf:
        out.append(fn("".join(plain_buf)))

    return "".join(out)


# -------------------- 第一人称转第二人称改写 --------------------

# 英文按最长优先单遍匹配，使用 \b 词边界避免误伤 Inspect 等普通词汇
_EN_PRONOUN_RULES: Tuple[Tuple[str, str], ...] = (
    (r"\bi\s+wasn't\b", "you weren't"),
    (r"\bi\s+was\b", "you were"),
    (r"\bi\s+am\b", "you are"),
    (r"\bi'm\b", "you're"),
    (r"\bi've\b", "you've"),
    (r"\bi'd\b", "you'd"),
    (r"\bi'll\b", "you'll"),
    (r"\bwe're\b", "you're"),
    (r"\bwe've\b", "you've"),
    (r"\bwe'd\b", "you'd"),
    (r"\bwe'll\b", "you'll"),
    (r"\bmyself\b", "yourself"),
    (r"\bourselves\b", "yourselves"),
    (r"\bmine\b", "yours"),
    (r"\bours\b", "yours"),
    (r"\bmy\b", "your"),
    (r"\bour\b", "your"),
    (r"\bme\b", "you"),
    (r"\bus\b", "you"),
    (r"\bwe\b", "you"),
    (r"\bi\b", "you"),
)

_EN_COMBINED_RE = re.compile(
    "|".join(f"(?P<r{idx}>{pat})" for idx, (pat, _) in enumerate(_EN_PRONOUN_RULES)),
    re.IGNORECASE,
)

# 中文受保护的非代词复合词与人称替换表
_CN_PROTECTED_COMPOUNDS: Tuple[str, ...] = (
    "自我",
    "忘我",
    "本我",
    "超我",
    "无我",
    "敌我",
    "你我",
    "唯我",
    "小我",
    "大我",
    "故我",
    "非我",
    "舍我",
)

_CN_PRONOUN_MAP: Dict[str, str] = {
    "我自己": "你自己",
    "我们": "你们",
    "我的": "你的",
    "我": "你",
}

_CN_COMBINED_RE = re.compile(
    "(?P<keep>"
    + "|".join(re.escape(w) for w in _CN_PROTECTED_COMPOUNDS)
    + ")|(?P<rep>我自己|我们|我的|我)"
)


def _match_case(src: str, target_lower: str) -> str:
    """保持英文替换结果与原文首字母/全大写风格一致。"""
    if not src:
        return target_lower
    if len(src) == 1:
        return target_lower.capitalize() if src.isupper() else target_lower
    alpha_chars = [c for c in src if c.isalpha()]
    if len(alpha_chars) > 1 and all(c.isupper() for c in alpha_chars):
        return target_lower.upper()
    if src[0].isupper():
        return target_lower[0].upper() + target_lower[1:]
    return target_lower


def _rewrite_pronouns_segment(segment: str) -> str:
    """对引号外的单个文本片段执行中英文第一人称到第二人称改写。"""
    if not segment:
        return segment

    def _en_sub(match: re.Match[str]) -> str:
        group_name = match.lastgroup
        if not group_name:
            return match.group(0)
        idx = int(group_name[1:])
        target = _EN_PRONOUN_RULES[idx][1]
        return _match_case(match.group(0), target)

    updated = _EN_COMBINED_RE.sub(_en_sub, segment)

    if "我" in updated:

        def _cn_sub(match: re.Match[str]) -> str:
            if match.group("keep") is not None:
                return match.group("keep")
            rep = match.group("rep")
            return _CN_PRONOUN_MAP.get(rep, rep)

        updated = _CN_COMBINED_RE.sub(_cn_sub, updated)

    return updated


def first_to_second_person(text: str) -> str:
    """在引号外将中英文第一人称代词安全改写为第二人称。"""
    if not text:
        return text
    return rewrite_outside_quotes(text, _rewrite_pronouns_segment)


# -------------------- 玩家输入提示词规整 --------------------

_EN_DONT_ADD_YOU = frozenset(
    {
        "you",
        "you're",
        "you've",
        "you'd",
        "you'll",
        "your",
        "yourself",
        "yourselves",
        "the",
        "a",
        "an",
        "yes",
        "no",
        "ok",
        "okay",
        "well",
        "suddenly",
        "meanwhile",
        "then",
        "now",
        "however",
        "oh",
        "ah",
        "hm",
        "hmm",
        "uh",
        "um",
        "hey",
        "hi",
        "hello",
    }
)

_CN_DONT_ADD_YOU_PREFIXES: Tuple[str, ...] = (
    "你们",
    "你",
    "突然",
    "接着",
    "此时",
    "然后",
    "于是",
    "随后",
    "这时",
    "不过",
    "但是",
    "……",
    "...",
    "嗯",
    "好",
    "是",
    "不",
)

_TERMINAL_PUNCT = frozenset(".!?。！？…")
_CLOSING_QUOTE_CHARS = frozenset('"\'”’」』）)')


def _is_pure_quoted_speech(s: str) -> bool:
    """判断整条输入是否为单一成对引号包裹的纯台词。"""
    if len(s) < 2:
        return False
    for opener, closer in _SPEECH_PAIRS:
        if s[0] != opener or s[-1] != closer:
            continue
        depth = 1
        i = 1
        n = len(s)
        closed_early = False
        while i < n:
            ch = s[i]
            if opener == '"' and ch == "\\" and i + 1 < n:
                i += 2
                continue
            if opener != closer and ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    if i != n - 1:
                        closed_early = True
                    break
            i += 1
        if not closed_early and depth == 0:
            return True
    return False


def _has_terminal_punctuation(s: str) -> bool:
    """判断字符串末尾是否已包含句末标点（兼容右引号包裹）。"""
    trimmed = s.rstrip()
    if not trimmed:
        return False
    idx = len(trimmed) - 1
    while idx >= 0 and trimmed[idx] in _CLOSING_QUOTE_CHARS:
        idx -= 1
    if idx < 0:
        return False
    return trimmed[idx] in _TERMINAL_PUNCT


def normalize_player_input_for_prompt(
    text: str,
    *,
    mode: Literal["off", "adventure_2nd_person", "delimiter_only"] = "off",
) -> str:
    """按指定模式将玩家行动规整为送入提示词的格式。

    - `"off"`：原样返回。
    - `"delimiter_only"`：仅加 `> ` 回合分隔符前缀。
    - `"adventure_2nd_person"`：经典文字冒险第二人称规整（纯台词自动加 `你说：`/`You say`，
      第一人称改第二人称，按需补全隐含主语与句末标点，并加 `> ` 前缀）。
    """
    if not text or not text.strip():
        return ""
    if mode == "off":
        return text

    s = text.strip()
    if mode == "delimiter_only":
        return f"> {s}"

    # 剥离玩家手动输入的前导 > 分隔符，避免双重前缀
    if re.match(r"^[>＞]\s*\S", s):
        s = re.sub(r"^[>＞]\s*", "", s)

    # 纯引号台词分支
    if _is_pure_quoted_speech(s):
        if _has_cjk(s):
            return f"> 你说：{s}"
        return f"> You say {s}"

    rewritten = first_to_second_person(s).strip()
    is_cjk = _has_cjk(rewritten)

    starts_with_quote = bool(rewritten) and rewritten[0] in _QUOTE_CLOSERS

    if is_cjk:
        skip_you = starts_with_quote or any(
            rewritten.startswith(prefix) for prefix in _CN_DONT_ADD_YOU_PREFIXES
        )
        if not skip_you:
            rewritten = f"你{rewritten}"
    else:
        skip_you = starts_with_quote or rewritten.startswith("...")
        if not skip_you:
            word_match = re.match(r"^([A-Za-z][A-Za-z']*)", rewritten)
            first_word = word_match.group(1) if word_match else ""
            if first_word.lower() in _EN_DONT_ADD_YOU:
                skip_you = True
            else:
                # 仅当首词为普通句首大写词（如 Open -> open）时小写，保留全大写缩写
                if (
                    first_word
                    and len(first_word) >= 2
                    and first_word[0].isupper()
                    and first_word[1:].islower()
                ):
                    rewritten = rewritten[0].lower() + rewritten[1:]
                rewritten = f"You {rewritten}"

    if not _has_terminal_punctuation(rewritten):
        rewritten = f"{rewritten}。" if is_cjk else f"{rewritten}."

    return f"> {rewritten}"


# -------------------- BPE 尾部空白卫生 --------------------


def strip_bpe_trailing_space(text: str) -> str:
    """剥离字符串末尾的空格与制表符，保留末尾换行符以避免 BPE 边界偏移。"""
    if not text:
        return text
    return text.rstrip(" \t")
