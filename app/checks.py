import math
from bisect import bisect_left
from dataclasses import asdict, dataclass, replace
from itertools import groupby
from statistics import StatisticsError, correlation, fmean, median

OK, ATTENTION, PROBLEM, UNKNOWN = "ok", "attention", "problem", "neutral"

VIBRATION_HIGH, VIBRATION_BAD = 30, 60
CLIPPING_BAD = 100
BOARD_SWING = 0.15
COMPASS_GREY, COMPASS_BAD = 0.30, 0.60
FIELD_LOW, FIELD_HIGH = 185, 875
EKF_THRESHOLD = 0.8
THROTTLE_FULL = 0.9
YAW_SHARE = 0.75
LASTS = 1
GAPS = 0.01
BITMASK = "Turn on the default LOG_BITMASK to check this."
TOO_SLOW = "The link was too slow for it."
SHORT = " It lasted under a second."
SHORTEST = 5
LOW_TIMER = 10

ARMED, DISARMED, LANDED_MAYBE, LANDED, AIRBORNE = 10, 11, 17, 18, 28
SAID = ("Arming motors", "Disarming motors")
MOTORS = {**{33 + n: n + 1 for n in range(8)}, **{82 + n: n + 9 for n in range(4)}}

ERRORS = {
    2: ("Radio receiver", {2: "No update from the receiver for two seconds"}, PROBLEM, "Check the receiver wiring."),
    3: (
        "Compass",
        {1: "Compass failed to start", 4: "Compass stopped answering"},
        PROBLEM,
        "Check the compass cable and connector.",
    ),
    5: ("Radio failsafe", {}, PROBLEM, "Check the range, the antennas and the receiver's power."),
    6: ("Battery failsafe", {}, PROBLEM, "Look at the battery findings, then check the battery's age and charge."),
    8: ("Ground station failsafe", {}, PROBLEM, "Check the link to the ground station at this time."),
    9: (
        "Fence failsafe",
        {
            1: "Went above the height fence",
            2: "Left the circle fence",
            3: "Broke both fences",
            4: "Left the area fence",
        },
        PROBLEM,
        "Check the fence settings and the flight plan.",
    ),
    10: (
        "Flight mode refused",
        {},
        ATTENTION,
        "The position estimate wasn't good enough for that mode. Wait for a good GPS fix before you switch.",
    ),
    11: (
        "GPS",
        {2: "GPS position jumped"},
        ATTENTION,
        "Check the GPS view of the sky and keep it away from video transmitters.",
    ),
    12: (
        "Crash check",
        {1: "Crash into the ground detected", 2: "Loss of control detected"},
        PROBLEM,
        "Look at the last finding before this time: it usually shows the cause.",
    ),
    15: (
        "Parachute",
        {2: "Not opened: too low", 3: "Not opened: already landed"},
        PROBLEM,
        "Check the parachute height.",
    ),
    16: (
        "Position estimate",
        {2: "The position estimate went bad"},
        PROBLEM,
        "Check compass, GPS and vibration findings.",
    ),
    17: ("Position estimate failsafe", {}, PROBLEM, "Check compass, GPS and vibration findings."),
    18: (
        "Barometer",
        {2: "Barometer height jumped", 4: "Barometer stopped answering"},
        PROBLEM,
        "Cover the barometer with foam and keep propeller wind away from it.",
    ),
    19: (
        "Flight controller overloaded",
        {},
        PROBLEM,
        "Turn off features you don't use, such as scripts or fast logging.",
    ),
    20: ("Aircraft nearby", {}, ATTENTION, "Another aircraft was close. Check where it was."),
    21: ("Terrain data", {2: "Terrain data was missing"}, ATTENTION, "Load the terrain data before the flight."),
    22: (
        "Navigation",
        {
            2: "Couldn't set the next point",
            3: "Return to launch restarted",
            4: "Circle couldn't start",
            5: "The next point was outside the fence",
        },
        ATTENTION,
        "Check the mission points.",
    ),
    23: ("Terrain failsafe", {}, PROBLEM, "Load the terrain data before the flight and check the rangefinder."),
    24: (
        "Position estimate switched",
        {},
        ATTENTION,
        "ArduPilot changed to another sensor set. Compare the vibration of each sensor.",
    ),
    25: ("Thrust loss", {}, PROBLEM, "Check the motors, propellers and speed controllers. Weigh the drone."),
    29: ("Vibration failsafe", {}, PROBLEM, "Balance the propellers and check the flight controller's mounting."),
    30: (
        "Internal error",
        {},
        PROBLEM,
        "Update ArduPilot. If it happens again, report it to the ArduPilot developers.",
    ),
    31: ("Dead reckoning", {}, PROBLEM, "The drone flew without GPS. Check the GPS and its power."),
}


