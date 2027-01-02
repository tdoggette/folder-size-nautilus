"""Runs the extension with real folders and processes, but a stand-in Nautilus."""

import json
import os
import random
import shutil
import signal
import subprocess
import sys
import time
import tracemalloc
import weakref

import pytest
from gi.repository import Gio, GLib

import folder_size as fs

pytestmark = pytest.mark.usefixtures("real_files")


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

    def invalidate_extension_info(self):
        GLib.idle_add(lambda: self.extension.update_file_info(self))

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


def run_until(condition, timeout=10):
    context = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        context.iteration(False)
        time.sleep(0.002)
    return condition()


def idle(extension):
    return not any(entry.busy for entry in extension._entries.values())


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


@pytest.fixture(params=["disk", "spinning disk"])
def extension(request, monkeypatch, scans, tmp_path_factory):
    cache = tmp_path_factory.mktemp("cache")
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(fs, "SAVE_DELAY", 0)
    monkeypatch.setattr(fs, "SAVE_INTERVAL", 0)
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 0.1)
    monkeypatch.setattr(fs, "COST_FACTOR", 0)
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 0)
    monkeypatch.setattr(fs, "ECHO_TIME", 0.3)
    monkeypatch.setattr(fs, "TOGETHER", 0.05)
    monkeypatch.setattr(fs, "LOOK_TIME", 0.05, raising=False)
    monkeypatch.setattr(fs, "WATCH_PAUSE", 20)
    extension = fs.FolderSizeNautilusExtension()
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", request.param != "disk"))
    return extension


@pytest.fixture
def endless(monkeypatch):
    """Scans that never end. The value is the list of jobs."""
    jobs = []
    start = fs.Job.__init__

    def spy(self, _command, *args, **kwargs):
        start(self, ["sleep", "60"], *args, **kwargs)
        jobs.append(self)

    monkeypatch.setattr(fs.Job, "__init__", spy)
    yield jobs
    for job in jobs:
        job._process.force_exit()


def state(job):
    """R, S (running), T (paused)..."""
    pid = job._process.get_identifier()
    if pid is None:
        return None
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as file:
            return file.read().rpartition(")")[2].split()[0]
    except (FileNotFoundError, ProcessLookupError):   # it has ended just now
        return None


def make(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as file:
        file.truncate(size)


def show(extension, path):
    file = FakeFile(path)
    file.extension = extension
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


@pytest.fixture
def measure(monkeypatch):
    monkeypatch.setattr(fs.Walk, "limit", 100)

    def run(*roots, workers=1):
        results = fs.measure(list(map(str, roots)), workers)
        return {index: result and (*result[:2], result[3], result[4])
                for index, result in filter(None, results)}

    return run


@pytest.mark.filterwarnings("ignore:.*multi-threaded")   # the real helper has no threads
@pytest.mark.parametrize("workers", [1, 4])
@pytest.mark.parametrize("share", [1, 10, 1000])
def test_folders_measure_the_same_as_du(tmp_path, monkeypatch, measure, workers, share):
    monkeypatch.setattr(fs, "FIRST_LOOK", 1)
    monkeypatch.setattr(fs, "SECOND_LOOK", 5)
    monkeypatch.setattr(fs, "SHARE", share)
    roots = [tmp_path / name for name in "small gone large larger".split()]
    small, _, large, larger = roots
    make(small / "a", 1234)
    os.link(small / "a", small / "b")
    os.mkfifo(small / "pipe")
    (small / "link").symlink_to("somewhere/else")
    (small / "folder-link").symlink_to(tmp_path)
    for root in (large, larger):
        for i in range(30):
            make(root / str(i) / "in/deeper/file", 1000 + i)
        for i in range(30):   # in parts that go to different processes
            os.link(root / str(i) / "in/deeper/file", root / str((i + 1) % 30) / "again")
    results = measure(*roots, workers=workers)
    assert results.pop(1) is None
    for index, (size, partial, complete, directories) in results.items():
        out = subprocess.check_output(["du", "-s", "--apparent-size", "-B1", roots[index]])
        assert (size, partial) == (int(out.split()[0]), False)
        assert not complete   # as another name could be outside
        found = subprocess.check_output(["find", roots[index], "-type", "d"], text=True)
        assert directories == len(found.splitlines())


def test_files_with_several_names_take_little_memory(tmp_path):
    """There are millions of them in backups."""
    walk = fs.Walk([])
    tracemalloc.start()
    for part in range(100):   # as from another process
        links = {(1, 2 ** 40 + part * 1000 + i): 10 for i in range(1000)}
        walk.add(0, False, False, links, 0, 0, [], [])
        walk.add(0, False, False, links, 0, 0, [], [])
    del links
    used = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    walk.add(0, False, False, {(2, 2 ** 40): 5}, 0, 0, [], [])   # the same number on another disk
    assert walk.result()[0] == 1_000_005 and not walk.result()[3]
    assert used < 500_000


def test_one_process_counts_links_as_it_goes(tmp_path, monkeypatch, measure):
    monkeypatch.setattr(fs, "SECOND_LOOK", 5)
    monkeypatch.setattr(fs, "SHARE", 5)
    for i in range(100):
        make(tmp_path / "d" / str(i) / "a", 10)
        os.link(tmp_path / "d" / str(i) / "a", tmp_path / "d" / str(i) / "b")
    waiting = []
    count = fs.Walk.count_links
    monkeypatch.setattr(fs.Walk, "count_links",
                        lambda self: waiting.append(len(self.links)) or count(self))
    assert measure(tmp_path / "d")[0][0] == 1000
    assert max(waiting) < 10


def test_small_folders_are_finished_first(tmp_path):
    for i in range(1200):
        make(tmp_path / "large" / str(i % 3) / str(i), 1)
    make(tmp_path / "large/0/in/x", 1)
    make(tmp_path / "small/a", 1)
    results = [result and result[0] for result in
               fs.measure([str(tmp_path / "large"), str(tmp_path / "small")], 1)
               if result is not False]
    assert results[:2] == [1, None]   # None is where what was found is reported
    assert results[-1] == 0


def test_skipped_paths_are_never_touched(tmp_path, monkeypatch, measure):
    make(tmp_path / "d/in/a", 1000)
    make(tmp_path / "d/share/b", 1000)
    root, share = str(tmp_path / "d"), str(tmp_path / "d/share")
    touched = []
    scandir = os.scandir
    monkeypatch.setattr(os, "scandir", lambda path: touched.append(path) or scandir(path))
    monkeypatch.setattr(fs.Walk, "skip", {share})
    assert measure(root) == {0: (1000, False, True, 2)}
    assert share not in touched


def test_named_directories_are_limited(tmp_path, monkeypatch, measure):
    for name in ("a/x", "b/y", "c/z"):
        (tmp_path / name).mkdir(parents=True)
    monkeypatch.setattr(fs.Walk, "limit", 4)
    _, _, complete, found = measure(tmp_path)[0]
    assert not complete
    assert found == 7


def test_a_failing_helper_keeps_the_last_size(extension, tmp_path):
    make(tmp_path / "d/a", 1000)
    works = extension._scanner._command
    extension._scanner._command = ["false"]
    file = show(extension, tmp_path / "d")
    assert run_until(done(file)) and file.shown == fs.UNKNOWN
    extension._scanner._command = works
    extension.update_file_info(file)
    assert run_until(lambda: file.shown == "1.0 kB")
    extension._scanner._command = ["false"]
    make(tmp_path / "d/b", 1000)
    run_for(0.4)
    assert file.shown == "1.0 kB"
    extension._scanner._command = works
    extension.update_file_info(file)
    assert run_until(lambda: file.shown == "2.0 kB")


def test_nothing_is_measured_by_another_version(extension, tmp_path, monkeypatch):
    """That is what is on the disk after an update, until Nautilus is restarted."""
    make(tmp_path / "old/a", 1000)
    make(tmp_path / "new/a", 1000)
    old = show(extension, tmp_path / "old")
    assert run_until(lambda: extension._entries[old.path].covered)
    monkeypatch.setattr(fs, "__version__", "0")   # only here, not in the helper
    make(tmp_path / "old/b", 1000)
    new = show(extension, tmp_path / "new")
    assert run_until(lambda: done(new)() and idle(extension))
    run_for(0.3)
    assert (old.shown, new.shown) == ("1.0 kB", fs.UNKNOWN)


def test_stopping_the_helper_stops_its_workers(tmp_path):
    """They could be waiting to hand over something large, or for something to do."""
    for i in range(40):
        for j in range(100):
            (tmp_path / "d" / str(i) / (f"{j}" * 60)).mkdir(parents=True)
    tiny = tmp_path / "tiny"
    tiny.mkdir()
    scanner = fs.Scanner(fs.Mounts(), lambda _entry: True, None, None)
    check = subprocess.run([*scanner._command, fs.__version__, "9999", "1", "0", "0", "0", "1",
                            str(tiny)], capture_output=True, check=False)
    assert check.returncode == 0 and check.stderr == b""
    for delay in range(12):
        with subprocess.Popen([*scanner._command, fs.__version__, "9999", "4", "0", "0", "0", "1",
                               *[str(tmp_path / "d")] * 9],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as helper:
            time.sleep(delay / 100)
            if helper.poll() is not None:
                assert helper.returncode == 0, helper.stderr.read().decode(errors="replace")
            helper.kill()
            start = time.monotonic()
            helper.stdout.read()   # until nobody has it open
            assert time.monotonic() - start < 2


def test_results_are_reported_as_they_come():
    written = []

    def results():
        yield from "ab"
        time.sleep(fs.REPORT_TIME)
        yield from "cd"
        yield None   # the next takes a while
        assert len(written) == 3
        yield "e"
        yield False
        assert len(written) == 3
        time.sleep(fs.REPORT_TIME)
        yield False
        assert len(written) == 4

    fs.report(results(), written.append)
    assert [fs.unpack(data)[0] for data in written] == [["a"], ["b", "c"], ["d"], ["e"]]


def test_a_spinning_disk_pauses_for_the_latest_request(tmp_path, monkeypatch, endless, scans,
                                                       tmp_path_factory):
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(tmp_path_factory.mktemp("c")))
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    spinning = True
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", spinning))
    extension = fs.FolderSizeNautilusExtension()
    files = []
    for number, name in enumerate("abc", 1):
        make(tmp_path / name / "in" / "x", 1)
        files.append(show(extension, tmp_path / name / "in"))
        assert run_until(lambda number=number: len(endless) == number)
    assert run_until(lambda: [state(job) for job in endless] == ["T", "T", "S"])
    endless[2]._process.force_exit()
    assert run_until(lambda: [state(job) for job in endless] == ["T", "S", None])
    files.clear()
    extension.get_background_items(FakeFile(tmp_path / "elsewhere"))   # also ends the paused
    assert run_until(lambda: idle(extension))
    assert [state(job) for job in endless] == [None] * 3


def test_only_a_paused_helper_is_told_to_go_on(tmp_path, monkeypatch, endless, tmp_path_factory):
    """One that is running would take it for the end of a pause."""
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(tmp_path_factory.mktemp("c")))
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    resumed = []
    monkeypatch.setattr(fs.Job, "resume", lambda job: resumed.append(job))
    extension = fs.FolderSizeNautilusExtension()
    files = []
    for number, name in enumerate("ab", 1):
        (tmp_path / name).mkdir()
        files.append(show(extension, tmp_path / name))
        assert run_until(lambda number=number: len(endless) == number)
    del files[0]
    extension._scanner.drop_unused()
    jobs = extension._scanner._disks["disk"].jobs
    assert run_until(lambda: jobs == [endless[1]]) and not resumed


def test_selecting_skips_folders_that_are_fully_watched(extension, scans, tmp_path):
    make(tmp_path / "d/in/a", 1000)
    folder = FakeFile(tmp_path)
    file = show(extension, tmp_path / "d")
    extension.get_background_items(folder)
    assert run_until(done(file))
    # Large folders are listed after they are measured, small ones at the same time.
    for expected in (1, 1, 1):   # watched before scanning
        run_for(0.4)
        extension.get_background_items(folder)
        assert run_until(lambda: idle(extension))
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


def test_the_column_comes_into_view_in_two_windows(extension, tmp_path):
    """Nautilus says so once, though the second may turn into a list later."""
    files = []
    for name in ("first/d", "second/d"):
        make(tmp_path / name / "a", 1000)
        files.append(show(extension, tmp_path / name))
        extension.get_background_items(FakeFile((tmp_path / name).parent))
    assert run_until(lambda: all(file.shown == "1.0 kB" for file in files) and idle(extension))
    FakeVisibility.showing = False
    for name in ("first/d", "second/d"):
        make(tmp_path / name / "a", 2000)
    run_for(0.4)
    assert [file.shown for file in files] == ["1.0 kB"] * 2
    FakeVisibility.showing = True
    extension._visibility.on_change()
    assert run_until(lambda: all(file.shown == "2.0 kB" for file in files))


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


@pytest.mark.parametrize("way", ["", "home/links/nas/", "work/"])
def test_a_share_is_never_asked_anything(extension, share, scans, tmp_path, monkeypatch, way):
    """Whoever looks after the server must not notice that somebody has this installed."""
    make(share / "d/deep/a", 1000)
    (tmp_path / "home/links").mkdir(parents=True)
    (tmp_path / "home/links/nas").symlink_to("../../share")
    (tmp_path / "work").symlink_to(tmp_path / "home/links/nas")   # through the other link
    folder = tmp_path / (way or "share")
    ways_in = tuple(str(tmp_path / each) + "/" for each in ("share", "home/links/nas", "work"))

    def refuse(path, *_args, **_kwargs):
        assert not str(path).startswith(ways_in), path

    for name in ("stat", "lstat", "statvfs", "scandir", "listdir", "open", "readlink"):
        real = getattr(os, name)
        monkeypatch.setattr(os, name, lambda path, *args, _real=real, **kwargs:
                            (refuse(path), _real(path, *args, **kwargs))[1])
    files = [show(extension, folder / name) for name in ("d", "d/deep", "d/deep/a")]
    for _ in range(2):
        extension.get_background_items(FakeFile(folder))
        extension._refresh_all()
        run_for(0.4)
    assert [file.shown for file in files] == [fs.NOT_MEASURED] * 3
    assert not (scans or extension._entries or extension._watches)


@pytest.mark.parametrize("text, detail, shown", [
    ("1.2 kB", "1.2 kB (1,234 bytes)", "1.2 kB"), ("5 bytes", "5 bytes", "5 bytes"),
    ("12 items", "12 items", "12 items"), ("—", None, "—"), (None, None, "—"), ("…", None, "—"),
    ("3 Objekte", "3 Objekte", "3 Objekte"), ("1.2 KB", "1.2 KB（1,234 字节）", "1.2 KB"), ("٣ عناصر", "٣ عناصر", "٣ عناصر")])
@pytest.mark.parametrize("where", ["share", "smb", "hard drive"])
def test_what_is_not_measured_shows_as_in_nautilus(extension, share, monkeypatch, text, detail,
                                                   shown, where):
    if where == "hard drive":   # with exFAT
        monkeypatch.setattr(fs.Mounts, "is_local", lambda *_args: True)
        monkeypatch.setattr(fs.Mounts, "is_measured", lambda *_args: False)
    elif where == "smb":
        monkeypatch.setattr(FakeFile, "get_uri_scheme", lambda _self: "smb")
    (share / "d").mkdir()
    file = FakeFile(share / "d")
    file.attributes.update(size=text, size_detail=detail)
    extension.update_file_info(file)
    assert file.shown == shown and not extension._entries


def test_sizes_that_nautilus_shows_sort_by_number(extension, share):
    texts = []
    for text, detail in (("—", None), ("3 items", "3 items"), ("12 items", "12 items"),
                         ("999 bytes", "999 bytes"), ("1.2 kB", "1.2 kB (1.234 Bytes)"),
                         ("1.3 KB", "1.3 KB（1,300 字节）"), ("5,1 Mo", "5,1 Mo (5\u202f100\u202f000 octets)"),
                         ("6 MB", "(6,000,000 bytes) 6.0 MB"), ("٧ م", "٧٫٠ م (٧٬٠٠٠٬٠٠٠ بايت)")):
        file = FakeFile(share / "x")
        file.attributes.update(size=text, size_detail=detail)
        extension.update_file_info(file)
        texts.append(file.attributes[fs.ATTRIBUTE].encode())
    assert texts == sorted(texts)


def test_a_folder_behind_a_link_is_measured_and_watched(extension, tmp_path):
    make(tmp_path / "disk/d/a", 1000)
    (tmp_path / "link").symlink_to("disk")
    file = show(extension, tmp_path / "link/d")
    assert run_until(lambda: file.shown == "1.0 kB")
    run_for(0.5)
    make(tmp_path / "disk/d/a", 5000)
    assert run_until(lambda: file.shown == "5.0 kB")
    # The link leads elsewhere now.
    make(tmp_path / "other/d/a", 7000)
    (tmp_path / "link").unlink()
    (tmp_path / "link").symlink_to("other")
    run_for(fs.Mounts.TTL)
    extension.update_file_info(file)
    assert run_until(lambda: file.shown == "7.0 kB")


def test_watches_are_limited_and_released(extension, tmp_path):
    extension._watches.limit = 10
    extension._scanner.max_directories = 2
    files = []
    for name in "abcd":
        for inside in range(8):
            (tmp_path / "in" / name / str(inside)).mkdir(parents=True)
        files.append(show(extension, tmp_path / "in" / name))
    assert run_until(lambda: idle(extension))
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


@pytest.mark.parametrize("during, noticed", [("first", False), ("second", True),
                                             ("second", False)])
def test_a_directory_made_during_a_scan_is_watched(extension, tmp_path, during, noticed):
    """By its parent's time after the first scan, by a watch after that, whether Nautilus
    gets to handle its event before the result or after."""
    show_result = extension._scanner._on_result
    scans_left = ["first", "second"]

    def make_one_first(entry, *args):
        if scans_left and scans_left.pop(0) == during:
            make(tmp_path / "d/new/x", 1000)
            if noticed:
                extension._watches._read()
        show_result(entry, *args)

    extension._scanner._on_result = make_one_first
    make(tmp_path / "d/in/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(done(file))
    if during == "second":
        make(tmp_path / "d/in/b", 1000)
    size = 2 if during == "first" else 3
    assert run_until(lambda: file.shown == f"{size}.0 kB")
    run_for(0.5)
    assert len(extension._watches) == 3
    make(tmp_path / "d/new/y", 5000)
    assert run_until(lambda: file.shown == f"{size + 5}.0 kB")


@pytest.mark.parametrize("limit", [0, 2, 100])
def test_a_time_in_the_future_is_not_a_change(extension, scans, tmp_path, limit):
    extension._watches.limit = extension._scanner.max_directories = limit
    make(tmp_path / "d/in/deeper/a", 1000)
    os.utime(tmp_path / "d/in", (2 ** 32, 2 ** 32))
    file = show(extension, tmp_path / "d")
    assert run_until(done(file))
    run_for(0.6)
    assert len(scans) <= 2


@pytest.mark.parametrize("nautilus_knows", ["before", "after"])
def test_renamed_folder_without_being_told(extension, tmp_path, nautilus_knows):
    """Nautilus 50 changes the file's path and says nothing."""
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: extension._entries[file.path].covered)
    if nautilus_knows == "before":
        file.path = str(tmp_path / "e")
    (tmp_path / "d").rename(tmp_path / "e")
    if nautilus_knows == "after":
        run_for(0.05)
        file.path = str(tmp_path / "e")
    assert run_until(lambda: file.path in extension._entries
                     and extension._entries[file.path].covered)
    assert file.shown == "1.0 kB"
    make(tmp_path / "e/b", 2000)
    assert run_until(lambda: file.shown == "3.0 kB")


def test_many_folders_deleted_at_once(extension, tmp_path, monkeypatch):
    """Going through all of them for each one would freeze Nautilus."""
    files = []
    for number in range(100):
        make(tmp_path / f"d{number}/a", 1000)
        files.append(show(extension, tmp_path / f"d{number}"))
    assert run_until(lambda: all(entry.covered for entry in extension._entries.values()))
    looked = []
    look = fs.Entry.renamed_files
    monkeypatch.setattr(fs.Entry, "renamed_files", lambda entry: looked.append(1) or look(entry))
    for number, file in enumerate(files):
        file.path = "/gone"
        shutil.rmtree(tmp_path / f"d{number}")
    run_for(1)
    assert len(looked) < 100 * 30


def test_renamed_while_being_measured(extension, tmp_path):
    make(tmp_path / "new folder/a", 1000)
    file = show(extension, tmp_path / "new folder")
    (tmp_path / "new folder").rename(tmp_path / "d")
    file.path = str(tmp_path / "d")
    assert run_until(lambda: file.shown == "1.0 kB")


@pytest.mark.parametrize("knows", ["before", "later"])
def test_renamed_halfway_through(extension, tmp_path, knows):
    for number in range(1500):
        make(tmp_path / f"d/{number}/in/a", 2000)
    for number, delay in enumerate((0.03, 0.05, 0.08, 0.12)):
        before = tmp_path / (f"d{number}" if number else "d")
        after = tmp_path / f"d{number + 1}"
        file = show(extension, before)
        run_for(delay)
        if knows == "before":
            file.path = str(after)
        before.rename(after)
        if knows == "later":
            run_for(0.05)
            file.path = str(after)
        assert run_until(lambda: file.path in extension._entries and file.shown == "3.0 MB"
                         and extension._entries[file.path].covered)


