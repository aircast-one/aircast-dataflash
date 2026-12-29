import json
import os
import queue
import time
from dataclasses import asdict, dataclass

from library import BLOCK, MB, missing_blocks, stamp
from link import START, STOP

BACK = 256
QUIET = 5
RETRY = 2
LANDED = 20
LOST = 30
SETTLE = 1
GROUND_ONLY = 50 * MB
SYNC = 2
ROOM_STEP = 4 * MB
WAITING_BLOCKS = 50_000


@dataclass
class Recording:
    began: float
    armed: float | None = None
    disarmed: float | None = None
    next: int = 0


class Disk:
    def __init__(self, library):
        self.library = library
        self.part = library.folder / "recording.part"
        self.state = library.folder / "recording.state"
        self.jobs = queue.SimpleQueue()
        self.file = None
        self.room = 0
        self.full = False

    def put(self, number, data):
        if self.jobs.qsize() < WAITING_BLOCKS:
            self.jobs.put(lambda: self.store(number, data))

    def open(self, fresh):
        self.file = os.open(self.part, os.O_RDWR | os.O_CREAT | (os.O_TRUNC if fresh else 0), 0o600)
        self.room = 0 if fresh else self.part.stat().st_size
        self.full = False

    def store(self, number, data):
        if self.file is None:
            return
        end = (number + 1) * BLOCK
        if end > self.room:
            size = self.part.stat().st_size
            if not self.library.make_room(ROOM_STEP):
                self.full = True
                return
            self.full = False
            self.room = max(end, size) + ROOM_STEP
        os.pwrite(self.file, data, number * BLOCK)

    def recheck(self):
        self.full = self.full and not self.library.fits(ROOM_STEP)

    def note(self, recording):
        self.library.write(self.state, asdict(recording))

    def close(self, recording, ended):
        if self.file is None:
            return
        os.fsync(self.file)
        os.close(self.file)
        self.file = None
        if recording and recording.armed and self.part.stat().st_size:
            about = {
                "began": recording.armed,
                "seconds": round((recording.disarmed or time.time()) - recording.armed),
                "from": "stream",
                "ended": ended,
                "full": self.full,
                "blocks": -(-self.part.stat().st_size // BLOCK),
                "missing": missing_blocks(self.part),
            }
            self.library.add(self.part, f"flight-{stamp(recording.armed)}", about)
        self.part.unlink(missing_ok=True)
        self.state.unlink(missing_ok=True)

    def drop(self):
        self.close(None, "")

    def run(self):
        synced = time.monotonic()
        while True:
            try:
                job = self.jobs.get(timeout=SYNC)
            except queue.Empty:
                job = None
            try:
                if job:
                    job()
                if self.file is not None and time.monotonic() - synced >= SYNC:
                    os.fsync(self.file)
                    synced = time.monotonic()
            except OSError as error:
                self.full = True
                print(f"the log can't be saved: {error}", flush=True)

    def left_over(self):
        try:
            return Recording(**json.loads(self.state.read_text())) if self.part.exists() else None
        except (OSError, ValueError, TypeError):
            return None


class Recorder:
    def __init__(self, link, library, streams, private, clock=time.monotonic, now=time.time):
        self.link = link
        self.streams = streams
        self.private = private
        self.clock = clock
        self.now = now
        self.disk = Disk(library)
        self.recording = self.disk.left_over()
        self.heard = clock() if self.recording else None
        self.started = None
        self.stopped = None
        self.disarmed = None
        self.asked = False
        if self.recording:
            self.recording.next = self.disk.part.stat().st_size // BLOCK
            self.disk.open(fresh=False)

    def block(self, number, data):
        if self.stopped_lately() and number >= BACK:
            return
        self.link.status_of_block(number)
        self.heard = self.clock()
        if self.private():
            self.forget()
            return
        if self.recording and self.fresh(number):
            self.finish("cut")
        if not self.recording:
            if number >= BACK:
                self.restart()
                return
            vehicle = self.link.live()
            self.recording = Recording(began=self.now(), armed=self.now() if vehicle and vehicle.armed else None)
            self.disk.jobs.put(lambda: self.disk.open(fresh=True))
            self.note()
        self.asked = False
        self.recording.next = max(self.recording.next, number + 1)
        self.disk.put(number, data)

    def fresh(self, number):
        return self.asked and (number + BACK < self.recording.next or (number == 0 and self.recording.next > 0))

    def note(self):
        saved = Recording(**asdict(self.recording))
        self.disk.jobs.put(lambda: self.disk.note(saved))

    def finish(self, ended):
        done, self.recording = self.recording, None
        self.disarmed = None
        self.disk.jobs.put(lambda: self.disk.close(done, ended))

    def forget(self):
        if self.recording:
            self.recording = None
            self.disk.jobs.put(self.disk.drop)

    def start(self):
        self.link.status_of_block(START)
        self.started = self.clock()
        self.asked = True

    def restart(self):
        self.link.status_of_block(STOP)
        self.stopped = self.clock()
        self.start()

    def recorded_lately(self):
        return self.heard is not None and self.clock() - self.heard < QUIET

    def tick(self):
        vehicle = self.link.live()
        if self.recording:
            self.follow(vehicle)
        if not vehicle or not vehicle.ardupilot:
            return
        waited = self.started is None or self.clock() - self.started >= RETRY
        if self.streams() and waited and not self.recorded_lately():
            self.start()

    def stopped_lately(self):
        return self.stopped is not None and self.clock() - self.stopped < SETTLE

    def follow(self, vehicle):
        recording = self.recording
        if vehicle is None:
            seen = self.link.vehicle.heard if self.link.vehicle else self.heard
            if self.clock() - max(seen, self.heard) > LOST:
                self.finish("cut")
            return
        if vehicle.armed:
            self.disarmed = None
            if recording.armed is None or recording.disarmed is not None:
                recording.armed = recording.armed or self.now()
                recording.disarmed = None
                self.note()
            return
        if recording.armed is None:
            if recording.next * BLOCK > GROUND_ONLY:
                self.finish("ground")
                self.restart()
            return
        if self.disarmed is None:
            self.disarmed = self.clock()
            recording.disarmed = recording.disarmed or self.now()
            self.note()
        if self.clock() - self.disarmed >= LANDED:
            self.finish("landed")
            self.restart()
