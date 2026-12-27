"""标准回合集成测试。仅临时存档与离线模型。"""

from unittest.mock import patch
import pytest
import test_v02
from trpg.models import CharacterCard, SessionPatch, AssetUpdate, WorldWiki
from trpg.interaction import parse, roster, canonical
from trpg.autonomy import command, purchase, now, tick
from trpg.authority import decode
from trpg.prompts import build_character_messages
from trpg.pipeline.scheduler import is_character_present
from trpg.asset_identity import sync_actor_names
from trpg.session import TRPGSession
from trpg.fake_llm import FakeLLMClient


@pytest.fixture
def game():
    c = test_v02.Campaign()
    c.setUp()
    c.s.characters.append(CharacterCard(name="沈阿棠", aliases=["沈"], initiative=0))
    c.k.initiative = 0
    sync_actor_names(c.s)
    c.people = roster(c.s)
    c.ref = c.k.asset_actor_id
    c.other = c.s.characters[1].asset_actor_id
    yield c
    c.doCleanups()


def say(c, text):
    return list(c.g.play(dict(type="say", format="standard", target=c.ref, text=text)))


@pytest.mark.parametrize("l,r", [("（", "）"), ("(", ")"), ("（", ")"), ("(", "）")])
def test_scopes(game, l, r):
    c = game
    a = parse(
        f"早。＠DM 来杯咖啡。\n{l}看表{r}\n还有茶吗？@K @沈 你们呢？@凯瑟琳·沃德 等等。",
        c.ref,
        c.people,
    )
    assert [x["to"] for x in a["segments"]] == [
        [c.ref],
        ["dm"],
        [],
        ["dm"],
        [c.ref, c.other],
        [c.ref],
    ]
    assert "@凯瑟琳·沃德 @沈阿棠" in canonical(a, c.people)
    assert parse("哦你来了", c.ref, c.people)["segments"][0]["to"] == [c.ref]


@pytest.mark.parametrize(
    "text",
    ["（未闭合", "多余）", "@不存在 你好", "@DM", "（）", "((不完整", "@K （开门）"],
)
def test_reject(game, text):
    with pytest.raises(ValueError):
        parse(text, game.ref, game.people)


def test_escapes(game):
    for x in ["abc@example.com", r"\@DM", "「@K （别走）」", '"@K"', "“@K”"]:
        assert parse(x, game.ref, game.people)["segments"][0]["to"] == [game.ref]
    assert (
        parse("（修正瞄准镜）", game.ref, game.people)["segments"][0]["kind"]
        == "action"
    )
    for x in ["((看看时间))", "（（现在几点））", "／／现在几点", "/fix 修改"]:
        assert parse(x, game.ref, game.people)["ooc"]


def test_alias(game):
    game.s.characters[1].aliases.append("K")
    with pytest.raises(ValueError):
        parse("@K 早", game.ref, roster(game.s))
    game.s.characters[1].name = game.k.name
    with pytest.raises(ValueError):
        parse("@凯瑟琳·沃德 早", game.ref, roster(game.s))


def test_activity(game):
    c = game
    command(c.g, c.k, '{"op":"leave","place":"楼下","title":"买早餐","seconds":60}')
    assert not is_character_present(c.s, c.k)
    with pytest.raises(ValueError):
        parse("早安", c.ref, roster(c.s))
    assert parse("@DM 你好", c.ref, roster(c.s))
    c.g._append("101", "user", "不在场的暗号")
    command(c.g, c.k, '{"op":"pause"}')
    c.s.game_clock.total_minutes += 5
    command(c.g, c.k, '{"op":"resume"}')
    assert c.k.activity.due == now(c.s) + 60
    c.s.game_clock.total_minutes += 1
    tick(c.s)
    command(c.g, c.k, '{"op":"finish"}')
    assert is_character_present(c.s, c.k)
    assert "不在场的暗号" not in str(build_character_messages(c.s, c.k))


def test_direct_or_silent(game):
    c = game
    list(c.g.play({"type": "start"}))
    c.k.talkativeness = 0
    for x in ["哦你来了，快进来。", "你怎么不开门？", "哎，早。"]:
        with patch.object(
            c.g.character_agent,
            "act_stream",
            return_value=iter([("text", "【动作】抬头。")]),
        ) as f:
            say(c, x)
            assert f.call_count == 1 and "dm_narrate" not in c.s.last_graph_trace
            assert c.s.messages[-1].content == "（抬头。）"
    with patch.object(
        c.g.character_agent, "act_stream", return_value=iter([("text", "【静默】")])
    ):
        say(c, "睡了？")
        assert c.s.messages[-1].kind == "user"


