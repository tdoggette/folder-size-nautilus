"""Runs the extension with real folders and a real du, but a stand-in Nautilus."""

import os
import subprocess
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
        self.type = Gio.FileType.DIRECTORY
        self.on_change = lambda: None

    def get_location(self):
        return Gio.File.new_for_path(self.path)

    def get_uri_scheme(self):
        return "file"

    def get_file_type(self):
        return self.type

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

    def __init__(self, _mounts, on_change):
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
    add = fs.Scanner.add

    def spy(self, entry):
        started.append(entry.path)
        add(self, entry)

    monkeypatch.setattr(fs.Scanner, "add", spy)
    return started


@pytest.fixture(params=["small", "du"])
def extension(request, monkeypatch, scans, tmp_path_factory):
    cache = tmp_path_factory.mktemp("cache")
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(fs, "SAVE_DELAY", 0)
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 0.1)
    monkeypatch.setattr(fs, "COST_FACTOR", 0)
    monkeypatch.setattr(fs, "ECHO_TIME", 0.3)
    monkeypatch.setattr(fs, "WATCH_PAUSE", 20)
    monkeypatch.setattr(fs, "CLOCK_LAG", 0)
    extension = fs.FolderSizeNautilusExtension()
    monkeypatch.setattr(fs, "FEW", 0 if request.param == "small" else 1000)
    return extension


@pytest.fixture
def endless_du(extension, tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "FEW", 1000)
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


def test_small_folders_measure_the_same_as_du(tmp_path):
    root = tmp_path / "d"
    make(root / "a", 1234)
    make(root / "in/deeper/b", 99)
    os.link(root / "a", root / "in/a")
    (root / "link").symlink_to("somewhere/else")
    (root / "folder-link").symlink_to(tmp_path)
    os.mkfifo(root / "pipe")
    out = subprocess.check_output(["du", "-s", "--apparent-size", "-B1", root])
    size, partial, directories = fs.measure(str(root))
    assert (size, partial) == (int(out.split()[0]), False)
    assert directories == [str(root), str(root / "in"), str(root / "in/deeper")]


def test_large_folders_are_left_to_du(tmp_path):
    for name in "abc":
        make(tmp_path / "d" / name, 1)
    assert fs.measure(str(tmp_path / "d"), limit=3)
    make(tmp_path / "d/e", 1)
    assert fs.measure(str(tmp_path / "d"), limit=3) is None
    assert fs.measure(str(tmp_path / "d"), limit=0)[0] == 4


def test_skipped_paths_are_never_touched(tmp_path, monkeypatch):
    make(tmp_path / "d/in/a", 1000)
    make(tmp_path / "d/share/b", 1000)
    root, share = str(tmp_path / "d"), str(tmp_path / "d/share")
    touched = []
    scandir = os.scandir
    monkeypatch.setattr(os, "scandir", lambda path: touched.append(path) or scandir(path))
    assert fs.measure(root, {share}, 0) == (1000, False, [root, root + "/in"])
    assert fs.list_directories(root, {share}, 9)[1:] == (False, [root, root + "/in"])
    assert share not in touched


def test_listing_directories_stops_at_the_limit(tmp_path):
    for name in ("a/x", "b/y", "c/z"):
        (tmp_path / name).mkdir(parents=True)
    _, partial, found = fs.list_directories(str(tmp_path), (), 4)
    assert partial and sorted(found) == [str(tmp_path), *(f"{tmp_path}/{n}" for n in "abc")]
    assert not fs.list_directories(str(tmp_path), (), 7)[1]


def test_du_takes_over_if_the_helper_fails(extension, tmp_path):
    extension._scanner._python = "false"
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(done(file)) and file.shown == "1.0 kB"


def test_a_batch_stops_when_time_is_up(tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "BATCH_TIME", 0)
    assert len(fs.run_helper("measure", "9999", "0", *[str(tmp_path)] * 5)) == 1
    assert len(fs.run_helper("measure", "0", "0", *[str(tmp_path)] * 5)) == 5


@pytest.mark.parametrize("batch_time", [0, 1])
def test_spinning_disk_does_one_thing_at_a_time(extension, tmp_path, monkeypatch,
                                                batch_time):
    most = 0
    start = fs.Scanner._start

    def spy(self, disk):
        nonlocal most
        start(self, disk)
        most = max(most, disk.measuring + disk.helping)

    monkeypatch.setattr(fs.Scanner, "_start", spy)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs, "MAX_BATCH", 2 + batch_time)
    files = []
    for number in range(6):
        for name in range(600 if number % 2 else 3):
            make(tmp_path / str(number) / str(name), 10)
        files.append(show(extension, tmp_path / str(number)))
    assert run_until(lambda: extension._scanner.idle)
    assert [file.shown for file in files] == ["30 bytes", "6.0 kB"] * 3
    assert most == 1