@dataclass(frozen=True)
class Finding:
    key: str
    title: str
    tone: str
    value: str
    then: str = ""
    at: float | None = None


@dataclass(frozen=True)
class Log:
    rows: dict
    params: dict
    end: float
    missing: int = 0
    blocks: int = 0
    messages: int = 0

    @property
    def dropped(self):
        return max((row.Dp for row in self.of("DMS")), default=0)

    @property
    def lost(self):
        blocks = self.missing / self.blocks if self.blocks else 0
        return max(blocks, self.dropped / (self.dropped + self.messages) if self.dropped else 0)

    def of(self, kind):
        return self.rows.get(kind, [])

    def param(self, name, default):
        return self.params.get(name, default)


@dataclass(frozen=True)
class Flight:
    armed: float
    spans: tuple
    disarmed: float | None
    landed: bool

    def airborne(self, rows):
        return [row for row in rows if any(start <= row.T <= end for start, end in self.spans)]

    @property
    def seconds(self):
        return sum(end - start for start, end in self.spans)


def switches(log):
    events = [(event.T, event.Id == ARMED) for event in log.of("EV") if event.Id in (ARMED, DISARMED)]
    states = [(row.T, row.ArmState == 1) for row in log.of("ARM")]
    texts = [(row.T, row.Message == SAID[0]) for row in log.of("MSG") if row.Message in SAID]
    return sorted([*events, *states, *texts])


def flight(log):
    events, switched = log.of("EV"), switches(log)
    ups = [event.T for event in events if event.Id == AIRBORNE]
    armed = min([*(moment for moment, on in switched if on), *ups], default=None)
    if armed is None:
        return None
    downs = sorted(
        [
            *(event.T for event in events if event.Id in (LANDED_MAYBE, LANDED)),
            *(moment for moment, on in switched if not on),
        ]
    )
    spans = tuple((up, next((down for down in downs if down > up), None)) for up in ups if up >= armed)
    off = next((moment for moment, on in reversed(switched) if not on), None)
    on = max((moment for moment, on in switched if on), default=armed)
    return Flight(
        armed,
        tuple((up, down or log.end) for up, down in spans) or ((armed, log.end),),
        off if off is not None and off >= on else None,
        bool(spans) and spans[-1][1] is not None,
    )


def stretches(rows, bad, lasts=LASTS):
    runs = ([row for row in run] for wrong, run in groupby(rows, bad) if wrong)
    return [run for run in runs if lasts <= run[-1].T - run[0].T]


def unknown(key, title, what):
    return Finding(key, title, UNKNOWN, f"Not enough data: {what}.", BITMASK)


def by(rows, field):
    ordered = sorted(rows, key=lambda row: (getattr(row, field), row.T))
    return {number: list(group) for number, group in groupby(ordered, lambda row: getattr(row, field))}


