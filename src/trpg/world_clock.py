"""统一游戏时钟与日程工程管理（FEAT-002）。

以 GameClock.total_minutes（自 start_date 00:00 起的累计分钟数）作为单一事实源，
统一驱动公历日期/时间格式化、回合耗时估算、预约日程到期/错过流转与长期工程进度。
"""

from datetime import date, timedelta
import re
from typing import Any, Dict, List, Optional

from .models import GameClock

# -------------------- 常量与轻量耗时关键词 --------------------

MINUTES_PER_DAY = 1440
APPOINTMENT_GRACE_MINUTES = 60

_REST_RE = re.compile(r"(?:休息|睡觉|入睡|过夜|长休|睡一觉|歇一夜|休整一夜|次日|第二天|等到天亮)")
_TRAVEL_RE = re.compile(
    r"(?:前往|赶往|出发去|开车|坐车|搭乘|地铁|出租车|浮空车|步行到|穿城|长途|旅行|转移到)"
)
_INVESTIGATE_RE = re.compile(
    r"(?:搜索|搜查|调查|骇入|黑客|破解|入侵|修理|维修|改装|治疗|包扎|审讯|查阅|分析|研究|潜入|摸索|翻找|排查)"
)
_QUICK_ACTION_RE = re.compile(
    r"(?:开枪|射击|攻击|挥砍|闪避|躲开|说话|回答|询问|大喊|低声|点头|摇头|握手|对话|交谈|递给|拔枪|冲上去|踹门)"
)


# -------------------- 日期解析与格式化 --------------------


def _parse_start_date(start_date: str) -> date:
    """解析起始公历日期 YYYY-MM-DD，非法时回退 2049-01-01。"""
    try:
        return date.fromisoformat((start_date or "").strip())
    except ValueError:
        return date(2049, 1, 1)


def format_minute_point(start_date: str, total_minutes: int) -> str:
    """将累计分钟数格式化为 'YYYY-MM-DD HH:MM（第N天）'。"""
    base = _parse_start_date(start_date)
    total = max(0, int(total_minutes))
    day_offset, rem = divmod(total, MINUTES_PER_DAY)
    hour, minute = divmod(rem, 60)
    cur_date = base + timedelta(days=day_offset)
    return f"{cur_date.isoformat()} {hour:02d}:{minute:02d}（第{day_offset + 1}天）"


def format_game_time(clock: GameClock) -> Dict[str, Any]:
    """导出统一游戏时钟的完整结构化视图（含待办预约与活跃工程摘要）。"""
    base = _parse_start_date(clock.start_date)
    total = max(0, int(clock.total_minutes))
    day_offset, rem = divmod(total, MINUTES_PER_DAY)
    hour, minute = divmod(rem, 60)
    cur_date = base + timedelta(days=day_offset)
    date_str = cur_date.isoformat()
    time_str = f"{hour:02d}:{minute:02d}"
    day_index = day_offset + 1
    if clock.second:
        time_str += f":{clock.second:02d}"
    formatted = f"{date_str} {time_str}（第{day_index}天）"

    upcoming_appointments: List[Dict[str, Any]] = []
    for appt in sorted(clock.appointments, key=lambda a: a.due_minute):
        if appt.status in ("pending", "due"):
            item = appt.model_dump()
            item["due_formatted"] = format_minute_point(clock.start_date, appt.due_minute)
            item["minutes_until"] = appt.due_minute - total
            upcoming_appointments.append(item)

    active_projects: List[Dict[str, Any]] = []
    for proj in clock.projects:
        if proj.status == "active":
            req = max(1, int(proj.required_minutes))
            elapsed = max(0, int(proj.elapsed_minutes))
            item = proj.model_dump()
            item["progress_pct"] = min(100, int(round(elapsed * 100 / req)))
            item["remaining_minutes"] = max(0, req - elapsed)
            active_projects.append(item)

    return {
        "start_date": base.isoformat(),
        "date": date_str,
        "time": time_str,
        "day_index": day_index,
        "total_minutes": total,
        "total_seconds": total * 60 + clock.second,
        "default_turn_minutes": int(clock.default_turn_minutes),
        "formatted": formatted,
        "upcoming_appointments": upcoming_appointments,
        "active_projects": active_projects,
    }


