"""Runs the extension with real folders and a real du, but a stand-in Nautilus."""

import os
import time
import weakref

import pytest
from gi.repository import Gio, GLib

import folder_size as fs


class FakeFile:
    """The parts of Nautilus.FileInfo that the extension uses."""

    def __init__(self, path):
        self.path = str(path)
        self.attributes = {}
        self.on_change = lambda: None

    def get_location(self):
        return Gio.File.new_for_path(self.path)

    def get_uri_scheme(self):
        return "file"

    def is_gone(self):
        return False

    def weak_ref(self):
        return weakref.ref(self)

    def get_string_attribute(self, name):
        return self.attributes.get(name)

    def add_string_attribute(self, name, value):
        self.attributes[name] = value
        self.on_change()

    @property
    def shown(self):
        return self.attributes[fs.ATTRIBUTE].lstrip(fs._DIGITS).replace("\u00a0", " ")


class FakeVisibility:
    showing = True

    def __init__(self, on_change):
        self.on_change = on_change

    def showing_in(self, _folder):
        return self.showing


def run_until(condition, timeout=5):
    context = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        context.iteration(False)
        time.sleep(0.002)
    return condition()


def run_for(seconds):
    run_until(lambda: False, seconds)


@pytest.fixture
def scans(monkeypatch):
    """Paths measured so far."""
    started = []
    start = fs.Scanner._start

    def spy(self, entry):
        started.append(entry.path)
        start(self, entry)

    monkeypatch.setattr(fs.Scanner, "_start", spy)
    return started


@pytest.fixture
def extension(monkeypatch, scans, tmp_path_factory):
    cache = tmp_path_factory.mktemp("cache")
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(fs, "SAVE_DELAY", 0)
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 0.1)
    monkeypatch.setattr(fs, "COST_FACTOR", 0)
    monkeypatch.setattr(fs, "ECHO_TIME", 0.3)
    return fs.FolderSizeNautilusExtension()


@pytest.fixture
def endless_du(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "du").write_text("#!/bin/sh\nexec sleep 60\n")
    (bin_dir / "du").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")