def vibration(log, flown):
    rows = flown.airborne(log.of("VIBE"))
    if len(rows) < 2:
        return [unknown("vibration", "Vibration", "the log has no vibration messages")]
    axes = "XYZ"
    peak, axis, row = max(
        ((getattr(row, f"Vibe{axis}"), axis, row) for row in rows for axis in axes), key=lambda p: p[0]
    )
    held = {
        axis: [
            run
            for sensor in by(rows, "IMU").values()
            for run in stretches(sensor, lambda row, axis=axis: getattr(row, f"Vibe{axis}") > VIBRATION_HIGH)
        ]
        for axis in axes
    }
    high = {axis for axis, runs in held.items() if runs}
    worst = max((getattr(row, f"Vibe{axis}") for axis in high for run in held[axis] for row in run), default=0)
    tone = PROBLEM if worst > VIBRATION_BAD else ATTENTION if high else OK
    return [
        Finding(
            "vibration",
            "Vibration",
            tone,
            f"Peak {peak:.0f} m/s² on {axis}, sensor {row.IMU + 1:.0f}. Up to {VIBRATION_HIGH} is fine."
            f"{SHORT if not high and peak > VIBRATION_HIGH else ''}",
            vibration_cause(high) if high else "",
            row.T,
        ),
        clipping(rows),
    ]


def vibration_cause(high):
    if {"X", "Y"} <= high:
        return "X and Y are both high: balance the propellers and check the motor bearings."
    if high & {"X", "Y"}:
        return "Only one side axis is high: check that no wire pulls or touches the flight controller."
    return "Z is high: look for a bent propeller blade or a motor that moves up and down."


def clipping(rows):
    grown = {number: (group[-1].Clip - group[0].Clip, group) for number, group in by(rows, "IMU").items()}
    count, group = max(grown.values(), key=lambda pair: pair[0])
    first = next((row.T for row in group if row.Clip > group[0].Clip), None)
    return Finding(
        "clipping",
        "Accelerometer clipping",
        PROBLEM if count >= CLIPPING_BAD else ATTENTION if count else OK,
        f"{count:.0f} times in the air. 0 is best, under {CLIPPING_BAD} is usually harmless.",
        "The shaking was stronger than the sensor can measure. Fix the vibration before the next flight."
        if count
        else "",
        first,
    )


def battery(log, flown):
    rows = [row for row in flown.airborne(log.of("BAT")) if row.Volt > 1]
    if len(rows) < 2:
        return [unknown("battery", "Battery", "the log has no battery voltage")]
    return [battery_pack(log, number, group) for number, group in by(rows, "Inst").items()]


def battery_pack(log, number, rows):
    prefix = "BATT_" if number == 0 else f"BATT{number + 1:.0f}_"
    title = "Battery" if number == 0 else f"Battery {number + 1:.0f}"
    low, critical = log.param(f"{prefix}LOW_VOLT", 0), log.param(f"{prefix}CRT_VOLT", 0)
    timer = log.param(f"{prefix}LOW_TIMER", LOW_TIMER)
    weak = log.param("MOT_BAT_VOLT_MIN", 0) if number == 0 else 0
    lowest = min(rows, key=lambda row: row.Volt)
    sag = max(rows, key=lambda row: row.VoltR - row.Volt)
    drop = max(0, sag.VoltR - sag.Volt)
    measured = f"Lowest {lowest.Volt:.1f} V, dropped by up to {drop:.1f} V under load at {sag.Curr:.0f} A."
    below = [
        (PROBLEM, critical, "critical", "Land earlier, and check the battery's age and internal resistance."),
        (ATTENTION, low, "low", "Land earlier, or use a fresher or bigger battery."),
        (ATTENTION, weak, "motor compensation", "Below this voltage the motors lose power. Land earlier."),
    ]
    hit = next(
        (
            (tone, limit, name, then, runs[0][0].T)
            for tone, limit, name, then in below
            if limit > 0 and (runs := stretches(rows, lambda row, limit=limit: row.Volt < limit, timer))
        ),
        None,
    )
    if hit:
        tone, limit, name, then, at = hit
        return Finding(
            f"battery{number:.0f}", title, tone, f"{measured} Stayed under the {name} limit of {limit:.1f} V.", then, at
        )
    if low <= 0:
        return Finding(
            f"battery{number:.0f}",
            title,
            UNKNOWN,
            f"{measured} No low-battery limit is set, so this can't be judged.",
            f"Set {prefix}LOW_VOLT for your battery, for example 3.5 V for each cell.",
            lowest.T,
        )
    return Finding(f"battery{number:.0f}", title, OK, f"{measured} The low limit is {low:.1f} V.", "", lowest.T)


