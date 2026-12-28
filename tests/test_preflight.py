from dataclasses import replace

import pytest
from preflight import State, fixes, warnings

GOOD = State(
    connected=True,
    healthy=True,
    params={"LOG_BACKEND_TYPE": 3.0, "LOG_BITMASK": 180222.0},
    running=3,
    streaming=True,
    newest_size=1000,
)


def params(**changes):
    return {**GOOD.params, **changes}


def test_a_drone_that_logs_has_no_warnings():
    assert warnings(GOOD) == []
    assert warnings(replace(GOOD, params=params(LOG_BACKEND_TYPE=1.0), running=1, streaming=False, waited=100)) == []


@pytest.mark.parametrize(
    ("change", "key", "fix"),
    [
        ({"params": params(LOG_BACKEND_TYPE=0.0), "running": 0}, "off", "logging"),
        ({"params": params(LOG_BACKEND_TYPE=1.0)}, "restart", ""),
        ({"running": 1, "streaming": False, "waited": 100}, "restart", ""),
        ({"params": params(LOG_BITMASK=0.0)}, "bitmask", "messages"),
        ({"healthy": False}, "storage", ""),
        ({"streaming": False, "waited": 20, "healthy": False}, "storage", ""),
        ({"streaming": False, "waited": 20, "armed": True}, "stream", "unstream"),
        (
            {
                "streaming": False,
                "waited": 20,
                "healthy": False,
                "running": 2,
                "params": params(LOG_BACKEND_TYPE=2.0),
            },
            "stream",
            "unstream",
        ),
        ({"newest_size": 0}, "empty", ""),
        ({"disk_full": True}, "disk", ""),
        ({"private": True}, "private", ""),
    ],
)
def test_each_trouble_gives_one_warning(change, key, fix):
    assert [(warning.key, warning.fix) for warning in warnings(replace(GOOD, **change))] == [(key, fix)]


def test_a_stream_gets_time_to_start():
    assert warnings(replace(GOOD, streaming=False, waited=10, armed=True)) == []
    assert warnings(replace(GOOD, streaming=False, waited=10, healthy=False)) == []


def test_silence_before_arming_is_normal():
    waiting = replace(GOOD, streaming=False, waited=1000)
    assert warnings(waiting) == []
    assert waiting.ready
    assert not replace(waiting, armed=True).ready
    assert not replace(waiting, healthy=False).ready
    assert not replace(waiting, running=1).ready


def test_nothing_is_said_before_the_settings_are_known():
    assert warnings(replace(GOOD, params={}, healthy=False)) == []
    assert warnings(replace(GOOD, connected=False)) == []


def test_every_spoken_warning_fits_a_status_text():
    states = [
        {"params": params(LOG_BACKEND_TYPE=0.0, LOG_BITMASK=0.0), "running": 0},
        {"healthy": False},
        {"streaming": False, "waited": 20, "armed": True},
    ]
    assert all(0 < len(w.spoken) <= 50 for change in states for w in warnings(replace(GOOD, **change)))


def test_recording_here_keeps_the_card_in_use_and_can_be_undone():
    sd = replace(GOOD, params=params(LOG_BACKEND_TYPE=1.0))
    assert fixes(sd)["stream"] == {"LOG_BACKEND_TYPE": 3, "LOG_MAV_BUFSIZE": 50}
    assert fixes(GOOD)["unstream"] == {"LOG_BACKEND_TYPE": 1}
