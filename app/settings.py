import json
from pathlib import Path

from aircast import Refused
from library import MB

SPACES = (1000, 2000, 5000, 10000, 20000)
SPACE = 2000


class Settings:
    def __init__(self, folder):
        self.path = Path(folder) / "settings.json"
        self.space = self.load()

    def load(self):
        try:
            space = json.loads(self.path.read_text())["space"]
        except (OSError, ValueError, KeyError, TypeError):
            return SPACE
        return space if space in SPACES else SPACE

    def cap(self):
        return self.space * MB

    def keep(self, value):
        if value not in map(str, SPACES):
            raise Refused(422, "Choose a size from the list", "space")
        fresh = self.path.with_suffix(".new")
        fresh.write_text(json.dumps({"space": int(value)}))
        fresh.replace(self.path)
        self.space = int(value)
