import math
import os
import time

os.environ["MAVLINK20"] = "1"
os.environ["MAVLINK_DIALECT"] = "ardupilotmega"

from pymavlink import mavutil

GUIDED, LAND = 4, 9


class Pilot:
    def __init__(self, address="udpout:127.0.0.1:24650"):
        self.link = mavutil.mavlink_connection(address, source_system=255, source_component=190)
        self.bytes = {}
        self.texts = []
        self.params = {}
        self.beat = None
        self.position = None
        self.greeted = 0
        self.until(lambda: self.beat, 30, "no heartbeat")
        self.every(mavutil.mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT, 5)

    def pump(self, seconds=0.0):
        end = time.monotonic() + seconds
        while True:
            if time.monotonic() - self.greeted > 1:
                self.link.mav.heartbeat_send(6, 8, 0, 0, 4)
                self.greeted = time.monotonic()
            message = self.link.recv_match(blocking=True, timeout=0.05)
            if message is not None:
                self.hear(message)
            if time.monotonic() >= end:
                return

    def hear(self, message):
        kind = message.get_type()
        self.bytes[kind] = self.bytes.get(kind, 0) + len(message.get_msgbuf())
        if message.get_srcSystem() != 1:
            return
        if kind == "HEARTBEAT" and message.get_srcComponent() == 1:
            self.beat = message
        if kind == "STATUSTEXT":
            self.texts.append(message.text)
        if kind == "PARAM_VALUE":
            self.params[message.param_id] = message.param_value
        if kind == "GLOBAL_POSITION_INT":
            self.position = message

    def until(self, ready, seconds, what):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if ready():
                return
            self.pump()
        raise TimeoutError(f"{what}; last messages {self.texts[-8:]}")

    def command(self, number, *values):
        self.link.mav.command_long_send(1, 1, number, 0, *[*values, *[0] * (7 - len(values))])

    def every(self, number, rate):
        self.command(mavutil.mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, number, 1e6 / rate)

    def set(self, name, value):
        self.params.pop(name, None)

        def written():
            self.link.mav.param_set_send(1, 1, name.encode(), value, mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
            self.pump(0.3)
            return math.isclose(self.params.get(name, 1e9), value, rel_tol=1e-4, abs_tol=1e-4)

        self.until(written, 15, f"{name} not set")

    def read(self, name):
        self.link.mav.param_request_read_send(1, 1, name.encode(), -1)
        self.pump(0.3)
        return self.params.get(name)

    def armed(self):
        return bool(self.beat.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)

    def mode(self, number):
        self.until(
            lambda: self.link.mav.set_mode_send(1, 1, number) or self.pump(0.3) or self.beat.custom_mode == number,
            40,
            f"mode {number}",
        )

    def takeoff(self, height=10):
        def climbing():
            self.mode(GUIDED)
            self.command(mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1)
            self.pump(1)
            self.command(mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, height)
            self.pump(5)
            return self.high(height / 3)

        self.until(climbing, 90, "not up")
        self.until(lambda: self.high(height * 0.9), 40, "not at height")

    def high(self, metres):
        return self.armed() and self.position and self.position.relative_alt > metres * 1000

    def fly(self, seconds, speed=4):
        end = time.monotonic() + seconds
        turn = 0
        while time.monotonic() < end:
            north, east = ((speed, 0), (0, speed), (-speed, 0), (0, -speed))[turn % 4]
            self.link.mav.set_position_target_local_ned_send(
                0, 1, 1, mavutil.mavlink.MAV_FRAME_LOCAL_NED, 0b110111000111, 0, 0, 0, north, east, 0, 0, 0, 0, 0, 0
            )
            self.pump(2)
            turn += 1

    def land(self):
        self.mode(LAND)
        self.until(lambda: not self.armed(), 60, "still armed")
