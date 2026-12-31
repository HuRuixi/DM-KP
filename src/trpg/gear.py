"""模组物资实例化与装备投影。模板随会话冻结，读档不重复发放。"""
from datetime import datetime
from .asset_identity import actors, sync_actor_names
from .assets import register_asset, find_asset, _is_asset_usable
from .models import Accounts, Product, TodoItem, AssetChangeRecord, AssetUpdate
from .world_clock import format_game_time


def launch_campaign(state, mod):
    if not mod.launch or state.catalog:
        return
    cfg = mod.launch
    contact = next((x for x in state.characters if x.name == cfg['contact']), None)
    if not contact or not contact.sheet or not state.persona.sheet:
        raise ValueError('请选择模组自带的主角和独立同伴')
    sync_actor_names(state)
    names = {'pc': state.persona.name, 'k': contact.name, 'corp': '康陶', '': ''}
    start = datetime.fromisoformat(cfg['start'])
    clock = state.game_clock
    clock.start_date = str(start.date())
    clock.total_minutes = start.hour * 60 + start.minute
    clock.second = start.second
    state.scene.location = cfg['location']
    state.scene.time = format_game_time(clock)['formatted']
    state.catalog = {key: Product(**v) for key, v in cfg['catalog'].items()}
    from .models import Place
    state.places = {k: Place(**v) for k,v in cfg.get('places',{}).items()}
    state.accounts = Accounts(balances=cfg['balances'], monthly=cfg['monthly'],
                              settled_month=clock.start_date[:7])
    state.wallet_refs[contact.asset_actor_id]=['k_cash','k_bank']
    state.terminal.todos = [TodoItem(**t, actor_ref=contact.asset_actor_id) for t in cfg['todos']]
    refs = {}
    for row in cfg['issues']:
        key = row['template']
        p = state.catalog[key]
        loc = row['location']
        a = register_asset(state, p.name, category=p.category, owner=names[row['owner']],
                           holder=names[row['holder']], location=refs.get(loc, loc),
                           equipped=bool(p.implant), reason='开局清点', notes=p.kind or p.implant)
        a.template_id = key
        a.quantity = row['quantity']
        refs[row.get('ref', key)] = '@' + a.asset_id
    for ref, actor in actors(state):
        if actor not in (contact, state.persona):
            continue
        sh = actor.sheet
        loss = sum(state.catalog[a.template_id].loss for a in state.assets if a.owner_ref == ref)
        sh.derived['原始EMP'] = sh.attributes['EMP']
        sh.resources['HUM'].current = max(0, sh.resources['HUM'].current - loss)
        sh.attributes['EMP'] = sh.resources['HUM'].current // 10
    project_gear(state)


def project_gear(state):
    from .loadout import reconcile
    reconcile(state)
    if not state.catalog:
        return
    for ref, actor in actors(state):
        if not actor.sheet or '原始EMP' not in actor.sheet.derived:
            continue
        equipped = [(a, state.catalog[a.template_id]) for a in state.assets
                    if a.template_id and (a.holder_ref or a.owner_ref) == ref
                    and a.equipped and _is_asset_usable(a) and a.location in ('随身','植入')]
        links = {p.implant for a,p in equipped if a.location == '植入'}
        linked = '神经连接' in links and bool({'智能握把','腕部接口'} & links)
        d = actor.sheet.derived
        d['护甲SP_头部'] = max((max(0,p.head - a.head_loss) for a,p in equipped), default=0)
        d['护甲SP_躯干'] = max((max(0,p.body - a.body_loss) for a,p in equipped), default=0)
        d['有效力量'] = actor.sheet.attributes['BODY']
        d['移动修正'] = d['REF修正'] = d['DEX修正'] = 0
        for a,p in equipped:
            if p.power:
                d['REF修正'] = d['DEX修正'] = 0 if a.powered else -2
                a.modifiers = {'隐匿':-2}
                d['有效力量'] += 2 if a.powered else 0
                d['移动修正'] = -1 if a.powered else -3
            if p.smart and not linked:
                a.connected = False
        strength = d['有效力量']
        d['徒手伤害D6'] = 1 if strength < 5 else 2 if strength < 7 else 3 if strength < 11 else 4
    for a in state.assets:
        if not a.template_id:
            continue
        p = state.catalog[a.template_id]
        if p.power and a.location != '随身':
            a.modifiers = {}
        if not a.equipped or a.location != '随身' or not _is_asset_usable(a):
            a.connected = False
        if p.skill:
            bonus = p.quality + int(p.smart and a.connected)
            a.modifiers = {p.skill: bonus, **({'自动射击': bonus} if p.auto else {})}
            a.effect_key = 'equipment:' + p.category


