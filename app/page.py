import time

from preflight import FAST_BAUD, FASTER, FILE, STREAM
from settings import SPACES

MB = 1_000_000
BADGES = {"problem": "Problem", "attention": "Check", "ok": "Good", "neutral": "Not checked"}
WAIT = "ArduPilot will refuse to arm while this computer is off or this extension is stopped."


def size(count):
    return f"{count / MB:.1f} MB" if count >= MB / 10 else f"{count / 1000:.0f} kB"


def span(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def day(moment):
    return time.strftime("%-d %b %Y, %H:%M", time.localtime(moment))


def counted(count, one, many):
    return f"{count} {one if count == 1 else many}"


def status(state):
    if state.unreachable:
        return {
            "text": "Add a UDP connection that waits for a ground station on the Telemetry page",
            "tone": "attention",
        }
    if not state.connected:
        return {"text": "No flight controller", "tone": "idle"}
    if not state.ardupilot:
        return {"text": "Works only with ArduPilot", "tone": "idle"}
    if state.ready and not state.private and not state.disk_full:
        return {"text": "Recording" if state.armed else "Ready to record", "tone": "ok"}
    return {"text": "Not recording on this computer", "tone": "attention"}


def warning_blocks(view):
    return [
        block
        for warning in view.warnings
        for block in (
            {"type": "alert", "tone": warning.tone, "text": f"{warning.title}. {warning.text}"},
            *(
                [{"type": "form", "form": fix_form(warning.fix, view.state)}]
                if warning.fix and not view.state.armed
                else []
            ),
        )
    ]


def menu_warning_blocks(view):
    full = any(warning.key == "disk" for warning in view.warnings)
    return [*warning_blocks(view), *([space_form(view)] if full else [])]


BRIEF = {
    "off": "Off",
    "bitmask": "Almost empty",
    "restart": "Restart needed",
    "stream": "Not recording",
    "slow": "Link too slow",
    "storage": "Can't be saved",
    "empty": "Last one empty",
    "disk": "No room here",
}


FIXES = {
    "logging": ("Turn on logging", "Saved. Restart the flight controller"),
    "messages": ("Log the usual messages", "Saved"),
    "stream": ("Record on this computer", "Saved. Restart the flight controller"),
    "unstream": ("Stop recording here", "Saved. Restart the flight controller"),
}


def record_question(state):
    if state.fast:
        return f"{WAIT} Turn it on?"
    if state.slow:
        return (
            f"{WAIT} The serial link runs at {state.baud} baud, so parts of each log will be lost. Turn it on anyway?"
        )
    return f"{WAIT} The serial link needs {FAST_BAUD} baud or more, or USB. Turn it on?"


def fix_form(name, state):
    label, success = FIXES[name]
    confirm = record_question(state) if name == "stream" else ""
    return {
        "label": label,
        "method": "PUT",
        "path": f"/fixes/{name}",
        "success": success,
        **({"confirm": confirm} if confirm else {}),
    }


def backend_of(state):
    backend = (state.params or {}).get("LOG_BACKEND_TYPE")
    return None if not state.connected or not state.ardupilot or backend is None else int(backend)


def link_text(state):
    if state.slow:
        return f"The serial link runs at {state.baud} baud, too slow for the whole log. {FASTER}"
    if state.fast:
        return f"The link is fast enough: {f'{state.baud} baud' if state.baud else 'USB'}."
    return ""


def saved_text(backend):
    if backend & STREAM:
        return f"Every flight is saved here while you fly. {WAIT}"
    if backend & FILE:
        return (
            "Flights are saved only on the flight controller. If its card burns or breaks in a crash, the log is lost."
        )
    return "Flights are not saved on this computer."


def recording_blocks(view):
    backend = backend_of(view.state)
    if backend is None:
        return []
    on = bool(backend & STREAM)
    fix = "unstream" if on else "stream"
    warned = any(warning.key == "slow" for warning in view.warnings)
    offered = view.state.armed or any(warning.fix == fix for warning in view.warnings)
    return [
        {
            "type": "row",
            "title": "Copy of each flight",
            "text": " ".join(filter(None, (saved_text(backend), "" if warned else link_text(view.state)))),
            "badge": {"text": "On" if on else "Off", "tone": "ok" if on else "attention"},
        },
        *([] if offered else [{"type": "form", "form": fix_form(fix, view.state)}]),
    ]


def menu_recording_blocks(view):
    backend = backend_of(view.state)
    return [] if backend is None or backend & STREAM else recording_blocks(view)


def finding_block(finding):
    when = "" if finding["at"] is None else f" at {span(finding['at'])}"
    return {
        "type": "row",
        "title": finding["title"],
        "text": " ".join(filter(None, (finding["value"], finding["then"]))),
        "badge": {"text": f"{BADGES[finding['tone']]}{when}", "tone": finding["tone"]},
    }


def verdict(report, working):
    if report is None:
        return {"text": "Checking" if working else "Waiting to be checked", "tone": "idle"}
    if "error" in report:
        return {"text": "Can't be checked", "tone": "neutral"}
    tones = [finding["tone"] for finding in report["findings"]]
    if "problem" in tones:
        return {"text": counted(tones.count("problem"), "problem", "problems"), "tone": "problem"}
    if "attention" in tones:
        return {"text": counted(tones.count("attention"), "thing to check", "things to check"), "tone": "attention"}
    return {"text": "Nothing wrong found", "tone": "ok"}


def passed_block(passed):
    return {
        "type": "list",
        "items": [
            {
                "title": counted(len(passed), "check passed", "checks passed"),
                "lines": [f"{finding['title']}: {finding['value']}" for finding in passed],
            }
        ],
    }


def log_block(log, first):
    report = log.report
    began = (report or {}).get("began") or log.about.get("began")
    title = day(began) if began else f"Log {log.about.get('number', '')}".strip()
    origin = "Copied from the flight controller" if log.about.get("from") == "autopilot" else "Recorded in flight"
    air = f"{span(report['flown'])} in the air" if report and "flown" in report else ""
    full = log.about.get("full") and "stopped early, no room" or ""
    findings = (report or {}).get("findings", [])
    passed = [finding for finding in findings if finding["tone"] == "ok"]
    others = [finding for finding in findings if finding["tone"] != "ok"]
    timed = any(finding["at"] is not None for finding in others)
    error = (report or {}).get("error")
    return {
        "type": "folded",
        "key": log.name,
        "title": " · ".join(filter(None, (title, air))),
        "badge": verdict(report, log.working),
        "open": first,
        "blocks": [
            {"type": "text", "text": " · ".join(filter(None, (origin, size(log.size), full)))},
            *([{"type": "text", "text": error}] if error else []),
            *([{"type": "text", "text": "Times are counted from arming."}] if timed else []),
            *map(finding_block, others),
            {"type": "links", "links": [{"label": "Download .bin", "path": f"/logs/{log.name}.bin"}]},
            *([passed_block(passed)] if passed else []),
            {
                "type": "form",
                "form": {
                    "label": "Delete",
                    "method": "DELETE",
                    "path": f"/logs/{log.name}",
                    "success": "Deleted",
                    "confirm": f"Delete the log from {title}? It can't be undone.",
                    "danger": True,
                },
            },
        ],
    }


def flights(view):
    if not view.logs:
        return [{"type": "text", "text": "No flights saved yet."}]
    return [log_block(log, place == 0) for place, log in enumerate(view.logs)]


def autopilot_blocks(view):
    state, progress = view.state, view.progress
    if not state.connected or not state.ardupilot:
        return [{"type": "text", "text": "Connect the flight controller to see its logs."}]
    if state.armed:
        return [{"type": "text", "text": "Logs can be copied only while the drone is disarmed."}]
    copying = progress and not progress.error
    share = progress.done / progress.size if progress and progress.size else 0
    return [
        *([{"type": "alert", "tone": "problem", "text": progress.error}] if progress and progress.error else []),
        *(
            [
                {
                    "type": "row",
                    "title": f"Copying log {progress.number}",
                    "text": f"{size(progress.done)} of {size(progress.size)}",
                    "badge": {"text": f"{share:.0%}", "tone": "ok"},
                }
            ]
            if copying
            else [
                {
                    "type": "form",
                    "form": {
                        "label": "Read the list" if view.entries is None else "Read the list again",
                        "method": "POST",
                        "path": "/autopilot/list",
                        "success": "List read",
                    },
                }
            ]
        ),
        *([{"type": "list", "items": [entry_item(entry, copying) for entry in view.entries]}] if view.entries else []),
        *([{"type": "text", "text": "The flight controller has no logs."}] if view.entries == () else []),
    ]


def entry_item(entry, copying):
    return {
        "title": f"Log {entry.number}",
        "lines": [" · ".join(filter(None, (day(entry.written) if entry.written > 1e9 else "", size(entry.size))))],
        "badges": [] if entry.size else [{"text": "Empty", "tone": "problem"}],
        "actions": [
            {
                "label": "Copy here",
                "method": "POST",
                "path": f"/autopilot/logs/{entry.number}",
                "success": "Copying",
            }
        ]
        if entry.size and not copying
        else [],
    }


def section(title, blocks):
    return [{"title": title, "blocks": blocks}] if blocks else []


def menu(view):
    return {
        "status": status(view.state),
        "sections": [
            *section("Before takeoff", menu_warning_blocks(view)),
            *section("Recording", menu_recording_blocks(view)),
            *section("Saved flights", flights(view)),
            *section("Logs on the flight controller", autopilot_blocks(view)),
        ],
    }


def flight(view):
    return {
        "status": status(view.state),
        "sections": [
            {
                "title": "",
                "blocks": [
                    {"type": "row", "title": "Flight log", "text": BRIEF[warning.key], "tone": warning.tone}
                    for warning in view.warnings
                    if warning.tone in ("problem", "attention")
                ],
            }
        ],
    }


def space_form(view):
    return {
        "type": "form",
        "form": {
            "label": "Save",
            "method": "PUT",
            "path": "/settings",
            "success": "Saved",
            "fields": [
                {
                    "name": "space",
                    "label": "Space for logs",
                    "type": "select",
                    "value": str(view.space),
                    "options": [{"value": str(space), "label": f"{space // 1000} GB"} for space in SPACES],
                }
            ],
        },
    }


def settings(view):
    return {
        "status": status(view.state),
        "sections": [
            *section("Before takeoff", warning_blocks(view)),
            *section("Recording", recording_blocks(view)),
            {
                "title": "Space",
                "blocks": [
                    {
                        "type": "text",
                        "text": f"Logs use {size(view.used)} now. When the space is full, the oldest go first. "
                        "The newest 3 always stay, and 500 MB of the card is never used.",
                    },
                    space_form(view),
                ],
            },
        ],
    }
