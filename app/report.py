import json
import os
import sys
from collections import namedtuple
from pathlib import Path

os.environ["MAVLINK20"] = "1"
os.environ["MAVLINK_DIALECT"] = "ardupilotmega"

from checks import Log, examine, flight, shown
from pymavlink import DFReader

PACE = 0.19
SLOW = {
    "VIBE": ("IMU", "VibeX", "VibeY", "VibeZ", "Clip"),
    "BAT": ("Inst", "Volt", "VoltR", "Curr"),
    "POWR": ("Vcc",),
    "MAG": ("I", "MagX", "MagY", "MagZ"),
    "XKF4": ("C", "SV", "SP", "SH", "SM"),
    "MOTB": ("ThrOut",),
    "RCOU": tuple(f"C{number}" for number in range(1, 15)),
    "PIDY": ("I",),
}
EVERY = {"EV": ("Id",), "ARM": ("ArmState",), "ERR": ("Subsys", "ECode"), "MSG": ("Message",), "DMS": ("Dp",)}
FIELDS = {**SLOW, **EVERY}
ROWS = {kind: namedtuple(kind, ("T", *fields)) for kind, fields in FIELDS.items()}
SENSOR = {"VIBE": "IMU", "BAT": "Inst", "MAG": "I"}
CLOCK_SET = 1_000_000_000


class Unreadable(Exception):
    pass


def opened(path):
    if path.stat().st_size == 0:
        raise Unreadable("This log is empty: nothing was written to it.")
    try:
        return DFReader.DFReader_binary(str(path))
    except Exception as error:  # noqa: BLE001
        raise Unreadable("This file can't be read as an ArduPilot log.") from error


def read(path, missing=0, blocks=0):
    reader = opened(path)
    rows = {kind: [] for kind in FIELDS}
    params, taken = {}, {}
    boot = end = 0
    while (message := reader.recv_match(type=[*FIELDS, "PARM"])) is not None:
        kind = message.get_type()
        if kind == "PARM":
            params[message.Name] = message.Value
            continue
        try:
            moment = message.TimeUS / 1e6
            if kind == "XKF4" and message.C != message.PI:
                continue
            source = kind, getattr(message, SENSOR[kind]) if kind in SENSOR else 0
            if kind in SLOW and 0 <= moment - taken.get(source, -1) < PACE:
                continue
            row = ROWS[kind](moment, *(getattr(message, field) for field in FIELDS[kind]))
        except AttributeError:
            continue
        taken[source] = moment
        rows[kind].append(row)
        end = max(end, moment)
        boot = message._timestamp - moment
    return Log(rows, params, end, missing, blocks, sum(reader.counts)), boot if boot > CLOCK_SET else None


def report(path, about):
    try:
        log, boot = read(path, about.get("missing", 0), about.get("blocks", 0))
    except Unreadable as error:
        return {"error": str(error)}
    flown = flight(log)
    if flown is None:
        return {
            "error": "The drone was never armed in this log."
            if log.end
            else "There are no readable messages in this log."
        }
    return {
        "began": boot and boot + flown.armed,
        "seconds": round((flown.disarmed or log.end) - flown.armed),
        "flown": round(flown.seconds),
        "findings": [shown(finding, flown.armed) for finding in examine(log)],
    }


if __name__ == "__main__":
    log = Path(sys.argv[1])
    notes = log.with_suffix(".json")
    print(json.dumps(report(log, json.loads(notes.read_text()) if notes.exists() else {})))