@pytest.mark.parametrize("last", ["f", "d"])
def test_renamed_again_before_nautilus_knows(extension, tmp_path, last):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: extension._entries[file.path].covered)
    (tmp_path / "d").rename(tmp_path / "e")
    (tmp_path / "e").rename(tmp_path / last)
    file.path = str(tmp_path / "e")
    run_for(0.05)
    file.path = str(tmp_path / last)
    run_for(0.2)
    assert file.shown == "1.0 kB"
    make(tmp_path / last / "b", 2000)
    assert run_until(lambda: file.shown == "3.0 kB")


def test_renamed_and_replaced_at_once(extension, tmp_path):
    make(tmp_path / "d/a", 1000)
    first = show(extension, tmp_path / "d")
    assert run_until(lambda: extension._entries[first.path].covered)
    (tmp_path / "d").rename(tmp_path / "e")
    make(tmp_path / "d/a", 5000)
    first.path = str(tmp_path / "e")
    second = show(extension, tmp_path / "d")
    make(tmp_path / "e/b", 2000)
    assert run_until(lambda: first.shown == "3.0 kB" and second.shown == "5.0 kB")


def test_renamed_in_a_nautilus_that_tells(extension, tmp_path, scans, held_up):
    held_up.touch()
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: extension._entries[file.path].covered)
    old = extension._entries[file.path]
    scans.clear()
    held_up.unlink()
    (tmp_path / "d").rename(tmp_path / "e")
    file.path = str(tmp_path / "e")
    extension.update_file_info(file)
    # Linux says that d was moved. If that is read only once e is watched, which is the same
    # directory, it counts for e too, and e is measured more often. So wait for it.
    assert run_until(lambda: not old.watches)
    held_up.touch()
    run_for(1)
    assert file.shown == "1.0 kB"
    assert len(scans) == 1   # watched before scanning


def test_change_inside_after_the_parent_was_renamed(extension, tmp_path):
    make(tmp_path / "top/d/a", 1000)
    file = show(extension, tmp_path / "top/d")
    assert run_until(lambda: extension._entries[file.path].covered)
    (tmp_path / "top").rename(tmp_path / "other")
    file.path = str(tmp_path / "other/d")
    make(tmp_path / "other/d/b", 2000)
    assert run_until(lambda: file.shown == "3.0 kB")


def test_deleted_folder_that_nautilus_keeps_is_left_alone(extension, tmp_path, scans):
    extension.get_background_items(FakeFile(tmp_path))
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: extension._entries[file.path].covered)
    shutil.rmtree(tmp_path / "d")
    run_for(1)
    scans.clear()
    run_for(1)
    assert not scans


def test_link_to_a_share_in_place_of_a_renamed_parent(extension, share, tmp_path, monkeypatch):
    make(tmp_path / "top/d/a", 1000)
    make(share / "d/a", 1000)
    file = show(extension, tmp_path / "top/d")
    assert run_until(lambda: extension._entries[file.path].covered)
    (tmp_path / "top").rename(tmp_path / "other")
    (tmp_path / "top").symlink_to(share)
    run_for(fs.Mounts.TTL + 0.1)
    touched = []
    lstat = os.lstat
    monkeypatch.setattr(os, "lstat", lambda path, *args, **options: touched.append(str(path))
                        or lstat(path, *args, **options))
    (tmp_path / "other/d/new").mkdir()
    run_for(1)
    inside = (str(tmp_path / "top") + "/", str(share) + "/")
    assert not [path for path in touched if path.startswith(inside)]


def test_link_to_a_share_in_place_of_the_parent_of_the_open_folder(extension, share, tmp_path,
                                                                    monkeypatch, held_up):
    for name in "abc":
        make(tmp_path / "top" / name / "x", 1000)
        make(share / name / "x", 1000)
    files = [show(extension, tmp_path / "top" / name) for name in "abc"]
    extension.get_background_items(FakeFile(tmp_path / "top"))
    assert run_until(lambda: extension._scanner._disks["disk"].jobs)
    (tmp_path / "top").rename(tmp_path / "other")
    (tmp_path / "top").symlink_to(share)
    run_for(fs.Mounts.TTL + 0.1)
    touched = []
    for name in ("lstat", "stat"):
        real = getattr(os, name)
        monkeypatch.setattr(os, name, lambda path, *args, _real=real, **options: (
            touched.append(str(path)), _real(path, *args, **options))[1])
    monkeypatch.setattr(os.path, "lexists", lambda path: touched.append(str(path)) or True)
    del files[1:]
    extension.get_background_items(FakeFile(tmp_path / "top/a"))
    run_for(0.5)
    inside = (str(tmp_path / "top") + "/", str(share) + "/")
    assert files and not [path for path in touched if path.startswith(inside)]


def test_parent_renamed_while_some_are_measured(extension, tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "MAX_BATCH", 1)
    monkeypatch.setattr(fs, "MAX_JOBS", 1)
    for number in range(6):
        for inside in range(400):
            make(tmp_path / f"top/{number}/{inside}/a", 1000)
    files = [show(extension, tmp_path / f"top/{number}") for number in range(6)]
    run_for(0.1)
    (tmp_path / "top").rename(tmp_path / "other")
    for number, file in enumerate(files):
        file.path = str(tmp_path / f"other/{number}")
    assert run_until(lambda: all(file.shown == "400.0 kB" for file in files))


@pytest.mark.parametrize("last", ["d", "f"])
def test_renamed_twice_while_measured(extension, tmp_path, monkeypatch, last):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    show_result = extension._show_result

    def rename_first(entry, *args):
        monkeypatch.setattr(extension._scanner, "_on_result", show_result)
        if last != "d":
            (tmp_path / "d").rename(tmp_path / last)
        file.path = str(tmp_path / "e")   # Nautilus only knows of the first
        GLib.timeout_add(50, lambda: setattr(file, "path", str(tmp_path / last)))
        show_result(entry, *args)

    monkeypatch.setattr(extension._scanner, "_on_result", rename_first)
    assert run_until(lambda: file.shown == "1.0 kB")


def test_folders_inside_a_renamed_one(extension, tmp_path):
    make(tmp_path / "top/d/a", 1000)
    extension.get_background_items(FakeFile(tmp_path / "top"))
    file = show(extension, tmp_path / "top/d")
    assert run_until(lambda: extension._entries[file.path].covered)
    (tmp_path / "top").rename(tmp_path / "other")
    file.path = str(tmp_path / "other/d")
    make(tmp_path / "other/d/b", 2000)
    extension.get_background_items(FakeFile(tmp_path / "other"))
    assert run_until(lambda: file.shown == "3.0 kB")


@pytest.mark.parametrize("how", ["made again", "swapped"])
@pytest.mark.parametrize("asks", [True, False])
def test_a_folder_that_was_replaced_is_watched(extension, tmp_path, how, asks):
    folder = tmp_path / "in/d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    entry = extension._entries[str(folder)]
    extension.get_background_items(FakeFile(tmp_path / "in"))
    assert run_until(lambda: entry.covered or extension._refresh_folder())
    if how == "made again":
        shutil.rmtree(folder)
        make(folder / "a", 3000)
    else:
        make(tmp_path / "new/a", 3000)
        folder.rename(tmp_path / "old")
        (tmp_path / "new").rename(folder)
    if asks:   # Nautilus may notice or not
        extension.update_file_info(file)
    assert run_until(lambda: file.shown == "3.0 kB")
    run_for(0.6)
    make(folder / "a", 5000)
    assert run_until(lambda: file.shown == "5.0 kB")


def test_a_folder_above_that_was_replaced_is_noticed(extension, tmp_path):
    folder = tmp_path / "in/d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    entry = extension._entries[str(folder)]
    extension.get_background_items(FakeFile(tmp_path / "in"))
    assert run_until(lambda: entry.covered or extension._refresh_folder())
    make(tmp_path / "new/d/a", 3000)
    (tmp_path / "in").rename(tmp_path / "old")
    (tmp_path / "new").rename(tmp_path / "in")
    extension.update_file_info(file)
    assert run_until(lambda: file.shown == "3.0 kB")
    run_for(0.6)
    make(folder / "a", 5000)
    assert run_until(lambda: file.shown == "5.0 kB")


def test_a_file_that_grows_before_it_is_watched(extension, tmp_path, monkeypatch):
    make(tmp_path / "d/a", 1000)
    watch_more = extension._watches.watch_more
    grown = []

    def grow_first(entry, directories, kept, max_dirs):
        if directories and not grown:
            grown.append(True)
            make(tmp_path / "d/a", 5000)
        return watch_more(entry, directories, kept, max_dirs)

    monkeypatch.setattr(extension._watches, "watch_more", grow_first)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: file.shown == "5.0 kB")


def test_programs_that_write_a_lot_do_not_freeze_nautilus(extension, tmp_path, monkeypatch):
    """They can report changes faster than those are read, so that there is no end."""
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(done(file)) and run_until(lambda: len(extension._watches) == 1)
    watches = extension._watches
    event = watches.EVENT.pack(*watches._owners, watches.MODIFY, 0, 0)
    read = []

    def endless(_descriptor, _size):
        read.append(event)
        if len(read) == 100:
            raise OSError
        return event

    monkeypatch.setattr(os, "read", endless)
    watches._read()
    monkeypatch.undo()
    assert len(read) == 1


@pytest.fixture
def watched(extension, tmp_path, monkeypatch):
    """A fully watched folder, that can't be measured again for a second."""
    make(tmp_path / "in/d/deep/a", 1000)
    file, beside = show(extension, tmp_path / "in/d"), tmp_path / "in/e"
    beside.mkdir()
    extension.get_background_items(FakeFile(tmp_path / "in"))
    entry = extension._entries[file.path]
    assert run_until(lambda: entry.covered)
    entry.next_scan = time.monotonic() + 1
    return file


def test_a_change_while_inside_the_folder_shows_when_back(extension, tmp_path, watched):
    extension.get_background_items(FakeFile(tmp_path / "in/d"))
    make(tmp_path / "in/d/deep/b", 5000)
    run_for(0.3)
    extension.get_background_items(FakeFile(tmp_path / "in"))
    assert run_until(lambda: watched.shown == "6.0 kB")


def test_a_change_while_the_column_is_hidden_shows_later(extension, tmp_path, watched,
                                                         monkeypatch):
    monkeypatch.setattr(FakeVisibility, "showing", False)
    make(tmp_path / "in/d/deep/b", 5000)
    run_for(0.3)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    extension._refresh_folder()
    assert run_until(lambda: watched.shown == "6.0 kB")


def test_a_folder_shown_in_another_window_is_updated(extension, tmp_path, watched):
    beside = show(extension, tmp_path / "in/e")
    extension.get_background_items(FakeFile(tmp_path / "in/d/deep"))   # the second window
    make(tmp_path / "in/d/deep/b", 5000)
    assert run_until(lambda: watched.shown == "6.0 kB")
    assert beside.shown == "0 bytes"


def test_a_directory_made_before_watching_on_a_disk_with_coarse_times(extension, tmp_path,
                                                                      monkeypatch):
    make(tmp_path / "d/a", 1000)
    watch_more = extension._watches.watch_more
    made = []

    def make_first(entry, directories, kept, max_dirs):
        if directories and not made:
            made.append(True)
            (tmp_path / "d/new").mkdir()
        return watch_more(entry, directories, kept, max_dirs)

    monkeypatch.setattr(extension._watches, "watch_more", make_first)
    file = show(extension, tmp_path / "d")
    entry = extension._entries[file.path]
    assert run_until(lambda: entry.covered)
    make(tmp_path / "d/new/b", 5000)
    assert run_until(lambda: file.shown == "6.0 kB")


def test_a_file_changed_through_another_name_shows_after_a_click(extension, tmp_path):
    make(tmp_path / "elsewhere/a", 1000)
    (tmp_path / "in/d").mkdir(parents=True)
    os.link(tmp_path / "elsewhere/a", tmp_path / "in/d/a")
    file = show(extension, tmp_path / "in/d")
    extension.get_background_items(FakeFile(tmp_path / "in"))
    assert run_until(done(file))
    run_for(0.6)
    make(tmp_path / "elsewhere/a", 5000)
    extension.get_background_items(FakeFile(tmp_path / "in"))
    assert run_until(lambda: file.shown == "5.0 kB")
    make(tmp_path / "in/d/b", 1000)   # and what can be seen still shows by itself
    assert run_until(lambda: file.shown == "6.0 kB")


def test_a_file_that_gets_another_name_later_shows_after_a_click(extension, tmp_path,
                                                                 watched):
    extension._entries[watched.path].next_scan = 0
    make(tmp_path / "elsewhere/a", 1000)
    os.link(tmp_path / "elsewhere/a", tmp_path / "in/d/b")
    assert run_until(lambda: watched.shown == "2.0 kB")
    run_for(0.6)
    make(tmp_path / "elsewhere/a", 5000)
    extension.get_background_items(FakeFile(tmp_path / "in"))
    assert run_until(lambda: watched.shown == "6.0 kB")


def test_leaving_thousands_of_folders_does_not_freeze(extension, tmp_path, monkeypatch):
    for number in range(3000):
        (tmp_path / str(number)).mkdir()
    files = [show(extension, tmp_path / str(number)) for number in range(3000)]
    dropped = []
    drop = extension._scanner.drop_unused
    monkeypatch.setattr(extension._scanner, "drop_unused", lambda: dropped.append(1) or drop())
    assert run_until(lambda: any(file.shown != fs.PENDING for file in files))
    files.clear()
    assert run_until(lambda: idle(extension))
    assert len(dropped) < 100


def test_measuring_once_more_waits_for_the_others(extension, tmp_path, monkeypatch):
    """On a slow disk each result could otherwise start a process of its own."""
    where = extension._scanner._command.index(fs.HELPER)
    extension._scanner._command[where] = """if True:
        import os, time
        scandir = os.scandir
        os.scandir = lambda path: time.sleep(0.002) or scandir(path)
        """ + fs.HELPER
    jobs = []
    start = fs.Job.__init__
    monkeypatch.setattr(fs.Job, "__init__", lambda self, *args, **kwargs: jobs.append(1) or start(
        self, *args, **kwargs))
    files = []
    for number in range(400):
        (tmp_path / str(number)).mkdir()
        files.append(show(extension, tmp_path / str(number)))
    entries = extension._entries.values()
    assert run_until(lambda: all(entry.covered for entry in entries), 20)
    assert len(jobs) <= 8   # not one for every few results, which is over 20


def test_waiting_ends_when_the_folder_was_measured_meanwhile(extension, scans, watched):
    entry = extension._entries[watched.path]
    scans.clear()
    extension._wait(entry, 0.1)
    run_for(1.3)
    assert not scans and not entry.timer


def test_a_link_that_leads_elsewhere_is_followed_after_a_click(extension, tmp_path):
    make(tmp_path / "a/d/file", 1000)
    make(tmp_path / "b/d/file", 5000)
    (tmp_path / "link").symlink_to("a")
    extension._watches.limit = extension._scanner.max_directories = 0
    file = show(extension, tmp_path / "link/d")
    extension.get_background_items(FakeFile(tmp_path / "link"))
    assert run_until(done(file))
    (tmp_path / "link").unlink()
    (tmp_path / "link").symlink_to("b")
    run_for(fs.Mounts.TTL)
    extension.get_background_items(FakeFile(tmp_path / "link"))
    assert run_until(lambda: file.shown == "5.0 kB")


def test_changes_before_an_overflow_are_kept(extension, tmp_path, watched, monkeypatch):
    watches, entry = extension._watches, extension._entries[watched.path]
    numbers = list(watches._owners)
    data = b"".join(watches.EVENT.pack(number, watches.IGNORED, 0, 0) for number in numbers)
    data += watches.EVENT.pack(-1, watches.OVERFLOW, 0, 0)
    changed = []
    monkeypatch.setattr(watches, "_on_change", lambda *what: changed.append(what))
    monkeypatch.setattr(os, "read", lambda *_: data)
    watches._read()
    monkeypatch.undo()
    assert changed == [(entry, True)]


def test_folders_no_longer_shown_are_not_measured(extension, scans, tmp_path):
    make(tmp_path / "d/a", 1000)
    files = [show(extension, tmp_path / "d")]
    assert run_until(lambda: len(extension._watches) == 1)
    files.clear()
    scans.clear()
    make(tmp_path / "d/b", 1000)
    assert run_until(lambda: len(extension._watches) == 0)
    assert not scans


@pytest.mark.parametrize("over", ["d", "d/deep"])
def test_a_share_mounted_while_measuring(extension, tmp_path, monkeypatch, held_up, over):
    """The helper may still name directories that are on the share by now."""
    make(tmp_path / "d/deep/a", 1000)
    make(tmp_path / "d/b", 1000)
    file = show(extension, tmp_path / "d")
    file.extension = extension
    run_for(0.2)
    share, mounts = str(tmp_path / over), extension._mounts
    row = ("nfs4", "0:9", "0:9", "nas:/x")
    find = mounts._find
    monkeypatch.setattr(mounts, "_find", lambda path: (
        row if (path + "/").startswith(share + "/") else find(path)))
    if over == "d/deep":
        mounts._inside = {file.path: [(share, *row)]}
    watched, touched, lstat = [], [], os.lstat
    watch_more = extension._watches.watch_more
    monkeypatch.setattr(extension._watches, "watch_more", lambda entry, directories, *rest: (
        watched.extend(directories), watch_more(entry, directories, *rest))[1])
    monkeypatch.setattr(os, "lstat", lambda path, **kwargs: (
        touched.append(str(path)), lstat(path, **kwargs))[1])
    mounts.on_change()
    held_up.touch()
    if over == "d":
        assert run_until(lambda: file.shown == fs.NOT_MEASURED and idle(extension))
    else:   # the next one leaves the share out and marks the total as partial
        assert run_until(lambda: file.shown == "≥ 1.0 kB" and idle(extension))
    run_for(0.5)
    assert not [path for path in watched + touched if (path + "/").startswith(share + "/")]
    assert file.shown == (fs.NOT_MEASURED if over == "d" else "≥ 1.0 kB")


def test_a_disk_mounted_inside_is_noticed(extension, tmp_path, monkeypatch):
    make(tmp_path / "d/a", 1000)
    make(tmp_path / "d/disk/b", 5000)
    monkeypatch.setattr(fs.Walk, "skip", {str(tmp_path / "d/disk")})
    file = show(extension, tmp_path / "d")
    assert run_until(done(file))
    run_for(0.3)
    file.extension = extension
    before = extension._entries[file.path].next_scan
    extension._mounts.on_change()
    run_for(0.3)
    assert extension._entries[file.path].next_scan == before
    extension._mounts._inside = {file.path: [
        (file.path + "/disk", "ext4", (b"8:9", b"/"), "8:9", "/dev/sdz")]}
    extension._mounts.on_change()
    assert run_until(lambda: extension._entries[file.path].next_scan > before)


def test_a_share_mounted_over_a_folder_is_noticed(extension, tmp_path, monkeypatch):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    file.extension = extension
    assert run_until(done(file))
    run_for(0.3)
    make(tmp_path / "d/b", 1000)
    assert run_until(lambda: file.shown == "2.0 kB")
    assert extension._entries[file.path].watches
    monkeypatch.setattr(fs.Mounts, "_find",
                        lambda *_args: ("nfs4", "0:9", "0:9", "nas:/x"))
    extension._mounts.on_change()
    assert not extension._entries[file.path].watches
    assert run_until(lambda: file.shown == fs.NOT_MEASURED)
    asked = []
    monkeypatch.setattr(file, "invalidate_extension_info", lambda: asked.append(1))
    extension._refresh_all()
    run_for(0.3)
    assert not extension._entries[file.path].watches and not asked and idle(extension)


@pytest.mark.parametrize("how", ["ends", "does not start"])
def test_a_failed_scan_does_not_count_as_up_to_date(extension, tmp_path, how):
    folder = FakeFile(tmp_path)
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    extension.get_background_items(folder)
    assert run_until(done(file))
    works = extension._scanner._command
    extension._scanner._command = ["false" if how == "ends" else "/no/such/program"]
    make(tmp_path / "d/b", 1000)
    run_for(0.5)
    assert file.shown == "1.0 kB" and idle(extension)
    extension._scanner._command = works
    extension.get_background_items(folder)
    assert run_until(lambda: file.shown == "2.0 kB")


def test_the_open_folder_itself_is_not_measured(extension, scans, tmp_path):
    """Nautilus keeps its file, and those of the folders above it."""
    make(tmp_path / "a/b/c", 1000)
    files = [show(extension, tmp_path / "a")]
    root = extension._entries["/"] = fs.Entry("/")
    extension.get_background_items(FakeFile(tmp_path))
    assert not extension._showing(root)
    assert run_until(done(files[0]))
    extension.get_background_items(FakeFile(tmp_path / "a/b"))
    run_for(0.2)
    scans.clear()
    make(tmp_path / "a/b/d", 1000)
    run_for(0.4)
    assert not scans
    extension.get_background_items(FakeFile(tmp_path))   # back again
    assert run_until(lambda: files[0].shown == "2.0 kB")


