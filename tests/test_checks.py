import pytest
from dataflash import formats, log, message
from report import report


def findings(tmp_path, data, about=None):
    path = tmp_path / "log.bin"
    path.write_bytes(data)
    found = report(path, about or {})
    return found if "error" in found else {finding["key"]: finding for finding in found["findings"]}


def between(start, end, bad, good):
    return lambda t: bad if start <= t < end else good


def test_a_normal_flight_has_nothing_wrong(tmp_path):
    found = findings(tmp_path, log())
    assert {finding["tone"] for finding in found.values()} == {"ok"}
    assert set(found) == {
        "vibration", "clipping", "battery0", "board", "compass", "ekf", "saturation", "balance", "errors",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("key", "tone", "at", "changes", "says"),
    [
        ("vibration", "attention", 25, {"VIBE": between(30, 34, (0, 8, 9, 45, 0), (0, 8, 9, 12, 0))}, "bent propeller"),
        ("vibration", "problem", 25, {"VIBE": between(30, 34, (0, 70, 65, 12, 0), (0, 8, 9, 12, 0))}, "balance the prop"),
        ("vibration", "attention", 25, {"VIBE": between(30, 34, (0, 40, 9, 12, 0), (0, 8, 9, 12, 0))}, "wire"),
        ("clipping", "problem", 25, {"VIBE": lambda t: (0, 8, 9, 12, 0 if t < 30 else 150)}, "stronger than the sensor"),
        ("clipping", "attention", 25, {"VIBE": lambda t: (0, 8, 9, 12, 0 if t < 30 else 7)}, "stronger than the sensor"),
        ("battery0", "attention", 25, {"BAT": between(30, 45, (0, 10.3, 11.5, 60), (0, 11.8, 12.2, 20))}, "fresher"),
        ("battery0", "problem", 25, {"BAT": between(30, 45, (0, 9.4, 11.5, 60), (0, 11.8, 12.2, 20))}, "resistance"),
        ("board", "attention", 25, {"POWR": between(30, 31, (4.6,), (5.0,))}, "own supply"),
        ("ekf", "problem", 25, {"XKF4": between(30, 34, (0, 1.0, 1.2, 0.1, 0.1, 0), (0, 0.1, 0.1, 0.1, 0.1, 0))}, "GPS"),
        ("ekf", "attention", 25, {"XKF4": between(30, 34, (0, 0.1, 0.1, 0.1, 0.9, 0), (0, 0.1, 0.1, 0.1, 0.1, 0))}, "compass"),
        ("saturation", "problem", 25, {"RCOU": between(30, 34, (1400, 1980, 1400, 1400, *[0] * 10), (1400,) * 4 + (0,) * 10)}, "motor 2"),
        ("saturation", "problem", 25, {"MOTB": lambda t: (0.95 if 30 <= t < 34 else 0.35 if t > 10 else 0,)}, "lighter"),
        ("balance", "problem", 25, {"PIDY": between(30, 34, (0.45,), (0.02,))}, "straight up"),
    ],
)  # fmt: skip
def test_each_fault_is_found_with_its_time_and_next_step(tmp_path, key, tone, at, changes, says):
    found = findings(tmp_path, log(changes))
    assert (found[key]["tone"], found[key]["at"]) == (tone, at)
    assert says in found[key]["then"]
    assert {name for name, finding in found.items() if finding["tone"] in ("problem", "attention")} == {key}


@pytest.mark.parametrize(
    ("scale", "tone", "says"), [(1.2, "ok", ""), (1.4, "attention", "throttle"), (1.8, "problem", "throttle")]
)
def test_compass_interference_that_follows_the_throttle(tmp_path, scale, tone, says):
    def field(t):
        share = scale if t >= 10 and int(t) % 10 < 5 else 1
        return 0, round(300 * share), round(100 * share), round(400 * share)

    def throttle(t):
        return (0 if t < 10 else 0.6 if int(t) % 10 < 5 else 0.2,)

    found = findings(tmp_path, log({"MAG": field, "MOTB": throttle}))["compass"]
    assert found["tone"] == tone
    assert says in found["then"]


def test_a_spike_shorter_than_a_second_is_shown_but_is_not_a_fault(tmp_path):
    found = findings(tmp_path, log({"VIBE": between(30, 30.4, (0, 8, 9, 45, 0), (0, 8, 9, 12, 0))}))["vibration"]
    assert found["tone"] == "ok"
    assert "Peak 45" in found["value"]
    assert "under a second" in found["value"]


