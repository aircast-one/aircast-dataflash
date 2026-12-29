#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
docker run --rm --platform linux/arm64 -v "$PWD/dist:/dist:ro" debian:trixie-slim sh -euc '
  apt-get update -qq && apt-get install -qq -y --no-install-recommends python3 >/dev/null
  mkdir /state && cp -r /dist /x && cp -r /x/arm64/. /x && cd /x
  STATE_DIRECTORY=/state RUNTIME_DIRECTORY=/run sh start.sh 2>/dev/null &
  python3 - <<PY
import http.client, json, socket, time
def status():
    link = http.client.HTTPConnection("x")
    link.sock = socket.socket(socket.AF_UNIX)
    try:
        link.sock.connect("/run/api.sock")
        link.request("GET", "/page/menu")
        return json.load(link.getresponse())
    except OSError:
        time.sleep(0.5)
answer = next(filter(None, (status() for _ in range(40))))
assert answer["status"]["text"] == "No flight controller", answer
print("the package starts and shows its page")
PY'