def board_power(log, flown):
    rows = [row for row in flown.airborne(log.of("POWR")) if row.Vcc > 1]
    if len(rows) < 2:
        return [
            Finding("board", "Flight controller power", UNKNOWN, "Not enough data: this board doesn't log its voltage.")
        ]
    low, high = min(rows, key=lambda row: row.Vcc), max(rows, key=lambda row: row.Vcc)
    swing = high.Vcc - low.Vcc
    bad = round(swing, 2) > BOARD_SWING
    return [
        Finding(
            "board",
            "Flight controller power",
            ATTENTION if bad else OK,
            f"From {low.Vcc:.2f} to {high.Vcc:.2f} V. A change of up to {BOARD_SWING} V is normal.",
            "Something else on this power supply takes too much. Give servos, video and radios their own supply."
            if bad
            else "",
            low.T,
        )
    ]


def level(share, ordered):
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def compass(log, flown):
    throttle = log.of("MOTB")
    rows = [row for row in log.of("MAG") if used(log, row.I)]
    if not rows or not throttle:
        return [unknown("compass", "Compass interference", "the log needs compass and throttle messages")]
    found = [
        result for number, group in by(rows, "I").items() if (result := one_compass(number, group, throttle, flown))
    ]
    if not found:
        return [unknown("compass", "Compass interference", "there is no compass reading with the motors slow")]
    return [max(found, key=lambda pair: pair[0])[1]]


def used(log, number):
    return log.param("COMPASS_USE" + ("" if number == 0 else f"{number + 1:.0f}"), 1) > 0


def strength(row):
    return math.hypot(row.MagX, row.MagY, row.MagZ)


def one_compass(number, rows, throttle, flown):
    start = flown.spans[0][0]
    before = [strength(row) for row in rows if start > row.T]
    air = flown.airborne(rows)
    if len(before) < 5 or len(air) < 10 or not median(before):
        return None
    calm = median(before)
    change = [(abs(strength(row) - calm) / calm, row) for row in air]
    share, row = level(0.95, sorted(change, key=lambda pair: pair[0]))
    at = next(row.T for moved, row in change if moved >= share)
    follows = follows_throttle(change, throttle)
    tone = PROBLEM if share > COMPASS_BAD else ATTENTION if share >= COMPASS_GREY else OK
    then = (
        "It follows the throttle: move the compass away from power wires, or run the compass motor calibration."
        if follows
        else "It doesn't follow the throttle: calibrate the compass again, away from metal."
        " If it stays, move the compass away from the power wires."
    )
    outside = not FIELD_LOW <= calm <= FIELD_HIGH
    measured = (
        f"Compass {number + 1:.0f}: the field changed by {share:.0%} in the air. Under {COMPASS_GREY:.0%} is fine."
    )
    if outside:
        return share, Finding(
            "compass",
            "Compass interference",
            max(tone, ATTENTION, key=(OK, ATTENTION, PROBLEM).index),
            f"{measured} The field before takeoff was {calm:.0f} mGauss, outside {FIELD_LOW} to {FIELD_HIGH}.",
            "Metal or a magnet is near the compass. Move it, then calibrate again.",
            at,
        )
    return share, Finding("compass", "Compass interference", tone, measured, "" if tone == OK else then, at)


def follows_throttle(change, throttle):
    times = [row.T for row in throttle]
    pairs = [(moved, throttle[nearest(times, row.T)].ThrOut) for moved, row in change]
    try:
        return correlation(*zip(*pairs, strict=True)) > 0.5
    except StatisticsError:
        return True


def nearest(times, moment):
    return min(bisect_left(times, moment), len(times) - 1)


