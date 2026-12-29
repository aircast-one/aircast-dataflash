import time
from dataclasses import dataclass
from pathlib import Path

import page
from aircast import Refused, wire, write_params
from preflight import READ, STREAM, State, fixes, warnings

PRIVATE = Path("/boot/firmware/aircast-fight-mode")
NOTE = "before a flight logging change"
ASK_EVERY = 30
SAY_EVERY = 60
LIST_AFTER = 30
WIRE_EVERY = 5


@dataclass(frozen=True)
class Saved:
    name: str
    size: int
    about: dict
    report: dict | None
    working: bool


@dataclass(frozen=True)
class View:
    state: State
    warnings: list
    logs: tuple
    entries: tuple | None
    progress: object
    used: int
    space: int


class Service:
    def __init__(self, link, recorder, library, downloads, reports, settings, clock=time.monotonic):
        self.link = link
        self.recorder = recorder
        self.library = library
        self.downloads = downloads
        self.reports = reports
        self.settings = settings
        self.clock = clock
        self.connected = None
        self.asked = None
        self.said = {}
        self.listed = False
        self.still = None
        self.armed = False
        self.turned = 0
        self.failed = None
        self.wire = None

    def routes(self):
        return {
            ("GET", "/page"): lambda: page.settings(self.view()),
            ("GET", "/page/menu"): lambda: page.menu(self.view()),
            ("GET", "/page/flight"): lambda: page.flight(self.view()),
            ("GET", r"/logs/([\w-]+)\.bin"): self.log,
            ("GET", r"/logs/([\w-]+)/report"): self.report,
            ("DELETE", r"/logs/([\w-]+)"): self.delete,
            ("PUT", "/settings"): self.save,
            ("PUT", r"/fixes/(\w+)"): self.fix,
            ("POST", "/autopilot/list"): self.list,
            ("POST", r"/autopilot/logs/(\d+)"): self.copy,
        }

    def state(self):
        vehicle = self.link.live()
        if not vehicle or self.connected is None:
            return State(unreachable=self.link.unreachable)
        entries = self.downloads.entries
        since = max(self.connected, self.recorder.heard or 0, self.turned, self.link.restarted)
        return State(
            connected=True,
            ardupilot=vehicle.ardupilot,
            armed=vehicle.armed,
            kind=vehicle.kind,
            healthy=vehicle.healthy,
            params=self.link.params,
            running=self.link.running,
            streaming=self.recorder.recorded_lately(),
            waited=self.clock() - since,
            private=PRIVATE.exists(),
            disk_full=self.recorder.disk.full,
            card_failed=self.failed is not None and self.failed >= self.link.restarted,
            newest_size=entries[0].size if entries else None,
            wire=self.wire,
        )

    def view(self):
        state = self.state()
        return View(
            state=state,
            warnings=warnings(state),
            logs=tuple(
                Saved(
                    path.stem,
                    path.stat().st_size,
                    self.library.about(path),
                    self.reports.of(path),
                    self.reports.working == path.stem,
                )
                for path in self.library.finished()
            ),
            entries=self.downloads.entries,
            progress=self.downloads.progress,
            used=self.library.used(),
            space=self.settings.space,
        )

    def streams(self):
        return bool((self.link.running or 0) & STREAM)

    def tick(self):
        self.recorder.tick()
        vehicle = self.link.live()
        if vehicle is None:
            self.connected, self.asked, self.still, self.listed = None, None, None, False
            return
        now = self.clock()
        self.connected = self.connected or now
        if vehicle.armed != self.armed:
            self.armed, self.turned = vehicle.armed, now
        self.still = None if vehicle.armed else self.still or now
        self.listed = self.listed and not vehicle.armed
        found = warnings(self.state())
        if any(warning.key == "storage" for warning in found):
            self.failed = now
        if vehicle.armed or not vehicle.ardupilot:
            return
        if self.asked is None or now - self.asked >= (ASK_EVERY if "LOG_BACKEND_TYPE" in self.link.params else 2):
            self.ask()
        for warning in found:
            if warning.tone == "problem" and now - self.said.get(warning.key, -SAY_EVERY) >= SAY_EVERY:
                self.link.say(warning.spoken)
                self.said[warning.key] = now

    def ask(self):
        self.asked = self.clock()
        for name in READ:
            self.link.ask_param(name)

    def watch_wire(self):
        while True:
            self.wire = wire()
            time.sleep(WIRE_EVERY)

    def watch_logs(self):
        while True:
            time.sleep(1)
            if not self.listed and self.still is not None and self.clock() - self.still >= LIST_AFTER:
                self.listed = True
                try:
                    self.downloads.list()
                except Refused as error:
                    print(f"logs not listed: {error}", flush=True)

    def find(self, name):
        path = self.library.find(name)
        if path is None:
            raise Refused(404, "That log isn't here any more")
        return path

    def log(self, name):
        return self.find(name)

    def report(self, name):
        found = self.reports.of(self.find(name))
        if found is None:
            raise Refused(409, "This log isn't checked yet")
        return found

    def delete(self, _, name):
        self.library.delete(self.find(name))
        self.recorder.disk.recheck()
        return {}

    def save(self, sent):
        self.settings.keep(sent.get("space"))
        self.recorder.disk.recheck()
        return {}

    def fix(self, _, name):
        state = self.state()
        if not state.connected or not state.ardupilot or "LOG_BACKEND_TYPE" not in (state.params or {}):
            raise Refused(409, "Connect the flight controller first")
        if state.armed:
            raise Refused(409, "Settings can change only while the drone is disarmed")
        wanted = fixes(state).get(name)
        if wanted is None:
            raise Refused(404, "Nothing here")
        write_params(wanted, NOTE)
        self.link.params = {**self.link.params, **wanted}
        self.ask()
        return {}

    def list(self, _):
        self.downloads.list()
        return {}

    def copy(self, _, number):
        self.downloads.start(int(number))
        return {}