def test_paths_that_are_too_long_for_one_command_are_split(extension, tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "MAX_BATCH_BYTES", len(str(tmp_path)) * 3)
    files = []
    for name in range(9):
        make(tmp_path / str(name) / "a", 1000)
        files.append(show(extension, tmp_path / str(name)))
    assert run_until(lambda: all(file.shown == "1.0 kB" for file in files))


def test_very_many_folders_do_not_freeze_nautilus(extension, tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "MAX_ENTRIES", 100)
    extension._prune_at = 100
    looked = []
    monkeypatch.setattr(fs.Entry, "files", lambda self: looked.append(1) or [self])
    monkeypatch.setattr(fs.Scanner, "add", lambda *_args: None)
    (tmp_path / "x").mkdir()
    for number in range(2000):
        extension._entries[str(number)] = fs.Entry(str(number))
        extension._prune()
    assert len(looked) < 2 * 2000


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


@pytest.mark.parametrize("saved, left", [("1.3.5", 0), ("now", 8000), ("damaged", 0)])
def test_which_saved_rests_count(extension, tmp_path, monkeypatch, saved, left):
    """Up to 1.3.5 they could be a week. Now more than an hour is right if measuring took long."""
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1")
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    (tmp_path / "d").mkdir()
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: idle(extension) and done(file)())
    entry = extension._entries[file.path]
    extension._scanner._finish(entry, 1000, False, 2_000_000)
    until, which = extension._saved.rest(file.path)
    if saved == "1.3.5":
        which = " ".join(map(str, ("boot 1", *entry.identity)))
    elif saved == "damaged":
        until = float("inf")
    extension._saved.set(file.path, (1000, False), (until, which))
    for _ in range(2):   # it must not start again each time
        entry.next_scan = 0
        extension._go_on_resting(entry)
        rest = entry.next_scan - time.monotonic() if entry.next_scan else 0
        assert left - 5 < rest <= left


@pytest.mark.parametrize("what", ["same", "replaced", "plugged in again", "not spinning"])
def test_a_spinning_disk_rests_on_after_a_restart(extension, scans, tmp_path, monkeypatch, what):
    """Nautilus ends soon after its last window is closed."""
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", what != "not spinning"))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1", raising=False)
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: file.shown == "1.0 kB" and idle(extension))
    entry = extension._entries[file.path]
    extension._scanner._finish(entry, 1000, False, 60_000)   # as if it had taken a minute
    assert run_until(lambda: len(fs.SavedSizes()._sizes.get(file.path, ()))
                     == (2 if what == "not spinning" else 4))
    make(tmp_path / "d/b", 1000)
    if what == "replaced":
        (tmp_path / "d").rename(tmp_path / "old")
        make(tmp_path / "d/a", 2000)
    elif what == "plugged in again":
        monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 2")
    del file
    scans.clear()
    restarted = fs.FolderSizeNautilusExtension()
    file = show(restarted, tmp_path / "d")
    assert file.shown == "1.0 kB"
    if what == "same":
        restarted.get_background_items(FakeFile(tmp_path))
        run_for(0.4)
        assert not scans and file.shown == "1.0 kB"
        left = restarted._entries[file.path].next_scan - time.monotonic()
        assert 2900 < left < 3000
    else:
        assert run_until(lambda: file.shown == "2.0 kB")


def test_a_long_rest_is_saved_before_nautilus_ends(extension, tmp_path, monkeypatch):
    """It ends 10 seconds after its last window, and large folders are finished last."""
    monkeypatch.setattr(fs, "SAVE_INTERVAL", 60)
    monkeypatch.setattr(fs, "SOON_INTERVAL", 1, raising=False)
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1", raising=False)
    files = [show(extension, tmp_path / name) for name in "ab" if not (tmp_path / name).mkdir()]
    assert run_until(lambda: idle(extension) and len(fs.SavedSizes()._sizes) == 2)
    for number, file in enumerate(files):   # the first waits its turn, the second can't
        extension._scanner._finish(extension._entries[file.path], 5000, False, number * 60_000)
    assert run_until(lambda: fs.SavedSizes().get(files[1].path) == (5000, False), 2)
    assert fs.SavedSizes().rest(files[1].path)


@pytest.mark.parametrize("link", [True, False])
def test_saving_a_rest_does_not_start_another_scan(extension, scans, tmp_path, monkeypatch, link):
    """The folder with the saved sizes can be in view itself."""
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(tmp_path / "home/cache"))
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 10 ** 6)
    monkeypatch.setattr(fs, "SPINNING_MAX_INTERVAL", 0.3)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1", raising=False)
    finish = fs.Scanner._finish   # each takes some time, which small ones here don't
    monkeypatch.setattr(fs.Scanner, "_finish", lambda self, entry, size, partial=False, took=0,
                        *rest, **kwargs: finish(self, entry, size, partial, max(took, 1), *rest, **kwargs))
    make(tmp_path / "home/store/a", 1000)
    if link:
        (tmp_path / "home/cache").symlink_to("store")
    else:
        (tmp_path / "home/store").rename(tmp_path / "home/cache")
    cache = "store" if link else "cache"
    make(tmp_path / "home/other/a", 1000)
    extension = fs.FolderSizeNautilusExtension()
    files = [show(extension, tmp_path / "home" / name) for name in (cache, "other")]
    run_for(3)
    count = len(scans)
    run_for(2)
    assert len(scans) == count
    assert all(fs.SavedSizes().rest(file.path) for file in files)
    make(tmp_path / "home/cache/b", 1_000_000)   # other changes there still show by themselves
    assert run_until(lambda: files[0].shown == "1.0 MB")


def test_such_a_disk_mounted_over_a_folder(extension, tmp_path, monkeypatch, scans):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    file.extension = extension
    assert run_until(lambda: file.shown == "1.0 kB" and idle(extension))
    run_for(0.3)
    scans.clear()
    monkeypatch.setattr(fs.Mounts, "is_measured", lambda *_args: False)
    asked = []
    monkeypatch.setattr(file, "invalidate_extension_info", lambda: (
        asked.append(1), FakeFile.invalidate_extension_info(file)))
    for _ in range(3):
        extension._request(extension._entries[file.path])
        run_for(0.1)
    assert file.shown == fs.NOT_MEASURED and not scans
    extension._refresh_all()
    run_for(0.1)
    assert len(asked) == 1
    monkeypatch.undo()
    monkeypatch.setattr(extension._mounts, "around", lambda _path: ("it was unmounted", []))
    extension._mounts_changed()
    assert run_until(lambda: file.shown == "1.0 kB")


@pytest.mark.parametrize("before", [True, False])
def test_a_share_mounted_while_waiting(extension, tmp_path, monkeypatch, endless, before):
    """Others are measured first, and then the folder isn't one on a disk any more."""
    start = fs.Scanner._start
    monkeypatch.setattr(fs.Scanner, "_start", lambda *_args: None)
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    file.extension = extension
    if before:
        run_for(0.1)
    monkeypatch.setattr(extension._mounts, "is_measured", lambda _path: False)
    extension._mounts_changed()
    monkeypatch.setattr(fs.Scanner, "_start", start)
    extension._scanner._start_all()
    assert run_until(lambda: file.shown == fs.NOT_MEASURED and idle(extension))
    # The extension of an earlier test may still be measuring its own folder.
    assert not [job for job in endless if any(e.path == file.path for e in job.entries.values())]


def test_measured_again_after_a_link_led_elsewhere(extension, tmp_path, monkeypatch):
    make(tmp_path / "a/d/x", 1000)
    make(tmp_path / "b/d/x", 1000)
    (tmp_path / "link").symlink_to("a")
    file = show(extension, tmp_path / "link/d")
    file.extension = extension
    assert run_until(lambda: file.shown == "1.0 kB" and idle(extension))
    monkeypatch.setattr(extension._mounts, "is_measured",
                        lambda path: path != str(tmp_path / "b/d"))
    entry = extension._entries[file.path]
    for name, shown in (("b", fs.NOT_MEASURED), ("a", "2.0 kB")):
        make(tmp_path / "a/d/y", 1000)
        (tmp_path / "link").unlink()
        (tmp_path / "link").symlink_to(name)
        extension._mounts._real_at = float("-inf")
        entry.next_scan = 0
        extension._request(entry)
        assert run_until(lambda shown=shown: file.shown == shown)


def test_a_share_that_is_unmounted_is_noticed(extension, tmp_path, monkeypatch, scans):
    """It was there before Nautilus showed the folder."""
    make(tmp_path / "nas/a", 1000)
    path, mounts = str(tmp_path / "nas"), extension._mounts
    find = mounts._find
    row = ("nfs4", "0:9", "0:9", "nas:/x")
    mounts._table[path] = row
    monkeypatch.setattr(mounts, "_find", lambda each: (
        row if (each + "/").startswith(path + "/") else find(each)))
    file = show(extension, path)
    file.extension = extension
    extension._refresh_all()
    run_for(0.3)
    assert file.shown == fs.NOT_MEASURED and not scans
    del mounts._table[path]
    monkeypatch.undo()
    extension._mounts_changed()
    assert run_until(lambda: file.shown == "1.0 kB")


def test_what_is_mounted_inside_does_not_keep_a_folder_from_being_watched(extension, tmp_path,
                                                                           scans):
    make(tmp_path / "d/a", 1000)
    make(tmp_path / "d/nas/b", 1000)
    path = str(tmp_path / "d")
    extension._mounts._inside[path] = [(path + "/nas", "nfs4", (b"0:9", b"/"), "0:9", "nas:/x")]
    file = show(extension, path)
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: extension._entries[path].covered)
    assert file.shown == "≥ 1.0 kB"
    count = len(scans)
    run_for(0.4)
    extension.get_background_items(FakeFile(tmp_path))
    run_for(0.2)
    assert len(scans) == count


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1)])
def test_a_disk_mounted_twice_inside_counts_once(extension, tmp_path, monkeypatch, order):
    """Also if the folders inside, which hold one of the two each, are shown as well."""
    paths = [str(tmp_path / name) for name in ("d", "d/a", "d/b")]
    twice = [(f"{path}/disk", "ext4", (b"8:9", b"/"), "8:9", "/dev/sdx9") for path in paths[1:]]
    extension._mounts._inside.update(zip(paths, (twice, twice[:1], twice[1:])))
    commands = []
    start = fs.Job.__init__

    def spy(self, command, *args, **kwargs):
        commands.append(command)
        start(self, command, *args, **kwargs)

    monkeypatch.setattr(fs.Job, "__init__", spy)
    for path in paths:
        make(tmp_path / path / "disk/x", 1000)
    files = [show(extension, paths[index]) for index in order]
    assert run_until(lambda: all(done(file)() for file in files) and idle(extension))
    def included_in(command):
        start_idx = command.index(str(extension._scanner.max_directories)) + 2
        skipped, included = map(int, command[start_idx:start_idx + 2])
        first_inc = start_idx + 4 + skipped
        return command[first_inc:first_inc + included]

    of_all = [command for command in commands if paths[0] in command]
    assert of_all and all(twice[0][0] in included_in(command)
                          and twice[1][0] not in included_in(command)
                          for command in of_all)
    assert any(twice[1][0] in included_in(command) for command in commands if paths[2] in command)
    first = [next(index for index, command in enumerate(commands) if path in command)
             for path in paths]
    assert first[0] > max(first[1:])   # the small ones don't wait for the one around them


def test_folders_that_need_different_disks_are_measured_apart(extension, monkeypatch):
    """Whichever of the two would enter a disk that the other must not."""
    entries = [fs.Entry("/d"), fs.Entry("/d/a")]
    monkeypatch.setattr(extension._mounts, "around",
                        lambda _path: (None, [("/d/a/1",), ("/d/a/2",)]))
    for disks, skipped in (
            ({"/d": ["/d/a/1"], "/d/a": []}, {"/d": ["/d/a/2"], "/d/a": ["/d/a/1", "/d/a/2"]}),
            ({"/d": [], "/d/a": ["/d/a/1"]}, {"/d": ["/d/a/1", "/d/a/2"], "/d/a": ["/d/a/2"]})):
        monkeypatch.setattr(extension._mounts, "disks_inside", disks.get)
        monkeypatch.setattr(extension._mounts, "skipped_inside", skipped.get)
        assert extension._scanner._fit_together(entries) == (
            [entries[1]], set(disks["/d/a"]), set(skipped["/d/a"]))


def test_measuring_stops_when_only_the_open_folder_is_left(extension, tmp_path, held_up):
    """Nautilus keeps the file of the open folder, though no window shows it any more."""
    for name in "ab":
        make(tmp_path / name / "x", 1000)
    files = [show(extension, tmp_path / name) for name in "ab"]
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: extension._scanner._disks["disk"].jobs)
    del files[1]
    extension.get_background_items(FakeFile(tmp_path / "a"))
    assert run_until(lambda: not extension._scanner._disks["disk"].jobs)
    held_up.touch()
    files.append(show(extension, tmp_path / "b"))   # and back
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: [file.shown for file in files] == ["1.0 kB"] * 2)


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
    assert len(scans) == 3   # each watched before its scan


def test_change_during_a_scan_is_measured_again(extension, scans, tmp_path):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    extension.update_file_info(file)
    assert run_until(lambda: len(scans) == 2)
    run_for(0.4)
    assert len(scans) == 2   # watched before its scan


def test_very_many_folders_are_measured_in_a_few_jobs(extension, tmp_path, monkeypatch,
                                                      endless):
    monkeypatch.setattr(fs, "MAX_BATCH", 2)
    files = []
    for name in range(40):
        (tmp_path / str(name)).mkdir()
        files.append(show(extension, tmp_path / str(name)))
    run_for(0.1)
    assert 0 < len(endless) <= fs.MAX_JOBS


def test_leaving_a_folder_stops_its_scans(extension, tmp_path, endless):
    files = []
    for name in "abc":
        make(tmp_path / "in" / name / "x", 1)
        files.append(show(extension, tmp_path / "in" / name))
    assert run_until(lambda: endless)
    files.clear()
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: idle(extension))
    assert len(endless) == 1 and state(endless[0]) is None


@pytest.fixture
def held_up(monkeypatch, tmp_path_factory):
    """The helper starts measuring only once the value, a file, is there."""
    gate = tmp_path_factory.mktemp("gate") / "open"
    start = fs.Job.__init__

    def spy(self, command, *args, **kwargs):
        wait = ["sh", "-c", f'while [ ! -e "{gate}" ]; do sleep 0.02; done; exec "$@"', "sh"]
        start(self, [*wait, *command], *args, **kwargs)

    monkeypatch.setattr(fs.Job, "__init__", spy)
    yield gate
    gate.touch()


@pytest.mark.parametrize("what", ["d", "parent", "back"])
def test_renamed_while_being_measured_for_long(extension, tmp_path, held_up, what):
    make(tmp_path / "parent/d/a", 1000)
    file = show(extension, tmp_path / "parent/d")
    extension.get_background_items(FakeFile(tmp_path / "parent"))
    run_for(0.2)
    new = tmp_path / ("other/d" if what == "parent" else "parent/e")
    if what == "parent":
        new.parent.parent.joinpath("parent").rename(new.parent)
    else:
        (tmp_path / "parent/d").rename(new)
    file.path = str(new)
    run_for(0.3)
    if what == "back":
        new.rename(tmp_path / "parent/d")
        file.path = str(tmp_path / "parent/d")
        run_for(0.3)
    held_up.touch()
    assert run_until(lambda: file.shown == "1.0 kB")


@pytest.mark.parametrize("running", [True, False])
def test_hidden_for_a_while_without_being_told(extension, tmp_path, held_up, running):
    """Such as when the columns of only this folder were changed."""
    make(tmp_path / "in/d/a", 1000)
    file = show(extension, tmp_path / "in/d")
    extension.get_background_items(FakeFile(tmp_path / "in"))
    if running:
        run_for(0.2)
    FakeVisibility.showing = False
    run_for(0.4)
    held_up.touch()
    run_for(0.2)
    assert file.shown == fs.PENDING and idle(extension)
    FakeVisibility.showing = True
    assert run_until(lambda: file.shown == "1.0 kB")
    assert run_until(lambda: not extension._scanner._looking)   # nothing is left to look for


def test_renamed_while_the_column_was_hidden(extension, tmp_path, held_up):
    make(tmp_path / "in/d/a", 1000)
    file = show(extension, tmp_path / "in/d")
    extension.get_background_items(FakeFile(tmp_path / "in"))
    run_for(0.2)
    (tmp_path / "in/d").rename(tmp_path / "in/e")
    file.path = str(tmp_path / "in/e")
    FakeVisibility.showing = False
    run_for(0.4)
    held_up.touch()
    FakeVisibility.showing = True
    assert run_until(lambda: file.shown == "1.0 kB")


def test_expanded_folders_are_measured_while_another_window_is_used(extension, tmp_path,
                                                                    monkeypatch, endless):
    """The column is on for the open folder only, not for those expanded inside it."""
    monkeypatch.setattr(FakeVisibility, "showing_in",
                        lambda _self, folder: folder == str(tmp_path / "a"))
    (tmp_path / "a/b/c").mkdir(parents=True)
    extension.get_background_items(FakeFile(tmp_path / "a"))
    file = show(extension, tmp_path / "a/b/c")
    assert run_until(lambda: endless and state(endless[0]) == "S")
    extension.get_background_items(FakeFile(tmp_path / "elsewhere"))
    run_for(0.4)
    assert state(endless[0]) == "S" and file.shown == fs.PENDING


def test_looking_ends_when_the_column_stays_hidden(extension, tmp_path, monkeypatch, endless):
    """So that a disk that nobody looks at isn't asked anything."""
    monkeypatch.setattr(fs, "RETURN_LOOKS", 5)
    file = show(extension, tmp_path)
    assert run_until(lambda: endless)
    FakeVisibility.showing = False
    assert run_until(lambda: idle(extension) and not extension._scanner._looking)
    assert file.shown == fs.PENDING


def test_looking_ends_when_a_window_without_the_column_is_closed(extension, tmp_path, endless):
    file = show(extension, tmp_path)
    extension.get_background_items(FakeFile(tmp_path.parent))
    assert run_until(lambda: endless)
    FakeVisibility.showing = False
    assert run_until(lambda: idle(extension) and extension._scanner._interrupted)
    del file
    assert run_until(lambda: not extension._scanner._looking)


@pytest.mark.parametrize("how", ["closed", "hidden"])
def test_measuring_stops_when_nobody_can_see_it(extension, tmp_path, monkeypatch, endless, how):
    """Nautilus doesn't tell of either, and a USB disk should come to rest."""
    monkeypatch.setattr(fs, "LOOK_TIME", 0.05, raising=False)
    for name in "ab":   # one window shows both, and another the one beside them
        make(tmp_path / name / "x", 1000)
    files = [show(extension, tmp_path / name) for name in "ab"]
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: endless and state(endless[0]) == "S")
    run_for(0.3)
    assert state(endless[0]) == "S"
    if how == "closed":
        files.clear()
    else:
        FakeVisibility.showing = False
    assert run_until(lambda: idle(extension), 2)
    assert [state(job) for job in endless] == [None] * len(endless)
    count = len(endless)
    run_for(0.3)
    assert len(endless) == count   # and it isn't started again
    assert not extension._watches
    if how == "hidden":
        FakeVisibility.showing = True
        extension._visibility.on_change()
        assert run_until(lambda: len(endless) > count)


def test_going_inside_does_not_stop_measuring(extension, tmp_path, monkeypatch, endless):
    """Another window may still show the folder, and nothing would start it again."""
    monkeypatch.setattr(fs, "LOOK_TIME", 0.05)
    (tmp_path / "d").mkdir()
    file = show(extension, tmp_path / "d")
    extension.get_background_items(FakeFile(tmp_path))
    assert run_until(lambda: endless and state(endless[0]) == "S")
    extension.get_background_items(FakeFile(tmp_path / "d"))
    run_for(0.4)
    assert state(endless[0]) == "S" and file.shown == fs.PENDING


def test_a_change_of_view_does_not_stop_measuring(extension, tmp_path, monkeypatch, endless):
    monkeypatch.setattr(fs, "LOOK_TIME", 0.1)
    file = show(extension, tmp_path)
    extension.get_background_items(FakeFile(tmp_path.parent))
    assert run_until(lambda: endless and state(endless[0]) == "S")
    FakeVisibility.showing = False
    assert run_until(lambda: endless[0].hidden_looks)
    FakeVisibility.showing = True
    run_for(0.4)
    assert state(endless[0]) == "S" and file.shown == fs.PENDING


def test_a_pause_is_not_counted_as_work(tmp_path):
    """Else the folder would rest 50 times as long as something else was measured."""
    for i in range(20):
        make(tmp_path / "d" / str(i) / "x", 1)
    slow = "import os, time; scandir = os.scandir; " \
        "os.scandir = lambda path: time.sleep(0.05) or scandir(path); "
    helper = subprocess.Popen(
        [sys.executable, "-c", slow + fs.HELPER, os.path.dirname(fs.__file__),
         fs.__version__, "100", "1", "0", "0", "0", "1", str(tmp_path / "d")],
        stdout=subprocess.PIPE)
    time.sleep(0.6)   # it takes 1 s
    helper.send_signal(signal.SIGSTOP)
    time.sleep(3)
    helper.send_signal(signal.SIGCONT)
    results, _ = fs.unpack(helper.communicate()[0])
    [(_, (size, _, milliseconds, *_))] = results
    assert size == 20 and 800 < milliseconds < 2500


