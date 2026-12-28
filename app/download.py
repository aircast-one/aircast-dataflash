import os
import queue
import threading
import time
from dataclasses import dataclass

from aircast import Refused
from library import stamp
from link import AUTOPILOT, mavlink

CHUNK = 90
WINDOW = 400
STALL = 1.5
TRIES = 20
LISTING = 5
CLOCK_SET = 1_000_000_000


@dataclass(frozen=True)
class Entry:
    number: int
    size: int
    written: int


@dataclass(frozen=True)
class Progress:
    number: int
    size: int
    done: int = 0
    error: str = ""


def missing(have, first, last):
    absent = [number for number in range(first, last) if number not in have]
    if not absent:
        return None
    end = next((n for n in range(absent[0], last) if n in have), last)
    return absent[0], end - absent[0]


class Stopped(Exception):
    pass


class Downloads:
    def __init__(self, link, library, stall=STALL):
        self.link = link
        self.library = library
        self.stall = stall
        self.entries = None
        self.progress = None
        self.lock = threading.Lock()
        self.inbox = queue.SimpleQueue()

    def entry(self, message):
        self.inbox.put(message)

    def ready(self):
        vehicle = self.link.live()
        return bool(vehicle and vehicle.ardupilot and not vehicle.armed)

    def require_ready(self):
        if not self.ready():
            raise Refused(409, "Logs can be read only when the drone is connected and disarmed")

    def drain(self):
        while not self.inbox.empty():
            self.inbox.get()

    def end(self):
        self.link.send(mavlink.MAVLink_log_request_end_message(self.link.vehicle.system, AUTOPILOT))

    def list(self):
        self.require_ready()
        if not self.lock.acquire(blocking=False):
            raise Refused(409, "A log is being copied. Wait until it's done")
        try:
            self.entries = self.listed()
        finally:
            self.lock.release()
        return self.entries

    def listed(self):
        self.drain()
        found, count = {}, None
        for _ in range(3):
            self.link.send(
                mavlink.MAVLink_log_request_list_message(self.link.vehicle.system, AUTOPILOT, 0, 0xFFFF),
            )
            end = time.monotonic() + LISTING
            while time.monotonic() < end and (count is None or len(found) < count):
                try:
                    message = self.inbox.get(timeout=self.stall)
                except queue.Empty:
                    break
                if message.get_msgId() != mavlink.MAVLINK_MSG_ID_LOG_ENTRY:
                    continue
                count = message.num_logs
                if message.id:
                    found[message.id] = Entry(message.id, message.size, message.time_utc)
            if count is not None and len(found) >= count:
                return tuple(sorted(found.values(), key=lambda entry: -entry.number))
        raise Refused(504, "The flight controller didn't list its logs. Try again")

    def start(self, number):
        self.require_ready()
        entry = next((entry for entry in self.entries or () if entry.number == number), None)
        if entry is None:
            raise Refused(404, "That log isn't on the flight controller any more. Read the list again")
        if entry.size == 0:
            raise Refused(422, "That log is empty: 0 bytes")
        if not self.lock.acquire(blocking=False):
            raise Refused(409, "Another log is being copied. Wait until it's done")
        if not self.library.make_room(entry.size):
            self.lock.release()
            raise Refused(507, "This computer has no room for that log. Delete old logs or allow more space")
        self.progress = Progress(entry.number, entry.size)
        threading.Thread(target=self.copy, args=(entry,), daemon=True).start()

    def copy(self, entry):
        part = self.library.folder / "download.part"
        try:
            with part.open("wb") as file:
                self.fetch(entry, file)
                file.flush()
                os.fsync(file.fileno())
            when = entry.written if entry.written > CLOCK_SET else None
            name = f"fc-{entry.number:05d}" + (f"-{stamp(when)}" if when else "")
            self.library.add(part, name, {"began": when, "from": "autopilot", "number": entry.number})
            self.progress = None
        except Stopped as error:
            self.progress = Progress(entry.number, entry.size, error=str(error))
        except OSError as error:
            self.progress = Progress(entry.number, entry.size, error=f"This computer can't save it: {error.strerror}")
        finally:
            part.unlink(missing_ok=True)
            self.end()
            self.lock.release()

    def fetch(self, entry, file):
        chunks = -(-entry.size // CHUNK)
        for first in range(0, chunks, WINDOW):
            self.window(entry, file, first, min(chunks, first + WINDOW))
            self.progress = Progress(entry.number, entry.size, min(entry.size, (first + WINDOW) * CHUNK))

    def window(self, entry, file, first, last):
        have = set()
        for _ in range(TRIES):
            gap = missing(have, first, last)
            if gap is None:
                return
            if not self.ready():
                raise Stopped("Stopped: the drone was armed or disconnected")
            self.drain()
            start, length = gap
            self.link.send(
                mavlink.MAVLink_log_request_data_message(
                    self.link.vehicle.system, AUTOPILOT, entry.number, start * CHUNK, length * CHUNK
                )
            )
            self.collect(entry, file, have, start, start + length)
        if missing(have, first, last):
            raise Stopped("Stopped: the flight controller stopped sending. Try again")

    def collect(self, entry, file, have, first, last):
        while any(number not in have for number in range(first, last)):
            try:
                message = self.inbox.get(timeout=self.stall)
            except queue.Empty:
                return
            if message.get_msgId() != mavlink.MAVLINK_MSG_ID_LOG_DATA or message.id != entry.number:
                continue
            number, offset = divmod(message.ofs, CHUNK)
            if offset or not first <= number < last or number in have:
                continue
            file.seek(message.ofs)
            file.write(bytes(message.data[: message.count]))
            have.add(number)
            if number == last - 1:
                return
