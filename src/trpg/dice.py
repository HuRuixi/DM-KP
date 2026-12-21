"""骰子引擎：标准骰子记法（1d4~1d100）、优劣势、奖惩骰与数值表达式求值。"""

import random
import re
from typing import List, Optional, Tuple

_DICE_PATTERN = re.compile(r"^\s*(\d+)?\s*[dD]\s*(\d+)\s*([+-]\s*\d+)?\s*$")
_SIGNED_DICE_PATTERN = re.compile(r"^\s*([+-])?\s*(\d+)?\s*[dD]\s*(\d+)\s*([+-]\s*\d+)?\s*$")
_INT_PATTERN = re.compile(r"^\s*[+-]?\s*\d+\s*$")

VALID_SIDES = {4, 6, 8, 10, 12, 20, 100}


# -------------------- 基础掷骰 --------------------
def roll(notation: str, rng: random.Random = None) -> Tuple[int, str]:
    """掷骰，返回 (总点数, 明细文本)。非法记法抛 ValueError。

    示例：roll("1d20") -> (13, "1d20[13]=13")；roll("2d6+3") -> (10, "2d6[4+3+3]=10")
    """
    m = _DICE_PATTERN.match(notation or "")
    if not m:
        raise ValueError(f"无法解析骰子记法：{notation!r}（示例：1d20、2d6+3）")
    count = int(m.group(1) or 1)
    sides = int(m.group(2))
    modifier = int(m.group(3).replace(" ", "")) if m.group(3) else 0
    if sides not in VALID_SIDES:
        raise ValueError(f"不支持的骰面 d{sides}（支持 d4/d6/d8/d10/d12/d20/d100）")
    if not 1 <= count <= 50:
        raise ValueError("骰子数量需在 1-50 之间")
    rng = rng or random
    rolls = [rng.randint(1, sides) for _ in range(count)]
    total = sum(rolls) + modifier
    detail = "+".join(str(r) for r in rolls)
    if modifier:
        detail += f"{modifier:+d}"
    return total, f"{count}d{sides}[{detail}]={total}"


# -------------------- 取高 / 取低 --------------------
def roll_keep_highest(
    count: int,
    sides: int,
    keep: int = 1,
    rng: Optional[random.Random] = None,
) -> Tuple[int, List[int], List[int]]:
    """掷 count 颗 d{sides} 并保留最高的 keep 颗，返回 (保留之和, 全部骰点, 保留骰点)。"""
    if sides not in VALID_SIDES:
        raise ValueError(f"不支持的骰面 d{sides}")
    if not 1 <= count <= 50 or not 1 <= keep <= count:
        raise ValueError("骰子数量或保留数量超出范围")
    rng = rng or random
    all_rolls = [rng.randint(1, sides) for _ in range(count)]
    kept = sorted(all_rolls, reverse=True)[:keep]
    return sum(kept), all_rolls, kept


def roll_keep_lowest(
    count: int,
    sides: int,
    keep: int = 1,
    rng: Optional[random.Random] = None,
) -> Tuple[int, List[int], List[int]]:
    """掷 count 颗 d{sides} 并保留最低的 keep 颗，返回 (保留之和, 全部骰点, 保留骰点)。"""
    if sides not in VALID_SIDES:
        raise ValueError(f"不支持的骰面 d{sides}")
    if not 1 <= count <= 50 or not 1 <= keep <= count:
        raise ValueError("骰子数量或保留数量超出范围")
    rng = rng or random
    all_rolls = [rng.randint(1, sides) for _ in range(count)]
    kept = sorted(all_rolls)[:keep]
    return sum(kept), all_rolls, kept


# -------------------- CoC 奖惩骰 --------------------
def _d100_from_digits(tens: int, units: int) -> int:
    """将十位 (0-9) 与个位 (0-9) 组合为 1-100（00+0=100）。"""
    val = tens * 10 + units
    return 100 if val == 0 else val


def roll_d100_bonus_penalty(
    bonus: int = 0,
    penalty: int = 0,
    rng: Optional[random.Random] = None,
) -> Tuple[int, List[int], str]:
    """CoC 7e 奖惩骰掷 d100：返回 (最终结果, 候选总点列表, 明细文本)。

    bonus 与 penalty 会相互抵消；奖励骰取最低候选总点，惩罚骰取最高候选总点。
    """
    rng = rng or random
    net = bonus - penalty
    extra = abs(net)
    units = rng.randint(0, 9)
    tens_list = [rng.randint(0, 9) for _ in range(1 + extra)]
    candidates = [_d100_from_digits(t, units) for t in tens_list]

    if net > 0:
        chosen = min(candidates)
        tag = f"奖励骰×{net}"
    elif net < 0:
        chosen = max(candidates)
        tag = f"惩罚骰×{-net}"
    else:
        chosen = candidates[0]
        tag = "d100"

    if extra == 0:
        detail = f"1d100[{chosen}]={chosen}"
    else:
        cand_str = "/".join(str(c) for c in candidates)
        detail = f"1d100({tag}, 候选[{cand_str}])={chosen}"
    return chosen, candidates, detail


# -------------------- 表达式求值 --------------------
def eval_value_expr(expr: str, rng: Optional[random.Random] = None) -> Tuple[int, str]:
    """求值整数或带符号骰子表达式（如 "-3"、"+5"、"-1d6"、"1d4+1"），返回 (值, 明细)。"""
    raw = str(expr or "").strip()
    if not raw:
        raise ValueError("空数值表达式")

    if _INT_PATTERN.match(raw):
        val = int(raw.replace(" ", ""))
        return val, str(val)

    m = _SIGNED_DICE_PATTERN.match(raw)
    if not m:
        raise ValueError(f"无法解析数值表达式：{expr!r}")
    sign = -1 if m.group(1) == "-" else 1
    count = int(m.group(2) or 1)
    sides = int(m.group(3))
    mod = int(m.group(4).replace(" ", "")) if m.group(4) else 0
    total, detail = roll(f"{count}d{sides}{mod:+d}" if mod else f"{count}d{sides}", rng=rng)
    signed_total = sign * total
    if sign < 0:
        return signed_total, f"-({detail})={signed_total}"
    return signed_total, detail


def max_value_expr(expr: str) -> int:
    """返回表达式的最大绝对可能值（用于 CoC 理智大失败等情况）。"""
    raw = str(expr or "").strip()
    if not raw:
        return 0
    if _INT_PATTERN.match(raw):
        return abs(int(raw.replace(" ", "")))
    m = _SIGNED_DICE_PATTERN.match(raw)
    if not m:
        raise ValueError(f"无法解析数值表达式：{expr!r}")
    count = int(m.group(2) or 1)
    sides = int(m.group(3))
    mod = int(m.group(4).replace(" ", "")) if m.group(4) else 0
    return max(0, count * sides + mod)