def estimate(log, flown):
    rows = flown.airborne(log.of("XKF4"))
    if len(rows) < 2:
        return [unknown("ekf", "Position estimate", "the log has no EKF3 messages")]
    set_to = log.param("FS_EKF_THRESH", EKF_THRESHOLD)
    limit = set_to if set_to > 0 else EKF_THRESHOLD
    names = {"SV": "speed", "SP": "position", "SH": "height", "SM": "compass"}
    worst, field, row = max(
        ((getattr(row, field), field, row) for row in rows for field in names), key=lambda peak: peak[0]
    )

    def failing(row):
        count = (limit <= row.SM) + (2 if 2 * limit <= row.SV else limit <= row.SV)
        return (limit <= row.SP and count >= 1) or count >= 2

    failed = stretches(rows, failing)
    over = {field: runs for field in names if (runs := stretches(rows, lambda row, f=field: getattr(row, f) >= limit))}
    tone = PROBLEM if failed else ATTENTION if over else OK
    checks = {
        "SV": "Check the GPS and the vibration.",
        "SP": "Check the GPS view of the sky.",
        "SH": "Check the barometer and the vibration.",
        "SM": "Calibrate the compass and look at its interference.",
    }
    first = failed[0][0].T if failed else min((runs[0][0].T for runs in over.values()), default=row.T)
    return [
        Finding(
            "ekf",
            "Position estimate",
            tone,
            f"Worst error {worst:.2f} on {names[field]}. ArduPilot's limit is {limit:.2f}."
            f"{SHORT if tone == OK and worst >= limit else ''}",
            checks[field] if tone != OK else "",
            first,
        )
    ]


def motors(log, flown):
    if not any(name.startswith("MOT_") for name in log.params):
        return [Finding("motors", "Motors", UNKNOWN, "This check works only for multirotors.")]
    outputs = motor_outputs(log, flown)
    throttle = flown.airborne(log.of("MOTB"))
    if not outputs or not throttle:
        return [unknown("motors", "Motors", "the log needs motor output and throttle messages")]
    return [saturation(log, outputs, throttle), balance(log, flown, outputs)]


def motor_outputs(log, flown):
    low, high = log.param("MOT_PWM_MIN", 1000), log.param("MOT_PWM_MAX", 2000)
    channels = {
        MOTORS[function]: channel
        for channel in range(1, 15)
        if (function := log.param(f"SERVO{channel}_FUNCTION", 0)) in MOTORS
    }
    rows = flown.airborne(log.of("RCOU"))
    return {
        motor: [(row.T, (getattr(row, f"C{channel}") - low) / (high - low)) for row in rows]
        for motor, channel in sorted(channels.items())
        if rows and high > low
    }


@dataclass(frozen=True)
class Output:
    T: float
    share: float


def saturation(log, outputs, throttle):
    limit = log.param("MOT_SPIN_MAX", 0.95)
    full = {
        motor: runs
        for motor, points in outputs.items()
        if (runs := stretches([Output(*point) for point in points], lambda point: point.share >= limit))
    }
    everything = stretches(throttle, lambda row: row.ThrOut >= THROTTLE_FULL)
    peak = max(throttle, key=lambda row: row.ThrOut)
    top_motor, top = max(
        ((motor, max(points, key=lambda p: p[1])) for motor, points in outputs.items()), key=lambda m: m[1][1]
    )
    measured = f"Highest throttle {peak.ThrOut:.0%}, highest motor output {top[1]:.0%} on motor {top_motor}."
    if everything:
        return Finding(
            "saturation",
            "Motor power",
            PROBLEM,
            f"{measured} The throttle stayed over {THROTTLE_FULL:.0%}.",
            "The drone had no spare power. Make it lighter, or use stronger motors or a fresh battery.",
            everything[0][0].T,
        )
    if full:
        names = " and ".join(str(motor) for motor in full)
        return Finding(
            "saturation",
            "Motor power",
            PROBLEM,
            f"{measured} Motor {names} stayed at its limit of {limit:.0%}.",
            f"Check motor {names}: its propeller, bearings and speed controller. It works harder than the others.",
            min(runs[0].T for motor_runs in full.values() for runs in motor_runs),
        )
    return Finding("saturation", "Motor power", OK, f"{measured}{SHORT if top[1] >= limit else ''}", "", top[0])


