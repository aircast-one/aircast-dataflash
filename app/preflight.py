from dataclasses import dataclass

FILE, STREAM = 1, 2
COPTERS = frozenset((2, 3, 4, 13, 14, 15, 29, 35))
COPTER_BITS, OTHER_BITS = 180222, 65535
BUFFER = 50
FAST_BAUD = 460800
READ = ("LOG_BACKEND_TYPE", "LOG_BITMASK", "LOG_MAV_BUFSIZE", "LOG_FILE_MB_FREE", "LOG_DISARMED")


@dataclass(frozen=True)
class State:
    connected: bool = False
    unreachable: bool = False
    ardupilot: bool = True
    armed: bool = False
    kind: int = 2
    healthy: bool | None = None
    params: dict | None = None
    running: int | None = None
    streaming: bool = False
    waited: float = 0
    private: bool = False
    disk_full: bool = False
    card_failed: bool = False
    newest_size: int | None = None
    wire: dict | None = None

    @property
    def ready(self):
        accepted = not self.armed and self.healthy is not False
        return bool((self.running or 0) & STREAM) and (self.streaming or accepted)

    @property
    def baud(self):
        return (self.wire or {}).get("baud")

    @property
    def slow(self):
        return self.baud is not None and self.baud < FAST_BAUD

    @property
    def fast(self):
        return self.wire is not None and not self.slow


@dataclass(frozen=True)
class Warning:
    key: str
    tone: str
    title: str
    text: str
    spoken: str
    fix: str = ""


PATIENCE = 15
FASTER = (
    "Set the flight controller's SERIALx_BAUD for this port to 460 and restart it, "
    f"then set {FAST_BAUD} on the Telemetry page. Or connect it over USB."
)


def fixes(state):
    backend = int((state.params or {}).get("LOG_BACKEND_TYPE", 0))
    bits = COPTER_BITS if state.kind in COPTERS else OTHER_BITS
    return {
        "logging": {"LOG_BACKEND_TYPE": FILE},
        "messages": {"LOG_BITMASK": bits},
        "stream": {"LOG_BACKEND_TYPE": backend | STREAM, "LOG_MAV_BUFSIZE": BUFFER},
        "unstream": {"LOG_BACKEND_TYPE": backend & ~STREAM},
    }


def warnings(state):
    if not state.connected or not state.ardupilot or not state.params or "LOG_BACKEND_TYPE" not in state.params:
        return []
    backend = int(state.params["LOG_BACKEND_TYPE"])
    running = backend if state.running is None else state.running
    streams = bool(running & STREAM)
    settled = state.streaming or state.waited > PATIENCE
    broken = state.healthy is False and settled
    lost = streams and settled and not state.streaming and (state.armed or (broken and not running & FILE))
    found = (
        backend == 0
        and Warning(
            "off",
            "problem",
            "Logging is off",
            "The flight controller writes no log. After a crash there will be nothing to look at.",
            "Flight logging is off",
            "logging",
        ),
        state.params.get("LOG_BITMASK", 1) == 0
        and Warning(
            "bitmask",
            "problem",
            "The log will be almost empty",
            "LOG_BITMASK is 0, so no flight data goes into the log.",
            "Flight log has no data: LOG_BITMASK is 0",
            "messages",
        ),
        running != backend
        and Warning(
            "restart",
            "attention",
            "Restart the flight controller",
            "The logging setting was changed. It works only after a restart.",
            "",
        ),
        lost
        and Warning(
            "stream",
            "problem",
            "The log isn't reaching this computer",
            "ArduPilot refuses to arm until it does. Restart the flight controller. "
            "If that doesn't help, stop recording here.",
            "Log is not reaching the companion computer",
            "unstream",
        ),
        backend & STREAM
        and state.slow
        and Warning(
            "slow",
            "attention",
            "The serial link is too slow for the whole log",
            f"It runs at {state.baud} baud, so parts of each log will be lost. {FASTER}",
            "",
        ),
        (state.card_failed or (broken and not lost))
        and running & FILE
        and Warning(
            "storage",
            "problem",
            "The flight controller can't save its log",
            "Its memory card is full, missing or broken. Copy the logs you need, then clear or replace the card. "
            "ArduPilot deletes old logs only at power on, "
            f"to keep {state.params.get('LOG_FILE_MB_FREE', 500):.0f} MB free.",
            "Flight log can't be saved. Check the SD card",
        ),
        state.newest_size == 0
        and Warning(
            "empty",
            "attention",
            "The newest log is empty",
            "The last log on the flight controller has 0 bytes. Try another memory card.",
            "The newest flight log is empty",
        ),
        state.disk_full
        and streams
        and Warning(
            "disk",
            "attention",
            "This computer has no room for a log",
            "The next flight won't be recorded here. Delete a saved flight, or allow more space for logs.",
            "Companion computer is full, no log copy",
        ),
        state.private
        and Warning(
            "private",
            "neutral",
            "No-trace mode is on",
            "Nothing is recorded on this computer.",
            "",
        ),
    )
    return [warning for warning in found if warning]