def validate_equipment(state, asset, upd):
    if not asset or not asset.template_id:
        return
    p = state.catalog[asset.template_id]
    if asset.installed_at and any(getattr(upd,k) is not None for k in ('owner','holder','location','equipped')):
        raise ValueError('请先从总部拆下设备')
    if p.implant and any(getattr(upd,k) is not None for k in ('owner','holder','location','equipped')):
        raise ValueError('植入物不能通过普通转移或穿脱操作处理')
    if upd.category and upd.category != p.category:
        raise ValueError('型号类别不可更改')
    if upd.equipped:
        if (upd.location or asset.location).strip() != '随身':
            raise ValueError('请先取出到随身位置')
        if not _is_asset_usable(asset) or not asset.quantity:
            raise ValueError('当前物品不可用')
        from .loadout import WEAPONS, holder, sockets
        if p.category == 'weapon' and not asset.slot and sum(
            x.slot in WEAPONS and holder(x) == holder(asset) for x in state.assets
        ) >= len(WEAPONS):
            raise ValueError('三个武器槽已满，请先卸下武器')
        for other in state.assets:
            if other is asset or not other.template_id or not other.equipped:
                continue
            if (asset.holder_ref or asset.owner_ref) != (other.holder_ref or other.owner_ref):
                continue
            q = state.catalog[other.template_id]
            if set(sockets(asset,p)).intersection(sockets(other,q)):
                raise ValueError('装备位置已占用，请先卸下' + other.name)


def operate(state, aid, op, count=1):
    a = find_asset(state, asset_id=aid)
    if not a or not a.template_id:
        raise ValueError('找不到已登记的型号')
    p = state.catalog[a.template_id]
    if op == 'power' and p.power:
        field, value = 'powered', not a.powered
    elif op == 'connect' and p.smart and a.equipped:
        field, value = 'connected', not a.connected
    elif op == 'consume' and p.stack and not p.ammo_type and 0 < count <= a.quantity:
        field, value = 'quantity', a.quantity-count
    else:
        raise ValueError('不支持该操作或数量不足')
    old = getattr(a,field)
    setattr(a,field,value)
    if not a.quantity:
        a.equipped = False
    project_gear(state)
    if getattr(a, field) != value:
        raise ValueError('需要启用兼容接口并手持武器')
    a.history.append(AssetChangeRecord(round=state.round, field=field, old_value=str(old),
                                      new_value=str(value), reason='终端操作'))


def character_action(state, card, command):
    """角色只能提交本人随身装备的穿脱，不能创造物品或替其他人转移资产。"""
    import json
    from .assets import resolve_update, apply_asset_updates
    data = json.loads(command)
    if not isinstance(data,dict) or not isinstance(data.get('id'),str):
        raise ValueError('无效请求')
    a = find_asset(state,asset_id=data['id'])
    if (not a or not card.asset_actor_id or (a.holder_ref or a.owner_ref) != card.asset_actor_id
            or a.location != '随身' or data.get('op') not in ('equip','unequip')):
        raise ValueError('超出角色权限')
    upd = AssetUpdate(asset_id=a.asset_id, equipped=data['op']=='equip', reason=card.name+'自主穿脱')
    resolve_update(state,upd)
    result = apply_asset_updates(state,[upd],current_round=state.round)
    project_gear(state)
    return '；'.join(result) or '装备状态未变'
