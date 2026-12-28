import struct

HEAD = b"\xa3\x95"
KINDS = {
    "PARM": (64, "QNff", "TimeUS,Name,Value,Default"),
    "EV": (65, "QB", "TimeUS,Id"),
    "ERR": (66, "QBB", "TimeUS,Subsys,ECode"),
    "MSG": (67, "QBBZ", "TimeUS,ID,Seq,Message"),
    "VIBE": (68, "QBfffI", "TimeUS,IMU,VibeX,VibeY,VibeZ,Clip"),
    "BAT": (69, "QBfff", "TimeUS,Inst,Volt,VoltR,Curr"),
    "POWR": (70, "Qf", "TimeUS,Vcc"),
    "MAG": (71, "QBhhh", "TimeUS,I,MagX,MagY,MagZ"),
    "XKF4": (72, "QBccccb", "TimeUS,C,SV,SP,SH,SM,PI"),
    "MOTB": (73, "Qf", "TimeUS,ThrOut"),
    "RCOU": (74, "Q" + "H" * 14, "TimeUS," + ",".join(f"C{n}" for n in range(1, 15))),
    "PIDY": (75, "Qf", "TimeUS,I"),
    "ARM": (77, "QB", "TimeUS,ArmState"),
    "DMS": (76, "QI", "TimeUS,Dp"),
}
PACK = {
    "Q": "Q",
    "B": "B",
    "b": "b",
    "f": "f",
    "h": "h",
    "H": "H",
    "I": "I",
    "c": "h",
    "n": "4s",
    "N": "16s",
    "Z": "64s",
}


def layout(form):
    return struct.Struct("<" + "".join(PACK[letter] for letter in form))


def described(name, number, form, columns):
    fields = struct.pack("<BB4s16s64s", number, 3 + layout(form).size, name.encode(), form.encode(), columns.encode())
    return HEAD + bytes([128]) + fields


def raw(letter, value):
    return round(value * 100) if letter == "c" else value.encode() if letter in "nNZ" else value


def message(name, *values):
    number, form, _ = KINDS[name]
    fields = (raw(letter, value) for letter, value in zip(form, (int(values[0] * 1e6), *values[1:]), strict=True))
    return HEAD + bytes([number]) + layout(form).pack(*fields)


def formats():
    itself = described("FMT", 128, "BBnNZ", "Type,Length,Name,Format,Columns")
    return itself + b"".join(described(name, *kind) for name, kind in KINDS.items())


PARAMS = {
    "BATT_LOW_VOLT": 10.5,
    "BATT_CRT_VOLT": 10.0,
    "BATT_LOW_TIMER": 10,
    "FS_EKF_THRESH": 0.8,
    "MOT_SPIN_MAX": 0.95,
    "MOT_PWM_MIN": 1000,
    "MOT_PWM_MAX": 2000,
    "ATC_RAT_YAW_IMAX": 0.5,
    "SERVO1_FUNCTION": 33,
    "SERVO2_FUNCTION": 34,
    "SERVO3_FUNCTION": 35,
    "SERVO4_FUNCTION": 36,
}
GOOD = {
    "VIBE": lambda t: (0, 8, 9, 12, 0),
    "BAT": lambda t: (0, 11.8, 12.2, 20),
    "POWR": lambda t: (5.0,),
    "MAG": lambda t: (0, 300, 100, 400),
    "XKF4": lambda t: (0, 0.1, 0.1, 0.1, 0.1, 0),
    "MOTB": lambda t: (0.0 if t < 10 else 0.35,),
    "RCOU": lambda t: tuple([1000 if t < 10 else 1400] * 4 + [0] * 10),
    "PIDY": lambda t: (0.02,),
}


def log(changes=None, params=None, extra=(), leave_out=(), landed=True, armed=5, up=10, down=60):
    makers = {name: maker for name, maker in {**GOOD, **(changes or {})}.items() if name not in leave_out}
    events = [
        (armed, message("EV", armed, 10)),
        (up, message("EV", up, 28)),
        *([(down, message("EV", down, 18)), (down + 1, message("EV", down + 1, 11))] if landed else []),
        *((values[1], message(*values)) for values in extra),
    ]
    steps = [
        (tick / 5, message(name, tick / 5, *maker(tick / 5)))
        for tick in range(5, (down + 2 if landed else down) * 5)
        for name, maker in makers.items()
    ]
    known = b"".join(message("PARM", 0.5, name, value, 0) for name, value in {**PARAMS, **(params or {})}.items())
    ordered = sorted([*events, *steps], key=lambda step: step[0])
    return formats() + known + b"".join(data for _, data in ordered)
