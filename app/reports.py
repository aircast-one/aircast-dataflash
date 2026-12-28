import json
import subprocess
import sys
import threading
import time
from pathlib import Path

VERSION = 1
SLOWEST = 1800
PAUSE = 1
SCRIPT = Path(__file__).with_name("report.py")


class Reports:
    def __init__(self, library, allowed):
        self.library = library
        self.allowed = allowed
        self.working = None

    def of(self, path):
        try:
            saved = json.loads(path.with_suffix(".report").read_text())
        except (OSError, ValueError):
            return None
        return saved if saved.get("version") == VERSION else None

    def waiting(self):
        return next((path for path in self.library.finished() if self.of(path) is None), None)

    def make(self, path):
        self.working = path.stem
        command = [sys.executable, SCRIPT, path]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as work:  # noqa: S603
            stop = threading.Event()
            threading.Thread(target=self.guard, args=(work, stop), daemon=True).start()
            answer = work.communicate()[0]
            stop.set()
        self.working = None
        if work.returncode < 0 and not self.allowed():
            return
        try:
            result = json.loads(answer)
        except ValueError:
            result = {"error": "This log can't be checked. Download it and open it in a log viewer."}
        if path.exists():
            self.library.write(path.with_suffix(".report"), {**result, "version": VERSION})

    def guard(self, work, stop):
        end = time.monotonic() + SLOWEST
        while not stop.wait(PAUSE):
            if not self.allowed() or time.monotonic() > end:
                work.kill()
                return

    def run(self):
        while True:
            path = self.waiting() if self.allowed() else None
            if path:
                self.make(path)
            else:
                time.sleep(PAUSE)
