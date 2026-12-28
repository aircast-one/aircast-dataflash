import http.client
import json
import socket
import threading
from dataclasses import replace
from types import SimpleNamespace

import aircast
import pytest
from dataflash import log
from download import Downloads
from fakes import Clock, FakeLink, library
from recorder import Recorder
from reports import Reports
from server import serve
from service import Service
from settings import Settings


@pytest.fixture
def device(tmp_path, monkeypatch, tmp_path_factory):
    clock = Clock()
    link = FakeLink(clock)
    shelf = library(tmp_path / "data")
    settings = Settings(tmp_path)
    downloads = Downloads(link, shelf, stall=0.02)
    reports = Reports(shelf, lambda: True)
    recorder = Recorder(link, shelf, lambda: True, lambda: False, clock, clock)
    service = Service(link, recorder, shelf, downloads, reports, settings, clock)
    calls = []
    monkeypatch.setattr(aircast, "call", lambda *args: calls.append(args) or {"changes": []})
    path = tmp_path_factory.mktemp("s") / "a"
    threading.Thread(target=serve, args=(service.routes(), path), daemon=True).start()
    service.tick()
    return SimpleNamespace(
        service=service, link=link, clock=clock, path=path, calls=calls, shelf=shelf, reports=reports, recorder=recorder
    )


def ask(device, method, path, body=None):
    link = http.client.HTTPConnection("x", timeout=5)
    link.sock = socket.socket(socket.AF_UNIX)
    while link.sock.connect_ex(str(device.path)):
        pass
    link.request(method, path, None if body is None else json.dumps(body))
    answer = link.getresponse()
    data = answer.read()
    return answer.status, json.loads(data) if answer.headers["Content-Type"] == "application/json" else data


def add(device, data):
    part = device.shelf.folder / "x.part"
    part.write_bytes(data)
    return device.shelf.add(part, "flight-1", {"began": 1_700_000_000, "from": "stream"})


def test_a_flight_is_explained_on_one_page_and_can_be_downloaded(device):
    path = add(device, log({"VIBE": lambda t: (0, 70, 65, 12, 0)}))
    device.reports.make(path)
    status, menu = ask(device, "GET", "/page/menu")
    flight = next(block for section in menu["sections"] for block in section["blocks"] if block["type"] == "folded")
    assert status == 200
    assert flight["badge"] == {"text": "1 problem", "tone": "problem"}
    assert "balance the propellers" in next(b["text"] for b in flight["blocks"] if b.get("title") == "Vibration")
    assert ask(device, "GET", "/logs/flight-1.bin") == (200, path.read_bytes())
    assert ask(device, "DELETE", "/logs/flight-1")[0] == 200
    assert ask(device, "GET", "/logs/flight-1.bin")[0] == 404


@pytest.mark.parametrize(
    "path", ["/logs/..%2Fsettings.bin", "/logs/../settings.json", "/logs/recording.bin", "/nothing"]
)
def test_only_finished_logs_can_be_read(device, path):
    (device.shelf.folder / "recording.bin").write_bytes(b"x")
    assert ask(device, "GET", path)[0] == 404


def test_settings_change_only_by_a_button_through_fc_tools_while_disarmed(device):
    device.link.params["LOG_BACKEND_TYPE"] = 1.0
    ask(device, "GET", "/page")
    device.service.tick()
    assert device.calls == []
    assert ask(device, "PUT", "/fixes/stream", {})[0] == 200
    method, path, body, _ = device.calls[0]
    assert (method, path) == ("PUT", "extensions/@aircast/fc-tools/params")
    assert body["params"] == {"LOG_BACKEND_TYPE": 3, "LOG_MAV_BUFSIZE": 50}
    device.link.vehicle = replace(device.link.vehicle, armed=True)
    assert ask(device, "PUT", "/fixes/stream", {})[0] == 409
    assert len(device.calls) == 1


def test_two_buttons_in_a_row_keep_the_card_logging(device):
    device.link.params["LOG_BACKEND_TYPE"] = 0.0
    assert ask(device, "PUT", "/fixes/logging", {})[0] == 200
    assert ask(device, "PUT", "/fixes/stream", {})[0] == 200
    assert device.calls[-1][2]["params"]["LOG_BACKEND_TYPE"] == 3


