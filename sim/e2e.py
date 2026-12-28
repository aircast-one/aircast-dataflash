import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from pilot import Pilot, mavutil

HERE = Path(__file__).parent
OUT = HERE / "out"
DEVICE = "http://127.0.0.1:28180/api/v1/extensions/@aircast/dataflash"
QUIET = {"ok", "neutral"}


def run(*command, check=True):
    return subprocess.run(command, check=check, capture_output=True, text=True).stdout.strip()


def lane(params=(), size="900m", image="dflog-stand", speed=3):
    text = "".join(f"{name} {value}\\n" for name, value in params)
    subprocess.run(
        [HERE / "lane.sh", image, text],
        check=True,
        env={**os.environ, "SD_SIZE": size, "SPEED": str(speed)},
        stdout=subprocess.DEVNULL,
    )


def ask(method, path, body=None):
    request = urllib.request.Request(
        f"{DEVICE}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=150) as answer:
            data = answer.read()
            return json.loads(data) if "json" in answer.headers["Content-Type"] else data
    except urllib.error.HTTPError as error:
        raise AssertionError(f"{method} {path}: {error.code} {error.read()}") from error


def until(found, seconds, what):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = found()
        if value:
            return value
        time.sleep(1)
    raise TimeoutError(what)


def blocks(page="/page/menu"):
    return [block for section in ask("GET", page)["sections"] for block in section["blocks"]]


def warnings():
    return [block["text"] for block in blocks("/page/flight")]


def flights():
    return [block for block in blocks() if block["type"] == "folded"]


def checked(count=1):
    def ready():
        found = flights()
        waiting = [flight for flight in found if flight["badge"]["tone"] == "idle"]
        return found if len(found) >= count and not waiting else None

    return until(ready, 90, "no checked flight")


def findings(flight):
    lists = [item for block in flight["blocks"] if block["type"] == "list" for item in block["items"]]
    passed = [line.split(": ", 1) for item in lists for line in item["lines"]]
    return {
        **{block["title"]: block for block in flight["blocks"] if block["type"] == "row"},
        **{title: {"title": title, "text": text, "badge": {"text": "Good", "tone": "ok"}} for title, text in passed},
    }


def saved():
    return json.loads(
        run("docker", "exec", "dflog-stand", "sh", "-c", "cat /var/lib/aircast-dataflash/data/flight-*.json")
    )


def ticks():
    script = (
        "for unit in aircast-dataflash aircastd; do "
        "cut -d' ' -f14,15 /proc/$(systemctl show -P MainPID $unit)/stat; done"
    )
    return [
        sum(map(int, line.split())) for line in run("docker", "exec", "dflog-stand", "sh", "-c", script).splitlines()
    ]


def measured(pilot, seconds, **flying):
    pilot.bytes.clear()
    before, start = ticks(), time.monotonic()
    pilot.fly(seconds, **flying)
    took = time.monotonic() - start
    used = [round((after - was) / took, 1) for was, after in zip(before, ticks(), strict=True)]
    log = sum(count for kind, count in pilot.bytes.items() if kind.startswith("REMOTE_LOG") or kind == "LOG_DATA")
    print(f"CPU: extension {used[0]}%, aircastd {used[1]}% of one core")
    print(f"ground link: {sum(pilot.bytes.values()) / took:.0f} B/s, of it log data {log / took:.0f} B/s")


def normal():
    lane(speed=1)
    pilot = Pilot()
    pilot.takeoff()
    folder = "/var/lib/aircast-dataflash/data"
    measured(pilot, 30)
    size = int(run("docker", "exec", "dflog-stand", "stat", "-c", "%s", f"{folder}/recording.part"))
    print(f"on this computer before landing: {size} bytes")
    assert size > 500_000
    pilot.land()
    flight = checked()[0]
    about = saved()
    print(f"blocks {about['blocks']}, missing {about['missing']}; {flight['title']}")
    show(flight)
    assert about["missing"] == 0
    assert flight["badge"]["tone"] == "ok", flight["badge"]
    copied(pilot)


def show(flight):
    print(flight["badge"]["text"], *(block["text"] for block in flight["blocks"] if block["type"] == "text"))
    for title, block in findings(flight).items():
        print(f"  {block['badge']['text']:18} {title}: {block['text']}")


def copied(pilot):
    ask("POST", "/autopilot/list", {})
    item = next(block for block in blocks() if block["type"] == "list")["items"][-1]
    number = int(re.search(r"\d+", item["title"])[0])
    start = time.monotonic()
    pilot.bytes.clear()
    ask("POST", f"/autopilot/logs/{number}", {})
    until(lambda: len(flights()) > 1 or pilot.pump(1), 200, "log not copied")
    took = time.monotonic() - start
    name = next(b["key"] for b in flights() if b["key"].startswith("fc-"))
    data = ask("GET", f"/logs/{name}.bin")
    source = OUT / "source.bin"
    run("docker", "exec", "dflog-sitl", "sh", "-c", f"cp /sd/logs/{number:08d}.BIN /root/source.bin")
    run("docker", "cp", "dflog-sitl:/root/source.bin", str(source))
    assert data == source.read_bytes()
    print(f"copied log {number}: {len(data)} bytes in {took:.0f} s, the same as on the flight controller")
    print(f"log data on the ground link during the copy: {pilot.bytes.get('LOG_DATA', 0)} bytes")


def killed():
    lane()
    pilot = Pilot()
    pilot.takeoff()
    pilot.fly(15)
    run("docker", "kill", "dflog-sitl")
    flight = checked()[0]
    show(flight)
    about = saved()
    print(f"blocks {about['blocks']}, missing {about['missing']}, ended: {about['ended']}")
    assert "The log stops in the air" in findings(flight)


def faulty(title, *params, crashes=False):
    lane()
    pilot = Pilot()
    pilot.takeoff()
    for name, value in params:
        pilot.set(name, value)
    pilot.fly(20)
    if crashes:
        run("docker", "kill", "dflog-sitl")
    else:
        pilot.land()
    flight = checked()[0]
    show(flight)
    found = {name for name, block in findings(flight).items() if block["badge"]["tone"] not in QUIET}
    print(f"found: {sorted(found)}")
    assert title in found


def vibration():
    faulty(
        "Vibration",
        ("SIM_VIB_FREQ_X", 180),
        ("SIM_VIB_FREQ_Y", 180),
        ("SIM_VIB_FREQ_Z", 180),
        ("SIM_ACC1_RND", 80),
        ("SIM_ACC2_RND", 80),
    )


def motor():
    faulty("Motor power", ("SIM_ENGINE_FAIL", 15), ("SIM_ENGINE_MUL", 0.62), crashes=True)


def magnet():
    faulty("Compass interference", ("SIM_MAG_MOT_X", 12), ("SIM_MAG_MOT_Z", 12))


def full():
    lane(size="12m")
    pilot = Pilot()
    pilot.takeoff()
    end = time.monotonic() + 90
    while "Can't be saved" not in warnings() and time.monotonic() < end:
        pilot.fly(4)
    print("in the air:", warnings())
    pilot.texts.clear()
    pilot.land()
    until(
        lambda: pilot.pump(1) or any("can't be saved" in text for text in pilot.texts), 30, f"not said: {pilot.texts}"
    )
    print("on the ground:", warnings(), [text for text in pilot.texts if "log" in text.lower()])
    pilot.pump(20)
    assert warnings() == ["Can't be saved"], warnings()


def press(fix):
    def pressed():
        try:
            return ask("PUT", f"/fixes/{fix}", {}) == {}
        except AssertionError as error:
            print(f"pressing again: {error}")
            return False

    until(pressed, 60, f"{fix} not changed")


def off():
    lane([("LOG_BACKEND_TYPE", 0)], speed=1)
    pilot = Pilot()
    until(lambda: pilot.pump(1) or "Off" in warnings(), 30, "no warning")
    until(lambda: pilot.pump(1) or "Flight logging is off" in pilot.texts, 15, "not said")
    print("warned:", warnings())
    press("logging")
    press("stream")
    pilot.until(lambda: pilot.read("LOG_BACKEND_TYPE") == 3, 10, "logging to the card is not on")
    until(lambda: pilot.pump(1) or warnings() == ["Restart needed"], 40, f"{warnings()}")
    print("before the restart:", warnings())
    pilot.command(mavutil.mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, 1)
    until(
        lambda: pilot.pump(1) or (warnings() == [] and "Ready to record" in ask("GET", "/page")["status"]["text"]),
        60,
        f"{warnings()}",
    )
    print("after the restart:", ask("GET", "/page")["status"]["text"])
    pilot.texts.clear()
    pilot.pump(25)
    assert warnings() == [], warnings()
    assert not [text for text in pilot.texts if "log" in text.lower()], pilot.texts
    print("quiet while it waits on the ground")


def slow(baud):
    lane([("SIM_BAUDLIMIT_EN", 1), ("SERIAL0_BAUD", baud)], speed=1)
    pilot = Pilot()
    pilot.takeoff()
    pilot.fly(25)
    pilot.land()
    flight = checked()[0]
    about = saved()
    gaps = findings(flight).get("Gaps in this log", {}).get("text", "no gaps")
    print(f"{baud * 1000} baud: {about['blocks']} blocks, missing {about['missing']}. {gaps}")
    show(flight)


SCENES = {scene.__name__: scene for scene in (normal, killed, vibration, motor, magnet, full, off)}
SCENES |= {f"slow{baud}": lambda baud=baud: slow(baud) for baud in (115, 230, 460, 921)}


def keep(name):
    folder = OUT / "logs" / name
    folder.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(
        ["docker", "exec", "dflog-stand", "tar", "c", "-C", "/var/lib/aircast-dataflash/data", "."],
        check=False,
        capture_output=True,
    ).stdout
    subprocess.run(["tar", "x", "-C", folder], input=archive, check=False)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    OUT.mkdir(exist_ok=True)
    for name in sys.argv[1:]:
        print(f"== {name}", flush=True)
        try:
            SCENES[name]()
        finally:
            keep(name)
        print(f"{name}: passed", flush=True)
