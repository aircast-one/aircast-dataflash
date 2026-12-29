from dataclasses import replace

import pytest
from fakes import Clock, FakeLink, library
from recorder import Recorder


class Drone:
    def __init__(self, folder, private=False, **limits):
        self.clock = Clock()
        self.link = FakeLink(self.clock)
        self.library = library(folder, **limits)
        self.private = private
        self.recorder = self.boot()

    def boot(self):
        return Recorder(
            self.link,
            self.library,
            lambda: self.link.params["LOG_BACKEND_TYPE"] >= 2,
            lambda: self.private,
            self.clock,
            self.clock,
        )

    def work(self):
        while not self.recorder.disk.jobs.empty():
            self.recorder.disk.jobs.get()()

    def wait(self, seconds, heard=True):
        for _ in range(int(seconds * 2)):
            self.clock.time += 0.5
            if heard:
                self.link.vehicle = replace(self.link.vehicle, heard=self.clock())
            self.recorder.tick()
        self.work()

    def blocks(self, *numbers):
        for number in numbers:
            self.recorder.block(number, bytes([number % 250 + 1]) * 200)
        self.work()

    def arm(self, armed=True):
        self.link.vehicle = replace(self.link.vehicle, armed=armed)
        self.wait(1)

    def logs(self):
        return [(path.stat().st_size // 200, self.library.about(path)) for path in reversed(self.library.finished())]


@pytest.fixture
def drone(tmp_path):
    return Drone(tmp_path)


def test_a_flight_is_saved_after_landing_and_the_next_log_starts_at_once(drone):
    drone.wait(1)
    assert drone.link.acks == ["start"]
    drone.blocks(0, 1, 2)
    drone.arm()
    drone.blocks(3, 4)
    drone.arm(False)
    drone.wait(21)
    ((size, about),) = drone.logs()
    assert (size, about["blocks"], about["missing"], about["ended"]) == (5, 5, 0, "landed")
    stop = drone.link.acks.index("stop")
    assert drone.link.acks[stop : stop + 2] == ["stop", "start"]


def test_the_log_is_on_the_disk_during_the_flight(drone):
    drone.arm()
    drone.blocks(0, 1, 2)
    assert (drone.library.folder / "recording.part").stat().st_size == 600


def test_blocks_out_of_order_and_repeated_land_in_place_and_lost_ones_are_counted(drone):
    drone.arm()
    drone.blocks(0, 2, 1, 2, 5)
    drone.arm(False)
    drone.wait(21)
    ((size, about),) = drone.logs()
    assert (size, about["missing"]) == (6, 2)
    path = drone.library.finished()[0]
    assert path.read_bytes()[200:400] == b"\x02" * 200


def test_a_dead_flight_controller_leaves_the_log(drone):
    drone.arm()
    drone.blocks(0, 1)
    drone.wait(31, heard=False)
    drone.wait(6, heard=False)
    ((size, about),) = drone.logs()
    assert (size, about["ended"]) == (2, "cut")


def test_a_flight_controller_that_restarts_in_the_air_makes_a_second_log(drone):
    drone.arm()
    drone.blocks(*range(10))
    drone.wait(6)
    drone.blocks(0, 1)
    ((size, about),) = drone.logs()
    assert (size, about["ended"]) == (10, "cut")
    assert drone.recorder.recording.next == 2


def test_a_block_sent_again_much_later_keeps_the_start_of_the_log(drone):
    drone.arm()
    drone.blocks(*range(158), *range(162, 425))
    drone.blocks(158, 159, 160, 161, 425)
    drone.arm(False)
    drone.wait(21)
    ((size, about),) = drone.logs()
    assert (size, about["missing"]) == (426, 0)


def test_a_restarted_program_goes_on_with_the_same_log(drone):
    drone.arm()
    drone.blocks(0, 1)
    drone.recorder = drone.boot()
    drone.blocks(2, 3)
    drone.arm(False)
    drone.wait(21)
    assert [size for size, _ in drone.logs()] == [4]


def test_a_log_joined_in_the_middle_is_started_again(drone):
    drone.blocks(900)
    assert drone.link.acks == [900, "stop", "start"]
    drone.blocks(901, 0, 1)
    assert drone.recorder.recording.next == 2


def test_a_log_without_a_flight_is_not_kept(drone):
    drone.blocks(0, 1)
    drone.wait(40, heard=False)
    assert drone.logs() == []
    assert list(drone.library.folder.iterdir()) == []


def test_a_full_disk_never_stops_the_answers_that_let_the_drone_arm(tmp_path):
    drone = Drone(tmp_path, free=500_000_000)
    drone.arm()
    drone.blocks(0, 1, 2)
    assert drone.link.acks[-3:] == [0, 1, 2]
    assert drone.recorder.disk.full
    assert (tmp_path / "recording.part").stat().st_size == 0


def test_no_trace_mode_answers_and_saves_nothing(tmp_path):
    drone = Drone(tmp_path)
    drone.arm()
    drone.blocks(0, 1)
    drone.private = True
    drone.blocks(2)
    assert drone.link.acks[-1] == 2
    assert list(tmp_path.iterdir()) == []


def test_nothing_is_asked_when_ardupilot_does_not_stream(drone):
    drone.link.params["LOG_BACKEND_TYPE"] = 1.0
    drone.wait(10)
    assert drone.link.acks == []