def test_without_fc_tools_it_says_what_to_install(device, monkeypatch):
    def absent(*args):
        raise aircast.Refused(503, "the @aircast/fc-tools extension is not running")

    monkeypatch.setattr(aircast, "call", absent)
    status, answer = ask(device, "PUT", "/fixes/unstream", {})
    assert status == 409
    assert "Flight controller tools" in answer["error"]


def test_what_fc_tools_refuses_is_passed_on(device, monkeypatch):
    def silent(*args):
        raise aircast.Refused(503, "the flight controller does not answer")

    monkeypatch.setattr(aircast, "call", silent)
    assert ask(device, "PUT", "/fixes/unstream", {}) == (503, {"error": "the flight controller does not answer"})


def test_the_warning_is_on_the_flight_page_and_spoken_once_a_minute(device):
    device.link.params["LOG_BACKEND_TYPE"] = 0.0
    device.link.running = 0
    device.service.tick()
    device.service.tick()
    [row] = ask(device, "GET", "/page/flight")[1]["sections"][0]["blocks"]
    assert (row["title"], row["text"]) == ("Flight log", "Off")
    assert device.link.spoken == ["Flight logging is off"]
    device.clock.time += 61
    device.link.vehicle = replace(device.link.vehicle, heard=device.clock())
    device.service.tick()
    assert len(device.link.spoken) == 2


def test_a_failed_card_is_remembered_until_a_restart(device):
    def row():
        device.clock.time += 20
        device.link.vehicle = replace(device.link.vehicle, heard=device.clock())
        device.service.tick()
        return [block["text"] for block in ask(device, "GET", "/page/flight")[1]["sections"][0]["blocks"]]

    device.link.vehicle = replace(device.link.vehicle, healthy=False)
    assert row() == ["Can't be saved"]
    device.link.vehicle = replace(device.link.vehicle, healthy=True)
    assert row() == ["Can't be saved"]
    device.link.restarted = device.clock() + 1
    assert row() == []


def test_nothing_is_said_in_the_air(device):
    device.link.params["LOG_BACKEND_TYPE"] = 0.0
    device.link.vehicle = replace(device.link.vehicle, armed=True)
    device.service.tick()
    assert device.link.spoken == []


def test_the_space_is_checked_and_kept(device, tmp_path):
    assert ask(device, "PUT", "/settings", {"space": "5000"})[0] == 200
    assert Settings(tmp_path).space == 5000
    status, answer = ask(device, "PUT", "/settings", {"space": "7"})
    assert (status, answer["field"]) == (422, "space")


def test_a_broken_log_is_reported_not_retried_forever(device):
    path = add(device, b"")
    device.reports.make(path)
    assert device.reports.waiting() is None
    assert "empty" in device.reports.of(path)["error"]


def buttons(menu):
    return [
        block["form"]["path"]
        for section in menu["sections"]
        if section["title"] in ("Before takeoff", "Recording")
        for block in section["blocks"]
        if block["type"] == "form"
    ]


def test_the_main_page_offers_recording_until_it_is_on(device):
    device.link.params["LOG_BACKEND_TYPE"] = 1.0
    device.link.running = 1
    menu = ask(device, "GET", "/page/menu")[1]
    assert menu["sections"][0]["title"] == "Recording"
    assert menu["sections"][0]["blocks"][0]["badge"]["text"] == "Off"
    assert buttons(menu) == ["/fixes/stream"]
    assert ask(device, "PUT", "/fixes/stream", {})[0] == 200
    menu = ask(device, "GET", "/page/menu")[1]
    assert "Recording" not in [section["title"] for section in menu["sections"]]
    assert "Restart the flight controller" in menu["sections"][0]["blocks"][0]["text"]


def test_with_logging_off_nothing_claims_the_card_has_the_flights(device):
    device.link.params["LOG_BACKEND_TYPE"] = 0.0
    device.link.running = 0
    menu = ask(device, "GET", "/page/menu")[1]
    assert buttons(menu) == ["/fixes/logging", "/fixes/stream"]
    assert "saved only on the flight controller" not in json.dumps(menu)


