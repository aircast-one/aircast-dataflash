from types import SimpleNamespace

import pytest
import report


class Reader:
    counts = (1,)

    def __init__(self, boot):
        self.messages = [
            SimpleNamespace(get_type=lambda: "ARM", TimeUS=8_000_000, ArmState=1, _timestamp=boot + 8),
        ]

    def recv_match(self, type):
        return self.messages.pop(0) if self.messages else None


@pytest.mark.parametrize(
    ("boot", "began"),
    [(1_700_000_000, 1_700_000_000), (0, None), (4294967295.971586, None)],
)
def test_a_log_is_dated_only_when_the_flight_controller_knew_the_time(monkeypatch, tmp_path, boot, began):
    monkeypatch.setattr(report, "opened", lambda path: Reader(boot))
    assert report.read(tmp_path)[1] == began
