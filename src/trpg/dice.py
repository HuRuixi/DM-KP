"""骰子引擎：标准骰子记法（1d4~1d100，如 1d20+3、2d6、1d100）。"""

import random
import re
from typing import Tuple

_DICE_PATTERN = re.compile(r"^\s*(\d+)?\s*[dD]\s*(\d+)\s*([+-]\s*\d+)?\s*$")
VALID_SIDES = {4, 6, 8, 10, 12, 20, 100}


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
