"""V0.2 离线模组、剧情图、终端与数据契约测试。"""
import os
import random
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
from server.app import app
from server.deps import get_trpg_store
from trpg.dm_agent import build_session_patch
from trpg.fake_llm import FakeLLMClient
from trpg.gear import launch_campaign, character_action
from trpg.models import SessionState, ChatMessage, SessionPatch, CheckRequest
from trpg.modules import load_module
from trpg.rules.cpred import validate_cpred_sheet_budget
from trpg.session import TRPGSession
from trpg.operations import settle
from trpg.world_clock import format_game_time
from trpg.assets import compute_equipment_modifiers


class Campaign(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ,DMKP_FAKE_LLM='1',DMKP_DATA_DIR=folder.name)
        env.start()
        self.addCleanup(env.stop)
        m = self.mod = load_module('cpred2049_101_v02')
        self.s = SessionState(persona=m.persona, characters=m.companions, ruleset=m.ruleset,
                              module_id=m.id, scenario=m.scenario, secrets=m.secrets, prep_mode='open_world')
        launch_campaign(self.s,m)
        self.k = self.s.characters[0]
        self.g = TRPGSession(self.s,FakeLLMClient(check_every=100))

    def api(self):
        self.c = TestClient(app)
        self.addCleanup(self.c.close)
        body = self.c.get('/api/modules/'+self.mod.id).json()
        self.assertNotIn('launch',body)
        body.update(module_id=self.mod.id,prep_mode='open_world')
        res = self.c.post('/api/sessions',json=body)
        self.assertEqual(res.status_code,200,res.text[:220])
        self.sid = res.json()['session_id']
        self.url = '/api/sessions/'+self.sid
        return self.c

    def load(self):
        return get_trpg_store().load_session(self.sid)

    def test_budget(self):
        fresh = load_module(self.mod.id)
        for a in [fresh.persona,*fresh.companions]:
            self.assertTrue(validate_cpred_sheet_budget(a.sheet,ruleset_mode='standard')['valid'])
        self.assertIn('做饭',fresh.persona.description)
        self.assertIn('做饭',fresh.companions[0].description)

    def test_launch(self):
        state = self.s
        self.assertEqual(state.scene.time[:16],'2049-01-01 09:17')
        initial = state.model_dump()
        launch_campaign(state,self.mod)
        self.assertEqual(initial,state.model_dump())
        self.assertEqual(len(state.assets),len({a.asset_id for a in state.assets}))
        self.assertEqual(state.persona.sheet.resources['HUM'].current,46)
        self.assertEqual(self.k.sheet.resources['HUM'].current,43)
        self.assertEqual(state.persona.sheet.derived['护甲SP_躯干'],0)
        self.assertEqual(len(state.terminal.todos),2)

    def test_dialog(self):
        list(self.g.play({'type':'start'}))
        self.assertEqual([m.kind for m in self.s.messages if m.kind!='system'],['dm','character'])
        self.assertIn('西红柿',self.s.messages[-1].content)
        for msg in ('K，新年快乐！','你昨晚睡得怎么样？'):
            list(self.g.play({'type':'say','text':msg}))
            self.assertNotIn('dm_narrate',self.s.last_graph_trace)
            self.assertEqual(self.s.messages[-1].kind,'character')
        self.assertLess(self.s.game_clock.second,35)
        list(self.g.play({'type':'say','text':'我检查车。'}))
        self.assertIn('dm_narrate',self.s.last_graph_trace)

    def test_names(self):
        self.k.talkativeness = 0
        for line in ('凯特没有说话。','K靠在车门边。'):
            self.s.messages=[ChatMessage(name='101',kind='user',content='OK，去看看。'),
                             ChatMessage(name='DM',kind='dm',content=line)]
            self.assertFalse(self.g._schedule())
        self.s.messages.append(ChatMessage(name='101',kind='user',content='K，你怎么看？'))
        self.assertEqual(self.g._schedule(),[self.k])
        self.s.variables['presence']={self.k.name:False}
        self.assertFalse(self.g._schedule())

    def test_clock(self):
        p=build_session_patch('检查',{'time_advance_minutes':3,'scene':{'time':'昨天'}})
        q=self.g._validate_and_apply_patch(p)[0]
        list(self.g._end_round_events(q))
        self.assertEqual(self.s.game_clock.total_minutes,560)
        for seconds in [38,27]:
            list(self.g._end_round_events(build_session_patch('说话',{'time_advance_seconds':seconds})))
        self.assertEqual(self.s.scene.time[:19],'2049-01-01 09:21:05')
        self.s.game_clock.total_minutes=31*1440
        settle(self.s)
        settle(self.s)
        self.assertEqual(self.s.accounts.balances['bank'],18000)
        self.assertEqual(self.s.accounts.balances['k_bank'],3700)
        self.assertEqual(self.s.accounts.balances['loan'],6050)

    def test_board(self):
        p=build_session_patch('约定',{'work_updates':[dict(title='去取货',reason='确认预约',due_minute=600)]})
        for _ in range(2):
            self.g._validate_and_apply_patch(p)
        self.assertEqual(len(self.s.terminal.todos),3)
        self.assertEqual(len(self.s.game_clock.appointments),1)
        task=self.s.terminal.todos[-1]
        self.g._validate_and_apply_patch(build_session_patch('取货',{'work_updates':[dict(id=task.id,reason='签收',phase='已完成')]}))
        self.assertTrue(task.done)
        self.assertEqual(self.s.game_clock.appointments[0].status,'completed')

    def test_operations(self):
        c=self.api()
        state=self.load()
        a=next(a for a in state.assets if a.template_id=='ex4' and a.holder_ref=='pc')
        route=self.url+'/assets/'+a.asset_id
        self.assertEqual(c.patch(route,json=dict(location='随身',equipped=True)).status_code,200)
        sheet=self.load().persona.sheet
        self.assertEqual(sheet.derived['有效力量'],9)
        self.assertEqual(sheet.derived['护甲SP_躯干'],14)
        op=self.url+'/terminal/operations'
        self.assertEqual(c.post(op,json=dict(op='power',target=a.asset_id)).status_code,200)
        self.assertEqual(self.load().persona.sheet.derived['有效力量'],7)
        self.assertEqual(c.patch(route,json=dict(equipped=False)).status_code,200)
        self.assertEqual(self.load().persona.sheet.derived['护甲SP_躯干'],0)
        self.assertEqual(c.post(op,json=dict(op='post',target='cash',amount=-501,reason='支出')).status_code,422)
        self.assertEqual(c.post(op,json=dict(op='post',target='cash',amount=-20,reason='吃饭')).status_code,200)
        self.assertEqual(self.load().accounts.balances['cash'],480)
        self.assertEqual(self.load().persona.sheet.resources['HUM'].current,46)

    def test_smartgun(self):
        c=self.api()
        gun=next(a for a in self.load().assets if a.template_id=='k46' and a.holder_ref=='pc')
        self.assertEqual(c.patch(self.url+'/assets/'+gun.asset_id,json=dict(location='随身',equipped=True)).status_code,200)
        self.assertEqual(c.post(self.url+'/terminal/operations',json=dict(op='connect',target=gun.asset_id)).status_code,200)
        state=self.load()
        check=CheckRequest(actor='101',kind='attack',target='手枪')
        self.assertEqual(compute_equipment_modifiers(check,state.persona.sheet,state.assets)[0],2)
        with self.assertRaises(ValueError):
            character_action(self.s,self.k,'{"id":"'+gun.asset_id+'","op":"unequip"}')

    def test_reload_undo(self):
        c = self.api()
        before = self.load()
        response = c.post(self.url+'/terminal/operations',
                          json=dict(op='post',target='bank',amount=-80,reason='日用品'))
        self.assertEqual(response.status_code,200)
        loaded = self.load()
        self.assertEqual(loaded.accounts.balances['bank'],11920)
        self.assertTrue(TRPGSession(loaded,FakeLLMClient()).undo_last_turn())
        get_trpg_store().save_session(loaded)
        restored = self.load()
        self.assertEqual(restored.accounts,before.accounts)
        self.assertEqual(restored.assets,before.assets)
        self.assertEqual(restored.game_clock,before.game_clock)