def balance(log, flown, outputs):
    mean = {motor: fmean(share for _, share in points) for motor, points in outputs.items()}
    hard, easy = max(mean, key=mean.get), min(mean, key=mean.get)
    spread = f"Motor {hard} worked hardest at {mean[hard]:.0%} on average, motor {easy} least at {mean[easy]:.0%}."
    texts = [
        row
        for row in log.of("MSG")
        if flown.armed <= row.T and ("Yaw Imbalance" in row.Message or "Potential Thrust Loss" in row.Message)
    ]
    limit = log.param("ATC_RAT_YAW_IMAX", 0)
    turning = stretches(flown.airborne(log.of("PIDY")), lambda row: abs(row.I) > YAW_SHARE * limit) if limit > 0 else []
    if texts or turning:
        said = (
            f' ArduPilot warned: "{texts[0].Message}".' if texts else " It needed too much force to keep its heading."
        )
        return Finding(
            "balance",
            "Motor balance",
            PROBLEM,
            spread + said,
            f"Check motor {hard}, that every motor points straight up, and calibrate the speed controllers.",
            texts[0].T if texts else turning[0][0].T,
        )
    return Finding("balance", "Motor balance", OK, spread)


def failsafes(log, flown):
    rows = [row for row in log.of("ERR") if flown.armed <= row.T and row.ECode != 0]
    if not rows:
        return [Finding("errors", "Failsafes and errors", OK, "ArduPilot reported none in this flight.")]
    return [error(number, code, same) for (number, code), same in grouped(rows).items()]


def grouped(rows):
    keys = dict.fromkeys((int(row.Subsys), int(row.ECode)) for row in rows)
    return {key: [row for row in rows if (row.Subsys, row.ECode) == key] for key in keys}


def error(number, code, rows):
    title, meanings, tone, then = ERRORS.get(
        number, (f"Error {number}", {}, ATTENTION, "Look this number up in the ArduPilot documentation.")
    )
    times = "" if len(rows) == 1 else f", {len(rows)} times"
    return Finding(f"error{number}-{code}", title, tone, f"{meanings.get(code, 'Happened')}{times}.", then, rows[0].T)


def recording(log, flown):
    if flown.disarmed is None and not flown.landed:
        ended = Finding(
            "ending",
            "The log stops in the air",
            PROBLEM,
            "The motors were still armed when the log stopped.",
            "Power was lost or the drone crashed. Check the battery connector and the power module.",
            log.end,
        )
        return [ended, *gaps(log)]
    return gaps(log)


def gaps(log):
    if not log.missing and not log.dropped:
        return []
    lost = f"{log.missing} of {log.blocks} parts are missing. " if log.blocks else ""
    return [
        Finding(
            "gaps",
            "Gaps in this log",
            ATTENTION if log.lost > GAPS else OK,
            f"{lost}The flight controller skipped {log.dropped} of {log.dropped + log.messages} messages.",
            "Raise the serial speed between the flight controller and this computer to 921600, or use USB."
            if log.lost > GAPS
            else "",
        )
    ]


CHECKS = (failsafes, vibration, battery, board_power, compass, estimate, motors)
ORDER = (PROBLEM, ATTENTION, OK, UNKNOWN)


def examine(log):
    flown = flight(log)
    if flown is None:
        return []
    if flown.seconds < SHORTEST:
        return [
            Finding("short", "Too short to check", UNKNOWN, f"The drone was up for {flown.seconds:.0f} seconds."),
            *recording(log, flown),
        ]
    checked = [finding for check in CHECKS for finding in check(log, flown)]
    blame = log.lost > GAPS
    found = [
        *recording(log, flown),
        *(replace(one, then=TOO_SLOW) if blame and one.then == BITMASK else one for one in checked),
    ]
    return sorted(found, key=lambda finding: ORDER.index(finding.tone))


def shown(finding, armed):
    return {**asdict(finding), "at": None if finding.at is None else max(0, round(finding.at - armed))}
