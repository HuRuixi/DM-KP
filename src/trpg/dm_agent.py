"""DM Agent：TRPG 主持人——旁白 + 确定性状态补丁。"""

from writing_assistant import DeepSeekClient

from .models import SessionPatch, SessionState
from .prompts import build_dm_messages


class DMAgent:
    """DM：输出旁白叙述与状态补丁（SessionPatch 结构化输出）。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def narrate(self, state: SessionState) -> SessionPatch:
        """生成本轮旁白与状态补丁。"""
        messages = build_dm_messages(state)
        patch = self.client.structured_output(messages, SessionPatch, temperature=0.8)
        if not patch.narration.strip():
            patch.narration = "（DM 陷入了沉思……）"
        return patch
