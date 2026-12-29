#!/bin/sh
set -eu
image=${1:-dflog-stand}
params=${2:-}
here=$(cd "$(dirname "$0")" && pwd)
docker rm -f dflog-sitl dflog-stand >/dev/null 2>&1 || true
docker network create dflog >/dev/null 2>&1 || true
page=http://127.0.0.1:28180/api/v1/extensions/@sim/dataflash
mkdir -p "$here/out"
printf 'LOG_BACKEND_TYPE 3\nLOG_MAV_BUFSIZE 50\nFS_GCS_ENABLE 0\nFS_THR_ENABLE 0\n%b' "$params" >"$here/out/extra.parm"
docker run -d --name dflog-sitl --network dflog --network-alias sitl --tmpfs /sd:size=${SD_SIZE:-900m} \
  -v "$here/out/extra.parm:/extra.parm:ro" --workdir /sd --entrypoint /usr/local/bin/arducopter ghcr.io/aircast-one/aircast-sitl:latest \
  -I0 -s${SPEED:-1} --model quad --serial0 tcp:0 --defaults /usr/local/share/ardupilot/default_params/copter.parm,/extra.parm >/dev/null
docker run -d --name dflog-stand --network dflog --privileged --cpus 4 -p 28180:80 -p 24650:14550/udp "$image" >/dev/null
until curl -sf http://127.0.0.1:28180/api/v1/vehicle | grep -q '"live":true'; do sleep 0.5; done
rm -rf "$here/out/package" && cp -R "$here/../dist" "$here/out/package"
python3 - "$here/out/package/extension.json" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
manifest = json.loads(path.read_text())
path.write_text(json.dumps({key: value for key, value in manifest.items() if key != "dependencies"} | {"id": "@sim/dataflash", "author": "Simulator"}))
PY
(cd "$here/out/package" && go run github.com/aircast-one/aircast-cli/cmd/aircast-cli@v0.1.1-0.20261228194339-46d1c960bc27 run 127.0.0.1:28180)
until curl -sf "$page/page" | grep -q '"status"'; do sleep 0.5; done