def test_multi(game):
    c = game
    with patch.object(
        c.g.character_agent,
        "act_stream",
        side_effect=lambda *_: iter([("text", "【台词】收到。")]),
    ):
        say(c, "@沈 @K 早上好。@凯瑟琳·沃德 你来得挺早。")
        assert [m.name for m in c.s.messages if m.kind == "character"] == [
            "沈阿棠",
            c.k.name,
        ]
        assert "@沈阿棠" in c.s.messages[0].content


def test_authority_and_mixed(game):
    c = game
    bad = SessionPatch(
        narration="【场景】凯特皱起眉头。",
        asset_updates=[AssetUpdate(op="create", name="假物品")],
    )
    good = SessionPatch(
        narration="【场景】柜台上有两盒零件。\n【NPC 店员｜台词】可以试。",
        time_advance_seconds=300,
    )
    queue = [bad, good]

    def scripted(*a, **kw):
        x = queue.pop(0)
        yield "token", x.narration
        yield "patch", x

    before = now(c.s)
    with (
        patch.object(c.g.dm, "narrate_stream", side_effect=scripted),
        patch.object(
            c.g.character_agent,
            "act_stream",
            return_value=iter(
                [
                    (
                        "text",
                        '【动作】拿起扳手。<<<ACTION>>>{"op":"start","title":"检查","seconds":120}',
                    )
                ]
            ),
        ),
    ):
        ev = say(c, "（打开盒子）@DM 能试吗？@凯瑟琳·沃德 带工具了吗？")
    assert "皱起眉头" not in str(ev)
    assert not any(x.name == "假物品" for x in c.s.assets)
    assert c.k.activity.status == "due" and now(c.s) - before == 300
    assert [x.kind for x in c.s.messages if x.kind != "system"] == [
        "user",
        "dm",
        "character",
    ]


def test_do_not_publish_failed_attempt(game):
    c = game
    with patch.object(
        c.g.dm,
        "narrate_stream",
        side_effect=lambda *a, **kw: iter(
            [("patch", SessionPatch(narration="K拿起杯子。"))]
        ),
    ):
        with pytest.raises(ValueError):
            say(c, "（拉开门）")
    assert not c.s.messages and not c.s.turn_snapshots


def test_dual(game):
    for x in [
        "【NPC 凯特｜台词】别动。",
        "【场景】她伸手开门。",
        "【场景】凯瑟琳·沃德点头。",
        "【场景】你打开房门。",
    ]:
        with pytest.raises(ValueError):
            decode(x, game.s)
    assert decode("【场景】子弹打在凯特的护甲上。", game.s)[0]
    with pytest.raises(ValueError):
        decode("【动作】沈阿棠打开门。", game.s, game.k)


def test_inventory(game):
    c = game
    aid = next(x.asset_id for x in c.s.assets if x.holder_ref == "pc")
    with pytest.raises(ValueError):
        command(c.g, c.k, '{"op":"take","id":"' + aid + '"}')
    for key in ["bank", "cash", "company"]:
        with pytest.raises(ValueError):
            purchase(c.s, c.k, (key, "衣服"), 10)
    old = c.s.accounts.balances["k_cash"]
    purchase(c.s, c.k, ("k_cash", "衣服"), 50)
    assert c.s.accounts.balances["k_cash"] == old - 50
    assert c.s.assets[-1].owner_ref == c.ref
    c.g._apply_patch_meta(
        SessionPatch(
            narration="试",
            asset_updates=[
                AssetUpdate(asset_id=aid, status="已检查"),
                AssetUpdate(asset_id=aid, status="遗失"),
            ],
        )
    )
    assert next(x for x in c.s.assets if x.asset_id == aid).status == "已检查"


def test_replay_and_restore(game):
    c = game
    c.s.wiki = WorldWiki(title="原世界")
    start = now(c.s)
    with patch.object(
        c.g.character_agent,
        "act_stream",
        return_value=iter(
            [
                (
                    "text",
                    '【动作】出门。<<<ACTION>>>{"op":"leave","title":"散步","place":"楼下","seconds":300}',
                )
            ]
        ),
    ):
        say(c, "早。")
    assert c.k.activity
    c.s.wiki.title = "新世界"
    purchase(c.s, c.k, ("k_cash", "衣服"), 50)
    c.g = TRPGSession(c.s, FakeLLMClient())
    with patch.object(
        c.g.character_agent, "act_stream", return_value=iter([("text", "【台词】早！")])
    ):
        list(c.g.play({"type": "regenerate"}))
    assert not c.s.characters[0].activity and c.s.wiki.title == "原世界"
    assert c.s.accounts.balances["k_cash"] == 120 and c.s.assets[-1].name != "衣服"
    assert len([x for x in c.s.messages if x.kind == "user"]) == 1
    assert c.g.undo_last_turn() and now(c.s) == start and not c.s.messages


