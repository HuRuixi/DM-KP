"""共创续写模块。

对话式共创循环：用户输入走向提示词 → 三智能体协作成文 → 用户可编辑文段，
编辑操作在后台被记录并纳入后续轮次的模型上下文。
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from .models import CoCreationTurn, Violation


class CoCreationSession:
    """共创续写会话：管理多轮「提示 → 成文 → 编辑」循环与上下文构建。"""

    DEFAULT_BASE_WINDOW = 3000  # 基础文档上下文窗口（字符数）

    def __init__(self, base_context: str = ""):
        self.base_context = base_context  # 进入会话时的文档全文
        self.turns: List[CoCreationTurn] = []

    def get_turn(self, turn_index: int) -> Optional[CoCreationTurn]:
        """按 1-based 轮次序号取轮次，不存在返回 None。"""
        for turn in self.turns:
            if turn.turn_index == turn_index:
                return turn
        return None

    def add_turn(
        self,
        user_prompt: str,
        generated_text: str,
        violations: Optional[List[Violation]] = None,
    ) -> CoCreationTurn:
        """记录一轮：用户提示词 + 三智能体成文。"""
        turn = CoCreationTurn(
            turn_index=len(self.turns) + 1,
            user_prompt=user_prompt,
            generated_text=generated_text,
            violations=violations or [],
            created_at=datetime.now().isoformat(),
        )
        self.turns.append(turn)
        return turn

    def record_edit(self, turn_index: int, edited_text: str) -> bool:
        """记录用户对某轮文段的编辑；内容无实际变化则不记录。"""
        turn = self.get_turn(turn_index)
        if turn is None or not edited_text.strip():
            return False
        if edited_text.strip() == turn.final_text.strip():
            return False
        turn.edited_text = edited_text.strip()
        turn.edited_at = datetime.now().isoformat()
        return True

    def replace_generated(
        self,
        turn_index: int,
        generated_text: str,
        violations: Optional[List[Violation]] = None,
    ) -> bool:
        """重新生成某轮文段并清除该轮编辑记录；仅允许最新一轮。"""
        if not self.turns or self.turns[-1].turn_index != turn_index:
            return False
        turn = self.turns[-1]
        turn.generated_text = generated_text
        turn.edited_text = ""
        turn.edited_at = ""
        turn.violations = violations or []
        turn.created_at = datetime.now().isoformat()
        return True

    def story_text(self) -> str:
        """共创产生的连续正文：各轮最终文段（用户编辑版优先）按序拼接。"""
        return "\n\n".join(t.final_text for t in self.turns if t.final_text.strip())

    def edit_log(self) -> str:
        """用户编辑记录摘要，注入上下文让模型对齐用户偏好。"""
        lines = []
        for t in self.turns:
            if t.is_edited:
                lines.append(
                    f"- 第{t.turn_index}轮（走向：{t.user_prompt[:30]}）："
                    f"用户修改了生成文段，后续创作以其修改版为准。"
                )
        return "\n".join(lines)

    def build_context(self, base_window: Optional[int] = None) -> str:
        """构建传入三智能体的完整上下文：文档末尾 + 共创正文 + 用户编辑记录。"""
        window = base_window or self.DEFAULT_BASE_WINDOW
        base = self.base_context
        if len(base) > window:
            start = len(base) - window
            next_newline = base.find("\n", start)
            if next_newline != -1:
                start = next_newline + 1
            base = base[start:]

        parts = []
        if base.strip():
            parts.append(f"【原文上下文】\n{base}")
        story = self.story_text()
        if story:
            parts.append(f"【共创正文（接续原文，含用户修改，以此为准）】\n{story}")
        log = self.edit_log()
        if log:
            parts.append(f"【用户编辑记录】\n{log}")
        return "\n\n".join(parts)

    def to_dict(self) -> Dict[str, Any]:
        """序列化为可 JSON 化的字典。"""
        return {
            "base_context": self.base_context,
            "turns": [t.model_dump() for t in self.turns],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CoCreationSession":
        """从字典恢复会话。"""
        session = cls(base_context=data.get("base_context", ""))
        session.turns = [CoCreationTurn(**t) for t in data.get("turns", [])]
        return session