def test_shaking_on_the_ground_is_ignored(tmp_path):
    found = findings(tmp_path, log({"VIBE": lambda t: (0, 90, 90, 90, 500) if t < 9 or t > 60 else (0, 8, 9, 12, 500)}))
    assert found["vibration"]["tone"] == found["clipping"]["tone"] == "ok"


def test_failsafes_are_named_counted_and_resolved_ones_are_left_out(tmp_path):
    extra = [("ERR", 30, 6, 1), ("ERR", 33, 6, 0), ("ERR", 40, 11, 2), ("ERR", 44, 11, 2), ("ERR", 2, 3, 4)]
    found = findings(tmp_path, log(extra=extra))
    assert found["error6-1"]["title"] == "Battery failsafe"
    assert found["error11-2"]["value"] == "GPS position jumped, 2 times."
    assert found["error11-2"]["at"] == 35
    assert not {"error6-0", "error3-4", "errors"} & set(found)


def test_thrust_loss_names_what_ardupilot_said(tmp_path):
    found = findings(tmp_path, log(extra=[("MSG", 30, 0, 0, "Potential Thrust Loss (3)")]))["balance"]
    assert found["tone"] == "problem"
    assert "Potential Thrust Loss (3)" in found["value"]


@pytest.mark.parametrize(
    ("left_out", "key"),
    [("VIBE", "vibration"), ("BAT", "battery"), ("POWR", "board"), ("MAG", "compass"), ("XKF4", "ekf"), ("RCOU", "motors")],
)  # fmt: skip
def test_missing_messages_mean_not_enough_data(tmp_path, left_out, key):
    found = findings(tmp_path, log(leave_out=[left_out]))[key]
    assert found["tone"] == "neutral"
    assert found["value"].startswith("Not enough data")


def test_a_battery_without_limits_is_not_called_good(tmp_path):
    found = findings(tmp_path, log(params={"BATT_LOW_VOLT": 0, "BATT_CRT_VOLT": 0}))["battery0"]
    assert found["tone"] == "neutral"


def test_a_log_cut_in_the_air_is_still_read(tmp_path):
    whole = log({"VIBE": between(30, 34, (0, 70, 65, 12, 0), (0, 8, 9, 12, 0))}, landed=False)
    found = findings(tmp_path, whole[:-17])
    assert found["ending"]["tone"] == "problem"
    assert found["vibration"]["tone"] == "problem"


@pytest.mark.parametrize(
    "extra",
    [[("ARM", 5, 1), ("ARM", 61, 0)], [("MSG", 5, 0, 0, "Arming motors"), ("MSG", 61, 0, 0, "Disarming motors")], []],
)
def test_a_dropped_arming_event_does_not_hide_the_flight(tmp_path, extra):
    data = log({"VIBE": between(30, 34, (0, 70, 65, 12, 0), (0, 8, 9, 12, 0))}, extra=extra)
    lost = data.replace(message("EV", 5, 10), b"").replace(message("EV", 61, 11), b"")
    found = findings(tmp_path, lost)
    assert found["vibration"]["at"] == (25 if extra else 20)
    assert "ending" not in found


def test_a_link_that_is_too_slow_is_not_called_good(tmp_path):
    slow = findings(tmp_path, log(leave_out=("VIBE",), extra=[("DMS", 60, 5000)]))
    assert slow["gaps"]["tone"] == "attention"
    assert "921600" in slow["gaps"]["then"]
    assert slow["vibration"]["then"] == "The link was too slow for it."
    fine = findings(tmp_path, log(extra=[("DMS", 60, 2)]))
    assert fine["gaps"]["tone"] == "ok"


def test_missing_blocks_do_not_stop_the_report(tmp_path):
    whole = bytearray(log().ljust(200))
    whole[20000:20600] = bytes(600)
    found = findings(tmp_path, bytes(whole), {"missing": 3, "blocks": 200})
    assert found["gaps"]["tone"] == "attention"
    assert "3 of 200" in found["gaps"]["value"]
    assert found["vibration"]["tone"] == "ok"


@pytest.mark.parametrize(
    ("data", "says"),
    [
        (b"", "empty"),
        (b"\0" * 5000, "no readable messages"),
        (b"hello" * 50, "no readable messages"),
        (formats()[:100], "no readable messages"),
        (formats() + message("VIBE", 1, 0, 1, 1, 1, 0), "never armed"),
    ],
)
def test_an_empty_or_broken_log_says_so(tmp_path, data, says):
    assert says in findings(tmp_path, data)["error"]
