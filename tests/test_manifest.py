import json
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_the_package_carries_the_manifest_on_one_line():
    manifest = json.loads((ROOT / "debian/aircast-dataflash.json").read_text())
    line = json.dumps(manifest, separators=(",", ":"), ensure_ascii=False).replace("'", "''")
    assert f"Aircast-Manifest: '{line}'" in (ROOT / "nfpm.yaml").read_text()


def test_the_manifest_is_complete():
    manifest = json.loads((ROOT / "debian/aircast-dataflash.json").read_text())
    fields = ("name", "summary", "category", "does", "worksWith", "without", "install", "icon", "places")
    assert all(manifest[key] for key in fields)
