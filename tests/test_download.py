import threading
from dataclasses import replace

import pytest
from aircast import Refused
from download import Downloads
from fakes import Clock, FakeLink, data, entry, library

LOG = bytes(range(256)) * 300


class Autopilot:
    def __init__(self, folder, lose=(), dies_after=None, written=1_700_000_000):
        self.link = FakeLink(Clock())
        self.link.answer = self.answer
        self.lose = set(lose)
        self.dies_after = dies_after
        self.written = written
        self.downloads = Downloads(self.link, library(folder), stall=0.02)

    def answer(self, message):
        kind = message.get_type()
        if kind == "LOG_REQUEST_LIST":
            for number, size in ((1, len(LOG)), (2, 0)):
                self.downloads.entry(entry(number, size, 2, self.written))
        if kind == "LOG_REQUEST_DATA":
            for offset in range(message.ofs, min(message.ofs + message.count, len(LOG)), 90):
                if self.dies_after is not None and offset >= self.dies_after:
                    return
                if offset in self.lose:
                    self.lose.remove(offset)
                    continue
                self.downloads.entry(data(message.id, offset, LOG[offset : offset + 90]))

    def copy(self, number):
        self.downloads.list()
        self.downloads.start(number)
        self.downloads.lock.acquire(timeout=10)
        self.downloads.lock.release()


def test_a_log_is_copied_whole_even_when_parts_get_lost(tmp_path):
    autopilot = Autopilot(tmp_path, lose=[0, 900, 990, 40500])
    autopilot.copy(1)
    (path,) = autopilot.downloads.library.finished()
    assert path.name == "fc-00001-20231114-221320.bin"
    assert path.read_bytes() == LOG
    assert autopilot.link.sent[-1].get_type() == "LOG_REQUEST_END"


@pytest.mark.parametrize("written", [0, 0xFFFFFFFF])
def test_a_log_from_a_flight_controller_without_a_clock_has_no_date(tmp_path, written):
    autopilot = Autopilot(tmp_path, written=written)
    autopilot.copy(1)
    (path,) = autopilot.downloads.library.finished()
    assert path.name == "fc-00001.bin"
    assert autopilot.downloads.library.about(path)["began"] is None


def test_a_copy_that_stops_leaves_no_half_file(tmp_path):
    autopilot = Autopilot(tmp_path, dies_after=9000)
    autopilot.copy(1)
    assert "stopped sending" in autopilot.downloads.progress.error
    assert list(tmp_path.iterdir()) == []
    assert autopilot.link.sent[-1].get_type() == "LOG_REQUEST_END"


def test_empty_and_unknown_logs_are_refused(tmp_path):
    autopilot = Autopilot(tmp_path)
    autopilot.downloads.list()
    for number, says in ((2, "0 bytes"), (9, "isn't on the flight controller")):
        with pytest.raises(Refused, match=says):
            autopilot.downloads.start(number)


def test_nothing_is_asked_from_an_armed_drone(tmp_path):
    autopilot = Autopilot(tmp_path)
    autopilot.link.vehicle = replace(autopilot.link.vehicle, armed=True)
    with pytest.raises(Refused, match="disarmed"):
        autopilot.downloads.list()
    assert autopilot.link.sent == []


def test_arming_stops_a_copy(tmp_path):
    autopilot = Autopilot(tmp_path)
    autopilot.downloads.list()
    whole = autopilot.answer
    asked = threading.Event()

    def arms(message):
        if message.get_type() == "LOG_REQUEST_DATA" and not asked.is_set():
            asked.set()
            autopilot.link.vehicle = replace(autopilot.link.vehicle, armed=True)
            return
        whole(message)

    autopilot.link.answer = arms
    autopilot.downloads.start(1)
    autopilot.downloads.lock.acquire(timeout=10)
    assert "armed" in autopilot.downloads.progress.error


def test_a_log_that_does_not_fit_is_refused(tmp_path):
    autopilot = Autopilot(tmp_path)
    autopilot.downloads.library = library(tmp_path, cap=1000)
    autopilot.downloads.list()
    with pytest.raises(Refused, match="no room"):
        autopilot.downloads.start(1)
