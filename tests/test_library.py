import os

from fakes import library
from library import MB, Library


def filled(shelf, *sizes):
    for place, size in enumerate(sizes):
        part = shelf.folder / "x.part"
        part.write_bytes(b"x" * size)
        path = shelf.add(part, f"flight-{place}", {"began": place})
        os.utime(path, (place, place))


def names(shelf):
    return [path.stem for path in shelf.finished()]


def test_the_oldest_logs_make_room_and_the_newest_three_stay(tmp_path):
    shelf = library(tmp_path, cap=7000)
    filled(shelf, *[1000] * 6)
    assert shelf.make_room(1500)
    assert names(shelf) == ["flight-5", "flight-4", "flight-3", "flight-2", "flight-1"]
    assert not shelf.make_room(6000)
    assert names(shelf) == ["flight-5", "flight-4", "flight-3"]


def test_half_a_gigabyte_of_the_card_always_stays_free(tmp_path):
    assert Library(tmp_path, lambda: 10**12, lambda path: 501 * MB).make_room(MB)
    assert not Library(tmp_path, lambda: 10**12, lambda path: 501 * MB).make_room(2 * MB)


def test_two_logs_with_one_name_are_both_kept(tmp_path):
    shelf = library(tmp_path)
    for text in (b"one", b"two"):
        (tmp_path / "x.part").write_bytes(text)
        shelf.add(tmp_path / "x.part", "fc-00001", {})
    assert sorted(path.read_bytes() for path in shelf.finished()) == [b"one", b"two"]


def test_deleting_removes_the_notes_and_the_report(tmp_path):
    shelf = library(tmp_path)
    filled(shelf, 10)
    path = shelf.finished()[0]
    shelf.write(path.with_suffix(".report"), {})
    shelf.delete(path)
    assert list(tmp_path.iterdir()) == []
