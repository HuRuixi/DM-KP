"""团队总部。点数由任务结算记录推导，安装仅引用真实设备。"""

from .models import HQEntry, Place
from .assets import find_asset, register_asset, _is_asset_usable
from uuid import uuid4

FACILITIES = {
    "workshop": {
        "name": "技术工坊",
        "en": "Workshop",
        "role": "技术专家",
        "subtitle": "可同时推进两个制造项目",
        "effects": [
            "技术专家在此升级、制造或发明时，可把同等工时计入第二个项目。",
            "可将同等工时再计入第三个项目。",
        ],
        "tools": ["tool4", "tool5", "tool8", "tool9"],
        "cost": 40,
    },
    "garage": {
        "name": "车库",
        "en": "Garage",
        "role": "团队 · 游牧民",
        "subtitle": "团队公用车辆",
        "effects": [
            "团队获得一辆不可出售的紧凑型汽车，不受游牧民的驾驭能力加成。车辆彻底报废会失去本项改进。",
            "游牧民的全部车辆完好且耐久全满时，可用一周休整时间重选驾驭能力配置。",
        ],
        "tools": ["tool6", "tool10"],
        "cost": 40,
    },
    "wall": {
        "name": "证据墙",
        "en": "Evidence Wall",
        "role": "执法者 · 媒体人",
        "subtitle": "调查线索与档案分析",
        "effects": [
            "执法者与媒体人在持续调查中，指定的资料检索、推理等检定获得 +2。",
            "执法者的加值提升至 +3。媒体人保留 +2，相关报道的可信度判定另有提升。",
        ],
        "tools": ["tool0", "tool2", "tool3"],
        "cost": 40,
    },
    "medbay": {
        "name": "医疗室",
        "en": "Medbay",
        "role": "团队 · 医疗技师",
        "subtitle": "自然恢复与医疗检定",
        "effects": [
            "成员自然恢复时按 BODY +2 计算。医疗技师在此进行急救、护理和手术检定时获得 +2。",
            "医疗技师可用化学技能进行街头药物相关的制造、改良与发明。",
        ],
        "tools": ["tool7"],
        "cost": 40,
    },
    "server": {
        "name": "服务器机房",
        "en": "Server Room",
        "role": "团队 · 网络行者",
        "subtitle": "总部网络与安防",
        "effects": [
            "总部获得网络架构和 20,000 EB 专项安防配置额度。余额不能保留，所购设备不得移走或变卖。",
            "网络行者可使用电子与安防技能改良、制造或发明网络接入设备和程序。",
        ],
        "tools": ["tool0", "tool1", "tool10"],
        "cost": 40,
    },
    "lounge": {
        "name": "会客室",
        "en": "Lounge",
        "role": "中间人 · 媒体人",
        "subtitle": "面对面会谈与交涉",
        "effects": [
            "中间人在此面谈时，指定的交易、说服、交谈等检定获得 +2。",
            "中间人和媒体人为约见符合条件的人脉安排面谈时，相关检定获得 +2。",
        ],
        "tools": ["tool0", "tool1"],
        "cost": 40,
    },
}


def balance(s):
    return sum(e.delta for e in s.hq_log)


def accessible(s, place):
    return place.controlled and s.scene.location in [place.location, *place.nearby]


def complete_mission(s, task, cmd):
    # 只有主持人提交的已完成任务能结算；勾选个人待办不产生点数。
    src = "mission:" + task.id
    if any(e.source == src for e in s.hq_log):
        return
    initial = s.module_id == "cpred2049_101_v02" and task.id == "OPS-001-A"
    loc = cmd.secured_site.strip() or ("海伍德旧汽修厂" if initial else "")
    if loc.startswith(("@", "npc:")) or loc in ("随身", "植入", "pc"):
        return
    award = 40 if initial else cmd.group_ip
    if not (loc or award or cmd.lost_site):
        return
    s.hq_log.append(HQEntry(source=src, title=task.title, delta=award))
    if award:
        yield f"团队任务结算 +{award} HQ IP"
    for place in s.places.values():
        if place.location == cmd.lost_site.strip():
            place.controlled = False
    if loc:
        existing = next((x for x in s.places.values() if x.location == loc), None)
        if existing:
            existing.controlled = True
        else:
            s.places[uuid4().hex] = Place(
                name=loc,
                location=loc,
                nearby=["海伍德旧汽修厂", "旧汽修厂", "汽修厂"] if initial else [],
            )
        yield f"取得据点控制权：{loc}"


def apply(s, c):
    place = s.places.get(c.target)
    f = FACILITIES.get(c.dest)
    if not place or not place.controlled or not f:
        raise ValueError("无效功能区或已失去控制")
    lv = place.levels.get(c.dest, 0)
    if c.op == "build":
        if lv >= len(f["effects"]) or balance(s) < f["cost"]:
            raise ValueError("点数不足或已满级")
        if not lv and c.dest == "garage":
            register_asset(
                s,
                "团队紧凑型汽车",
                "vehicle",
                "外勤组",
                place.location,
                notes="车库配发，不可出售",
                current_round=s.round,
                reason="建设车库",
            )
        place.levels[c.dest] = lv + 1
        s.hq_log.append(
            HQEntry(
                source=c.target,
                title=place.name + " · " + f["name"] + ("升级" if lv else "建设"),
                delta=-f["cost"],
            )
        )
        return
    if not lv:
        raise ValueError("请先建设功能区")
    if c.op == "decorate":
        place.decor[c.dest] = c.value.strip()
        return
    a = find_asset(s, asset_id=c.value)
    if (
        not accessible(s, place)
        or not a
        or not a.quantity
        or a.location != place.location
        or a.template_id not in f["tools"]
    ):
        raise ValueError("只能操作现场的适配设备")
    if c.op == "install":
        if a.installed_at or not _is_asset_usable(a):
            raise ValueError("设备被占用或不可用")
        a.installed_at, a.facility = c.target, c.dest
    elif (a.installed_at, a.facility) == (c.target, c.dest):
        a.installed_at = a.facility = ""
    else:
        raise ValueError("设备不在此功能区")


def brief(s):
    lines = [
        "总部规则：仅在明确完成团队任务时用 work_updates 提交已完成及 group_ip（团体奖励，10至80的整十数）。实际接管或失去场地时在该事项填 secured_site 或 lost_site，沿用准确地点名。个人待办无奖励。"
    ]
    for site, p in s.places.items():
        lines.append(p.location + (" 已控制" if p.controlled else " 已失守"))
        if not accessible(s, p):
            continue
        for k, n in p.levels.items():
            f = FACILITIES[k]
            lines.append(
                f["name"]
                + "："
                + "".join(f["effects"][:n])
                + " 安装设备："
                + "、".join(
                    a.name
                    for a in s.assets
                    if a.installed_at == site and a.facility == k
                )
                + " 陈设（仅描述）："
                + p.decor.get(k, "")[:90]
            )
    return "\n".join(lines)[:1400]
