"""设定直出角色卡：把自由文本角色设定锻造为结构化 CharacterCard。"""

from writing_assistant import DeepSeekClient

from .models import CharacterCard


FORGE_SYSTEM_PROMPT = """你是一位 TRPG 角色卡撰写专家。用户提供一段角色设定，你要把它扩展为一张可直接跑团的角色卡。

各字段要求：
1. description：角色核心定义（外貌、背景、能力、处境），忠实于设定并适度丰满，200 字以内。
2. personality：性格一句话摘要（10-25 字）。
3. first_mes：开场白——角色登场的第一句话/第一个动作，符合其身份与口吻，可使用 {{char}}（角色名）、{{user}}（玩家名）宏，80 字以内。
4. mes_example：一段示例对话（{{char}} 与 {{user}} 各 1-2 轮，展示说话风格），100 字以内。
5. depth_prompt：角色注——提醒该角色最重要的行为准则或秘密（一句话）。
6. talkativeness：发言积极性 0.2-0.8，健谈外向者高、沉默内敛者低。
7. system_prompt / post_history_instructions / tags：留空/空列表即可。"""


def forge_card(client: DeepSeekClient, setting_text: str) -> CharacterCard:
    """由自由文本设定锻造角色卡（LLM 结构化输出）。"""
    messages = [
        {"role": "system", "content": FORGE_SYSTEM_PROMPT},
        {"role": "user", "content": f"角色设定：\n{setting_text}\n\n请输出角色卡。"},
    ]
    card = client.structured_output(messages, CharacterCard, temperature=0.7)
    if not card.name.strip():
        raise RuntimeError("角色卡生成失败：未给出角色名，请补充设定后重试。")
    return card
