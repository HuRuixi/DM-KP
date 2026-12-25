"""ARCH-002 / 004 回归。直接运行，无模型调用。"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trpg.assets import (apply_asset_updates, container_path, find_asset,
                         format_assets_brief, register_asset)
from trpg.dm_agent import build_session_patch, split_dm_output
from trpg.models import AssetUpdate, CharacterSheet, Persona, SessionState
from trpg.pipeline import ParsedPlayerInput, TRPGPipeline
from trpg.session import TRPGSession
from trpg.store import TRPGStore


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        sheet = CharacterSheet(name="101", inventory=["无人机", "水"])
        self.s = SessionState(session_id="test", persona=Persona(name="101", sheet=sheet))
        # 直接测试 DM 解析 → 校验 → 提交，不创建 LLM 客户端或启动图。
        self.game = TRPGSession.__new__(TRPGSession)
        self.game.state = self.s
        self.game.pipeline = TRPGPipeline.default()

    def submit(self, parsed=None, **data):
        patch = build_session_patch("行动", data)
        return self.game._validate_and_apply_patch(patch, parsed)[1]

    def test_parse_and_persist(self):
        text = '卸货。\n<<<STATE>>>\n{"asset_updates":[{"op":"create","name":"货车","location":"后院","reason":"公司交车"}]}'
        patch = build_session_patch(*split_dm_output(text))
        self.game._validate_and_apply_patch(patch)
        with tempfile.TemporaryDirectory() as root:
            store = TRPGStore(root)
            store.save_session(self.s)
            saved = store.load_session("test")
            self.assertEqual(saved.assets[0].location, "后院")
            self.assertEqual(saved.assets[0].history[0].reason, "公司交车")

    def test_ambiguous_and_wrong_ids(self):
        a = register_asset(self.s, "车", aliases=["小白"])
        b = register_asset(self.s, "车")
        self.assertIsNone(find_asset(self.s, name="车"))
        for fields in [dict(name="车"), dict(asset_id="AST-9999", name="小白"),
                       dict(asset_id=b.asset_id, name="小白")]:
            r = self.submit(asset_updates=[dict(**fields, location="码头", reason="开车")])
            self.assertFalse(r.valid_asset_updates)
        self.submit(asset_updates=[dict(name="小白", location="码头", reason="开车")])
        self.assertEqual((a.location, b.location), ("随身", "随身"))
        self.submit(asset_updates=[dict(op="update", asset_id=a.asset_id, location="码头", reason="开车")])
        self.assertEqual((a.location, b.location), ("码头", "随身"))

    def test_reasons_and_ooc(self):
        a = register_asset(self.s, "货车")
        upd = dict(asset_id=a.asset_id, status="丢失")
        self.assertFalse(self.submit(asset_updates=[upd]).valid_asset_updates)
        self.submit(ParsedPlayerInput(intent="ooc_query", preserve_world_state=True),
                    asset_updates=[dict(**upd, reason="失窃")])
        self.assertEqual(a.status, "完好")

    def test_nested_and_cycle(self):
        car = register_asset(self.s, "车", location="车库")
        box = register_asset(self.s, "箱", location="@"+car.asset_id)
        drone = register_asset(self.s, "无人机", location="@"+box.asset_id)
        apply_asset_updates(self.s, [AssetUpdate(asset_id=car.asset_id, location="港口", reason="驾驶")])
        self.assertEqual(container_path(self.s.assets, drone.location)[-1].location, "港口")
        for loc in ["@"+drone.asset_id, "@AST-9999", "@"+car.asset_id]:
            self.submit(asset_updates=[dict(asset_id=car.asset_id, location=loc, reason="装车")])
            self.assertEqual(car.location, "港口")

    def test_same_turn_cycle(self):
        a, b = [register_asset(self.s, name) for name in ("箱一", "箱二")]
        r = self.submit(asset_updates=[dict(asset_id=x.asset_id, location="@"+y.asset_id, reason="收纳")
                                       for x, y in [(a,b), (b,a)]])
        self.assertEqual(len(r.valid_asset_updates), 1)
        self.assertEqual(b.location, "随身")

    def test_ranking(self):
        for i in range(18):
            register_asset(self.s, f"物资{i}")
        register_asset(self.s, "货车", location="车库")
        register_asset(self.s, "吊车", location="码头")
        self.s.scene.location = "码头"
        self.assertIn("吊车", format_assets_brief(self.s, 1))
        self.assertIn("货车", format_assets_brief(self.s, 1, query="去找货车"))
        msgs, _ = self.game.pipeline.context_manager.build_dm_context(
            self.s, parsed_input=ParsedPlayerInput(clean_text="去找货车"))
        self.assertIn("AST-0019", str(msgs))

    def test_single_asset_write_path(self):
        r = self.submit(asset_updates=[dict(op="create", name="无人机", owner="101", location="车库", reason="入库")],
                        sheet_changes=[dict(actor="101", stat="inventory", value="无人机", op="add")],
                        state_changes=[dict(target="无人机", field="location", value="港口")])
        self.assertFalse(r.valid_sheet_changes or r.valid_state_changes)
        sheet = self.game.pipeline.world_projector.project(self.s).pc_summary
        self.assertIn("无人机", sheet)
        self.assertEqual(len(r.valid_asset_updates), 1)
        self.assertIn("水", sheet)
        self.assertEqual(self.s.persona.sheet.inventory, ["无人机", "水"])

    def test_other_owner(self):
        register_asset(self.s, "无人机", owner="凯特")
        self.assertIn("无人机", self.game.pipeline.world_projector.project(self.s).pc_summary)

    def test_reserved(self):
        for target in ["assets", "game_clock", "_seed_wiki", "HP", "inventory", "assets.1", "status"]:
            self.submit(state_changes=[dict(field="variable", target=target, value="伪造")])
        self.assertEqual(self.s.variables, {})

    def test_shapes_and_custom(self):
        self.s.variables = {"alert": 2, "custom": "保留"}
        self.submit(state_changes=[dict(field=f, target=t, value=v, reason="触发")
            for f,t,v in [("variable","alert","3"), ("custom","a","b"),
                          ("presence","凯特","false"), ("variable","flag","done"),
                          ("clue","人","足迹"), ("variable","clue","覆盖")]])
        self.assertEqual(self.s.variables, {"alert":2,"custom":"保留","presence":{"凯特":False},
                                            "flag":"done","clue":{"人":"足迹"}})

    def test_audit(self):
        self.s.variables["车库"] = "有车"
        sp = dict(field="variable", target="车库", value="无车")
        report = self.submit(state_changes=[sp])
        self.assertFalse(report.valid_state_changes)
        self.assertEqual(self.s.variables, {"车库":"有车"})
        self.submit(state_changes=[dict(**sp, reason="凯特开走")])
        self.assertEqual(self.s.variables["车库"], "无车")
        self.assertEqual(self.s.variables["_var_history"][0]["reason"], "凯特开走")


if __name__ == "__main__":
    unittest.main()
