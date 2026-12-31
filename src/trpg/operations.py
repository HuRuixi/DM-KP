"""工作事项只跟踪承诺，不反向创造世界事实。"""
from datetime import date
from .models import ScheduledAppointment, TodoItem
from .asset_identity import owner_binding
from .world_clock import format_game_time


def settle(state):
    info = format_game_time(state.game_clock)
    state.scene.time = info['formatted']
    book = state.accounts
    if not book.settled_month:
        return
    b, terms = book.balances, book.monthly
    while book.settled_month < info['date'][:7]:
        y, m = map(int, book.settled_month.split('-'))
        book.settled_month = date(y + m//12, m%12 + 1, 1).isoformat()[:7]
        pay = min(terms['payment'], b['loan'])
        b['loan'] -= pay
        b['bank'] += terms['bank']
        net = terms['k_bank'] + terms['subsidy'] - terms['rent'] - pay
        b['k_bank'] += net
        book.entries.append(f"{book.settled_month} 月结 · 101 +{terms['bank']} · K 净额 {net:+} · 还贷 {pay}")


def post(state, account, delta, reason):
    book = state.accounts
    if account not in book.balances or account == 'loan' or not delta or not reason.strip():
        raise ValueError('需要有效账户、非零金额与收支依据')
    if book.balances[account] + delta < 0:
        raise ValueError('余额不足')
    book.balances[account] += delta
    book.entries.append(f"{format_game_time(state.game_clock)['formatted']} {account} {delta:+} · {reason}")


def record_work(state, changes):
    items = state.terminal.todos
    clock = state.game_clock
    for cmd in changes[:6]:
        if not cmd.reason.strip():
            continue
        task = next((t for t in items if t.id == cmd.id), None)
        if cmd.id and not task:
            continue
        if cmd.asset_id and not any(x.asset_id == cmd.asset_id for x in state.assets):
            continue
        if cmd.project_id and not any(x.id == cmd.project_id for x in clock.projects):
            continue
        try:
            actor_ref = owner_binding(state, cmd.actor)[1] if cmd.actor else ''
        except ValueError:
            continue
        if not task:
            title = cmd.title.strip()
            if not title or any(''.join(t.title.split()).casefold() == ''.join(title.split()).casefold() for t in items):
                continue
            if cmd.parent and not any(t.id == cmd.parent for t in items):
                continue
            task = TodoItem(title=title, parent=cmd.parent)
            items.append(task)
        task.done = cmd.phase == '已完成'
        if not task.done:
            task.phase = cmd.phase
        task.actor_ref = actor_ref or task.actor_ref
        for key in ('detail','asset_id','project_id','location'):
            if getattr(cmd,key):
                setattr(task,key,getattr(cmd,key))
        if cmd.due_minute is not None:
            task.due_minute = cmd.due_minute
            appt = next((a for a in clock.appointments if a.id == task.appointment_id),None)
            if not appt:
                appt = ScheduledAppointment(title=task.title,due_minute=cmd.due_minute,
                                             location=task.location,counterparty=cmd.actor)
                clock.appointments.append(appt)
                task.appointment_id = appt.id
            appt.due_minute = cmd.due_minute
            appt.status = 'pending'
        if state.catalog and task.done:
            from .hq import complete_mission
            yield from complete_mission(state,task,cmd)
        yield f'{task.title} · {cmd.phase}（{cmd.reason}）'


def sync_work(state):
    projects = {p.id:p for p in state.game_clock.projects}
    appts = {a.id:a for a in state.game_clock.appointments}
    for t in state.terminal.todos:
        a = appts.get(t.appointment_id)
        if a:
            t.due_minute = a.due_minute
            if t.done:
                a.status = 'completed'
            elif t.phase in ('已取消','已失效'):
                a.status = 'cancelled'
        p = projects.get(t.project_id)
        if p and p.status == 'completed' and t.phase not in ('已取消','已失效'):
            t.done = True
