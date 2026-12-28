import os
import struct
import threading
import time
from dataclasses import dataclass, replace

os.environ["MAVLINK20"] = "1"

from pymavlink.dialects.v20 import ardupilotmega as mavlink
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

STREAM = os.environ.get("AIRCASTD_API", "http://127.0.0.1:80").replace("http", "ws", 1) + "/api/v1/telemetry/mavlink"
COMPONENT = mavlink.MAV_COMP_ID_ONBOARD_COMPUTER4
LOGGER = mavlink.MAV_COMP_ID_LOG
AUTOPILOT = mavlink.MAV_COMP_ID_AUTOPILOT1
LOGGING = mavlink.MAV_SYS_STATUS_LOGGING
START = mavlink.MAV_REMOTE_LOG_DATA_BLOCK_START
STOP = mavlink.MAV_REMOTE_LOG_DATA_BLOCK_STOP
BLOCK = mavlink.MAVLINK_MSG_ID_REMOTE_LOG_DATA_BLOCK
WANTED = frozenset(
    (
        mavlink.MAVLINK_MSG_ID_HEARTBEAT,
        mavlink.MAVLINK_MSG_ID_SYS_STATUS,
        mavlink.MAVLINK_MSG_ID_PARAM_VALUE,
        mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT,
        mavlink.MAVLINK_MSG_ID_LOG_ENTRY,
        mavlink.MAVLINK_MSG_ID_LOG_DATA,
    )
)
HEADER, CHECKSUM, SIGNATURE = 10, 2, 13
BLOCK_BYTES = 206
SILENT = 5
TICK = 0.5
LATE = 2000
BACKEND = "LOG_BACKEND_TYPE"


@dataclass(frozen=True)
class Vehicle:
    system: int
    kind: int
    ardupilot: bool
    armed: bool
    heard: float
    healthy: bool | None = None


def frames(data):
    start = 0
    while start + HEADER + CHECKSUM <= len(data) and data[start] == mavlink.PROTOCOL_MARKER_V2:
        end = start + HEADER + data[start + 1] + CHECKSUM + SIGNATURE * (data[start + 2] & 1)
        yield data[start:end]
        start = end


def log_block(frame):
    payload = frame[HEADER : HEADER + frame[1]].ljust(BLOCK_BYTES, b"\0")
    return struct.unpack_from("<I", payload)[0], payload[6:BLOCK_BYTES]


class Link:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.vehicle = None
        self.params = {}
        self.running = None
        self.uptime = 0
        self.restarted = 0
        self.listeners = {}
        self.tick = lambda: None
        self.socket = None
        self.lock = threading.Lock()
        self.wire = mavlink.MAVLink(None, srcSystem=1, srcComponent=COMPONENT)
        self.wire.robust_parsing = True

    def live(self):
        vehicle = self.vehicle
        return vehicle if vehicle and self.clock() - vehicle.heard < SILENT else None

    def send(self, message):
        socket = self.socket
        if socket is None:
            return
        with self.lock:
            packed = message.pack(self.wire)
            self.wire.seq = (self.wire.seq + 1) % 256
        try:
            socket.send(packed)
        except (OSError, WebSocketException):
            return

    def status_of_block(self, number):
        vehicle = self.vehicle
        if vehicle:
            self.send(
                mavlink.MAVLink_remote_log_block_status_message(
                    vehicle.system, LOGGER, number, mavlink.MAV_REMOTE_LOG_DATA_BLOCK_ACK
                )
            )

    def say(self, text):
        self.send(mavlink.MAVLink_statustext_message(mavlink.MAV_SEVERITY_WARNING, text.encode()[:50]))

    def ask_param(self, name):
        vehicle = self.vehicle
        if vehicle:
            self.send(mavlink.MAVLink_param_request_read_message(vehicle.system, AUTOPILOT, name.encode(), -1))

    def hear(self, frame):
        number = int.from_bytes(frame[7:10], "little")
        if number == BLOCK:
            self.listeners[BLOCK](*log_block(frame))
            return
        if number not in WANTED or frame[6] != AUTOPILOT:
            return
        message = self.wire.decode(bytearray(frame))
        if number == mavlink.MAVLINK_MSG_ID_HEARTBEAT:
            self.heartbeat(message)
        elif not self.vehicle or message.get_srcSystem() != self.vehicle.system:
            return
        elif number == mavlink.MAVLINK_MSG_ID_SYS_STATUS:
            present = message.onboard_control_sensors_present & LOGGING
            healthy = bool(message.onboard_control_sensors_health & LOGGING) if present else None
            self.vehicle = replace(self.vehicle, healthy=healthy)
        elif number == mavlink.MAVLINK_MSG_ID_PARAM_VALUE:
            self.params = {**self.params, message.param_id: message.param_value}
            if message.param_id == BACKEND and self.running is None:
                self.running = int(message.param_value)
        elif number == mavlink.MAVLINK_MSG_ID_GLOBAL_POSITION_INT:
            self.follow_uptime(message.time_boot_ms)
        elif number in self.listeners:
            self.listeners[number](message)

    def follow_uptime(self, uptime):
        if uptime + LATE < self.uptime:
            self.params, self.running, self.restarted = {}, None, self.clock()
            self.vehicle = replace(self.vehicle, healthy=None)
        self.uptime = uptime

    def heartbeat(self, message):
        if message.autopilot == mavlink.MAV_AUTOPILOT_INVALID:
            return
        self.vehicle = Vehicle(
            system=message.get_srcSystem(),
            kind=message.type,
            ardupilot=message.autopilot == mavlink.MAV_AUTOPILOT_ARDUPILOTMEGA,
            armed=bool(message.base_mode & mavlink.MAV_MODE_FLAG_SAFETY_ARMED),
            heard=self.clock(),
            healthy=self.vehicle.healthy if self.vehicle else None,
        )

    def listen(self, socket):
        due = 0
        while True:
            try:
                data = socket.recv(timeout=TICK)
            except TimeoutError:
                data = b""
            for frame in frames(data):
                try:
                    self.hear(frame)
                except mavlink.MAVError as error:
                    print(f"a MAVLink message can't be read: {error}", flush=True)
            if self.clock() >= due:
                self.tick()
                due = self.clock() + TICK

    def run(self):
        while True:
            try:
                with connect(STREAM, compression=None, open_timeout=5) as socket:
                    self.socket = socket
                    self.listen(socket)
            except (OSError, WebSocketException) as error:
                print(f"no MAVLink from Aircast: {error}", flush=True)
            finally:
                self.socket = None
            self.tick()
            time.sleep(1)