def test_spinning_disks_are_spared(tmp_path, monkeypatch, tmp_path_factory):
    """One process there, and a rest of 50 times what measuring took, up to an hour."""
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(tmp_path_factory.mktemp("c")))
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(fs, "WORKERS", 4)
    monkeypatch.setattr(fs.Mounts, "disk", lambda _self, path: (path, "/spinning/" in path))
    commands = []
    start = fs.Job.__init__

    def spy(self, command, *args, **kwargs):
        commands.append(command)
        start(self, command, *args, **kwargs)

    monkeypatch.setattr(fs.Job, "__init__", spy)
    extension = fs.FolderSizeNautilusExtension()
    for name, workers, factor in (("fast", "4", 20), ("spinning", "1", 50)):
        (tmp_path / name / "d").mkdir(parents=True)
        file = show(extension, tmp_path / name / "d")
        assert run_until(done(file))
        after = commands[-1].index(str(extension._scanner.max_directories))
        assert commands[-1][after + 1] == workers
        entry = extension._entries[file.path]
        for seconds in (1, 60, 200, 2000):
            extension._scanner._finish(entry, 1, False, seconds * 1000)
            expected = max(seconds * 4, min(seconds * factor, 120 if factor == 20 else 3600))
            assert abs(entry.next_scan - time.monotonic() - expected) < 1


def test_a_disk_that_would_have_to_jump_is_left_alone(extension, tmp_path, monkeypatch, scans):
    make(tmp_path / "d/a", 1000)
    monkeypatch.setattr(fs.Mounts, "is_measured", lambda *_args: False)
    file, inside = show(extension, tmp_path / "d"), show(extension, tmp_path / "d/a")
    extension.get_background_items(FakeFile(tmp_path))
    run_for(0.3)
    assert (file.shown, inside.shown) == (fs.NOT_MEASURED, "1.0 kB")
    assert not scans and not extension._watches


def test_a_link_that_leads_to_such_a_disk_later(extension, tmp_path, monkeypatch, scans):
    for name in "ab":
        make(tmp_path / name / "d/x", 1000)
    (tmp_path / "link").symlink_to("a")
    file = show(extension, tmp_path / "link/d")
    file.extension = extension
    assert run_until(lambda: file.shown == "1.0 kB" and idle(extension))
    run_for(0.3)
    count = len(scans)
    monkeypatch.setattr(fs.Mounts, "is_measured",
                        lambda _self, path: path != str(tmp_path / "b/d"))
    (tmp_path / "link").unlink()
    (tmp_path / "link").symlink_to("b")
    extension._mounts._real_at = float("-inf")
    extension._request(extension._entries[file.path])
    assert run_until(lambda: file.shown == fs.NOT_MEASURED)
    assert len(scans) == count


def test_measuring_ends_with_nautilus(tmp_path):
    make(tmp_path / "d/a", 1)
    command = "import os, sys; sys.path.insert(0, sys.argv.pop(1)); import folder_size as fs; " \
        "fs.Walk.parent = 0; fs.Walk([(0, sys.argv[1], 0)]).go(9)"
    ended = subprocess.run([sys.executable, "-", os.path.dirname(fs.__file__),
                            str(tmp_path)], input=command, text=True, check=False)
    assert ended.returncode == 1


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


def test_the_helper_leaves_room_for_other_programs(tmp_path):
    scanner = fs.Scanner(fs.Mounts(), lambda _entry: True, None, None)
    prefix = scanner._command[:scanner._command.index("-I") - 1]
    asked = subprocess.check_output([*prefix, "ionice"], text=True)
    assert asked.strip() == "idle"
    make(tmp_path / "a", 1)
    command = "import os, sys; sys.path.insert(0, sys.argv.pop(1)); import folder_size as fs; " \
        "fs.main(*sys.argv[1:]); print(os.nice(0), file=sys.stderr)"
    ended = subprocess.run([sys.executable, "-", os.path.dirname(fs.__file__),
                            fs.__version__, "9", "1", "0", "0", "0", "1", str(tmp_path)],
                           input=command.encode(), capture_output=True, check=True)
    assert int(ended.stderr.split()[-1]) == os.nice(0) + fs.NICENESS


@pytest.mark.parametrize("seed", range(int(os.environ.get("STRESS", "1"))))
def test_sizes_are_right_after_much_has_changed(extension, tmp_path, seed):
    """STRESS=50 in the environment tries it 50 times, differently."""
    choose = random.Random(seed)
    tops = [tmp_path / "in" / name for name in "abcdef"]
    for top in tops:
        make(top / "file", 100)
    files = {top: show(extension, top) for top in tops}
    # Or it is another window that shows them, and this one has gone somewhere else.
    extension.get_background_items(FakeFile(tmp_path / choose.choice(["in", "elsewhere"])))

    def show_column(showing):
        if showing != FakeVisibility.showing:
            FakeVisibility.showing = showing
            extension._visibility.on_change()

    def notice(top):
        """Nautilus tells of a new folder. The watches should do without, but there are none
        while the column is hidden."""
        if not extension._entries[str(top)].watches:
            GLib.timeout_add(100, lambda: extension.update_file_info(files[top]))

    def change():
        directories = [path for path in (tmp_path / "in").rglob("*") if path.is_dir()]
        directory = choose.choice(directories)
        name = directory / str(choose.randrange(9))
        what = choose.randrange(6)
        if what < 2 and not name.exists():
            make(name / "deep" / "x", choose.randrange(9999))
        elif what < 4 and not name.is_dir():
            with open(name, "ab") as file:
                file.write(bytes(choose.randrange(9999)))
        elif what == 4:
            shutil.rmtree(directory)
            if directory in tops:
                make(directory / "again", choose.randrange(9999))
                notice(directory)
        elif directory in tops:   # another takes its place
            make(tmp_path / "new" / "deep" / "x", choose.randrange(9999))
            directory.rename(tmp_path / f"old{choose.random()}")
            (tmp_path / "new").rename(directory)
            notice(directory)
        else:   # to another folder
            directory.rename(choose.choice(tops) / f"moved{choose.random()}")

    for _ in range(40):
        for _ in range(choose.randrange(4)):
            change()
        if choose.random() < 0.2:
            show_column(not FakeVisibility.showing)
        run_for(choose.choice([0, 0.01, 0.05, 0.15]))
    show_column(True)

    def right():
        for top, file in files.items():
            size = sum(path.stat().st_size for path in top.rglob("*") if path.is_file())
            if not file.attributes[fs.ATTRIBUTE] == fs.format_total(size):
                return False
        return True

    assert run_until(right)   # without a click
    assert run_until(lambda: all(entry.covered for entry in extension._entries.values()))
    for directory in list((tmp_path / "in").rglob("*")):
        if directory.is_dir():
            make(directory / "last", 1)
            run_for(0.03)
    assert run_until(right)


def test_root_deleted_before_scandir_is_unknown(tmp_path, monkeypatch):
    root = tmp_path / "gone"
    root.mkdir()
    real_open = os.open

    def vanish(path, flags, *args, **kwargs):
        if str(path) == str(root):
            raise FileNotFoundError(str(root))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", vanish)
    res = [item for item in fs.measure([str(root)], 1) if isinstance(item, tuple)]
    assert res == [(0, None)]


def test_unmounted_subvolume_is_partial_but_watched(tmp_path, monkeypatch):
    make(tmp_path / "d/a", 1000)
    make(tmp_path / "d/sub/b", 2000)
    sub = str(tmp_path / "d/sub")
    real_lstat = os.lstat

    class FakeStat:
        def __init__(self, info, dev):
            self.st_mode = info.st_mode
            self.st_dev = dev
            self.st_ino = info.st_ino
            self.st_nlink = info.st_nlink
            self.st_size = info.st_size

    monkeypatch.setattr(os, "lstat", lambda path, *a, **kw: (
        FakeStat(real_lstat(path, *a, **kw), 999999)
        if str(path) == sub or (str(path) == "sub" and kw.get("dir_fd") is not None)
        else real_lstat(path, *a, **kw)))
    monkeypatch.setattr(fs.Walk, "limit", 10)
    res = list(fs.measure([str(tmp_path / "d")], 1))
    _, (size, partial, _ms, complete, _dirs) = [item for item in res if isinstance(item, tuple)][0]
    assert (size, partial, complete) == (1000, True, True)
    # Marked in Walk.skip: Walk itself reports exact/complete; Mounts.has_unmeasured_inside adds >=.
    monkeypatch.setattr(fs.Walk, "skip", frozenset({sub}))
    res = list(fs.measure([str(tmp_path / "d")], 1))
    _, (size, partial, _ms, complete, _dirs) = [item for item in res if isinstance(item, tuple)][0]
    assert (size, partial, complete) == (1000, False, True)


def test_mixed_spinning_jobs_resume_paused_job(tmp_path, monkeypatch, endless):
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(fs, "MAX_JOBS", 3)
    cache = tmp_path / "cache"
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    ext = fs.FolderSizeNautilusExtension()
    spinning = True
    monkeypatch.setattr(ext._mounts, "disk_to_spare", lambda _p: ("disk", spinning))
    files = []
    for name in "abc":
        (tmp_path / name).mkdir()
        files.append(show(ext, tmp_path / name))
        run_for(0.05)
        if name == "b":
            spinning = False   # simulate unmounting nested HDD before job 2 starts
    assert run_until(lambda: len(endless) == 2)
    job0, job1 = endless
    assert job0.paused and not job1.paused
    run_for(0.2)
    assert len(endless) == 2   # non-spinning job waits until spinning jobs finish
    job1._process.force_exit()
    assert run_until(lambda: job1 not in ext._scanner._disks["disk"].jobs and not job0.paused)
    assert len(endless) == 2 and state(job0) != "T"
    job0._process.force_exit()
    assert run_until(lambda: len(endless) == 3 and not endless[2].paused)
    assert files


def test_shown_in_is_cleared_when_opening_parent_with_column_hidden(extension, tmp_path,
                                                                   monkeypatch, scans):
    make(tmp_path / "a/b/c/x", 1000)
    shown_map = {str(tmp_path / "a"): True, str(tmp_path / "a/b"): False}
    monkeypatch.setattr(FakeVisibility, "showing_in",
                        lambda _self, folder: shown_map.get(folder, True))
    ext = extension
    ext.get_background_items(FakeFile(tmp_path / "a"))
    file = show(ext, tmp_path / "a/b/c")
    assert run_until(done(file))
    entry = ext._entries[file.path]
    assert entry.shown_in == str(tmp_path / "a")
    ext.get_background_items(FakeFile(tmp_path / "a/b"))
    scans.clear()
    assert not ext._showing(entry)
    assert entry.shown_in is None


def test_hiding_column_unwatches_covered_entries(extension, tmp_path):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    entry = extension._entries[file.path]
    assert run_until(lambda: entry.covered) and entry.watches
    FakeVisibility.showing = False
    extension._refresh_all()
    assert not entry.watches and not entry.covered and not extension._watches


def test_watches_budget_ignores_dead_and_shared_wds(tmp_path):
    watches = fs.Watches(lambda *_a: None)
    watches.limit = 4
    dirs = []
    for i in range(6):
        d = tmp_path / f"d{i}"
        d.mkdir()
        dirs.append(str(d))
    a, b = fs.Entry(dirs[0]), fs.Entry(dirs[1])
    assert watches.watch(a, dirs[:2])
    assert watches.watch(b, dirs[:4])
    # Stale wd number left in a.watches must not inflate reclaimable room.
    a.watches.add(999999)
    assert not watches.watch(a, dirs[4:])
    assert len(watches) <= 4
    watches.watch(a, [])
    watches.watch(b, [])
    # Init closes fd if LIMIT_FILE fails.
    old_limit = fs.Watches.LIMIT_FILE
    fs.Watches.LIMIT_FILE = str(tmp_path / "nonexistent")
    try:
        broken = fs.Watches(lambda *_a: None)
        assert broken.limit == 0 and broken._fd == -1
    finally:
        fs.Watches.LIMIT_FILE = old_limit


def test_symlink_retargeting_unwatches_and_refreshes_identity(extension, tmp_path, monkeypatch):
    for name in "ab":
        make(tmp_path / name / "d/x", 1000)
    (tmp_path / "link").symlink_to("a")
    file = show(extension, tmp_path / "link/d")
    entry = extension._entries[file.path]
    assert run_until(lambda: entry.covered) and entry.watches
    # Repoint to another local folder and call _request directly: identity must refresh.
    (tmp_path / "link").unlink()
    (tmp_path / "link").symlink_to("b")
    extension._mounts._real_at = float("-inf")
    entry.next_scan = 0
    extension._request(entry)
    b_info = os.lstat(tmp_path / "b/d")
    assert entry.real == str(tmp_path / "b/d")
    assert entry.identity == (b_info.st_dev, b_info.st_ino)
    # Repoint to an unmeasured folder and call _text_for: watches must be released.
    assert run_until(lambda: entry.covered)
    monkeypatch.setattr(fs.Mounts, "is_measured", lambda _self, p: p != str(tmp_path / "a/d"))
    (tmp_path / "link").unlink()
    (tmp_path / "link").symlink_to("a")
    extension._mounts._real_at = float("-inf")
    extension.update_file_info(file)
    assert entry.left_alone and not entry.watches


def test_outdated_helper_stops_respawning_and_saving(extension, tmp_path, monkeypatch):
    spawned = []
    start = fs.Job.__init__
    monkeypatch.setattr(fs.Job, "__init__", lambda self, *a, **kw: (
        spawned.append(1), start(self, *a, **kw))[1])
    make(tmp_path / "old/a", 1000)
    make(tmp_path / "new/a", 1000)
    make(tmp_path / "newer/a", 1000)
    old = show(extension, tmp_path / "old")
    assert run_until(lambda: extension._entries[old.path].covered)
    monkeypatch.setattr(fs, "__version__", "0")
    saves = []
    monkeypatch.setattr(extension._saved, "set", lambda *a, **kw: saves.append(a))
    new = show(extension, tmp_path / "new")
    assert run_until(lambda: new.shown == fs.UNKNOWN and extension._scanner._outdated)
    count = len(spawned)
    run_for(0.4)
    newer = show(extension, tmp_path / "newer")
    assert newer.shown == fs.UNKNOWN
    assert len(spawned) == count
    assert not saves and not extension._entries[new.path].timer


def test_monotonic_fail_and_wait_clamp(extension, tmp_path, monkeypatch):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    entry = extension._entries[file.path]
    entry.measured_at = time.monotonic_ns()
    real_time_ns = time.time_ns
    monkeypatch.setattr(time, "time_ns", lambda: real_time_ns() + 30 * 24 * 3600 * 10 ** 9)
    extension._scanner._fail(entry)
    assert entry.next_scan - time.monotonic() < 60
    seen = []
    monkeypatch.setattr(GLib, "timeout_add", lambda ms, *_a: seen.append(ms) or 1)
    extension._wait(entry, 100 * 24 * 3600)
    assert seen and seen[0] <= fs.LONGEST_REST * 1000


@pytest.mark.filterwarnings("ignore:.*multi-threaded")   # the real helper has no threads
def test_team_wall_clock_time_is_not_summed_across_workers(tmp_path, monkeypatch):
    walks = []
    for i in range(2):
        (tmp_path / str(i)).mkdir()
        walk = fs.Walk([(0, str(tmp_path / str(i)), 0)], 1)
        walk.seconds = 0.0
        walks.append((i, walk))
    orig_go = fs.Walk.go

    def slow_go(self, limit, descend=True):
        orig_go(self, limit, descend=descend)
        self.seconds = 5.0
        time.sleep(0.05)

    monkeypatch.setattr(fs.Walk, "go", slow_go)
    results = [item for item in fs.Team(2).finish(walks) if item is not None]
    for _index, (_size, _partial, ms, _complete, _dirs) in results:
        assert ms < 2000   # wall clock ~50ms, not summed 5000ms


def test_saved_sizes_serialize_overlapping_writes(tmp_path, monkeypatch):
    saved = fs.SavedSizes(tmp_path / "sizes.json")
    callbacks = []

    class FakeFile:
        def __init__(self, _path):
            pass

        def replace_contents_bytes_async(self, data, _etag, _backup, _flags, _cancel, cb):
            callbacks.append((data.get_data(), cb))

        def replace_contents_finish(self, _res):
            return (True, None)

    monkeypatch.setattr(fs.Gio.File, "new_for_path", FakeFile)
    saved.set("/a", (1, False))
    saved._save()
    saved.set("/b", (2, False))
    saved._save()
    assert len(callbacks) == 1   # second save waits until first finishes
    saved._written(FakeFile(None), None)
    assert len(callbacks) == 2
    assert b'"/b"' in callbacks[1][0]


def test_text_of_nautilus_handles_huge_and_bidi_numbers(extension, share):
    huge = FakeFile(share / "huge")
    huge.attributes.update(size="20 EB", size_detail="20 EB (20,000,000,000,000,000,000 bytes)")
    extension.update_file_info(huge)
    assert huge.attributes[fs.ATTRIBUTE].startswith(fs.sort_key(2 ** 64 - 1))
    bidi = FakeFile(share / "bidi")
    bidi.attributes.update(size="1.2 kB", size_detail="1\u200f,234 bytes")
    extension.update_file_info(bidi)
    assert bidi.attributes[fs.ATTRIBUTE].startswith(fs.sort_key(1234))


def test_watches_keep_does_not_resurrect_dropped_wds(tmp_path):
    watches = fs.Watches(lambda *_a: None)
    watches.limit = 4
    d = tmp_path / "d"
    d.mkdir()
    entry = fs.Entry(str(d))
    kept = set()
    assert watches.watch_more(entry, [str(d)], kept, 4)
    assert kept and kept == entry.watches
    watches.watch(entry, [])   # simulates _unwatch while scan is still running
    assert watches.keep(entry, kept) is False
    assert not entry.watches and not watches


def test_unwatch_while_busy_marks_changed(extension, tmp_path):
    make(tmp_path / "d/a", 1000)
    file = show(extension, tmp_path / "d")
    entry = extension._entries[file.path]
    entry.busy = True
    extension._unwatch(entry)
    assert entry.changed and not entry.covered and not entry.all_watched


def test_watch_failure_with_change_keeps_rest_timer(extension, tmp_path, monkeypatch, scans):
    make(tmp_path / "d/sub/x", 1000)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 5)
    extension._scanner.max_directories = 1
    watch_level = extension._watch_level

    def fail_and_change(job, request):
        reply = watch_level(job, request)
        for index, _ in request:
            if not job.watch_ok.get(index, True):
                job.entries[index].changed = True
        return reply

    monkeypatch.setattr(extension._scanner, "_on_watch", fail_and_change)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    assert extension._entries[file.path].next_scan > time.monotonic() + 2
    assert len(scans) == 1


def test_folder_replaced_by_regular_file_during_scan(extension, tmp_path, monkeypatch, scans):
    make(tmp_path / "d/a", 1000)
    watch_level = extension._watch_level
    replaced = False

    def replace_with_file(job, request):
        nonlocal replaced
        if not replaced:
            replaced = True
            shutil.rmtree(tmp_path / "d")
            (tmp_path / "d").write_bytes(b"hello")
        return watch_level(job, request)

    monkeypatch.setattr(extension._scanner, "_on_watch", replace_with_file)
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: idle(extension) and extension._entries[file.path].left_alone)
    run_for(0.3)
    assert len(scans) == 1
    assert file.shown == "5 bytes"


def test_is_there_rejects_regular_file_with_reused_inode(extension, tmp_path, monkeypatch):
    import stat
    folder = tmp_path / "d"
    folder.mkdir()
    real_lstat = os.lstat
    info = real_lstat(folder)
    entry = fs.Entry(str(folder))
    entry.real = str(folder)
    entry.identity = (info.st_dev, info.st_ino)

    def fake_lstat(path, *args, **kwargs):
        result = real_lstat(path, *args, **kwargs)
        if os.fspath(path) == entry.real:
            return os.stat_result((
                stat.S_IFREG | 0o644,
                result.st_ino,
                result.st_dev,
                result.st_nlink,
                result.st_uid,
                result.st_gid,
                result.st_size,
                result.st_atime,
                result.st_mtime,
                result.st_ctime,
            ))
        return result

    monkeypatch.setattr(os, "lstat", fake_lstat)
    assert extension._is_there(entry) is False


def test_crashed_helper_does_not_retry_loop(extension, tmp_path, monkeypatch, scans):
    make(tmp_path / "d/a", 1000)
    monkeypatch.setattr(extension._scanner, "_command", ["sh", "-c", "exit 1"])
    file = show(extension, tmp_path / "d")
    assert run_until(lambda: idle(extension))
    entry = extension._entries[file.path]
    assert entry.timer == 0 and entry.changed is False and len(scans) == 1
    run_for(0.3)
    assert len(scans) == 1