@pytest.mark.parametrize("path", ["/page", "/page/menu"])
def test_a_log_that_never_arrives_can_be_turned_off_beside_the_warning(device, path):
    device.link.params["LOG_BACKEND_TYPE"] = 2.0
    device.link.running = 2
    device.clock.time += 20
    device.link.vehicle = replace(device.link.vehicle, heard=device.clock(), healthy=False)
    page = ask(device, "GET", path)[1]
    [alert, form] = page["sections"][0]["blocks"]
    assert "isn't reaching this computer" in alert["text"]
    assert form["form"]["path"] == "/fixes/unstream"
    assert buttons(page) == ["/fixes/unstream"]


def test_a_full_computer_is_fixed_beside_the_warning(device):
    device.link.params["LOG_BACKEND_TYPE"] = 3.0
    device.link.running = 3
    device.recorder.disk.full = True
    assert buttons(ask(device, "GET", "/page/menu")[1]) == ["/settings"]
    device.shelf.free = lambda path: 0
    assert ask(device, "PUT", "/settings", {"space": "5000"})[0] == 200
    assert buttons(ask(device, "GET", "/page/menu")[1]) == ["/settings"]
    device.shelf.free = lambda path: 10**12
    assert ask(device, "PUT", "/settings", {"space": "5000"})[0] == 200
    assert buttons(ask(device, "GET", "/page/menu")[1]) == []


PINS = {"kind": "pins", "baud": 115200}


def recording(page):
    [section] = [section for section in page["sections"] if section["title"] == "Recording"]
    return section["blocks"]


@pytest.mark.parametrize(
    ("wire", "says", "asks"),
    [
        (PINS, "runs at 115200 baud, too slow", "parts of each log will be lost"),
        ({"kind": "pins", "baud": 921600}, "fast enough: 921600 baud", "stopped. Turn it on?"),
        ({"kind": "usb"}, "fast enough: USB", "stopped. Turn it on?"),
        (None, "the log is lost.", "needs 460800 baud or more"),
    ],
)
def test_recording_is_offered_with_the_speed_of_this_link(device, wire, says, asks):
    device.link.params["LOG_BACKEND_TYPE"] = 1.0
    device.link.running = 1
    device.service.wire = wire
    [row, form] = recording(ask(device, "GET", "/page/menu")[1])
    assert says in row["text"]
    assert asks in form["form"]["confirm"]
    assert ask(device, "GET", "/page/flight")[1]["sections"][0]["blocks"] == []


def test_recording_over_a_slow_link_is_warned_about_once(device):
    device.service.wire = PINS
    [row] = ask(device, "GET", "/page/flight")[1]["sections"][0]["blocks"]
    assert (row["text"], row["tone"]) == ("Link too slow", "attention")
    page = ask(device, "GET", "/page")[1]
    assert json.dumps(page).count("115200 baud") == 1
    assert device.link.spoken == []
    device.service.wire = {"kind": "usb"}
    assert ask(device, "GET", "/page/flight")[1]["sections"][0]["blocks"] == []


def test_an_aircast_that_does_not_answer_leaves_the_speed_unknown(monkeypatch):
    def silent(*args):
        raise aircast.Refused(503, "Aircast doesn't answer")

    monkeypatch.setattr(aircast, "call", silent)
    assert aircast.wire() is None


def test_the_download_comes_before_the_passed_checks(device):
    path = add(device, log({"VIBE": lambda t: (0, 70, 65, 12, 0)}))
    device.reports.make(path)
    menu = ask(device, "GET", "/page/menu")[1]
    flight = next(block for section in menu["sections"] for block in section["blocks"] if block["type"] == "folded")
    kinds = [block["type"] for block in flight["blocks"]]
    [passed] = next(block["items"] for block in flight["blocks"] if block["type"] == "list")
    assert kinds.index("links") < kinds.index("list")
    assert passed["title"] == f"{len(passed['lines'])} checks passed"
    assert any(line.startswith("Accelerometer clipping: ") for line in passed["lines"])
    shown = [block["badge"] for block in flight["blocks"] if block["type"] == "row"]
    assert shown[0]["text"].startswith("Problem at ")
    assert "ok" not in {badge["tone"] for badge in shown}