def test_selecting_skips_folders_that_are_fully_watched(extension, scans, tmp_path):
    make(tmp_path / "d/in/a", 1000)
    folder = FakeFile(tmp_path)
    file = show(extension, tmp_path / "d")
    extension.get_background_items(folder)
    assert run_until(done(file))
    # Large folders are listed after they are measured, small ones at the same time.
    for expected in (2, 2, 2):   # once more for what the first scan could have missed
        run_for(0.4)
        extension.get_background_items(folder)
        assert run_until(lambda: extension._scanner.idle)
        assert len(scans) == expected
    make(tmp_path / "d/in/b", 1000)
    assert run_until(lambda: file.shown == "2.0 kB")


def test_folders_expanded_in_the_list_are_refreshed(extension, tmp_path):
    make(tmp_path / "outer/d/1/2/3/4/a", 1000)
    folder = FakeFile(tmp_path)
    file = show(extension, tmp_path / "outer/d")
    extension.get_background_items(folder)
    assert run_until(done(file))
    make(tmp_path / "outer/d/1/2/3/4/a", 9000)
    run_for(0.4)
    extension.get_background_items(folder)
    assert run_until(lambda: file.shown == "9.0 kB")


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


def test_deep_changes_show_by_themselves(extension, tmp_path):
    deep = tmp_path / "d" / "/".join("abcdefghijklmnopqrst")
    make(deep / "x", 1000)
    for number in range(100):
        (tmp_path / "d" / str(number) / "in").mkdir(parents=True)
    file = show(extension, tmp_path / "d")
    assert run_until(done(file))
    assert run_until(lambda: len(extension._watches) == 221)
    make(deep / "y", 1000)
    assert run_until(lambda: file.shown == "2.0 kB")
    (deep / "x").unlink()
    assert run_until(lambda: file.shown == "1.0 kB")


def test_two_folders_can_watch_the_same_directory(extension, tmp_path):
    make(tmp_path / "d/in/a", 1000)
    outer, inner = show(extension, tmp_path / "d"), show(extension, tmp_path / "d/in")
    assert run_until(lambda: len(extension._watches) == 2)
    make(tmp_path / "d/in/b", 1000)
    assert run_until(lambda: outer.shown == inner.shown == "2.0 kB")
    extension._unwatch(extension._entries[outer.path])
    assert len(extension._watches) == 1
    make(tmp_path / "d/in/c", 1000)
    assert run_until(lambda: inner.shown == "3.0 kB")


@pytest.fixture
def share(tmp_path, monkeypatch):
    """A folder that counts as a network share."""
    path = str(tmp_path / "share")
    os.mkdir(path)
    monkeypatch.setattr(fs.Mounts, "_find", lambda _self, name: (
        ("nfs4", "0:9", "0:9", "nas:/x") if (name + "/").startswith(path + "/")
        else ("ext4", "8:1", "8:1", "/dev/sda1")))
    return tmp_path / "share"


def test_shares_are_measured_without_touching_them_here(extension, share, monkeypatch):
    make(share / "d/deep/a", 1000)
    make(share / "file", 1234)
    folder, file, link = (FakeFile(share / name) for name in ("d", "file", "link"))
    file.type, link.type = Gio.FileType.REGULAR, Gio.FileType.SYMBOLIC_LINK
    file.attributes["size_detail"] = "1.2 kB (1,234 bytes)"

    def refuse(path, *_args, **_kwargs):
        assert not str(path).startswith(str(share)), path

    for name in ("stat", "lstat", "scandir", "listdir", "open"):
        real = getattr(os, name)
        monkeypatch.setattr(os, name, lambda path, *args, _real=real, **kwargs:
                            refuse(path) or _real(path, *args, **kwargs))
    for each in (folder, file, link):
        extension.update_file_info(each)
    assert run_until(done(folder)) and folder.shown == "1.0 kB"
    assert (file.shown, link.shown) == ("1.2 kB", fs.NOT_MEASURED)
    entry = extension._entries[folder.path]
    assert not entry.watches
    assert entry.next_scan > time.monotonic() + 50