def test_watches_watch_more_cannot_exceed_limit_when_rekeeping(tmp_path):
    watches = fs.Watches(lambda *_a: None)
    watches.limit = 4
    dirs = {}
    for name in ("old1", "old2", "other1", "other2", "new1", "new2"):
        path = tmp_path / name
        path.mkdir()
        dirs[name] = str(path)
    entry_a = fs.Entry(str(tmp_path / "a"))
    entry_b = fs.Entry(str(tmp_path / "b"))
    assert watches.watch(entry_a, [dirs["old1"], dirs["old2"]])
    assert watches.watch(entry_b, [dirs["other1"], dirs["other2"]])
    assert len(watches) == 4
    complete = watches.watch(entry_a, [dirs["new1"], dirs["new2"], dirs["old1"]])
    assert complete is False
    assert len(watches) <= 4


def test_watches_interleaved_sharing_cannot_exceed_limit(tmp_path):
    watches = fs.Watches(lambda *_a: None)
    watches.limit = 4
    dirs = {}
    for name in ("old1", "old2", "other1", "other2", "new1", "new2"):
        path = tmp_path / name
        path.mkdir()
        dirs[name] = str(path)
    entry_a = fs.Entry(str(tmp_path / "a"))
    entry_b = fs.Entry(str(tmp_path / "b"))
    assert watches.watch(entry_a, [dirs["old1"], dirs["old2"]])
    assert watches.watch(entry_b, [dirs["other1"], dirs["other2"]])
    assert len(watches) == 4
    kept_a, kept_b = set(), set()
    watches.keep(entry_b, set())
    assert watches.watch_more(entry_b, [dirs["other1"], dirs["other2"]], kept_b, 4)
    watches.keep(entry_a, set())
    assert watches.watch_more(entry_a, [dirs["new1"], dirs["new2"]], kept_a, 4)
    ok_b = watches.watch_more(entry_b, [dirs["old1"], dirs["old2"]], kept_b, 4)
    watches.keep(entry_a, kept_a)
    watches.keep(entry_b, kept_b)
    assert ok_b is False
    assert len(watches) <= 4


def test_mid_scan_folder_replacement_discards_stale_result_and_rest(extension, tmp_path,
                                                                    monkeypatch, scans):
    folder = tmp_path / "d"
    old_dir = tmp_path / "old"
    make(folder / "a", 5000)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 5)
    file = show(extension, folder)
    assert run_until(lambda: len(scans) == 1 and extension._entries[file.path].measured_at > 0)
    # Replace folder with a brand-new folder while scan is in flight.
    folder.rename(old_dir)
    make(folder / "b", 100)
    extension.update_file_info(file)
    assert run_until(lambda: idle(extension) and file.shown == "100 bytes")
    assert len(scans) >= 2
    saved = extension._saved.get(file.path)
    assert saved == (100, False)


def test_mid_scan_and_resting_mount_change_does_not_show_stale_exact_size(extension, tmp_path,
                                                                          monkeypatch, scans):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 5)
    file = show(extension, folder)
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    assert entry.next_scan > time.monotonic() + 2

    # Simulate an unmeasured mount appearing inside folder while resting.
    unmeasured = True
    orig_around = extension._mounts.around
    orig_has = extension._mounts.has_unmeasured_inside
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (orig_around(p)[0], [("m", "nfs4", (b"0:9", b"/"), "0:9", "s:/")]
                                   if unmeasured and p == entry.real else orig_around(p)[1]))
    monkeypatch.setattr(extension._mounts, "has_unmeasured_inside",
                        lambda p: True if unmeasured and p == entry.real else orig_has(p))
    extension._mounts_changed()
    assert entry.total == (1000, True) and entry.text.replace("\xa0", " ").endswith("≥ 1.0 kB")
    assert "≥" in file.shown
    if extension._mounts.disk_to_spare(entry.real)[1]:
        assert entry.next_scan > time.monotonic() + 2
        run_for(0.2)
        assert len(scans) == 1
    else:
        assert entry.next_scan == 0
        assert run_until(lambda: idle(extension) and len(scans) >= 2)
    assert "≥" in file.shown


def test_folder_replaced_by_regular_file_while_busy_does_not_overwrite_size(extension, tmp_path,
                                                                            scans):
    folder = tmp_path / "d"
    make(folder / "a", 77777)
    file = show(extension, folder)
    assert run_until(lambda: len(scans) == 1 and extension._entries[file.path].busy)
    entry = extension._entries[file.path]
    shutil.rmtree(folder)
    folder.write_bytes(b"hello")
    extension.update_file_info(file)
    assert file.shown == "5 bytes"
    assert run_until(lambda: idle(extension))
    run_for(0.2)
    assert file.shown == "5 bytes"
    assert entry.left_alone is True


def test_scanner_re_evaluates_spinning_per_entry_in_batch(extension, tmp_path, monkeypatch):
    ssd_dir = tmp_path / "ssd_dir"
    hdd_dir = tmp_path / "hdd_dir"
    ssd_dir.mkdir()
    hdd_dir.mkdir()
    disk_map = {str(ssd_dir): ("disk_hdd", True), str(hdd_dir): ("disk_hdd", True)}
    monkeypatch.setattr(extension._mounts, "disk_to_spare",
                        lambda p: disk_map.get(p, ("disk_ssd", False)))
    launched = []
    orig_init = fs.Job.__init__

    def spy_init(self, command, entries, *args, **kwargs):
        launched.append((command, [e.real for e in entries], kwargs.get("spinning")))
        orig_init(self, command, entries, *args, **kwargs)

    monkeypatch.setattr(fs.Job, "__init__", spy_init)
    f1 = show(extension, ssd_dir)
    f2 = show(extension, hdd_dir)
    # Before START_DELAY fires, ssd_dir moves off the HDD.
    disk_map[str(ssd_dir)] = ("disk_ssd", False)
    assert run_until(lambda: idle(extension) and f1.shown and f2.shown)
    for command, paths, spinning in launched:
        if str(hdd_dir) in paths:
            assert spinning is True
            idx = command.index(str(extension._scanner.max_directories)) + 1
            assert command[idx] == "1"


def test_resting_entry_moved_away_resets_rest_on_change(extension, tmp_path, monkeypatch, scans):
    folder = tmp_path / "d"
    other = tmp_path / "other"
    make(folder / "a", 1000)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 60)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    assert entry.next_scan > time.monotonic() + 30
    folder.rename(other)
    make(folder / "b", 2000)
    extension._changed(entry, True)
    assert entry.next_scan == 0
    assert run_until(lambda: idle(extension) and len(scans) >= 2 and file.shown == "2.0 kB")


def test_opening_subfolder_directly_clears_shown_in(extension, tmp_path, monkeypatch):
    make(tmp_path / "a/other/x", 100)
    make(tmp_path / "a/b/c/y", 200)
    shown_map = {str(tmp_path / "a"): True, str(tmp_path / "a/b"): False}
    monkeypatch.setattr(FakeVisibility, "showing_in",
                        lambda _self, folder: shown_map.get(folder, True))
    extension.get_background_items(FakeFile(tmp_path / "a"))
    other = show(extension, tmp_path / "a/other")
    sub = show(extension, tmp_path / "a/b/c")
    entry = extension._entries[sub.path]
    assert extension._visible(entry) is True and entry.shown_in == str(tmp_path / "a")
    # Opening /a/b directly with hidden column clears shown_in in O(1) so collapsing /a/b stops measuring.
    extension.get_background_items(FakeFile(tmp_path / "a/b"))
    assert extension._visible(entry) is False
    assert entry.shown_in is None
    assert other and sub


def test_scanner_start_all_rebuckets_to_new_disk_without_runtime_error(extension, tmp_path,
                                                                       monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1234)
    current = {"disk": ("disk_old", False)}
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: current["disk"])
    file = show(extension, folder)
    scanner = extension._scanner
    assert "disk_old" in scanner._disks
    current["disk"] = ("disk_brand_new", False)
    scanner._start_all()
    assert "disk_brand_new" in scanner._disks
    assert run_until(lambda: idle(extension) and file.shown == "1.2 kB")


def test_changed_missing_folder_while_busy_bumps_generation(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    other = tmp_path / "other"
    make(folder / "a", 5000)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 60)
    file = show(extension, folder)
    entry = extension._entries[file.path]
    entry.busy = True
    gen_before = entry.generation
    folder.rename(other)
    make(folder / "b", 100)
    extension._changed(entry, True)
    assert entry.generation > gen_before
    assert entry.identity is None and entry.total is None
    # Old in-flight scan result must be discarded as stale (no saved size, no rest timer).
    extension._scanner._finish(entry, 5000, False, 10, True, 1,
                               stale=(gen_before != entry.generation))
    assert entry.total is None
    assert entry.next_scan == 0
    assert extension._saved.get(file.path) is None


def test_helper_crash_after_replacement_does_not_save_old_size(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    old_dir = tmp_path / "old"
    make(folder / "a", 100_000)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 60)
    file = show(extension, folder)
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "100.0 kB")
    entry = extension._entries[file.path]
    old_gen = entry.generation
    folder.rename(old_dir)
    make(folder / "b", 50)
    # Simulate _watch_level detecting the in-place replacement while a job is in flight.
    entry.busy = True
    entry.mounts = extension._mounts.around(entry.real)
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: old_gen},
        "stopped": False,
        "exit_status": -9,
    })()
    extension._watch_level(job, [(0, [os.fsencode(entry.real)])])
    assert entry.total is None and entry.text is None
    assert entry.generation > old_gen
    assert not job.first_level
    saved_before = extension._saved.get(file.path)
    extension._scanner._ended(job)
    assert extension._saved.get(file.path) == saved_before
    assert entry.total is None
    assert entry.next_scan == 0
    # _text_for (F5) must not report the old 100.0 kB size.
    assert extension._text_for(file) != fs.format_total(100_000)


def test_folder_replaced_by_file_via_changed_shows_file_size(extension, tmp_path):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    shutil.rmtree(folder)
    folder.write_bytes(b"hello")
    assert run_until(lambda: idle(extension) and file.shown == "5 bytes")


def test_scanner_blocks_non_spinning_job_while_spinning_job_active(extension, tmp_path,
                                                                 monkeypatch):
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    d1.mkdir()
    d2.mkdir()
    entry = fs.Entry(str(d2))
    entry.real = str(d2)
    entry.busy = True
    disk = fs.Disk("shared_dev")
    fake_spinning = type("FakeSpinningJob", (), {"spinning": True, "paused": False})()
    disk.jobs.append(fake_spinning)
    disk.waiting[entry.path] = entry
    extension._scanner._disks["shared_dev"] = disk
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("shared_dev", False))
    monkeypatch.setattr(extension._scanner, "_wanted", lambda _e: True)
    extension._scanner._start(disk)
    assert len(disk.jobs) == 1 and entry.path in disk.waiting


def test_saved_hdd_rest_notices_mount_change_after_restart(tmp_path, monkeypatch, scans):
    cache = tmp_path / "cache"
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    real_mounts_init = fs.Mounts.__init__
    monkeypatch.setattr(fs.Mounts, "__init__",
                        lambda self, source=str(mountinfo), *a, **kw: real_mounts_init(
                            self, source, *a, **kw))
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(fs, "SAVE_DELAY", 0)
    monkeypatch.setattr(fs, "SAVE_INTERVAL", 0)
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 0.1)
    monkeypatch.setattr(fs, "COST_FACTOR", 0)
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(fs, "ECHO_TIME", 0.3)
    monkeypatch.setattr(fs, "TOGETHER", 0.05)
    monkeypatch.setattr(fs, "LOOK_TIME", 0.05)
    monkeypatch.setattr(fs, "WATCH_PAUSE", 20)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1")

    folder = tmp_path / "d"
    nas = folder / "nas"
    make(folder / "a", 1000)
    ext1 = fs.FolderSizeNautilusExtension()
    f1 = show(ext1, folder)
    assert run_until(lambda: f1.shown == "1.0 kB" and idle(ext1))
    e1 = ext1._entries[f1.path]
    ext1._scanner._finish(e1, 1000, False, 60_000)   # saves ~3000s rest
    assert run_until(lambda: len(fs.SavedSizes()._sizes.get(f1.path, ())) == 4)

    # Subcase 1: share mounted inside folder while resting after restart.
    ext2 = fs.FolderSizeNautilusExtension()
    f2 = show(ext2, folder)
    f2.extension = ext2
    e2 = ext2._entries[f2.path]
    assert f2.shown == "1.0 kB" and e2.next_scan > time.monotonic() + 2900
    mountinfo.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:9 / {nas} rw - nfs4 srv:/exp rw\n"
    )
    scans.clear()
    ext2._mounts._changed()
    assert e2.next_scan > time.monotonic() + 2900
    assert e2.total == (1000, True) and "≥" in e2.text
    run_for(0.2)
    assert str(folder) not in scans
    assert "≥" in f2.shown

    # Subcase 2: share already mounted inside folder before opening after restart.
    ext3 = fs.FolderSizeNautilusExtension()
    scans.clear()
    f3 = show(ext3, folder)
    f3.extension = ext3
    e3 = ext3._entries[f3.path]
    assert f3.shown == "≥ 1.0 kB"
    assert e3.next_scan == 0
    assert run_until(lambda: idle(ext3) and str(folder) in scans)
    assert "≥" in f3.shown


def test_saved_hdd_rest_rejects_old_format(tmp_path, monkeypatch, scans):
    cache = tmp_path / "cache"
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    real_mounts_init = fs.Mounts.__init__
    monkeypatch.setattr(fs.Mounts, "__init__",
                        lambda self, source=str(mountinfo), *a, **kw: real_mounts_init(
                            self, source, *a, **kw))
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(fs, "SAVE_DELAY", 0)
    monkeypatch.setattr(fs, "SAVE_INTERVAL", 0)
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 0.1)
    monkeypatch.setattr(fs, "COST_FACTOR", 0)
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(fs, "ECHO_TIME", 0.3)
    monkeypatch.setattr(fs, "TOGETHER", 0.05)
    monkeypatch.setattr(fs, "LOOK_TIME", 0.05)
    monkeypatch.setattr(fs, "WATCH_PAUSE", 20)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1")

    folder = tmp_path / "d"
    make(folder / "a", 1000)
    sizes_file = cache / "folder-size-nautilus" / "sizes.json"
    sizes_file.parent.mkdir(parents=True)
    until = time.clock_gettime(time.CLOCK_BOOTTIME) + 3000.0
    ino = os.lstat(folder).st_ino
    dev = os.lstat(folder).st_dev
    for fmt, accepted in (("2", False), ("3", False), (fs.REST_FORMAT, True)):
        ext_probe = fs.FolderSizeNautilusExtension()
        probe_entry = fs.Entry(str(folder), (1000, False))
        probe_entry.real, probe_entry.identity = str(folder), (dev, ino)
        which = ext_probe._which(probe_entry, "boot 1").split(" ", 1)[1]
        saved_which = f"{fmt} boot 1 {dev} {ino}" if fmt == "2" else f"{fmt} {which}"
        sizes_file.write_text(
            json.dumps({str(folder): [1000, False, until, saved_which]}),
            encoding="utf-8")
        ext_legacy = fs.FolderSizeNautilusExtension()
        scans.clear()
        f_legacy = show(ext_legacy, folder)
        e_legacy = ext_legacy._entries[f_legacy.path]
        if accepted:
            assert e_legacy.next_scan > time.monotonic() + 2900
        else:
            assert e_legacy.next_scan == 0
            assert run_until(lambda: idle(ext_legacy) and str(folder) in scans)


def test_saved_hdd_rest_ignores_non_disk_device_number_change(tmp_path, monkeypatch, scans):
    cache = tmp_path / "cache"
    mountinfo = tmp_path / "mountinfo"
    folder = tmp_path / "d"
    cloud = folder / "cloud"
    mountinfo.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:50 / {cloud} rw - fuse.sshfs host:/a rw\n"
    )
    real_mounts_init = fs.Mounts.__init__
    monkeypatch.setattr(fs.Mounts, "__init__",
                        lambda self, source=str(mountinfo), *a, **kw: real_mounts_init(
                            self, source, *a, **kw))
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(fs, "SAVE_DELAY", 0)
    monkeypatch.setattr(fs, "SAVE_INTERVAL", 0)
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 0.1)
    monkeypatch.setattr(fs, "COST_FACTOR", 0)
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(fs, "ECHO_TIME", 0.3)
    monkeypatch.setattr(fs, "TOGETHER", 0.05)
    monkeypatch.setattr(fs, "LOOK_TIME", 0.05)
    monkeypatch.setattr(fs, "WATCH_PAUSE", 20)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1")

    make(folder / "a", 1000)
    ext1 = fs.FolderSizeNautilusExtension()
    f1 = show(ext1, folder)
    assert run_until(lambda: idle(ext1) and "≥" in f1.shown)
    e1 = ext1._entries[f1.path]
    ext1._scanner._finish(e1, 1000, True, 60_000)
    assert run_until(lambda: (
        (entry := fs.SavedSizes()._sizes.get(f1.path, ()))
        and len(entry) == 4 and entry[1] is True and entry[3].startswith(f"{fs.REST_FORMAT} ")))

    # Synthetic device number change keeps the saved rest.
    mountinfo.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:99 / {cloud} rw - fuse.sshfs host:/a rw\n"
    )
    ext2 = fs.FolderSizeNautilusExtension()
    f2 = show(ext2, folder)
    e2 = ext2._entries[f2.path]
    assert e2.next_scan > time.monotonic() + 2900

    # Changing the source invalidates the rest.
    mountinfo.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:99 / {cloud} rw - fuse.sshfs host:/b rw\n"
    )
    ext3 = fs.FolderSizeNautilusExtension()
    f3 = show(ext3, folder)
    e3 = ext3._entries[f3.path]
    assert e3.next_scan == 0

    # Unmounting invalidates the rest.
    mountinfo.write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    ext4 = fs.FolderSizeNautilusExtension()
    f4 = show(ext4, folder)
    e4 = ext4._entries[f4.path]
    assert e4.next_scan == 0


def test_saved_hdd_rest_notices_same_drive_mount_change_after_restart(tmp_path, monkeypatch, scans):
    cache = tmp_path / "cache"
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    real_mounts_init = fs.Mounts.__init__
    monkeypatch.setattr(fs.Mounts, "__init__",
                        lambda self, source=str(mountinfo), *a, **kw: real_mounts_init(
                            self, source, *a, **kw))
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(cache))
    monkeypatch.setattr(fs, "SAVE_DELAY", 0)
    monkeypatch.setattr(fs, "SAVE_INTERVAL", 0)
    monkeypatch.setattr(fs, "ColumnVisibility", FakeVisibility)
    monkeypatch.setattr(FakeVisibility, "showing", True)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 0.1)
    monkeypatch.setattr(fs, "COST_FACTOR", 0)
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(fs, "ECHO_TIME", 0.3)
    monkeypatch.setattr(fs, "TOGETHER", 0.05)
    monkeypatch.setattr(fs, "LOOK_TIME", 0.05)
    monkeypatch.setattr(fs, "WATCH_PAUSE", 20)
    monkeypatch.setattr(fs.Mounts, "disk", lambda *_args: ("disk", True))
    monkeypatch.setattr(fs.Mounts, "plugged_in", lambda *_args: "boot 1")

    folder = tmp_path / "d"
    part2 = folder / "part2"
    make(folder / "a", 1000)
    part2.mkdir()
    ext1 = fs.FolderSizeNautilusExtension()
    f1 = show(ext1, folder)
    assert run_until(lambda: f1.shown == "1.0 kB" and idle(ext1))
    e1 = ext1._entries[f1.path]
    ext1._scanner._finish(e1, 1000, False, 60_000)   # saves ~3000s rest
    assert run_until(lambda: len(fs.SavedSizes()._sizes.get(f1.path, ())) == 4)

    # Second local partition on same physical drive mounted while Nautilus was closed.
    mountinfo.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 / {part2} rw - ext4 /dev/sda2 rw\n"
    )
    ext2 = fs.FolderSizeNautilusExtension()
    scans.clear()
    f2 = show(ext2, folder)
    e2 = ext2._entries[f2.path]
    assert e2.next_scan == 0
    assert run_until(lambda: idle(ext2) and str(folder) in scans)


def test_watches_allow_sharing_idle_entry_during_rescan(tmp_path):
    watches = fs.Watches(lambda *_a: None)
    watches.limit = 4
    dirs = {}
    for name in ("old1", "old2", "c1", "c2", "new1", "new2"):
        path = tmp_path / name
        path.mkdir()
        dirs[name] = str(path)
    entry_a = fs.Entry(str(tmp_path / "a"))
    entry_c = fs.Entry(str(tmp_path / "c"))
    entry_e = fs.Entry(str(tmp_path / "e"))
    assert watches.watch(entry_a, [dirs["old1"], dirs["old2"]])
    assert watches.watch(entry_c, [dirs["c1"], dirs["c2"]])
    assert len(watches) == 4
    kept_a, kept_e = set(), set()
    # A drops old1/old2 at first_level before watching new1/new2.
    watches.keep(entry_a, set())
    assert watches.watch_more(entry_a, [dirs["new1"], dirs["new2"]], kept_a, 4)
    # E co-owns idle C's watches (adds 0 kernel watches) -> must succeed.
    ok_e = watches.watch_more(entry_e, [dirs["c1"], dirs["c2"]], kept_e, 4)
    watches.keep(entry_a, kept_a)
    watches.keep(entry_e, kept_e)
    assert ok_e is True
    assert len(watches) <= 4


