import os
import threading
from pathlib import Path

from download import Downloads
from library import Library
from link import BLOCK, Link, mavlink
from recorder import Recorder
from reports import Reports
from server import serve
from service import PRIVATE, Service
from settings import Settings


def forever(work):
    def run():
        try:
            work()
        finally:
            os._exit(1)

    threading.Thread(target=run, daemon=True).start()


def main():
    folder = Path(os.environ.get("STATE_DIRECTORY", "."))
    link, settings = Link(), Settings(folder)
    library = Library(folder / "data", settings.cap)
    downloads = Downloads(link, library)
    reports = Reports(library, lambda: not (link.live() and link.live().armed))
    recorder = Recorder(link, library, lambda: service.streams(), PRIVATE.exists)
    service = Service(link, recorder, library, downloads, reports, settings)
    link.listeners = {
        BLOCK: recorder.block,
        mavlink.MAVLINK_MSG_ID_LOG_ENTRY: downloads.entry,
        mavlink.MAVLINK_MSG_ID_LOG_DATA: downloads.entry,
    }
    link.tick = service.tick
    for work in (recorder.disk.run, link.run, reports.run, service.watch_logs, service.watch_wire):
        forever(work)
    socket = Path(os.environ.get("RUNTIME_DIRECTORY", ".")) / "api.sock"
    print(f"dataflash listens on {socket}", flush=True)
    serve(service.routes(), socket)


if __name__ == "__main__":
    main()
