# Autopilot logs

An Aircast extension that saves every ArduPilot flight log on the companion computer while you fly, copies logs from the flight controller, warns before takeoff when no log would be saved, and explains the flight after landing.

![The report of a simulated flight: the vibration is too high, everything else is good](docs/report.png)

[Aircast](https://aircast.one/?utm_source=github&utm_medium=readme&utm_campaign=aircast-dataflash) sends live drone video and telemetry over 4G or Starlink from a Raspberry Pi. The software is free: flash one SD card and fly.

**[Get the free setup guide →](https://aircast.one/docs/start/what-you-need?utm_source=github&utm_medium=readme&utm_campaign=aircast-dataflash)**

Want to try it on a real drone? **[Get free help setting it up →](https://aircast.one/contact?extension=%40aircast%2Fdataflash&utm_source=github&utm_medium=readme&utm_campaign=aircast-dataflash#message-form)** In return, tell me what worked and what didn't.

**It runs on a Raspberry Pi 4 with a real flight controller over USB, in simulated flights (ArduPilot Copter 4.7.2). It has not run over a real serial cable or on a real drone.** See [What was tested](#what-was-tested).

It never arms, changes the flight mode or moves the drone. It changes a parameter only when you press the button that says so, while the drone is disarmed, and through the Flight controller tools extension, which saves a backup first.

## What it does

| | |
| --- | --- |
| **Saves in flight** | ArduPilot sends its log over MAVLink as it writes it (`LOG_BACKEND_TYPE` bit 2). The file on this computer survives a burnt SD card, and a flight controller that loses power. |
| **Copies logs** | Lists the logs on the flight controller while the drone is disarmed and copies the ones you choose. Every saved log downloads as `.bin`. |
| **Warns before takeoff** | On the Flight page and as a message in the ground station: logging is off, `LOG_BITMASK` is 0, a changed setting still needs a restart, the card is full or broken, the newest log is empty, or the log doesn't reach this computer. |
| **Explains** | Fixed checks, no AI. Each finding shows what was measured, when, and what to check next. When the log lacks the messages for a check, it says "Not enough data". |

## Set up

1. Install this extension. Flight controller tools comes with it.
2. Open it and press **Record on this computer**. This sets `LOG_BACKEND_TYPE` to also stream, and `LOG_MAV_BUFSIZE` to 50. Logging to the SD card stays on.
3. Restart the flight controller. The page says **Ready to record**.

### Before you fly

- **ArduPilot refuses to arm when the stream is on and nobody receives it** ("Logging failed"). If this computer is off or the extension is stopped, the drone will not arm. Press **Stop recording here** before you uninstall. A drone that is already flying keeps flying.
- **The link must be fast enough.** The log takes about 28 kB/s on top of telemetry. See the table below. A slow serial link loses parts of the log, and the report says how many. It needs 460800 baud or more, or USB. Aircast uses 115200 on serial pins unless you change it. The page shows the speed your link runs at, and warns when it is too slow.

### The copy saved in flight has less detail

ArduPilot sends the fast messages at most 10 times a second each (`LOG_MAV_RATEMAX`, 10 by default). That is enough for the report. In one flight all events and messages arrived, and the motion sensors came in 17 times a second here and 50 times on the flight controller's card. For close work on vibration or tuning, copy the log from the flight controller.

## Space

- Logs use up to 2 GB. You can choose 1, 2, 5, 10 or 20 GB.
- The oldest logs go first. The newest 3 always stay.
- 500 MB of the card is never used.
- When there is no room, the flight controller still gets its answers, so a full card here never stops the drone from arming. The page warns that the flight isn't recorded.
- In no-trace mode nothing is saved.

## Traffic

Log data stays between the flight controller and this computer. This needs an `aircastd` that sends log messages only to the program that asked for them. With older drone software every log block also goes to every connected ground station and the cloud.

It reads MAVLink from the UDP connection on the Telemetry page that waits for a ground station, port 14550 unless you changed it. Without one, the page asks you to add it. It runs in Aircast's sandbox and can't reach the network.

## The checks

A value has to stay over its limit for 1 second to count. This second is our choice, except where the source gives its own time. Only the time in the air counts.

| Check | Limit | Source |
| --- | --- | --- |
| Vibration | over 30 m/s²: check, over 60 m/s²: problem | [Measuring vibration](https://ardupilot.org/copter/docs/common-measuring-vibration.html) gives 30 as the highest acceptable value. 60 is our choice |
| Which axis | X and Y: propellers and motors. X or Y: mounting. Z: propeller track or motor play | same page |
| Clipping | 0 is good, under 100: check, 100 or more: problem | same page: "low numbers (<100) are likely ok" |
| Battery | under `BATT_LOW_VOLT` or `BATT_CRT_VOLT` for `BATT_LOW_TIMER` seconds, or under `MOT_BAT_VOLT_MIN` | `AP_BattMonitor_Params.cpp`, `AP_MotorsMulticopter.cpp` |
| Flight controller power | changes by more than 0.15 V | [Diagnosing problems using logs](https://ardupilot.org/copter/docs/common-diagnosing-problems-using-logs.html) |
| Compass interference | the field changes by 30%: check, 60%: problem, compared with the field before takeoff | same page |
| Compass field | outside 185 to 875 mGauss | `AP_Arming.cpp` |
| Position estimate | the two-out-of-three rule of `ekf_check.cpp` with `FS_EKF_THRESH` (0.8 when it is off) for 1 second: problem. One value over it: check | `ArduCopter/ekf_check.cpp` |
| Motor power | throttle over 90%, or a motor at `MOT_SPIN_MAX`, for 1 second | `ArduCopter/crash_check.cpp`, `AP_MotorsMulticopter.cpp` |
| Motor balance | "Yaw Imbalance" or "Potential Thrust Loss" from ArduPilot, or the yaw I term over 75% of `ATC_RAT_YAW_IMAX` | `ArduCopter/crash_check.cpp` |
| Failsafes and errors | every `ERR` message that isn't "resolved" | [ERR table](https://ardupilot.org/copter/docs/common-downloading-and-analyzing-data-logs-in-mission-planner.html), `AP_Logger.h` |
| Log stops in the air | armed, no landing and no disarming at the end | |

The motor and position checks follow ArduCopter. On planes and rovers the motor checks say so and stay out.

## What was tested

### On a Raspberry Pi

Version 0.1.1 from the store on a Raspberry Pi 4, with a CUAV X7 over USB. The flight controller ran ArduPilot Copter 4.7.2 built for [simulation on hardware](https://ardupilot.org/dev/docs/sim-on-hardware.html): the real board, a simulated flight, no motors.

| Test | Result |
| --- | --- |
| Turn recording on with the button, restart, fly 77 seconds, land | Saved while flying. 0 of 11,356 parts missing. The report found nothing wrong |
| The same flight against the flight controller's own log | The same events at the same times. Fast messages are fewer, as [above](#the-copy-saved-in-flight-has-less-detail) |
| Time until the saved flight is ready | About 10 seconds after landing |
| Copy a 4 MB log from the flight controller, twice | The same byte for byte |
| A flight controller that doesn't know the date | The flight is called "Log 1" |

### In the simulator

Everything below ran in ArduPilot Copter 4.7.2 SITL, with this extension installed in the sandbox of a real `aircastd` (1.1.0 in development), on a Mac.

| Test | Result |
| --- | --- |
| Normal flight, 1 minute in the air | Saved while flying. 0 of 14,734 parts missing. The report found nothing wrong |
| Flight controller killed in the air | The log opens and ends at the cut. 0 of 10,752 parts missing |
| Copy an 8 MB log from the flight controller | 12 s, the same byte for byte |
| Log data on the ground station link | 0 B/s, in flight and while copying |
| CPU while recording | extension 0.7%, `aircastd` 0.8% of one core |
| Memory | 35 to 40 MB, and more for a moment while it starts and while it checks a log |
| Memory card full, logging off | Warned on the page and in the ground station |
| Logging turned on with the buttons, then a restart | Ready to record, and no false warnings on the ground |
| Vibration, magnetic field, weak motors added in the simulator | Found |

How much of the log gets through a serial link (SITL's baud limit):

| Baud | Messages lost |
| --- | --- |
| 115200 (the Aircast default for serial pins) | 57% |
| 230400 | 21% |
| 460800 | 26 of 71,502 |
| 921600 | 2 of 72,221 |

When messages are lost, the report says so and suggests a faster link.

**Not tested:** a real drone, a real serial cable, losing power in flight on real hardware, planes and rovers, other ArduPilot versions.

## Develop

```bash
uv sync
uv run pytest
just package
```

`just package` needs `uv` and Go, builds `dist/` and checks it as the store does. `sim/check_package.sh` needs Docker and starts it on a plain Debian 13.

The simulator needs Docker, and `aircastd` and `aircast-fc-tools` built for linux/arm64 in `sim/stand/`. It installs `dist/` as `@sim/dataflash`, because Aircast takes `@aircast/` names only from the store:

```bash
docker build -t dflog-stand sim/stand
sim/scenes.sh normal killed off full vibration motor magnet
```

`sim/pilot.py` arms and flies the simulated drone. Nothing in `app/` can.

## Release

It goes to the Aircast store as `@aircast/dataflash`, sent the way any author sends theirs, with [aircast-cli](https://github.com/aircast-one/aircast-cli).

1. Raise `version` in `extension.json` and merge it.
2. Tag that commit `v` and the version, like `v0.1.0`. The release workflow publishes it.

The workflow needs the secret `AIRCAST_TOKEN`, made with `aircast-cli token github`.

## Licence

GPL-3.0. Logs are read with ArduPilot's own [pymavlink](https://github.com/ArduPilot/pymavlink). Its package is LGPL-3.0, but `DFReader.py` says GPL-3.0 or later, so this extension is GPL-3.0 too.