def make(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as file:
        file.truncate(size)


def show(extension, path):
    file = FakeFile(path)
    extension.update_file_info(file)
    return file


def done(file):
    return lambda: file.shown != fs.PENDING


def test_folder_total_includes_everything_inside(extension, tmp_path):
    make(tmp_path / "d/a", 1000)
    make(tmp_path / "d/deep/er/b", 2_000_000)
    file = show(extension, tmp_path / "d")
    assert file.shown == fs.PENDING
    assert run_until(done(file))
    assert file.shown == "2.0 MB"


def test_hard_links_count_once(extension, tmp_path):
    make(tmp_path / "d/a", 5000)
    os.link(tmp_path / "d/a", tmp_path / "d/b")
    file = show(extension, tmp_path / "d")
    assert run_until(done(file)) and file.shown == "5.0 kB"


@pytest.mark.parametrize("name", [b"new\nline", b"-x", b"tab\there", b"bad\xff"])
def test_awkward_names(extension, tmp_path, name):
    folder = tmp_path / os.fsdecode(name)
    make(folder / "a", 3000)
    file = show(extension, folder)
    assert run_until(done(file)) and file.shown == "3.0 kB"


def test_files_and_links_are_not_scanned(extension, scans, tmp_path):
    make(tmp_path / "a", 7000)
    (tmp_path / "link").symlink_to(tmp_path)
    assert show(extension, tmp_path / "a").shown == "7.0 kB"
    assert show(extension, tmp_path / "link").shown == fs.NOT_MEASURED
    assert scans == []


def test_nothing_is_measured_while_the_column_is_hidden(extension, scans, tmp_path):
    FakeVisibility.showing = False
    (tmp_path / "d").mkdir()
    file = show(extension, tmp_path / "d")
    extension.get_background_items(FakeFile(tmp_path))
    run_for(0.2)
    assert scans == []
    FakeVisibility.showing = True
    extension._visibility.on_change()
    assert run_until(done(file))


def test_changes_inside_show_by_themselves(extension, tmp_path):
    make(tmp_path / "d/deep/er/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(done(file)) and file.shown == "1.0 kB"
    make(tmp_path / "d/deep/er/b", 8000)
    assert run_until(lambda: file.shown == "9.0 kB")
    make(tmp_path / "d/new/c", 1000)
    assert run_until(lambda: file.shown == "10.0 kB")
    make(tmp_path / "d/new/d", 1000)   # in a directory that appeared later
    assert run_until(lambda: file.shown == "11.0 kB")


def test_watches_are_limited_and_released(extension, tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "MAX_WATCHES", 10)
    files = []
    for name in "abcd":
        for inside in range(8):
            (tmp_path / "in" / name / str(inside)).mkdir(parents=True)
        files.append(show(extension, tmp_path / "in" / name))
    assert run_until(lambda: extension._scanner.idle)
    watched = [len(entry.monitors) for entry in extension._entries.values()]
    assert watched == [2, 2, 2, 2]
    files.clear()
    extension.get_background_items(FakeFile(tmp_path))
    assert not any(entry.monitors for entry in extension._entries.values())


def test_last_size_shows_at_once_after_a_restart(extension, scans, tmp_path):
    folder = tmp_path / os.fsdecode(b"bad\xff")
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(done(file))
    run_for(0.3)
    make(folder / "b", 1000)
    restarted = fs.FolderSizeNautilusExtension()
    file = show(restarted, folder)
    assert file.shown == "1.0 kB"
    assert run_until(lambda: file.shown == "2.0 kB")


def test_selecting_refreshes_a_deep_change(extension, tmp_path):
    make(tmp_path / "d/1/2/3/4/a", 1000)   # deeper than is watched
    folder = FakeFile(tmp_path)
    file = show(extension, tmp_path / "d")
    extension.get_background_items(folder)
    assert run_until(done(file)) and file.shown == "1.0 kB"
    make(tmp_path / "d/1/2/3/4/a", 9000)
    run_for(0.4)
    extension.get_background_items(folder)
    assert run_until(lambda: file.shown == "9.0 kB")


def test_showing_a_result_does_not_start_another_scan(extension, scans, tmp_path):
    """Nautilus calls get_background_items after every attribute change."""
    folder = FakeFile(tmp_path)
    files = []
    for name in "abc":
        make(tmp_path / name / "x", 1000)
        file = show(extension, tmp_path / name)
        file.on_change = lambda: GLib.timeout_add(
            150, lambda: bool(extension.get_background_items(folder)))
        files.append(file)
    extension.get_background_items(folder)
    run_for(1.2)
    assert [file.shown for file in files] == ["1.0 kB"] * 3
    assert len(scans) == 3


def test_change_during_a_scan_is_measured_again(extension, scans, tmp_path):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    extension.update_file_info(file)
    assert run_until(lambda: len(scans) == 2)
    run_for(0.4)
    assert len(scans) == 2


def test_leaving_a_folder_stops_its_scans(extension, tmp_path, endless_du):
    files = []
    for name in "abc":
        (tmp_path / "in" / name).mkdir(parents=True)
        files.append(show(extension, tmp_path / "in" / name))
    scanner = extension._scanner
    assert len(scanner._running) == fs.MAX_JOBS and len(scanner._queue) == 1
    files.clear()
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: scanner.idle)


def test_a_scan_that_takes_too_long_is_abandoned(extension, tmp_path, monkeypatch, endless_du):
    monkeypatch.setattr(fs, "SCAN_TIMEOUT", 1)
    (tmp_path / "d").mkdir()
    file = show(extension, tmp_path / "d")
    assert run_until(done(file)) and file.shown == fs.UNKNOWN
    assert extension._scanner.idle


def test_unreadable_contents_are_flagged(extension, tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root can read everything")
    make(tmp_path / "d/a", 1000)
    make(tmp_path / "d/locked/b", 1000)
    (tmp_path / "d/locked").chmod(0)
    file = show(extension, tmp_path / "d")
    assert run_until(done(file))
    (tmp_path / "d/locked").chmod(0o755)
    assert file.shown == "≥ 1.0 kB"
