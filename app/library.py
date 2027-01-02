import json
import os
import shutil
import time
from pathlib import Path

MB = 1_000_000
RESERVE = 500 * MB
KEEP = 3
BLOCK = 200
CLOCK_SET = 1_000_000_000
NO_CLOCK = 0xFFFFFFFF


def missing_blocks(path):
    empty = bytes(BLOCK)
    with path.open("rb") as log:
        return sum(1 for block in iter(lambda: log.read(BLOCK), b"") if block == empty[: len(block)])


class Library:
    def __init__(self, folder, cap, free=lambda path: shutil.disk_usage(path).free):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.cap = cap
        self.free = free

    def logs(self):
        return sorted(self.folder.glob("*.bin"), key=lambda path: path.stat().st_mtime, reverse=True)

    def finished(self):
        return [path for path in self.logs() if path.with_suffix(".json").exists()]

    def find(self, name):
        return next((path for path in self.finished() if path.stem == name), None)

    def used(self):
        return sum(path.stat().st_size for path in self.folder.iterdir())

    def fits(self, size):
        return self.free(self.folder) - size >= RESERVE and self.used() + size <= self.cap()

    def make_room(self, size):
        while not self.fits(size):
            old = self.finished()[KEEP:]
            if not old:
                return False
            self.delete(old[-1])
        return True

    def delete(self, path):
        for file in (path, path.with_suffix(".json"), path.with_suffix(".report")):
            file.unlink(missing_ok=True)

    def about(self, path):
        try:
            return json.loads(path.with_suffix(".json").read_text())
        except (OSError, ValueError):
            return {}

    def write(self, path, value):
        fresh = path.with_suffix(".new")
        with fresh.open("w") as file:
            json.dump(value, file)
            file.flush()
            os.fsync(file.fileno())
        fresh.replace(path)

    def add(self, part, name, about):
        path = next(
            path
            for path in (self.folder / f"{name}{end}.bin" for end in ("", *(f"-{n}" for n in range(2, 1000))))
            if not path.exists()
        )
        part.replace(path)
        self.write(path.with_suffix(".json"), about)
        return path


def dated(moment):
    return moment if CLOCK_SET < moment < NO_CLOCK else None


def stamp(moment):
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime(moment))
