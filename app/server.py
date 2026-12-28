import json
import os
import re
import shutil
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import ThreadingMixIn, UnixStreamServer
from urllib.parse import urlsplit

from aircast import Refused

MAX_BODY = 4096


class Server(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True

    def get_request(self):
        request, _ = super().get_request()
        return request, ("aircast", 0)


def handler(routes):
    compiled = [(method, re.compile(pattern), work) for (method, pattern), work in routes.items()]

    class Handler(BaseHTTPRequestHandler):
        timeout = 60

        def json(self, status, value):
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def file(self, path):
            with path.open("rb") as log:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(os.fstat(log.fileno()).st_size))
                self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
                self.end_headers()
                shutil.copyfileobj(log, self.wfile)

        def body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                raise ValueError("too long")
            sent = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(sent, dict):
                raise ValueError("not an object")
            return sent

        def answer(self):
            path = urlsplit(self.path).path
            match = next(
                (
                    (found, work)
                    for method, pattern, work in compiled
                    if method == self.command and (found := pattern.fullmatch(path))
                ),
                None,
            )
            if match is None:
                self.json(404, {"error": "Nothing here"})
                return
            found, work = match
            try:
                result = work(*found.groups()) if self.command == "GET" else work(self.body(), *found.groups())
            except Refused as error:
                self.json(error.status, {"error": str(error), **({"field": error.field} if error.field else {})})
            except ValueError:
                self.json(400, {"error": "Send a JSON object"})
            except OSError as error:
                self.json(507, {"error": f"This computer can't save it: {error.strerror}"})
            else:
                self.file(result) if isinstance(result, Path) else self.json(200, result)

        do_GET = do_POST = do_PUT = do_DELETE = answer

        def log_message(self, *args):
            pass

    return Handler


def serve(routes, path):
    Path(path).unlink(missing_ok=True)
    Server(str(path), handler(routes)).serve_forever()
