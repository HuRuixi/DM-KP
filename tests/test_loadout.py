import test_v02 as base


class Equipment(base.TestCase):
    setUp = base.Campaign.setUp
    api = base.Campaign.api
    load = base.Campaign.load

    def start(self):
        self.api()
        self.url2 = self.url + "/loadout"
        res = self.c.post(self.url2)
        self.assertEqual(res.status_code, 200, res.text[:120])
        self.v = res.json()

    def item(self, key):
        return next(
            a
            for a in self.v["assets"]
            if a["template_id"] == key and a["holder_ref"] in ("pc", "")
        )

    def do(self, op, key="", dest="", status=200, **kw):
        target = self.item(key)["asset_id"] if key else ""
        payload = dict(op=op, target=target, dest=dest, revision=self.v["revision"])
        payload.update(kw)
        res = self.c.post(self.url2, json=payload)
        self.assertEqual(res.status_code, status, res.text[:150])
        if status == 200 and not kw.get("preview"):
            self.v = res.json()
        return res.json()

    def test_swap_and_ammo(self):
        self.start()
        for n, k in enumerate(("k46", "p45", "knife")):
            self.do("transfer", k, "随身")
            self.do("equip", k, "w" + str(n + 1))
        self.do("hold", "k46")
        self.do("connect", "k46")
        self.assertIn("装备 +2", self.v["actors"][0]["skills"]["手枪"]["detail"])
        self.do("equip", "k46", "w2")
        self.assertEqual(self.item("p45")["slot"], "w1")
        self.do("hold", "p45")
        self.assertFalse(self.item("k46")["connected"])
        self.do("transfer", "ammo_k46", "随身", count=161, status=422)
        self.do("transfer", "ammo_k46", "随身", count=60)
        self.do("reload", "k46")
        self.assertEqual(self.item("k46")["loaded"], 40)
        self.assertEqual(
            sum(
                a["quantity"]
                for a in self.v["assets"]
                if a["template_id"] == "ammo_k46"
            ),
            120,
        )
        self.do("reload", "k46", status=422)
        self.assertEqual(self.c.post(self.url + "/undo").status_code, 200)
        self.v = self.c.post(self.url2).json()
        self.assertEqual(self.item("k46")["loaded"], 0)

    def test_armor_and_remote(self):
        self.start()
        for k in ("ex4", "helmet", "vest"):
            self.do("transfer", k, "随身")
        self.do("equip", "ex4", "head")
        self.do("power", "ex4")
        self.do("equip", "helmet", "head", preview=True)
        self.assertTrue(self.item("ex4")["equipped"])
        self.do("equip", "helmet", "head")
        self.do("equip", "vest", "body")
        self.assertEqual(self.v["actors"][0]["stats"]["身体 SP"], 11)
        self.assertEqual(self.v["actors"][0]["stats"]["头部 SP"], 7)
        self.do("transfer", "ex4", "@" + self.item("car")["asset_id"])
        self.do("transfer", "ex4", "K临时公寓", 422)
        self.do("transfer", "ex4", "101临时公寓", revision="stale", status=409)
        self.do("transfer", "ex4", "101临时公寓")
        self.do("build", target="home", dest="garage", status=422)

    def test_inventory(self):
        self.start()
        self.assertFalse(
            any(x["template_id"] in ["box", "locker"] for x in self.v["assets"])
        )
        self.do("equip", "k46", "w1")
        self.do("hold", "k46")
        aid = self.item("k46")["asset_id"]
        other = self.v["actors"][1]["ref"]
        self.do("transfer", target=aid, dest=other)
        self.assertFalse(
            next(x for x in self.v["assets"] if x["asset_id"] == aid)["equipped"]
        )
        self.do("equip", target=aid, dest="w1", actor=other)
        self.do("transfer", target=aid, dest="pc")
        self.assertFalse(self.item("k46")["slot"])

    def test_hq(self):
        from trpg.models import WorkChange
        from trpg.operations import record_work

        self.start()
        state = self.load()
        cmd = WorkChange(id="OPS-001-A", phase="已完成", reason="接管完成")
        list(record_work(state, [cmd, cmd]))
        base.get_trpg_store().save_session(state)
        self.v = self.c.post(self.url2).json()
        self.assertEqual(self.v["hq_ip"], 40)
        self.assertEqual(len(self.v["places"]), 3)
        self.do("build", target="home", dest="workshop")
        self.do("build", target="home", dest="workshop", status=422)
        self.do("decorate", target="home", dest="workshop", value="暖光灯")
        aid = self.item("tool4")["asset_id"]
        self.do("install", target="home", dest="workshop", value=aid)
        self.do("transfer", target=aid, dest="pc", status=422)
        self.do("uninstall", target="home", dest="workshop", value=aid)
        self.assertEqual(self.load().places["home"].decor["workshop"], "暖光灯")
        self.assertEqual(self.c.post(self.url + "/undo").status_code, 200)
        self.assertEqual(
            next(x for x in self.load().assets if x.asset_id == aid).installed_at,
            "home",
        )