def test_stopped_job_does_not_requeue_left_alone_entry(extension, tmp_path, scans):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    entry.left_alone = True
    entry.busy = True
    scans.clear()
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "generations": {0: entry.generation},
        "stopped": True,
        "exit_status": -9,
    })()
    extension._scanner._ended(job)
    assert not scans
    assert entry.path not in extension._scanner._interrupted
    extension._scanner._interrupt(entry)
    assert entry.path not in extension._scanner._interrupted


def test_watch_level_regular_file_clears_identity_so_request_does_not_rescan(extension, tmp_path,
                                                                           scans):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    shutil.rmtree(folder)
    folder.write_bytes(b"hello")
    entry.busy = True
    entry.mounts = extension._mounts.around(entry.real)
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: entry.generation},
        "stopped": False,
    })()
    extension._watch_level(job, [(0, [os.fsencode(entry.real)])])
    entry.busy = False
    scans.clear()
    extension._request(entry)
    assert entry.identity is None
    assert entry.left_alone is True
    assert not scans
    assert file.shown != fs.UNKNOWN


def test_watches_concurrent_rescan_keeps_unrelated_folder_watches_at_limit(tmp_path):
    watches = fs.Watches(lambda *_a: None)
    watches.limit = 4
    dirs = {}
    for name in ("a1", "a2", "b1", "b2", "a3", "a4"):
        d = tmp_path / name
        d.mkdir()
        dirs[name] = str(d)
    ea = fs.Entry(str(tmp_path / "a"))
    eb = fs.Entry(str(tmp_path / "b"))
    assert watches.watch(ea, [dirs["a1"], dirs["a2"]])
    assert watches.watch(eb, [dirs["b1"], dirs["b2"]])
    assert len(watches) == 4
    ka, kb = set(), set()
    # Both drop their old exclusive watches at first_level before re-watching.
    watches.keep(ea, set())
    assert watches.watch_more(ea, [dirs["a3"], dirs["a4"]], ka, 4)
    watches.keep(eb, set())
    assert watches.watch_more(eb, [dirs["b1"], dirs["b2"]], kb, 4)
    watches.keep(ea, ka)
    watches.keep(eb, kb)
    assert len(eb.watches) == 2
    assert len(watches) == 4


def test_watches_respect_limit_strictly_without_reclaim_borrowing(tmp_path):
    watches = fs.Watches(lambda *_a: None)
    watches.limit = 4
    dirs = [str(tmp_path / f"d{i}") for i in range(6)]
    for d in dirs:
        os.mkdir(d)
    ea = fs.Entry(str(tmp_path / "ea"))
    eb = fs.Entry(str(tmp_path / "eb"))
    assert watches.watch(ea, dirs[:3])
    ka = set()
    # Calling watch_more on ea (which already owns 3 watches) must not borrow against them.
    assert watches.watch_more(ea, dirs[3:6], ka, 4) is False
    assert len(watches) == 4
    assert len(ka) == 1
    # Co-owning existing watches adds zero kernel watches.
    kb = set()
    assert watches.watch_more(eb, dirs[:2], kb, 4) is True
    assert len(watches) == 4


def test_scanner_passes_skipped_disks_into_helper_skip(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    same = folder / "same"
    make(folder / "a", 100)
    make(same / "b", 500)
    monkeypatch.setattr(extension._mounts, "skipped_disks_inside",
                        lambda p: [str(same)] if p == str(folder) else [])
    commands = []
    orig_init = fs.Job.__init__

    def spy(self, command, *args, **kwargs):
        commands.append(command)
        orig_init(self, command, *args, **kwargs)

    monkeypatch.setattr(fs.Job, "__init__", spy)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "100 bytes")
    assert commands
    cmd = commands[0]
    start_idx = cmd.index(str(extension._scanner.max_directories)) + 2
    skipped = int(cmd[start_idx])
    skip_slice = cmd[start_idx + 4:start_idx + 4 + skipped]
    assert str(same) in skip_slice


def test_follow_renamed_keeps_displayed_size_after_changed_clears_total(extension, tmp_path):
    folder = tmp_path / "d"
    dest = tmp_path / "f"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    folder.rename(dest)
    file.path = str(dest)
    extension._changed(entry, True)
    assert entry.total is None
    extension._follow_renamed(entry)
    assert file.shown == "1.0 kB"


def test_scanner_start_drains_repeated_launch_failures_without_recursion(extension, tmp_path,
                                                                         monkeypatch):
    monkeypatch.setattr(fs, "MAX_BATCH", 1)

    def fail_launch(*_args, **_kwargs):
        raise GLib.Error("boom")

    monkeypatch.setattr(fs.Gio.Subprocess, "new", fail_launch)
    disk = fs.Disk("d")
    for i in range(1100):
        path = str(tmp_path / f"f{i}")
        entry = fs.Entry(path)
        entry.real = path
        entry.busy = True
        disk.waiting[path] = entry
    monkeypatch.setattr(extension._scanner, "_wanted", lambda _e: True)
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("d", False))
    extension._scanner._start(disk)
    assert not disk.waiting


def test_watch_level_unmeasured_mount_clears_stale_total_and_text(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    monkeypatch.setattr(extension._mounts, "is_local",
                        lambda p: False if p == entry.real else True)
    monkeypatch.setattr(extension._mounts, "is_measured",
                        lambda p: False if p == entry.real else True)
    entry.busy = True
    entry.mounts = extension._mounts.around(entry.real)
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: entry.generation},
        "stopped": False,
    })()
    extension._watch_level(job, [(0, [os.fsencode(entry.real)])])
    assert entry.identity is None
    assert entry.total is None
    assert entry.text is None
    entry.busy = False
    extension._request(entry)
    assert entry.left_alone is True


def test_watch_level_drops_old_watches_on_first_level_and_ignores_stale_generation(
        extension, tmp_path):
    folder = tmp_path / "d"
    sub = folder / "sub"
    make(sub / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    assert extension._watches.watch(entry, [str(folder), str(sub)])
    old_watches = set(entry.watches)
    assert len(old_watches) == 2

    # Stale generation must be rejected without touching entry.watches.
    entry.busy = True
    entry.mounts = extension._mounts.around(entry.real)
    stale_job = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: entry.generation - 1},
        "stopped": False,
    })()
    reply = extension._watch_level(stale_job, [(0, [os.fsencode(entry.real)])])
    assert reply == b"\x00"
    assert stale_job.watch_ok[0] is False
    assert entry.watches == old_watches
    assert not stale_job.watches[0]

    # Current generation drops old watches at first_level before installing level-0 watches.
    live_job = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: entry.generation},
        "stopped": False,
    })()
    reply = extension._watch_level(live_job, [(0, [os.fsencode(entry.real)])])
    assert reply == b"\x01"
    assert len(entry.watches) == 1
    assert entry.watches == live_job.watches[0]


def test_helper_crash_on_hdd_rests_in_memory_without_saving_and_retries_changed(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "hdd"
    make(folder / "a", 1000)
    monkeypatch.setattr(fs, "MIN_INTERVAL", 2)
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(fs, "SPINNING_MAX_INTERVAL", 3600)
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("sda", True))
    monkeypatch.setattr(extension._mounts, "plugged_in", lambda _p: "boot 1")
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    saved_before = extension._saved.rest(file.path)
    saved_calls = []
    monkeypatch.setattr(extension._saved, "set", lambda *a, **k: saved_calls.append((a, k)))

    # 10s elapsed on HDD -> rests ~500s in memory, but does NOT persist to sizes.json.
    entry.measured_at = time.monotonic_ns() - 10 * 10 ** 9
    entry.busy = True
    entry.changed = False
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "generations": {0: entry.generation},
        "stopped": False,
        "exit_status": -9,
    })()
    extension._scanner._ended(job)
    rest_left = entry.next_scan - time.monotonic()
    assert 400 < rest_left <= fs.SPINNING_MAX_INTERVAL + 1
    assert not saved_calls
    assert extension._saved.rest(file.path) == saved_before
    assert not entry.watches
    assert entry.changed is False
    assert entry.timer == 0
    assert entry.total == (1000, False)
    assert file.shown == "1.0 kB"

    # If a change happened mid-scan before the crash, a retry timer is armed after the rest.
    entry.measured_at = time.monotonic_ns() - 10 * 10 ** 9
    entry.busy = True
    entry.changed = True
    extension._scanner._ended(job)
    assert entry.changed is False
    assert entry.timer != 0
    GLib.source_remove(entry.timer)
    entry.timer = 0

    # Without a prior size, crash displays UNKNOWN and still does not save.
    entry.total = entry.text = None
    entry.busy = True
    extension._scanner._ended(job)
    assert file.shown == fs.UNKNOWN
    assert not saved_calls

    # measured_at == 0 falls back to MIN_INTERVAL instead of VM uptime.
    entry.measured_at = 0
    entry.busy = True
    extension._scanner._ended(job)
    assert 0 < entry.next_scan - time.monotonic() <= fs.MIN_INTERVAL + 1


def test_mounts_changed_while_hidden_clears_file_attribute(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        file = show(extension, folder)
        assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
        entry = extension._entries[file.path]
        monkeypatch.setattr(FakeVisibility, "showing", False)
        locate_calls = []
        orig_locate = extension._mounts.locate
        monkeypatch.setattr(extension._mounts, "locate",
                            lambda p: (locate_calls.append(p), orig_locate(p))[1])

        # Real nfs4 mount inside folder upgrades exact 1.0 kB to >= 1.0 kB while hidden.
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 0:9 / {folder}/nas rw - nfs4 s:/ rw\n")
        extension._mounts._load()
        extension._mounts_changed()
        assert not locate_calls
        assert entry.total == (1000, True)
        assert file.shown == "≥ 1.0 kB"

        # Real proc mount inside an exact folder clears stale exact size to PENDING.
        entry.total = (1000, False)
        entry.text = fs.format_total(1000, False)
        file.add_string_attribute(fs.ATTRIBUTE, entry.text)
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 0:20 / {folder}/proc rw - proc proc rw\n")
        extension._mounts._load()
        extension._mounts_changed()
        assert not locate_calls
        assert entry.total is None
        assert entry.text is None
        assert file.shown == fs.PENDING

        # Real ext4 mount inside a partial folder keeps the >= total while hidden.
        entry.total = (1000, True)
        entry.text = fs.format_total(1000, True)
        file.add_string_attribute(fs.ATTRIBUTE, entry.text)
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 8:2 / {folder}/usb rw - ext4 /dev/sdb1 rw\n")
        extension._mounts._load()
        # Same disk change clears to PENDING; non-disk change on partial keeps >= 1.0 kB.
        extension._mounts_changed()
        assert entry.total is None
        assert file.shown == fs.PENDING

        entry.total = (1000, True)
        entry.text = fs.format_total(1000, True)
        entry.mounts = extension._mounts.around(entry.real)
        file.add_string_attribute(fs.ATTRIBUTE, entry.text)
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 8:2 / {folder}/usb rw - ext4 /dev/sdb1 rw\n"
            f"3 1 0:9 / {folder}/nas rw - nfs4 s:/ rw\n")
        extension._mounts._load()
        extension._mounts_changed()
        assert entry.total == (1000, True)
        assert file.shown == "≥ 1.0 kB"
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()

    # left_alone entry on a symlink while hidden keeps Nautilus's own text, not PENDING.
    entry.total = entry.text = None
    entry.left_alone = True
    entry.real = str(tmp_path / "other_nfs")
    file.add_string_attribute(fs.ATTRIBUTE, fs.NOT_MEASURED)
    extension._mounts_changed()
    assert not locate_calls
    assert file.shown == fs.NOT_MEASURED

    # Hidden own-mount change clears entry.identity so the next scan does not run stale.
    entry.left_alone = False
    entry.real = entry.path
    entry.identity = (1, 2)
    entry.mounts = (("ext4", (b"8:1", b"/"), "8:1", "/dev/sda1"), [])
    monkeypatch.setattr(extension._mounts, "around",
                        lambda _p: (("ext4", (b"8:2", b"/"), "8:2", "/dev/sdb1"), []))
    extension._mounts_changed()
    assert entry.identity is None


def test_mounts_changed_rechecks_ancestor_symlink(extension, tmp_path, monkeypatch):
    target_a = tmp_path / "a/sub"
    target_b = tmp_path / "b/sub"
    make(target_a / "f", 1000)
    make(target_b / "f", 2000)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "a")
    file = show(extension, link / "sub")
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    assert entry.real == str(target_a)
    # Simulate a mount appearing over the ancestor symlink so locate() resolves elsewhere.
    monkeypatch.setattr(extension._mounts, "locate",
                        lambda p: str(target_b) if p == entry.path else p)
    extension._mounts_changed()
    assert entry.real == str(target_b)
    assert entry.identity is None
    assert entry.total is None
    assert run_until(lambda: idle(extension) and file.shown == "2.0 kB")


def test_stopped_job_requeues_through_request_not_add(extension, tmp_path, monkeypatch, scans):
    folder = tmp_path / "d"
    other = tmp_path / "other"
    make(folder / "a", 1000)
    make(other / "b", 2000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    entry.busy = True
    scans.clear()
    # Pretend the folder is visible to _visible() but not _showing() (e.g. lone open folder).
    monkeypatch.setattr(extension, "_showing", lambda _e: False)
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "generations": {0: entry.generation},
        "stopped": True,
        "exit_status": -9,
    })()
    extension._scanner._ended(job)
    assert not entry.busy
    assert not scans
    assert entry.path in extension._scanner._interrupted

    # When _outdated is True, stopped job and _interrupt must NOT enqueue into _interrupted.
    extension._scanner._interrupted.clear()
    monkeypatch.setattr(extension, "_showing", lambda _e: True)
    entry.busy = True
    extension._scanner._outdated = True
    extension._scanner._ended(job)
    assert entry.path not in extension._scanner._interrupted
    assert file.shown == "1.0 kB"
    entry.busy = True
    monkeypatch.setattr(extension._scanner, "_wanted", lambda _e: False)
    extension._scanner._ended(job)
    assert entry.path not in extension._scanner._interrupted
    monkeypatch.setattr(extension._scanner, "_wanted",
                        lambda e: fs.Scanner._wanted(extension._scanner, e))

    # Repointed symlink resets entry.real via _request instead of scanning stale target.
    extension._scanner._outdated = False
    entry.busy = True
    entry.total = (1000, False)
    monkeypatch.setattr(extension._mounts, "locate",
                        lambda p: str(other) if p == entry.path else p)
    extension._scanner._ended(job)
    assert entry.real == str(other)
    assert run_until(lambda: idle(extension) and file.shown == "2.0 kB")


def test_changed_missing_folder_does_not_overwrite_display_before_nautilus_updates_uri(
        extension, tmp_path):
    folder = tmp_path / "d"
    dest = tmp_path / "moved"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    folder.rename(dest)
    # MOVE_SELF arrives before Nautilus updates file.path (file still in entry.files()).
    extension._changed(entry, True)
    assert entry.total is None
    assert file.shown == "1.0 kB"


def test_request_repointed_left_alone_symlink_keeps_nautilus_text_and_invalidates(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "link"
    nas1 = tmp_path / "nas1"
    nas2 = tmp_path / "nas2"
    nas1.mkdir()
    nas2.mkdir()
    file = FakeFile(folder)
    file.add_string_attribute(fs.ATTRIBUTE, fs.NOT_MEASURED)
    entry = extension._entries[file.path] = fs.Entry(file.path)
    entry.real = str(nas1)
    entry.left_alone = True
    entry.add_file(file)
    invalidated = []
    monkeypatch.setattr(file, "invalidate_extension_info", lambda: invalidated.append(True))
    monkeypatch.setattr(extension._mounts, "locate", lambda _p: str(nas2))
    monkeypatch.setattr(extension._mounts, "is_measured", lambda _p: False)
    extension._request(entry)
    assert file.shown == fs.NOT_MEASURED
    assert entry.real == str(nas2)
    assert invalidated == [True]


def test_go_on_resting_requires_entry_total(extension, tmp_path, monkeypatch):
    folder = tmp_path / "hdd"
    make(folder / "a", 1000)
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("sda", True))
    monkeypatch.setattr(extension._mounts, "plugged_in", lambda _p: "boot 1")
    entry = fs.Entry(str(folder), None)
    entry.real = str(folder)
    entry.identity = (1, 2)
    which = extension._which(entry, "boot 1")
    until = extension._since_boot() + 3600
    monkeypatch.setattr(extension._saved, "rest", lambda _p: (until, which))
    extension._go_on_resting(entry)
    assert entry.next_scan == 0


def test_watch_level_missing_folder_keeps_old_size_and_level1_preserves_level0(
        extension, tmp_path):
    folder = tmp_path / "d"
    sub = folder / "sub"
    make(sub / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    entry.busy = True
    entry.mounts = extension._mounts.around(entry.real)
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: entry.generation},
        "stopped": False,
    })()
    # Level 0 watches folder; level 1 adds sub without dropping folder's watch.
    assert extension._watch_level(job, [(0, [os.fsencode(str(folder))])]) == b"\x01"
    assert len(entry.watches) == 1
    assert extension._watch_level(job, [(0, [os.fsencode(str(sub))])]) == b"\x01"
    assert len(entry.watches) == 2

    # Missing folder at first_level must not overwrite displayed size with PENDING.
    shutil.rmtree(folder)
    job2 = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: entry.generation},
        "stopped": False,
    })()
    assert extension._watch_level(job2, [(0, [os.fsencode(str(folder))])]) == b"\x00"
    assert entry.total is None
    assert file.shown == "1.0 kB"
    assert not entry.watches


def test_mounts_changed_busy_and_left_alone_recovery(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    orig_around = extension._mounts.around
    unmeasured = {"on": True}
    monkeypatch.setattr(extension._mounts, "is_measured",
                        lambda p: not (unmeasured["on"] and p == entry.real))
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (orig_around(p)[0], [("m", "nfs4", (b"0:9", b"/"), "0:9", "s:/")])
                        if unmeasured["on"] and p == entry.real else orig_around(p))
    # Busy entry updates entry.mounts unconditionally on mount change.
    entry.busy = True
    extension._mounts_changed()
    assert entry.mounts == extension._mounts.around(entry.real)
    entry.busy = False

    # Becomes left_alone while unmeasured, then recovers when unmounted.
    extension._request(entry)
    assert entry.left_alone is True
    unmeasured["on"] = False
    extension._mounts_changed()
    assert run_until(lambda: idle(extension) and not entry.left_alone and file.shown == "1.0 kB")


