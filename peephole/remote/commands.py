"""Telegram command handling. Duck-typed against Guard and Status."""

from __future__ import annotations

from datetime import datetime

# (command, arguments, what it does): one list for /help and Telegram's "/" menu
COMMANDS = (
    ("status", "", "Current state"),
    ("arm", "", "Start guarding now"),
    ("disarm", "", "Stop guarding"),
    ("mode", "silent|deter|lockdown", "Set response"),
    ("snap", "", "Photo from camera"),
    ("live", "[min]|stop", "Live camera video (link) or photo view"),
    ("listen", "[s]", "Record audio clip"),
    ("warn", "[text]", "Show warning screen"),
    ("say", "text", "Speak on laptop"),
    ("lock", "", "Lock the laptop"),
    ("log", "[n]", "Recent incidents"),
    ("help", "", "List commands"),
)
HELP = "\n".join(f"/{c}{' ' + a if a else ''} - {d}" for c, a, d in COMMANDS)
MENU = [(c, f"{d} · /{c} {a}" if a else d) for c, a, d in COMMANDS]
_HINT = "Unknown command. Send /help for the list."
_MODES = ("silent", "deter", "lockdown")
_SENSORS = (("camera", "Camera"), ("input", "Input"), ("power", "Charger"), ("mic", "Mic"))


def _when(v) -> datetime | None:
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            return None
    return v


def _reason(inc: dict) -> str:
    return (inc.get("reasons") or [inc.get("reason") or "unknown"])[0]


def _sensor(label: str, value: str) -> str:
    return f"{label} {value.split(':')[0]}"


def format_status(st) -> str:
    state = str(getattr(st.state, "value", st.state))
    lines = []
    if state == "armed":
        lines.append(f"Guarding · {st.mode}")
        if st.armed_since:
            lines.append(f"Since {st.armed_since:%H:%M}")
    elif state == "arming":
        lines += [f"Arming · {st.arming_left_s} s left", f"Mode · {st.mode}"]
    else:
        lines += ["Not guarding", f"Mode · {st.mode}"]
    if st.active_incident:
        lines.append(f"Incident in progress · #{st.active_incident}")
    sensors = [_sensor(lbl, st.sensors[k]) for k, lbl in _SENSORS if k in st.sensors]
    if sensors:
        lines.append(" · ".join(sensors))
    power = []
    if st.battery is not None:
        power.append(f"Battery {st.battery} %")
    if st.on_ac is not None:
        power.append("on charger" if st.on_ac else "on battery")
    lines.append(" · ".join(power) if power else "Battery unknown")
    inc = st.last_incident
    if inc:
        t = _when(inc.get("started_at"))
        at = f" · {t:%H:%M}" if t else ""
        lines.append(f"Last incident #{inc['id']}{at} · {_reason(inc)}")
    else:
        lines.append("No incidents yet")
    lines.append(f"Queued messages: {st.outbox_pending}")
    return "\n".join(lines)


def format_log(incidents: list[dict]) -> str:
    if not incidents:
        return "No incidents recorded."
    out = []
    for i in incidents:
        t = _when(i.get("started_at"))
        parts = [f"#{i['id']}"]
        if t:
            parts.append(f"{t:%d %b %H:%M}")
        parts += [
            ", ".join(i.get("reasons") or [i.get("reason", "unknown")]),
            f"face {i.get('face') or 'n/a'}",
        ]
        if i.get("actions"):
            parts.append(", ".join(i["actions"]))
        out.append(" · ".join(parts))
    return "\n".join(out)


def _int_arg(arg: str, default: int, hi: int) -> int | None:
    if not arg:
        return default
    return int(arg) if arg.isdigit() and 1 <= int(arg) <= hi else None


def handle(guard, text: str) -> str:
    parts = text.strip().split(None, 1)
    if not parts or not parts[0].startswith("/"):
        return _HINT
    cmd = parts[0].split("@")[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    src = "telegram"

    if cmd in ("/help", "/start"):
        return HELP
    if cmd == "/status":
        return format_status(guard.status())
    if cmd == "/arm":
        return guard.arm(src, immediate=True)
    if cmd == "/disarm":
        return guard.disarm(src)
    if cmd == "/mode":
        mode = arg.lower()
        return guard.set_mode(mode, src) if mode in _MODES else "Usage: /mode silent|deter|lockdown"
    if cmd == "/snap":
        return guard.snap(src)
    if cmd == "/live":
        if arg.lower() == "stop":
            return guard.live(0, src)
        n = _int_arg(arg, 5, 10)
        return guard.live(n * 60, src) if n else "Usage: /live [minutes 1-10] or /live stop"
    if cmd == "/listen":
        n = _int_arg(arg, 10, 60)
        return guard.listen(n, src) if n else "Usage: /listen [seconds 1-60]"
    if cmd == "/warn":
        return guard.warn(arg or None, src)
    if cmd == "/say":
        return guard.say(arg, src) if arg else "Usage: /say text"
    if cmd == "/lock":
        return guard.lock(src)
    if cmd == "/log":
        n = _int_arg(arg, 5, 10)
        return format_log(guard.recent_incidents(n)) if n else "Usage: /log [count 1-10]"
    return _HINT