def test_api(game):
    c = game.api()
    ppl = c.get(game.url).json()["state"]["audience"]
    body = dict(
        type="say", format="standard", text="（看表）@K 你好", target=ppl[0]["ref"]
    )
    res = c.post(game.url + "/input/preview", json=dict(**body, people=ppl))
    assert len(res.json()["segments"]) == 2
    assert c.post(game.url + "/turn", json={**body, "text": "（"}).status_code == 422
    res = c.post(game.url + "/turn", json={**body, "text": "哦你来了。"})
    assert res.status_code == 200 and "回合执行失败" not in res.text
    assert game.load().messages[-1].kind == "character"


def test_schedule_and_parallel(game):
    c = game
    order = []

    def agent(*args, **kw):
        order.append("角色")
        yield (
            "text",
            '【动作】试着检查车锁。<<<ACTION>>>{"op":"attempt","title":"查锁"}',
        )

    def dm(*args, **kw):
        order.append("世界")
        yield (
            "patch",
            SessionPatch(narration="【场景】锁孔内有划痕。", time_advance_seconds=45),
        )

    before = now(c.s)
    with (
        patch.object(c.g.character_agent, "act_stream", side_effect=agent),
        patch.object(c.g.dm, "narrate_stream", side_effect=dm),
    ):
        say(c, "能帮我查一下锁吗？")
    assert order == ["角色", "世界"]
    assert now(c.s) - before == 45


def test_money_handshake(game):
    c = game
    with (
        patch.object(
            c.g.character_agent,
            "act_stream",
            return_value=iter(
                [
                    (
                        "text",
                        '【动作】试着去买饮料。<<<ACTION>>>{"op":"buy","name":"饮料","account":"k_cash"}',
                    )
                ]
            ),
        ),
        patch.object(
            c.g.dm,
            "narrate_stream",
            return_value=iter(
                [
                    (
                        "patch",
                        SessionPatch(narration="【NPC 店员｜台词】十块。\n【报价】10"),
                    )
                ]
            ),
        ),
    ):
        say(c, "你也买点喝的吧。")
    assert c.s.accounts.balances["k_cash"] == 110
    assert c.s.assets[-1].owner_ref == c.ref and c.s.assets[-1].name == "饮料"
    assert c.g.undo_last_turn()
    assert c.s.accounts.balances["k_cash"] == 120 and c.s.assets[-1].name != "饮料"


def test_color_identity(game):
    c = game
    c.s.characters.reverse()
    c.k.name = "更名"
    sync_actor_names(c.s)
    assert c.k.asset_actor_id == c.ref
    assert c.k.tint == c.people[0]["color"] != c.people[1]["color"]


def test_asset_authority(game):
    from trpg.pipeline.interfaces import ParsedPlayerInput

    c = game
    a = next(x for x in c.s.assets if x.holder_ref == c.ref)
    patch = SessionPatch(
        narration="试",
        asset_updates=[AssetUpdate(asset_id=a.asset_id, holder="101", reason="转交")],
    )
    result = c.g.pipeline.validator.validate_patch(
        c.s, patch, ParsedPlayerInput(segments=[{"kind": "speech"}])
    )
    assert not result.valid_asset_updates and result.issues


def test_nested_and_ooc(game):
    c = game
    a = parse("（拿起工具(小号)）你说'@DM'？", c.ref, c.people)
    assert [x["kind"] for x in a["segments"]] == ["action", "speech"]
    before = now(c.s)
    with patch.object(c.g.character_agent, "act_stream") as f:
        say(c, "((现在几点？))")
    assert not f.called and now(c.s) == before


def test_reject_impersonation_retry(game):
    c = game
    with (
        patch.object(
            c.g.character_agent,
            "act_stream",
            return_value=iter([("text", "【动作】沈阿棠靠着墙。")]),
        ),
        patch.object(c.g.character_agent, "act", return_value="【台词】好的。"),
    ):
        events = say(c, "来吗？")
    assert "靠着墙" not in str(events)
    assert c.s.messages[-1].content == "好的。"


def test_talking_about_travel_does_not_skip_time(game):
    c = game
    t = now(c.s)
    with patch.object(
        c.g.dm,
        "narrate_stream",
        return_value=iter(
            [("patch", SessionPatch(narration="【NPC 店员｜台词】我不知道。"))]
        ),
    ):
        say(c, "@DM 你为什么要在这里等待三天？等待72小时有用吗？")
    assert now(c.s) - t < 60