def test_a_dead_share_gets_one_process_and_recovers(extension, share, monkeypatch):
    """A process waiting for a dead share can't be killed until the share is back."""
    monkeypatch.setattr(fs, "CHECK_TIMEOUT", 1)
    monkeypatch.setattr(fs, "SCAN_TIMEOUT", 1)
    monkeypatch.setattr(fs.Job, "stop", lambda self: setattr(self, "stopped", True))
    running = []
    spawn = fs.Job.__init__

    def stuck(self, _command, *args):
        spawn(self, ["sleep", "3"], *args)
        process = self._process
        self._process = type("Stuck", (), {"force_exit": lambda _self: None})()
        running.append(process)

    monkeypatch.setattr(fs.Job, "__init__", stuck)
    files = []
    for name in "abc":
        make(share / name / "x", 1000)
        files.append(show(extension, share / name))
    run_for(2)
    assert len(running) == 1
    monkeypatch.setattr(fs.Job, "__init__", spawn)
    assert run_until(lambda: sum(file.shown == "1.0 kB" for file in files) >= 2)


def test_watches_are_limited_and_released(extension, tmp_path):
    extension._watches.limit = 10
    files = []
    for name in "abcd":
        for inside in range(8):
            (tmp_path / "in" / name / str(inside)).mkdir(parents=True)
        files.append(show(extension, tmp_path / "in" / name))
    assert run_until(lambda: extension._scanner.idle)
    run_until(lambda: len(extension._watches) == 8)
    watched = [len(entry.watches) for entry in extension._entries.values()]
    assert watched == [2, 2, 2, 2]
    assert len(extension._watches) == 8


def test_measuring_again_at_the_limit_keeps_the_watches(extension, tmp_path):
    extension._watches.limit = 3
    for name in "abcd":
        (tmp_path / "d" / name).mkdir(parents=True)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: len(extension._watches) == 3)
    for size in (1000, 2000):
        make(tmp_path / "d/x", size)
        assert run_until(lambda size=size: file.shown == f"{size // 1000}.0 kB")
        run_for(0.3)
        assert len(extension._watches) == 3


def test_watches_end_when_the_folder_is_closed(extension, tmp_path):
    (tmp_path / "in/a/b").mkdir(parents=True)
    files = [show(extension, tmp_path / "in/a")]
    assert run_until(lambda: len(extension._watches) == 2)
    files.clear()
    extension.get_background_items(FakeFile(tmp_path))
    assert not any(entry.watches for entry in extension._entries.values())
    assert len(extension._watches) == 0


def test_last_size_shows_at_once_after_a_restart(extension, scans, tmp_path):
    folder = tmp_path / os.fsdecode(b"bad\xff")
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(done(file))
    assert run_until(lambda: fs.SavedSizes().get(str(folder)))
    make(folder / "b", 1000)
    restarted = fs.FolderSizeNautilusExtension()
    file = show(restarted, folder)
    assert file.shown == "1.0 kB"
    assert run_until(lambda: file.shown == "2.0 kB")


def test_selecting_refreshes_what_is_not_watched(extension, tmp_path):
    extension._watches.limit = 2
    make(tmp_path / "d/1/2/3/4/a", 1000)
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


@pytest.mark.parametrize("spinning", [False, True])
def test_leaving_a_folder_stops_its_scans(extension, tmp_path, monkeypatch, endless_du,
                                          spinning):
    monkeypatch.setattr(fs, "MAX_JOBS", 4)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", spinning))
    files = []
    for name in "abcde":
        make(tmp_path / "in" / name / "x", 1)
        files.append(show(extension, tmp_path / "in" / name))
    scanner = extension._scanner
    assert run_until(lambda: scanner._running)
    assert len(scanner._running) == (1 if spinning else 4)
    files.clear()
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: scanner.idle)


def test_the_last_small_folders_do_not_wait_for_a_large_one(extension, tmp_path, monkeypatch):
    """What a batch had no time for goes in the next batch, however few they are."""
    monkeypatch.setattr(fs, "FEW", 1000)
    checked = []
    monkeypatch.setattr(fs.Scanner, "_check", lambda _self, disk: checked.append(disk))
    disk = fs.Disk(True)
    disk.unchecked[str(tmp_path)] = object()
    extension._scanner._start(disk)
    assert checked == [disk]
    assert not disk.large


def test_a_scan_that_takes_too_long_is_abandoned(extension, tmp_path, monkeypatch, endless_du):
    monkeypatch.setattr(fs, "SCAN_TIMEOUT", 1)
    make(tmp_path / "d/x", 1)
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
