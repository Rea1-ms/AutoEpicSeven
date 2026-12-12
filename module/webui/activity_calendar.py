from datetime import datetime, timedelta
from html import escape

from pywebio.output import put_html, put_text, put_warning

from module.game_info.catalog import SERVER_FAMILIES, GamePeriod, aware_time, load_info
from module.webui.lang import t

ACTIVITY_CALENDAR_PAGE = "ActivityCalendar"

CALENDAR_STYLE = """<style>
    .aes-activity-calendar { margin: .75rem 0; }
    .aes-activity-calendar h3 { font-size: 1rem; margin: .8rem 0 .3rem; }
    .aes-calendar-row {
        display: grid;
        grid-template-columns: minmax(15rem, 40%) minmax(0, 1fr);
        align-items: center;
        gap: .75rem;
        padding: .38rem 0;
        border-bottom: 1px solid rgba(127, 127, 127, .2);
    }
    .aes-calendar-dates { display: block; font-size: .77rem; opacity: .8; }
    .aes-calendar-axis, .aes-calendar-track { position: relative; height: .9rem; }
    .aes-calendar-axis { container: calendar-axis / inline-size; }
    .aes-calendar-axis span {
        position: absolute;
        left: var(--tick-position);
        transform: translateX(-50%);
        white-space: nowrap;
    }
    .aes-calendar-axis span:first-child { left: 0; transform: none; }
    .aes-calendar-axis span:last-child:not(:first-child) { left: auto; right: 0; transform: none; }
    @container calendar-axis (max-width: 17rem) {
        .aes-calendar-axis span:not(:first-child, :nth-child(3), :last-child) { display: none; }
    }
    @container calendar-axis (max-width: 10rem) {
        .aes-calendar-axis span:not(:first-child, :last-child) { display: none; }
    }
    .aes-calendar-track { background: rgba(127, 127, 127, .12); border-radius: .3rem; }
    .aes-calendar-bar { position: absolute; height: 100%; min-width: 2px; border-radius: .3rem; }
    .aes-calendar-bar.ongoing { background: #397bc9; }
    .aes-calendar-bar.upcoming { background: rgba(71, 139, 219, .38); border: 1px solid #397bc9; }
    .aes-calendar-bar.grace, .aes-grace-key {
        background: rgba(143, 113, 202, .18);
        border: 1px dashed #9270ce;
        box-sizing: border-box;
    }
    .aes-calendar-bar.grace { border-radius: 0 .3rem .3rem 0; }
    .aes-calendar-bar.before-grace { border-radius: .3rem 0 0 .3rem; }
    .aes-grace-key {
        display: inline-block;
        width: 1.6rem;
        height: .7rem;
        margin-inline-end: .4rem;
        vertical-align: middle;
    }
    .aes-activity-calendar details { margin-top: .9rem; }
    .aes-activity-calendar li { margin: .35rem 0; }
    @media (max-width: 650px) {
        .aes-calendar-row { grid-template-columns: 1fr; gap: .3rem; }
    }
</style>"""


def _label(key: str) -> str:
    return escape(t(f"Gui.ActivityCalendar.{key}"))


def _date_range(period: GamePeriod) -> str:
    start, end = period.start, period.end
    basis = f" · {_label('Estimated')}" if period.inferred else ""
    return (
        f'<time datetime="{start.isoformat()}">{start:%Y-%m-%d %H:%M}</time> – '
        f'<time datetime="{end.isoformat()}">{end:%Y-%m-%d %H:%M}</time>{basis}'
    )


def _bar(start: datetime, end: datetime, first: datetime, span: timedelta, style: str) -> str:
    start = max(start, first)
    if end <= start:
        return ""
    left, width = (start - first) / span, (end - start) / span
    return (f'<span class="aes-calendar-bar {style}" '
            f'style="left:{left:.3%};width:{width:.3%}"></span>')


def _timeline(periods: list[GamePeriod], at: datetime) -> str:
    first = at.replace(hour=0, minute=0, second=0, microsecond=0)
    last = max(period.end for period in periods).replace(hour=0, minute=0, second=0, microsecond=0)
    last_day = (last - first).days
    days = last_day + 1
    span = timedelta(days=days)
    step = (days + 4) // 5
    ticks = [f"<span>{first:%m/%d}</span>"]
    ticks.extend(
        f'<span style="--tick-position:{day / days:.2%}">{first + timedelta(days=day):%m/%d}</span>'
        for day in range(step, min(last_day, days - step + 1), step)
    )
    if last_day:
        ticks.append(f"<span>{last:%m/%d}</span>")
    axis = (
        '<div class="aes-calendar-row"><span class="aes-calendar-dates">UTC+8</span>'
        f'<span class="aes-calendar-axis aes-calendar-dates" aria-hidden="true">{"".join(ticks)}</span></div>'
    )
    html = [axis]
    if any(p.grace_start for p in periods):
        html.insert(0, f'<span class="aes-calendar-dates"><i class="aes-grace-key" aria-hidden="true"></i>'
                       f'{_label("Grace")}</span>')

    for family in SERVER_FAMILIES:
        family_periods = sorted(
            (period for period in periods if period.server_family == family),
            key=lambda period: (period.start, period.end, period.name),
        )
        if not family_periods:
            continue
        html.append(f"<h3>{_label(family)}</h3>")
        for period in family_periods:
            cutoff = period.grace_start
            status = "Upcoming" if period.start > at else "Ongoing"
            style = status.lower() + (" before-grace" if cutoff else "")
            bars = _bar(period.start, cutoff or period.end, first, span, style)
            note = ""
            if cutoff:
                bars += _bar(cutoff, period.end, first, span, "grace")
                if at >= cutoff:
                    status = "Grace"
                key = {
                    "artena_idle_forge": "GraceForge",
                    "epic_path": "GracePath",
                    "completion_record": "GraceAttendance",
                }.get(period.kind, "Grace")
                note = (f'<span class="aes-calendar-dates"><time datetime="{cutoff.isoformat()}">'
                        f'{cutoff:%m/%d %H:%M}</time> – {period.end:%m/%d %H:%M} · {_label(key)}</span>')
            html.append(
                f'<div class="aes-calendar-row"><div>{escape(period.name)}'
                f'<span class="aes-calendar-dates">{_date_range(period)} · {_label(status)}</span>{note}</div>'
                f'<div class="aes-calendar-track" aria-hidden="true">{bars}</div></div>'
            )
    return "".join(html)


def put_activity_calendar() -> None:
    try:
        periods = load_info().periods
    except (OSError, ValueError):
        put_warning(t("Gui.ActivityCalendar.Unavailable"))
        return

    at = aware_time()
    current = [period for period in periods if period.end > at]
    if not current:
        put_text(t("Gui.ActivityCalendar.Empty"))

    content = [_timeline(current, at)] if current else []
    history = sorted(
        (period for period in periods if period.end <= at), key=lambda period: period.end, reverse=True,
    )
    if history:
        entries = "".join(
            f'<li>{escape(period.name)} · {_label(period.server_family)}'
            f'<span class="aes-calendar-dates">{_date_range(period)}</span></li>'
            for period in history
        )
        content.append(f"<details><summary>{_label('History')}</summary><ul>{entries}</ul></details>")

    if content:
        if not current:
            content.insert(0, '<span class="aes-calendar-dates">UTC+8</span>')
        put_html(f'{CALENDAR_STYLE}<div class="aes-activity-calendar">{"".join(content)}</div>')
