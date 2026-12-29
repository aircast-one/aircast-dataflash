import json
import os
import urllib.error
import urllib.request

API = os.environ.get("AIRCASTD_API", "http://127.0.0.1:80")
FC_TOOLS = "extensions/@aircast/fc-tools"
WRITE_TIMEOUT = 130
ABSENT = "extension is not running"


class Refused(Exception):
    def __init__(self, status, message, field=None):
        super().__init__(message)
        self.status = status
        self.field = field


def reason(error):
    try:
        return json.loads(error.read())["error"]
    except (OSError, ValueError, KeyError, TypeError):
        return f"Aircast answered {error.code}"


def call(method, path, body=None, timeout=5):
    request = urllib.request.Request(  # noqa: S310
        f"{API}/api/v1/{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise Refused(error.code, reason(error)) from error
    except (OSError, ValueError) as error:
        raise Refused(503, f"Aircast doesn't answer: {error}") from error


def wire():
    try:
        return call("GET", "vehicle").get("wire")
    except Refused:
        return None


def endpoints():
    return call("GET", "settings/telemetry").get("endpoints") or []


def write_params(params, note):
    try:
        changes = call("PUT", f"{FC_TOOLS}/params", {"params": params, "note": note}, WRITE_TIMEOUT)["changes"]
    except Refused as error:
        if ABSENT in str(error):
            raise Refused(409, "Install Flight controller tools on the Extensions page first") from error
        raise
    failed = [f"{change['name']}: {change['error']}" for change in changes if change.get("error")]
    if failed:
        raise Refused(502, "; ".join(failed))