def test_mounts_changed_hidden_symlink_drops_covered_without_locate(
        extension, tmp_path, monkeypatch):
    # /a/link1 -> /b/link2 -> /c; entry /a/link1/sub is measured and covered.
    target_c = tmp_path / "c"
    target_d = tmp_path / "d"
    dir_b = tmp_path / "b"
    dir_a = tmp_path / "a"
    make(target_c / "sub/f", 1000)
    make(target_d / "sub/f", 2000)
    dir_b.mkdir()
    dir_a.mkdir()
    (dir_b / "link2").symlink_to(target_c)
    (dir_a / "link1").symlink_to(dir_b / "link2")

    mountinfo = tmp_path / "mountinfo"
    base = (b"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            b"2 1 8:2 / /home rw - ext4 /dev/sda2 rw\n")
    mountinfo.write_bytes(base)
    with open(mountinfo, "rb") as source:
        monkeypatch.setattr(extension._mounts, "_source", source)
        extension._mounts._load()
        file = show(extension, dir_a / "link1/sub")
        assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
        entry = extension._entries[file.path]
        assert entry.path != entry.real
        assert entry.covered is True
        entry.next_scan = time.monotonic() + 3600
        saved_identity = entry.identity
        saved_total = entry.total
        saved_next = entry.next_scan

        monkeypatch.setattr(FakeVisibility, "showing", False)
        locate_calls = []
        orig_locate = extension._mounts.locate
        monkeypatch.setattr(extension._mounts, "locate",
                            lambda p: (locate_calls.append(p), orig_locate(p))[1])

        # Unrelated mount event drops covered/watches without calling locate() or wiping rest.
        mountinfo.write_bytes(base + b"3 1 8:3 / /tmp/unrelated rw - ext4 /dev/sda3 rw\n")
        extension._mounts._load()
        extension._mounts_changed()
        assert not locate_calls
        assert entry.covered is False
        assert not entry.watches
        assert entry.identity == saved_identity
        assert entry.total == saved_total
        assert entry.next_scan == saved_next

        # Returning after /b/link2 changes target re-locates and rescans when shown again.
        (dir_b / "link2").unlink()
        (dir_b / "link2").symlink_to(target_d)
        entry.next_scan = 0
        monkeypatch.setattr(FakeVisibility, "showing", True)
        extension._refresh_all()
        assert run_until(lambda: idle(extension) and file.shown == "2.0 kB")
        assert entry.real == str(target_d / "sub")


def test_mounts_changed_visible_own_change_clears_total(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    mountinfo = tmp_path / "mountinfo"
    base = b"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
    mountinfo.write_bytes(base)
    with open(mountinfo, "rb") as source:
        monkeypatch.setattr(extension._mounts, "_source", source)
        extension._mounts._load()
        file = show(extension, folder)
        assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
        entry = extension._entries[file.path]
        mountinfo.write_bytes(
            base + f"2 1 8:2 / {folder} rw - ext4 /dev/sdb1 rw\n".encode())
        extension._mounts._load()
        extension._mounts_changed()
        assert entry.identity is None
        assert entry.total is None
        assert entry.text is None
        assert extension._text_for(file) == fs.PENDING


def test_mounts_changed_after_busy_none_still_processes_later_mount_change(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    nas = folder / "nas"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    monkeypatch.setattr(file, "invalidate_extension_info", lambda: None)
    orig_around = extension._mounts.around
    orig_has = extension._mounts.has_unmeasured_inside
    phase = {"step": 0}

    def around(path):
        if path == entry.real and phase["step"] == 1:
            return (orig_around(path)[0], [(str(nas), "nfs4", (b"0:9", b"/"), "0:9", "srv:/exp")])
        if path == entry.real and phase["step"] == 2:
            return (("ext4", (b"8:9", b"/"), "8:9", "/dev/sdz1"), [])
        return orig_around(path)

    monkeypatch.setattr(extension._mounts, "around", around)
    monkeypatch.setattr(extension._mounts, "has_unmeasured_inside",
                        lambda p: True if phase["step"] == 1 and p == entry.real else orig_has(p))
    # First mount change while busy updates entry.mounts immediately and keeps >= total.
    entry.busy = True
    phase["step"] = 1
    extension._mounts_changed()
    phase1_mounts = entry.mounts
    assert phase1_mounts == around(entry.real)
    assert entry.total == (1000, True)

    # An unrelated mount event does not wipe identity, total, or rest.
    saved_identity, saved_total = entry.identity, entry.total
    extension._mounts_changed()
    assert entry.identity == saved_identity
    assert entry.total == saved_total

    # Second mount change while still busy (own mount changed) is also processed immediately.
    monkeypatch.setattr(FakeVisibility, "showing", False)
    phase["step"] = 2
    extension._mounts_changed()
    assert entry.mounts == around(entry.real)
    assert entry.total is None
    assert entry.identity is None


def test_mounts_changed_stops_jobs_and_stale_discard_rests_hdd(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    is_hdd = extension._mounts.disk_to_spare(entry.real)[1]
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    stopped = []
    old_gen = entry.generation
    fake_job = type("FakeJob", (), {
        "entries": {0: entry},
        "generations": {0: old_gen},
        "stopped": False,
        "exit_status": -15,
        "stop": lambda self: (setattr(self, "stopped", True), stopped.append(True)),
    })()
    disk = extension._scanner._disks.setdefault("disk", fs.Disk("disk"))
    disk.jobs.append(fake_job)
    entry.busy = True
    orig_around = extension._mounts.around
    orig_has = extension._mounts.has_unmeasured_inside
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (orig_around(p)[0], [("m", "nfs4", (b"0:9", b"/"), "0:9", "s:/")])
                        if p == entry.real else orig_around(p))
    monkeypatch.setattr(extension._mounts, "has_unmeasured_inside",
                        lambda p: True if p == entry.real else orig_has(p))
    entry.measured_at = time.monotonic_ns() - 5 * 10 ** 9
    extension._mounts_changed()
    assert stopped == [True]
    assert entry.total == (1000, True)
    if is_hdd:
        assert entry.next_scan > time.monotonic() + 200
    else:
        assert entry.next_scan == 0

    # End the stopped job through Scanner._ended to verify the generation guard preserves HDD rest.
    disk.jobs.remove(fake_job)
    saved_next = entry.next_scan
    extension._scanner._ended(fake_job)
    assert entry.measured_at == 0
    if is_hdd:
        assert entry.next_scan >= saved_next > time.monotonic() + 200
    else:
        assert entry.next_scan == 0
    if entry.timer:
        GLib.source_remove(entry.timer)
        entry.timer = 0
    entry.busy = False

    # Also verify stale discard on a non-disk mount change rests HDD (keeping >=) and clears SSD.
    entry.next_scan = 0
    entry.mounts = orig_around(entry.real)
    entry.total = (1000, True)
    extension._show_result(entry, 1000, False, milliseconds=5000, stale=True)
    if is_hdd:
        assert entry.next_scan > time.monotonic() + 200
        assert entry.total == (1000, True)
    else:
        assert entry.next_scan == 0


def test_mounts_changed_hidden_left_alone_clears_and_invalidates_on_return(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "share"
    folder.mkdir()
    reg = folder / "file"
    mountinfo = tmp_path / "mountinfo"
    base = b"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
    mountinfo.write_bytes(
        base + f"2 1 0:9 / {folder} rw - nfs4 srv:/exp rw\n".encode())
    with open(mountinfo, "rb") as source:
        monkeypatch.setattr(extension._mounts, "_source", source)
        extension._mounts._load()
        file = FakeFile(folder)
        extension.update_file_info(file)
        entry = extension._entries[file.path]
        assert entry.left_alone is True
        assert file.shown == fs.NOT_MEASURED

        # Hide column, unmount NFS revealing a regular file underneath.
        monkeypatch.setattr(FakeVisibility, "showing", False)
        shutil.rmtree(folder)
        folder.write_bytes(b"regular")
        assert not reg.exists()
        mountinfo.write_bytes(base)
        extension._mounts._load()
        extension._mounts_changed()
        assert entry.left_alone is False
        assert file.shown == fs.NOT_MEASURED

        # Return to column: _request must invalidate file rather than staying stuck on NOT_MEASURED.
        invalidated = []
        monkeypatch.setattr(file, "invalidate_extension_info", lambda: invalidated.append(True))
        monkeypatch.setattr(FakeVisibility, "showing", True)
        extension._request(entry)
        assert invalidated == [True]


def test_watch_level_missing_folder_does_not_rescan_to_unknown(extension, tmp_path, scans):
    folder = tmp_path / "old_name"
    make(folder / "a", 1000)
    file = show(extension, folder)
    file.extension = extension
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    # Simulate rename before Nautilus updates file.path.
    renamed = tmp_path / "new_name"
    folder.rename(renamed)
    entry.busy = True
    entry.mounts = extension._mounts.around(entry.real)
    job = type("FakeJob", (), {
        "entries": {0: entry},
        "watching": {0},
        "watches": {0: set()},
        "watch_ok": {0: True},
        "first_level": {0},
        "generations": {0: entry.generation},
        "stopped": False,
    })()
    scans.clear()
    extension._watch_level(job, [(0, [os.fsencode(str(folder))])])
    entry.busy = False
    extension._request(entry)
    run_for(0.3)
    assert str(folder) not in scans
    assert file.shown == "1.0 kB"

    # Once Nautilus updates file's path, _follow_all_renamed picks up the renamed folder.
    file.path = str(renamed)
    extension._follow_all_renamed()
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")


def test_request_repoint_measured_symlink_to_unmeasured_does_not_flash_pending(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "link"
    local = tmp_path / "local"
    nas = tmp_path / "nas"
    make(local / "a", 1000)
    nas.mkdir()
    file = FakeFile(folder)
    file.extension = extension
    entry = extension._entries[file.path] = fs.Entry(file.path)
    entry.add_file(file)
    entry.real = str(local)
    entry.total = (1000, False)
    entry.text = "1.0 kB"
    file.add_string_attribute(fs.ATTRIBUTE, "1.0 kB")
    seen_texts = []
    orig_add = file.add_string_attribute
    monkeypatch.setattr(file, "add_string_attribute",
                        lambda k, v: (seen_texts.append(v), orig_add(k, v))[1])
    monkeypatch.setattr(extension._mounts, "locate", lambda _p: str(nas))
    monkeypatch.setattr(extension._mounts, "is_measured", lambda _p: False)
    monkeypatch.setattr(extension._mounts, "is_local", lambda _p: False)
    extension._request(entry)
    assert entry.left_alone is True
    assert run_until(lambda: file.shown == fs.NOT_MEASURED)
    assert seen_texts and fs.PENDING not in seen_texts


def test_scanner_add_clears_stale_measured_at(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    # Simulate an old scan timestamp from hours ago before queueing a new scan.
    entry.measured_at = time.monotonic_ns() - 3600 * 10 ** 9
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    extension._scanner.add(entry)
    assert entry.measured_at == 0
    assert entry.busy is True
    orig_around = extension._mounts.around
    orig_has = extension._mounts.has_unmeasured_inside
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (orig_around(p)[0], [("m", "nfs4", (b"0:9", b"/"), "0:9", "s:/")])
                        if p == entry.real else orig_around(p))
    monkeypatch.setattr(extension._mounts, "has_unmeasured_inside",
                        lambda p: True if p == entry.real else orig_has(p))
    extension._mounts_changed()
    assert entry.next_scan - time.monotonic() <= fs.MIN_INTERVAL + 1


def test_hdd_inside_measured_mount_and_first_scan_do_not_stall_on_pending(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "hdd"
    usb = folder / "usb"
    make(folder / "a", 1000)
    usb.mkdir()
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("sda", True))
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    entry.next_scan = time.monotonic() + 3600
    orig_around = extension._mounts.around
    # Mounting a measured ext4 disk inside an exact resting HDD folder clears total and next_scan.
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (orig_around(p)[0], [(str(usb), "ext4", (b"8:9", b"/"), "8:9", "/dev/sdz1")])
                        if p == entry.real else orig_around(p))
    extension._mounts_changed()
    assert entry.total is None
    assert entry.next_scan == 0

    # A first scan (entry.total is None) interrupted by an inside mount does not rest on PENDING.
    entry.busy = True
    entry.measured_at = time.monotonic_ns() - 10 * 10 ** 9
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (orig_around(p)[0], [("m", "nfs4", (b"0:9", b"/"), "0:9", "s:/")])
                        if p == entry.real else orig_around(p))
    extension._mounts_changed()
    assert entry.total is None
    assert entry.next_scan == 0


def test_f5_during_rest_clears_covered_and_rescans_after_rest(extension, tmp_path, scans):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and entry_covered(extension, file.path))
    entry = extension._entries[file.path]
    entry.next_scan = time.monotonic() + 0.15
    scans.clear()
    # Pressing F5 calls update_file_info while resting and covered.
    extension.update_file_info(file)
    assert entry.covered is False
    assert entry.timer != 0
    assert run_until(lambda: idle(extension) and str(folder) in scans)


def entry_covered(extension, path):
    entry = extension._entries.get(path)
    return bool(entry and entry.covered)


def test_root_never_measured_and_virtual_location_keeps_last_folder(extension, tmp_path, scans):
    root_file = FakeFile("/")
    assert extension._text_for(root_file) == fs.NOT_MEASURED
    assert "/" not in extension._entries
    assert extension._visible(fs.Entry("/")) is False

    home = tmp_path / "home"
    sub = home / "sub"
    make(sub / "a", 1000)
    # Open local folder first, then navigate to trash:// (virtual location with path=None).
    local_dir = FakeFile(sub)
    extension.get_background_items(local_dir)
    home_file = show(extension, home)
    home_entry = extension._entries[home_file.path]
    assert extension._is_open(home_entry) is True

    class VirtualFile:
        def get_location(self):
            class Loc:
                def get_path(self):
                    return None
            return Loc()

        def get_uri_scheme(self):
            return "trash"

    extension.get_background_items(VirtualFile())
    assert extension._folder is None
    assert extension._last_folder == str(sub)
    assert extension._is_open(home_entry) is True
    assert extension._showing(home_entry) is False
    scans.clear()
    extension._refresh_all()
    run_for(0.15)
    assert str(home) not in scans


def test_leave_alone_and_identity_change_stop_busy_scan(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    stopped = []
    monkeypatch.setattr(extension._scanner, "stop_entry", lambda e: stopped.append(e.path))
    entry.busy = True
    extension._leave_alone(entry)
    assert stopped == [str(folder)]

    # Identity change in _text_for stops an obsolete busy scan too.
    stopped.clear()
    old = tmp_path / "old"
    folder.rename(old)
    make(folder / "b", 500)
    entry.left_alone = False
    entry.identity = (1, 2)
    entry.busy = True
    extension._text_for(file)
    assert stopped == [str(folder)]


def test_hdd_partial_folder_clears_on_inside_disk_unmount_and_show_result_parity(
        extension, tmp_path, monkeypatch):
    folder = tmp_path / "hdd"
    usb = folder / "usb"
    make(folder / "a", 1000)
    usb.mkdir()
    monkeypatch.setattr(fs, "SPINNING_FACTOR", 50)
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("sda", True))
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    orig_around = extension._mounts.around
    own = orig_around(entry.real)[0]
    usb_row = (str(usb), "ext4", (b"8:9", b"/"), "8:9", "/dev/sdz1")
    nfs_row = (str(folder / "nas"), "nfs4", (b"0:9", b"/"), "0:9", "srv:/exp")

    # Already-partial HDD folder resting with a 500 GB lower bound and a mounted USB disk.
    entry.mounts = (own, [usb_row])
    entry.total = (500 * 10 ** 9, True)
    entry.text = fs.format_total(*entry.total)
    entry.next_scan = time.monotonic() + 3600

    # Non-disk churn (NFS added) keeps the >= total and preserves HDD rest.
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (own, [usb_row, nfs_row]) if p == entry.real else orig_around(p))
    extension._mounts_changed()
    assert entry.total == (500 * 10 ** 9, True)
    assert entry.next_scan > time.monotonic() + 3000

    # Unmounting the measured USB disk clears the stale >= 500 GB and schedules immediate rescan.
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (own, [nfs_row]) if p == entry.real else orig_around(p))
    extension._mounts_changed()
    assert entry.total is None
    assert entry.next_scan == 0

    # _show_result parity: disk_changed clears total & next_scan and shows PENDING;
    # non-disk churn computes HDD rest via _rest_for (50 * 5s = 250s) and keeps >=.
    entry.mounts = (own, [usb_row, nfs_row])
    entry.total = (500 * 10 ** 9, True)
    entry.next_scan = time.monotonic() + 3600
    monkeypatch.setattr(FakeVisibility, "showing", False)
    extension._show_result(entry, 500 * 10 ** 9, True, milliseconds=5000)
    assert entry.total is None
    assert entry.next_scan == 0
    assert file.shown == fs.PENDING

    entry.mounts = (own, [usb_row])
    entry.total = (1000, True)
    entry.next_scan = 0
    monkeypatch.setattr(extension._mounts, "around",
                        lambda p: (own, [usb_row, nfs_row]) if p == entry.real else orig_around(p))
    extension._show_result(entry, 1000, True, milliseconds=5000)
    assert entry.total == (1000, True)
    assert 200 < entry.next_scan - time.monotonic() <= 260
    assert run_until(lambda: idle(extension))


def test_show_result_unwatches_on_walk_gone(extension, tmp_path):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and entry_covered(extension, file.path))
    entry = extension._entries[file.path]
    assert entry.watches
    extension._show_result(entry, None, complete=False, directories=0, watch_state=(set(), True))
    assert entry.total is None
    assert not entry.watches


def test_reset_and_request_cancel_stale_long_timer(extension, tmp_path):
    folder = tmp_path / "d"
    make(folder / "a", 1000)
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    # Simulate a long rest timer armed for 1 hour.
    entry.next_scan = time.monotonic() + 3600
    extension._wait(entry, 3600)
    stale_timer = entry.timer
    assert stale_timer != 0
    ctx = GLib.MainContext.default()

    # _reset(..., keep_rest=False) cancels the stale timer.
    extension._reset(entry, keep_rest=False)
    assert entry.next_scan == 0
    assert entry.timer == 0
    assert ctx.find_source_by_id(stale_timer) is None

    # Starting a scan in _request also cancels any leftover timer before queueing.
    extension._wait(entry, 3600)
    stale_timer2 = entry.timer
    assert stale_timer2 != 0
    entry.next_scan = 0
    extension._request(entry, changed=True)
    assert entry.timer == 0
    assert ctx.find_source_by_id(stale_timer2) is None
    assert run_until(lambda: idle(extension))


def test_mounts_changed_stops_busy_symlink_entry_when_not_showing(
        extension, tmp_path, monkeypatch):
    target_a = tmp_path / "a/sub"
    target_b = tmp_path / "b/sub"
    make(target_a / "f", 1000)
    make(target_b / "f", 5000)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "a")
    entry_path = str(link / "sub")
    file = FakeFile(entry_path)
    extension.get_background_items(FakeFile(str(link)))
    extension.update_file_info(file)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[entry_path]

    # Simulate an active scan after the user entered the folder (_showing is False).
    monkeypatch.setattr(extension, "_showing", lambda _e: False)
    stopped = []
    monkeypatch.setattr(extension._scanner, "stop_entry", lambda e: stopped.append(e.path))
    entry.busy = True
    old_gen = entry.generation
    link.unlink()
    link.symlink_to(tmp_path / "b")
    extension._mounts._load()
    extension._mounts_changed()
    assert stopped == [entry_path]
    assert entry.generation > old_gen
    assert entry.real == str(target_b)
    assert entry.total is None
    assert file.shown == fs.PENDING


def test_show_result_stale_without_mount_change_keeps_hdd_rest(extension, tmp_path, monkeypatch):
    folder = tmp_path / "hdd"
    make(folder / "a", 1000)
    monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("sda", True))
    file = show(extension, folder)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    # Simulate _mounts_changed having already updated entry.mounts and armed HDD rest.
    rest_until = time.monotonic() + 1800
    entry.next_scan = rest_until
    entry.total = (1000, True)
    entry.text = fs.format_total(*entry.total)
    extension._show_result(entry, 1000, True, milliseconds=5000, stale=True)
    assert entry.next_scan >= rest_until
    assert entry.total == (1000, True)


def test_hidden_text_for_avoids_nested_mount_lstat_until_shown(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    sub = folder / "sub"
    make(folder / "a", 1000)
    sub.mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        file = show(extension, folder)
        assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
        entry = extension._entries[file.path]
        # Mount a second copy of the disk inside folder while column is hidden.
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 8:1 / {folder}/a_copy rw - ext4 /dev/sda1 rw\n")
        extension._mounts._load()
        monkeypatch.setattr(FakeVisibility, "showing", False)
        lstats = []
        real_lstat = os.lstat

        def spy_lstat(path, *a, **kw):
            lstats.append(str(path))
            return real_lstat(path, *a, **kw)

        monkeypatch.setattr(os, "lstat", spy_lstat)
        entry.next_scan = time.monotonic() + 3600
        extension.update_file_info(file)
        assert f"{folder}/a_copy" not in lstats
        assert entry.total == (1000, True)
        assert file.shown == "≥ 1.0 kB"
        assert entry.next_scan == 0

        # Once shown again, _request starts the rescan.
        monkeypatch.setattr(FakeVisibility, "showing", True)
        extension._request(entry)
        assert run_until(lambda: idle(extension))
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_duplicate_disk_mount_displays_partial_end_to_end(extension, tmp_path):
    folder = tmp_path / "d"
    sub = folder / "dup"
    make(folder / "a", 1000)
    make(sub / "b", 500)
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:1 / {sub} rw - ext4 /dev/sda1 rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        file = show(extension, folder)
        assert run_until(lambda: idle(extension) and file.shown == "≥ 1.0 kB")
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_zfs_pool_scanner_serializes_only_when_system_has_hdd(tmp_path, monkeypatch):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 0:30 / / rw - zfs rpool/ROOT rw\n"
        "2 1 0:31 / /home rw - zfs rpool/home rw\n"
        "3 1 0:32 / /data rw - zfs rpool/data rw\n")
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    e1, e2 = fs.Entry("/home"), fs.Entry("/data")
    e1.real, e2.real = "/home", "/data"
    f1, f2 = FakeFile("/home"), FakeFile("/data")
    e1.add_file(f1)
    e2.add_file(f2)

    started = []

    class FakeJob:
        def __init__(self, command, entries, *_args, spinning=False, **_kwargs):
            self.command = command
            self.entries = {i: e for i, e in enumerate(entries)}
            self.spinning = spinning
            self.paused = False
            self.stopped = False
            started.append(self)

        def pause(self):
            self.paused = True

        def resume(self):
            self.paused = False

        def stop(self):
            self.stopped = True

    def workers_of(job):
        return job.command[job.command.index(fs.__version__) + 2]

    monkeypatch.setattr(fs, "Job", FakeJob)

    # On a spinning system, Scanner._start uses workers=1 and pauses the earlier ZFS job.
    monkeypatch.setattr(mounts, "_any_spins", lambda: True)
    scanner = fs.Scanner(mounts, lambda _e: True, lambda _e: None, lambda *_a, **_kw: None)
    disk = fs.Disk("zfs:rpool")
    scanner._disks["zfs:rpool"] = disk
    disk.waiting[e1.path] = e1
    scanner._start(disk)
    disk.waiting[e2.path] = e2
    scanner._start(disk)
    assert len(started) == 2
    assert started[0].spinning is True and started[1].spinning is True
    assert workers_of(started[0]) == "1" and workers_of(started[1]) == "1"
    assert started[0].paused is True and started[1].paused is False

    # On an SSD-only system, Scanner._start uses workers=WORKERS and does not pause.
    started.clear()
    mounts._load()
    monkeypatch.setattr(mounts, "_any_spins", lambda: False)
    scanner2 = fs.Scanner(mounts, lambda _e: True, lambda _e: None, lambda *_a, **_kw: None)
    disk2 = fs.Disk("zfs:rpool")
    scanner2._disks["zfs:rpool"] = disk2
    disk2.waiting[e1.path] = e1
    scanner2._start(disk2)
    disk2.waiting[e2.path] = e2
    scanner2._start(disk2)
    assert len(started) == 2
    assert started[0].spinning is False and started[1].spinning is False
    assert workers_of(started[0]) == str(fs.WORKERS)
    assert workers_of(started[1]) == str(fs.WORKERS)
    assert started[0].paused is False


