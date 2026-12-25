"""资产契约回归。仅使用临时存档与 FastAPI TestClient。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from fastapi.testclient import TestClient
from server.app import app
from server.deps import get_trpg_store
from trpg.assets import compute_equipment_modifiers, describe_location, register_asset
from trpg.dm_agent import build_session_patch
from trpg.models import CharacterCard, CharacterSheet, CheckRequest, Persona, SessionState
from trpg.pipeline import TRPGPipeline
from trpg.session import TRPGSession


class IdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, DMKP_DATA_DIR=tmp.name, DMKP_FAKE_LLM="1")
        env.start()
        self.addCleanup(env.stop)
        self.db = get_trpg_store()
        sheet = CharacterSheet(name="101", inventory=["无人机", "水"])
        self.s = SessionState(session_id="case", persona=Persona(name="101", sheet=sheet),
                              characters=[CharacterCard(name="凯特", aliases=["Kate"])])
        self.db.save_session(self.s)
        self.game = TRPGSession.__new__(TRPGSession)
        self.game.state = self.s
        self.game.pipeline = TRPGPipeline.default()
        self.c = TestClient(app)
        self.addCleanup(self.c.close)
        self.url = "/api/sessions/case/assets"

    def submit(self, **kw):
        command = build_session_patch("行动", {"asset_updates": [{"reason": "交接", **kw}]})
        return self.game._validate_and_apply_patch(command)[1]

    def load(self):
        return self.db.load_session("case")

    def post(self, **kw):
        r = self.c.post(self.url, json=kw)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["asset"]["asset_id"]

    def test_create_twice_then_modify_only_second(self):
        for owner in ["101", "Kate"]:
            self.submit(op="create", name="车", owner=owner)
        a, b = self.s.assets
        self.assertNotEqual(a.asset_id, b.asset_id)
        self.assertEqual(b.owner, "凯特")
        self.submit(op="update", asset_id=b.asset_id, rename_to="二号", category="vehicle")
        self.assertEqual((a.name, b.name, b.category), ("车", "二号", "vehicle"))
        self.submit(op="update", asset_id=b.asset_id, location="码头")
        self.assertEqual(b.category, "vehicle")

    def test_no_implicit_transfer(self):
        self.submit(op="create", name="车", owner="101")
        for data in [dict(name="车"), dict(op="update", name="车"),
                     dict(op="create", name="车", asset_id="AST-0001")]:
            self.assertFalse(self.submit(owner="凯特", **data).valid_asset_updates)
        self.assertEqual([a.owner for a in self.s.assets], ["101"])

    def test_model_cannot_grant_bonus(self):
        r = self.submit(op="create", name="夜视仪", modifiers={"感知": 99}, owner="101")
        self.assertFalse(r.valid_asset_updates or self.s.assets)
        a = register_asset(self.s, "镜", owner="101", modifiers={"感知": 2})
        self.submit(asset_id=a.asset_id, modifiers={"感知": 99})
        self.assertEqual(a.modifiers, {"感知": 2})

    def test_gear_must_be_active_and_accessible(self):
        box = register_asset(self.s, "箱子")
        a = register_asset(self.s, "无人机", owner="101", modifiers={"感知": 2})
        def value():
            q = CheckRequest(actor="101", target="感知")
            return compute_equipment_modifiers(q, None, self.s.assets)[0]
        self.assertEqual(value(), 0)
        self.submit(asset_id=a.asset_id, equipped=True)
        self.assertEqual(value(), 2)
        self.submit(asset_id=a.asset_id, location="@"+box.asset_id)
        self.assertFalse(a.equipped)
        self.assertEqual(value(), 0)
        self.submit(asset_id=a.asset_id, location="随身", equipped=True)
        self.assertEqual(value(), 2)
        self.submit(asset_id=a.asset_id, owner="凯特", equipped=True)
        self.assertFalse(a.equipped)

    def test_role_identity_survives_rename_and_reload(self):
        a = register_asset(self.s, "车", owner="Kate")
        self.s.characters[0].name = "凯瑟琳"
        self.db.save_session(self.s)
        b = self.load().assets[0]
        self.assertEqual((a.owner_ref, b.owner), (b.owner_ref, "凯瑟琳"))

    def test_ambiguous_actors(self):
        self.s.characters.append(CharacterCard(name="另一人", aliases=["Kate"]))
        self.assertFalse(self.submit(op="create", name="车", owner="Kate").valid_asset_updates)

    def test_explicit_create_required(self):
        self.assertFalse(self.submit(name="短刀", owner="101").valid_asset_updates)
        self.assertFalse(self.s.assets)

    def test_manual_transfer_delete_and_undo(self):
        aid = self.post(name="无人机", owner="101")
        item = self.url+"/"+aid
        change = dict(owner="凯特", name="小黑")
        self.assertEqual(self.c.patch(item, json=change).status_code, 200)
        self.assertEqual(self.load().persona.sheet.inventory, ["无人机", "水"])
        self.assertEqual(self.c.delete(item).status_code, 200)
        self.game.state = self.load()
        self.assertTrue(self.game.undo_last_turn())
        self.assertEqual(self.game.state.assets[0].name, "小黑")
        self.assertTrue(self.game.undo_last_turn())
        self.assertEqual(self.game.state.assets[0].owner, "101")
        self.assertIn("无人机", self.game.state.persona.sheet.inventory)
        self.assertTrue(self.game.undo_last_turn())
        self.assertNotEqual(register_asset(self.game.state,"新物品").asset_id, aid)

    def test_parent_move_and_delete_guard(self):
        car = self.post(name="车", location="车库")
        box = self.post(name="箱", location="@"+car)
        self.post(name="设备", location="@"+box, owner="凯特")
        self.assertEqual(self.c.patch(self.url+"/"+car, json={"location":"@"+box}).status_code,422)
        self.assertEqual(self.c.patch(self.url+"/"+car, json={"location":"港口"}).status_code,200)
        assets = self.load().assets
        self.assertIn("港口", describe_location(assets[-1],assets))
        self.assertEqual(assets[-1].owner, "凯特")
        self.assertEqual(self.c.delete(self.url+"/"+box).status_code,409)

    def test_loan_without_change_of_title(self):
        asset = register_asset(self.s, "扫描仪", owner="康陶", holder="Kate", equipped=True,
                               modifiers={"感知": 2})
        self.assertEqual((asset.owner, asset.holder), ("康陶", "凯特"))
        for actor, expected in [("101", 0), ("凯特", 2)]:
            req = CheckRequest(actor=actor, target="感知")
            self.assertEqual(compute_equipment_modifiers(req, None, self.s.assets)[0], expected)
        self.submit(op="update", asset_id=asset.asset_id, holder="")
        self.assertEqual((asset.owner, asset.holder, asset.equipped), ("康陶", "", False))

    def test_streaming_and_context(self):
        from trpg.dm_agent import DMAgent

        class Client:
            def chat_completion_stream(self, *args, **kwargs):
                yield "收到。\n<<<ST"
                yield 'ATE>>>\n{"asset_updates":[{"op":"create","name":"车","owner":"101","reason":"交车"}]}'

        self.game.dm = DMAgent(Client())
        events = list(self.game._stream_dm_turn(messages=[{"role":"user","content":"接车"}]))
        self.assertNotIn("asset_updates", "".join(e["text"] for e in events if e["type"] == "token"))
        self.assertEqual(len(self.s.assets), 1)
        messages, _ = self.game.pipeline.context_manager.build_dm_context(self.s)
        self.assertIn("AST-0001", str(messages))

    def test_existing_ids_high_water(self):
        a = register_asset(self.s, "车")
        a.asset_id = "AST-0901"
        self.s.asset_seq = 0
        self.assertEqual(register_asset(self.s, "箱").asset_id, "AST-0902")


if __name__ == "__main__":
    unittest.main()
