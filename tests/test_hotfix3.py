"""BUG-002：模拟语义复核、叙事隔离、重抽和回滚。"""

import pytest
from unittest.mock import Mock, patch
from writing_assistant import DeepSeekClient
from trpg.authority import decode, semantic_review
from trpg.models import SessionPatch, AssetUpdate
from test_v021 import game, say


@pytest.mark.parametrize(
    "line",
    [
        "门开了，凯特踢掉鞋子。",
        "门开了，她拎着袋子进了厨房。",
        "她的嘴角微微扬起。",
        "凯特皱起眉头。",
        "门开了, K蹦上了车。",
        "雨停了；凯瑟琳沃德掸了掸衣袖。",
        "铃响了，**凯特**陷入沉思。",
        "凯特的嘴角微微扬起。",
        "她拎着袋子进了厨房。",
        "门开了，随后凯瑟琳·沃德快步进屋。",
        "【NPC 凯瑟琳 沃德｜台词】好。",
        "【NPC Ｋ｜动作】微笑。",
        "【NPC 凯\u200b特｜台词】你好。",
        "【NPC 她｜台词】我来了。",
    ],
)
def test_forbidden(game, line):
    with pytest.raises(ValueError):
        decode(line if line.startswith("【") else "【场景】" + line, game.s)


@pytest.mark.parametrize(
    "line",
    [
        "【NPC 店员｜台词】凯特，你要咖啡吗？",
        "【场景】子弹打在凯特的护甲上。",
        "【场景】凯特面前的门自动打开。",
        "【NPC 店员｜动作】她从柜台下拿出一杯水。",
        "【场景】走廊另一头传来了脚步声。",
        "【场景】凯特的手机响了。",
    ],
)
def test_permitted(game, line):
    assert decode(line, game.s)[0]


def test_semantic_gate(game):
    client = Mock(spec=DeepSeekClient)
    with patch.object(game.g, "client", client):
        semantic_review(game.g, decode("【场景】窗外正在下雨。", game.s)[0])
        client.chat_completion.assert_not_called()
        draft = decode("【场景】身旁的短发女人把外套搭在椅背上。", game.s)[0]
        for result in ["BLOCK", "不能确定", ""]:
            client.chat_completion.return_value = result
            with pytest.raises(ValueError):
                semantic_review(game.g, draft)
        client.chat_completion.return_value = "ALLOW"
        semantic_review(game.g, draft)


def test_rejected_draft_is_never_committed(game):
    client = Mock(spec=DeepSeekClient)
    client.chat_completion.return_value = "BLOCK"
    invalid = SessionPatch(
        narration="【场景】身旁的短发女人把外套搭在椅背上。",
        asset_updates=[AssetUpdate(op="create", name="错误外套", reason="违规草稿")],
        wiki_notes="错误笔记",
    )
    valid = SessionPatch(narration="【场景】门外传来雨声。")
    queue = [invalid, valid]

    def stream(*args, **kwargs):
        candidate = queue.pop(0)
        yield "token", candidate.narration
        yield "patch", candidate

    with (
        patch.object(game.g, "client", client),
        patch.object(game.g.dm, "narrate_stream", side_effect=stream),
    ):
        events = say(game, "（开门）")
    assert client.chat_completion.call_count == 1
    assert not queue and "门外传来雨声" in str(events)
    for text in ["短发女人", "错误笔记", "错误外套"]:
        assert text not in str(events) and text not in str(game.s.messages)
        assert text not in game.s.model_dump_json()