def test_opening_root_does_not_measure_root(extension, tmp_path):
    home = tmp_path / "home"
    make(home / "f", 1000)
    file = show(extension, home)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    extension.get_background_items(FakeFile("/"))
    assert extension._text_for(FakeFile("/")) == fs.NOT_MEASURED
    assert "/" not in extension._entries
    assert extension._visible(fs.Entry("/")) is False
    assert extension._showing(extension._entries[file.path]) is True


def test_same_root_overmount_detected_by_mounts_changed(extension, tmp_path):
    parent = tmp_path / "home/me"
    mnt = parent / "mnt"
    mnt.mkdir(parents=True)
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 / {parent} rw - ext4 /dev/sda2 rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        file = show(extension, mnt)
        assert run_until(lambda: idle(extension) and entry_covered(extension, file.path))
        assert file.shown == "0 bytes"
        entry = extension._entries[file.path]
        old_gen = entry.generation
        # Mount the same (8:2, /) over mnt itself.
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 8:2 / {parent} rw - ext4 /dev/sda2 rw\n"
            f"3 2 8:2 / {mnt} rw - ext4 /dev/sda2 rw\n")
        extension._mounts._load()
        extension._mounts_changed()
        assert entry.generation > old_gen
        assert entry.covered is False
        assert entry.total is None
        assert entry.identity is None
        assert run_until(lambda: idle(extension))
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_hidden_saved_rest_defers_nested_disk_lstat_until_shown(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    usb = folder / "usb"
    make(folder / "a", 1000)
    usb.mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 / {usb} rw - ext4 /dev/sdb1 rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("sdb", True))
        monkeypatch.setattr(extension._mounts, "plugged_in", lambda _p: "boot 1")
        real_lstat = os.lstat
        lstats = []
        monkeypatch.setattr(os, "lstat",
                            lambda p, *a, **kw: (lstats.append(str(p)), real_lstat(p, *a, **kw))[1])
        info = real_lstat(folder)
        entry_tmp = fs.Entry(str(folder))
        entry_tmp.real = str(folder)
        entry_tmp.identity = (info.st_dev, info.st_ino)
        which = extension._which(entry_tmp, "boot 1")
        extension._saved.set(
            str(folder), (1000, False), (extension._since_boot() + 1800, which), soon=False)

        # Hidden _text_for must not call _go_on_resting or lstat nested DISK_FS mount.
        extension._mounts._plans.clear()
        lstats.clear()
        monkeypatch.setattr(FakeVisibility, "showing", False)
        file = FakeFile(str(folder))
        extension.get_background_items(FakeFile(str(tmp_path)))
        extension._text_for(file)
        assert str(usb) not in lstats
        entry = extension._entries[str(folder)]
        assert entry.rest_checked is False

        # When shown, _request restores the saved HDD rest.
        monkeypatch.setattr(FakeVisibility, "showing", True)
        extension._request(entry)
        assert entry.rest_checked is True
        assert entry.next_scan > time.monotonic() + 1000

        # A hidden reset (keep_rest=False) sets rest_checked=True so saved rest won't resurrect.
        entry.rest_checked = False
        extension._reset(entry, clear_total=True, keep_rest=False)
        assert entry.rest_checked is True
        assert entry.next_scan == 0
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_hidden_mounts_changed_avoids_nested_disk_lstat(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    usb = folder / "usb"
    make(folder / "a", 1000)
    usb.mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 / {usb} rw - ext4 /dev/sdb1 rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        file = show(extension, folder)
        assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
        entry = extension._entries[file.path]
        real_lstat = os.lstat
        lstats = []
        monkeypatch.setattr(os, "lstat",
                            lambda p, *a, **kw: (lstats.append(str(p)), real_lstat(p, *a, **kw))[1])
        monkeypatch.setattr(FakeVisibility, "showing", False)

        # Case 1: exact total with nested DISK_FS upgrades to >= without lstat on usb.
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 8:2 / {usb} rw - ext4 /dev/sdb1 rw\n"
            f"3 1 0:9 / {folder}/tmp rw - tmpfs tmpfs rw\n")
        extension._mounts._load()
        extension._mounts_changed()
        assert str(usb) not in lstats
        assert entry.total == (1000, True)
        assert file.shown == "≥ 1.0 kB"

        # Case 2: resting >= total with nested HDD keeps >= and rest without lstat on usb.
        entry.total = (1000, True)
        entry.text = fs.format_total(1000, True)
        entry.mounts = extension._mounts.around(entry.real)
        entry.next_scan = time.monotonic() + 1800
        file.add_string_attribute(fs.ATTRIBUTE, entry.text)
        monkeypatch.setattr(extension._mounts, "disk",
                            lambda p: ("sdb", True) if p == str(usb) else ("sda", False))
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 8:2 / {usb} rw - ext4 /dev/sdb1 rw\n"
            f"3 1 0:9 / {folder}/tmp rw - tmpfs tmpfs rw\n"
            f"4 1 0:10 / {folder}/nas rw - nfs4 s:/ rw\n")
        extension._mounts._load()
        lstats.clear()
        extension._mounts_changed()
        assert str(usb) not in lstats
        assert entry.total == (1000, True)
        assert entry.next_scan > time.monotonic() + 1000
        assert file.shown == "≥ 1.0 kB"
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_repointed_symlink_to_missing_child_shows_unknown_and_recovers(extension, tmp_path):
    a_sub = tmp_path / "a/sub"
    b_dir = tmp_path / "b"
    make(a_sub / "f", 1000)
    b_dir.mkdir()
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "a")
    file = FakeFile(str(link / "sub"))
    extension.get_background_items(FakeFile(str(link)))
    extension.update_file_info(file)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[file.path]
    entry.covered = False

    # Repoint /link to /b where sub does not exist.
    link.unlink()
    link.symlink_to(b_dir)
    extension._mounts._real_at = 0
    extension._request(entry)
    assert entry.real == str(b_dir / "sub")
    assert entry.total is None
    assert file.shown == fs.UNKNOWN

    # Repointing back recovers cleanly on click.
    link.unlink()
    link.symlink_to(tmp_path / "a")
    extension._mounts._real_at = 0
    extension._request(entry, changed=True)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")


def test_mounts_changed_ignores_closed_entries_and_clears_left_alone(extension, tmp_path, monkeypatch):
    folder = tmp_path / "closed"
    make(folder / "f", 1000)
    entry = fs.Entry(str(folder))
    entry.real = str(folder)
    entry.mounts = extension._mounts.around(entry.real)
    extension._entries[entry.path] = entry
    showing_calls, locate_calls = [], []
    orig_showing = extension._visibility.showing_in
    orig_locate = extension._mounts.locate
    monkeypatch.setattr(extension._visibility, "showing_in",
                        lambda p: (showing_calls.append(p), orig_showing(p))[1])
    monkeypatch.setattr(extension._mounts, "locate",
                        lambda p: (locate_calls.append(p), orig_locate(p))[1])

    # Unrelated mount change must not query visibility or locate() for closed entries.
    extension._mounts_changed()
    assert not showing_calls
    assert not locate_calls

    # Own mount change on a closed left_alone entry clears left_alone.
    entry.left_alone = True
    entry.mounts = (("/", ("ext4", (b"8:1", b"/"), "8:1", "/dev/sda1")), [])
    monkeypatch.setattr(extension._mounts, "around",
                        lambda _p: (("/", ("ext4", (b"8:2", b"/"), "8:2", "/dev/sdb1")), []))
    extension._mounts_changed()
    assert entry.left_alone is False


def test_visible_skips_sibling_disk_probe_when_column_hidden(extension, tmp_path, monkeypatch):
    parent = tmp_path / "parent"
    a, b = parent / "a", parent / "b"
    make(a / "f", 1000)
    make(b / "f", 1000)
    fa, fb = show(extension, a), FakeFile(str(b))
    extension.update_file_info(fb)
    assert run_until(lambda: idle(extension) and fa.shown == "1.0 kB")
    extension.get_background_items(FakeFile(str(a)))
    entry_a = extension._entries[str(a)]
    entry_b = extension._entries[str(b)]
    entry_b.refs.clear()   # simulate Nautilus dropping sibling b

    probed = []
    orig_is_there = extension._is_there
    monkeypatch.setattr(extension, "_is_there",
                        lambda e: (probed.append(e.path), orig_is_there(e))[1])
    monkeypatch.setattr(FakeVisibility, "showing", False)
    assert extension._visible(entry_a) is False
    assert not probed


def test_overmount_missing_dir_transitions_pending_to_unknown(extension, tmp_path):
    mnt = tmp_path / "mnt"
    photos = mnt / "photos"
    make(photos / "pic", 500)
    file = show(extension, photos)
    assert run_until(lambda: idle(extension) and file.shown == "500 bytes")
    entry = extension._entries[file.path]

    # Overmount cleared identity/total and displayed PENDING; missing folder must show UNKNOWN.
    extension._reset(entry, clear_identity=True, clear_total=True, clear_display=True)
    assert file.shown == fs.PENDING
    photos.rename(tmp_path / "photos_gone")
    extension._request(entry)
    assert file.shown == fs.UNKNOWN

    # Non-repointed Nautilus 50 rename with an existing displayed size keeps the old size.
    file.add_string_attribute(fs.ATTRIBUTE, "500 bytes")
    entry.identity = None
    extension._request(entry)
    assert file.shown == "500 bytes"


def test_nested_disk_shadowed_by_tmpfs_clears_hdd_total_and_rest(extension, tmp_path, monkeypatch):
    folder = tmp_path / "hdd"
    sub = folder / "sub"
    usb = sub / "usb"
    make(folder / "a", 1000)
    usb.mkdir(parents=True)
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 / {usb} rw - ext4 /dev/sdb1 rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        monkeypatch.setattr(extension._mounts, "disk_to_spare", lambda _p: ("sda", True))
        file = show(extension, folder)
        assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
        entry = extension._entries[file.path]
        entry.total = (10 ** 9, False)
        entry.text = fs.format_total(10 ** 9, False)
        entry.next_scan = time.monotonic() + 3600

        # Rapidly mounting tmpfs at sub and usb beneath it shadows usb out of _disk_mounts.
        mounts_file.write_text(
            f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 0:20 / {sub} rw - tmpfs tmpfs rw\n"
            f"3 2 8:2 / {usb} rw - ext4 /dev/sdb1 rw\n")
        extension._mounts._load()
        extension._mounts_changed()
        assert entry.total is None
        assert entry.next_scan == 0
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_reap_watches_cancels_orphaned_timer_on_closed_watchless_entry(extension, tmp_path):
    folder = tmp_path / "d"
    folder.mkdir()
    entry = fs.Entry(str(folder))
    entry.real = str(folder)
    extension._entries[entry.path] = entry
    extension._wait(entry, 3600)
    timer = entry.timer
    assert timer != 0 and not entry.watches and not entry.files()
    extension._reap_watches()
    assert entry.timer == 0
    assert GLib.MainContext.default().find_source_by_id(timer) is None


def test_follow_renamed_skips_redundant_write_and_updates_last_result(extension, tmp_path, monkeypatch):
    old_dir = tmp_path / "old"
    new_dir = tmp_path / "new"
    make(new_dir / "f", 1000)
    file = FakeFile(str(new_dir))
    entry = fs.Entry(str(old_dir))
    entry.refs.append(file.weak_ref())
    extension._entries[entry.path] = entry
    writes = []
    orig_add = file.add_string_attribute
    monkeypatch.setattr(file, "add_string_attribute",
                        lambda attr, val: (writes.append(val), orig_add(attr, val))[1])
    monkeypatch.setattr(extension, "_text_for", lambda _f: "1.0 kB")

    # Same text already shown -> no redundant write.
    file.add_string_attribute(fs.ATTRIBUTE, "1.0 kB")
    writes.clear()
    extension._last_result = 0
    extension._follow_renamed(entry)
    assert writes == []
    assert extension._last_result == 0

    # Different text -> writes attribute and updates _last_result.
    entry.refs.append(file.weak_ref())
    file.add_string_attribute(fs.ATTRIBUTE, "2.0 kB")
    writes.clear()
    extension._follow_renamed(entry)
    assert writes == ["1.0 kB"]
    assert extension._last_result > 0


def test_hidden_saved_exact_size_marks_partial_when_unmeasured_mount_inside(extension, tmp_path, monkeypatch):
    folder = tmp_path / "d"
    sub = folder / "tmp"
    make(folder / "a", 1000)
    sub.mkdir(parents=True)
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:20 / {sub} rw - tmpfs tmpfs rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        extension._saved.set(str(folder), (1000, False))
        monkeypatch.setattr(extension._visibility, "showing_in", lambda _p: False)
        # Cold-load path: entry is not yet cached in _entries.
        cold_file = FakeFile(str(folder))
        extension.update_file_info(cold_file)
        assert cold_file.shown == "≥ 1.0 kB"
        assert extension._entries[str(folder)].total == (1000, True)

        # Cached path: existing ref is notified when a new hidden file triggers the upgrade.
        old_file = FakeFile(str(folder))
        old_file.add_string_attribute(fs.ATTRIBUTE, "1.0 kB")
        entry = extension._entries[str(folder)] = fs.Entry(str(folder), (1000, False))
        entry.real = str(folder)
        entry.add_file(old_file)
        new_file = FakeFile(str(folder))
        extension.update_file_info(new_file)
        assert new_file.shown == "≥ 1.0 kB"
        assert entry.total == (1000, True)
        assert old_file.shown == "≥ 1.0 kB"
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_deeper_readable_subfolders_stay_watched_past_cache_dir(extension, tmp_path, monkeypatch):
    # Extension cache folder sits at depth 2; deeper readable folders must still update live.
    root = tmp_path / "home"
    deep = root / "a" / "b" / "c"
    make(deep / "f", 1000)
    cache_dir = root / ".cache" / "folder-size-nautilus"
    cache_dir.mkdir(parents=True)
    monkeypatch.setattr(extension._saved, "folder", frozenset([str(cache_dir)]))
    file = show(extension, root)
    assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    entry = extension._entries[str(root)]
    assert not entry.all_watched and not entry.covered
    make(deep / "g", 1000)
    assert run_until(lambda: idle(extension) and file.shown == "2.0 kB")


def test_deeper_readable_subfolders_stay_watched_past_unreadable_dir(extension, tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root can read chmod 000 directories")
    root = tmp_path / "home"
    deep = root / "a" / "b" / "c"
    make(deep / "f", 1000)
    locked = root / "lost+found"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        file = show(extension, root)
        assert run_until(lambda: idle(extension) and file.shown == "≥ 1.0 kB")
        entry = extension._entries[str(root)]
        assert not entry.all_watched and not entry.covered
        make(deep / "g", 1000)
        assert run_until(lambda: idle(extension) and file.shown == "≥ 2.0 kB")
    finally:
        locked.chmod(0o700)


def test_scanner_go_on_does_not_kill_watchdog(extension, tmp_path, monkeypatch):
    import types

    d1, d2 = tmp_path / "d1", tmp_path / "d2"
    make(d1 / "a", 1000)
    make(d2 / "b", 2000)
    f1 = show(extension, d1)
    assert run_until(lambda: idle(extension) and f1.shown == "1.0 kB")
    e1 = extension._entries[str(d1)]
    e1.next_scan = 0
    e1.covered = False
    e1.busy = False

    # Simulate an active job on d2 while d1 is resumed by _go_on.
    stopped = []
    active_job = types.SimpleNamespace(
        entries={0: e1}, stopped=False, paused=False, hidden_looks=0,
        pause=lambda: setattr(active_job, "paused", True),
        resume=lambda: setattr(active_job, "paused", False),
        stop=lambda: (stopped.append(True), setattr(active_job, "stopped", True)))
    jobs = extension._scanner._disks.setdefault("disk", fs.Disk("disk")).jobs
    jobs.append(active_job)
    try:
        extension._scanner._interrupted[e1.path] = e1
        extension._scanner._return_looks = 2
        monkeypatch.setattr(extension._scanner, "_wanted", lambda _e: False)

        # Must not raise KeyError (which would kill _look while leaving _looking=True).
        assert extension._scanner._look() is True
        assert e1.busy is True
        assert e1.path not in extension._scanner._interrupted
        assert extension._scanner._looking is True

        # Subsequent watchdog ticks must still stop the hidden active job.
        active_job.hidden_looks = fs.HIDDEN_LOOKS
        extension._scanner._look()
        assert stopped == [True]
    finally:
        if active_job in jobs:
            jobs.remove(active_job)
    assert run_until(lambda: idle(extension))


def test_repointing_symlink_out_of_left_alone_updates_display(extension, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    local_empty = tmp_path / "local_empty"
    local_full = tmp_path / "local_full"
    outside.mkdir()
    local_empty.mkdir()
    make(local_full / "sub" / "f", 1000)
    link = tmp_path / "link"
    link.symlink_to(outside)
    target = link / "sub"
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:20 / {outside} rw - tmpfs tmpfs rw\n")
    orig_source = extension._mounts._source
    extension._mounts._source = open(mounts_file, "rb")
    extension._mounts._load()
    try:
        # Leave entry left_alone=True pointing at unmeasured mount.
        file = FakeFile(str(target))
        file.add_string_attribute(fs.ATTRIBUTE, "—")
        entry = extension._entries[str(target)] = fs.Entry(str(target))
        entry.real = str(outside / "sub")
        entry.left_alone = True
        entry.add_file(file)
        monkeypatch.setattr(extension, "_showing", lambda _e: True)

        # Repoint to a local dir lacking sub -> clears left_alone and displays "?".
        link.unlink()
        link.symlink_to(local_empty)
        extension._mounts._real_at = 0
        extension._request(entry)
        assert entry.left_alone is False
        assert file.shown == "?"

        # Reset back to left_alone=True and repoint to a local dir with sub -> shows "…" then size.
        entry.left_alone = True
        entry.real = str(outside / "sub")
        entry.identity = None
        entry.total = entry.text = None
        file.add_string_attribute(fs.ATTRIBUTE, "—")
        link.unlink()
        link.symlink_to(local_full)
        extension._mounts._real_at = 0
        extension._request(entry)
        assert entry.left_alone is False
        assert file.shown == "…"
        assert run_until(lambda: idle(extension) and file.shown == "1.0 kB")
    finally:
        extension._mounts._source.close()
        extension._mounts._source = orig_source
        extension._mounts._load()


def test_watch_level_stops_on_enospc_and_max_directories(extension, tmp_path, monkeypatch):
    import ctypes
    import errno
    import types

    folder = tmp_path / "d"
    sub = folder / "sub"
    sub2 = folder / "sub2"
    sub.mkdir(parents=True)
    sub2.mkdir(parents=True)
    file = FakeFile(str(folder))
    info = os.lstat(folder)
    entry = fs.Entry(str(folder))
    entry.real = str(folder)
    entry.identity = (info.st_dev, info.st_ino)
    entry.mounts = extension._mounts.around(str(folder))
    entry.add_file(file)
    extension._entries[str(folder)] = entry
    monkeypatch.setattr(extension, "_showing", lambda _e: True)

    # ENOSPC stops asking for deeper levels.
    orig_add = extension._watches._libc.inotify_add_watch
    def fail_enospc(_fd, _path, _mask):
        ctypes.set_errno(errno.ENOSPC)
        return -1
    monkeypatch.setattr(extension._watches._libc, "inotify_add_watch", fail_enospc)
    job = types.SimpleNamespace(
        entries={0: entry}, watching={0}, watch_ok={0: True},
        generations={0: entry.generation}, watches={0: set()}, first_level=set())
    assert extension._watch_level(job, [(0, [os.fsencode(str(sub))])]) == b"\x00"
    assert extension._watches.full is True
    assert job.watch_ok[0] is False

    # Exact fit at max_directories keeps watching and stays watch_ok; exceeding it stops.
    monkeypatch.setattr(extension._watches._libc, "inotify_add_watch", orig_add)
    extension._watches.full = False
    extension._scanner.max_directories = 1
    job2 = types.SimpleNamespace(
        entries={0: entry}, watching={0}, watch_ok={0: True},
        generations={0: entry.generation}, watches={0: set()}, first_level=set())
    assert extension._watch_level(job2, [(0, [os.fsencode(str(sub))])]) == b"\x01"
    assert extension._watches.full is False
    assert job2.watch_ok[0] is True
    assert extension._watch_level(job2, [(0, [os.fsencode(str(sub2))])]) == b"\x00"
    assert extension._watches.full is True
    assert job2.watch_ok[0] is False