def format_clock_brief(clock: GameClock) -> str:
    """生成供 DM 上下文与个人终端复用的紧凑游戏时钟摘要。"""
    info = format_game_time(clock)
    lines = [f"当前游戏时间：{info['formatted']}"]

    upcoming = info["upcoming_appointments"][:3]
    if upcoming:
        appt_parts = []
        for a in upcoming:
            tag = "【已到期】" if a["status"] == "due" else ""
            loc = f"@{a['location']}" if a.get("location") else ""
            appt_parts.append(f"{tag}{a['title']}{loc}（{a['due_formatted']}）")
        lines.append("近期预约：" + "；".join(appt_parts))

    active = info["active_projects"][:3]
    if active:
        proj_parts = [
            f"{p['title']}（{p['elapsed_minutes']}/{p['required_minutes']}分钟，{p['progress_pct']}%）"
            for p in active
        ]
        lines.append("活跃工程：" + "；".join(proj_parts))

    return "\n".join(lines)


# -------------------- 时钟推进与耗时估算 --------------------


def advance_game_clock(clock: GameClock, minutes: int, reason: str = "") -> Dict[str, Any]:
    """推进统一游戏时钟，同步更新预约状态与活跃长期工程进度。"""
    old_total = max(0, int(clock.total_minutes))
    old_formatted = format_minute_point(clock.start_date, old_total)
    delta = int(minutes)
    new_total = max(0, old_total + delta)
    actual_added = new_total - old_total
    clock.total_minutes = new_total
    new_formatted = format_minute_point(clock.start_date, new_total)

    due_appointments: List[Dict[str, Any]] = []
    missed_appointments: List[Dict[str, Any]] = []
    completed_projects: List[Dict[str, Any]] = []

    if actual_added > 0:
        for appt in clock.appointments:
            if appt.status == "pending" and new_total >= appt.due_minute:
                if new_total > appt.due_minute + APPOINTMENT_GRACE_MINUTES:
                    appt.status = "missed"
                    missed_appointments.append(appt.model_dump())
                else:
                    appt.status = "due"
                    due_appointments.append(appt.model_dump())
            elif appt.status == "due" and new_total > appt.due_minute + APPOINTMENT_GRACE_MINUTES:
                appt.status = "missed"
                missed_appointments.append(appt.model_dump())

        for proj in clock.projects:
            if proj.status != "active":
                continue
            proj.elapsed_minutes = min(proj.required_minutes, proj.elapsed_minutes + actual_added)
            if proj.elapsed_minutes >= proj.required_minutes:
                proj.status = "completed"
                completed_projects.append(proj.model_dump())

    return {
        "minutes_added": actual_added,
        "reason": reason,
        "old_formatted": old_formatted,
        "new_formatted": new_formatted,
        "due_appointments": due_appointments,
        "missed_appointments": missed_appointments,
        "completed_projects": completed_projects,
    }


def infer_turn_minutes(
    action_text: str,
    clock: GameClock,
    declared_minutes: Optional[int] = None,
) -> int:
    """估算单回合消耗的游戏内分钟数（DM 显式声明优先，否则按轻量关键词推断）。"""
    if declared_minutes is not None:
        return max(0, min(10080, int(declared_minutes)))

    text = (action_text or "").strip()
    if text:
        if _REST_RE.search(text):
            return 480
        if _TRAVEL_RE.search(text):
            return 60
        if _INVESTIGATE_RE.search(text):
            return 30
        if _QUICK_ACTION_RE.search(text):
            return 5

    return max(0, int(clock.default_turn_minutes))


def turn_seconds(text, clock, patch):
    """一次行动只结算一次。没有显式耗时的简短对话按秒估算。"""
    if patch and patch.time_advance_seconds is not None:
        return patch.time_advance_seconds
    if patch and patch.time_advance_minutes is not None:
        return patch.time_advance_minutes * 60
    match = re.search(r'(?:等待|等了|休息|睡了?|跳过)\s*(\d+)\s*(秒|分钟|小时|天)', text)
    if match:
        return min(604800, int(match[1]) * {'秒':1,'分钟':60,'小时':3600,'天':86400}[match[2]])
    if any(rx.search(text) for rx in (_REST_RE, _TRAVEL_RE, _INVESTIGATE_RE)):
        return 60 * infer_turn_minutes(text, clock)
    if text and (text.endswith(('？','?','”','！','!')) or re.search('说|聊|回答|问道|你好|早安',text)):
        return max(4, min(90, len(text)//3 + 5))
    return 60 * infer_turn_minutes(text, clock)
