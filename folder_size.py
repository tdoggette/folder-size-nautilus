# SPDX-FileCopyrightText: 2026 tdoggette
# SPDX-License-Identifier: MIT
"""Nautilus extension: a "Total Size" list-view column with recursive folder sizes.

Needs nautilus-python 4 (Nautilus 43 or later) and GNU coreutils.
Install as ~/.local/share/nautilus-python/extensions/folder_size.py, then run
`nautilus -q`. Turn the column on under "Visible Columns" in list view.

Folders are measured by `du`. When there are many, the small ones are added up in batches
by this same file, run as a separate program. Both run at idle priority, one at a time
on a spinning disk, and only while the column is visible. The last known sizes, with
their folders' paths, are kept in ~/.cache/folder-size-nautilus/sizes.json.
"""

import os
import stat
import sys
import time

SMALL_FOLDER = 500        # up to this many things inside, du isn't worth starting
BATCH_TIME = 0.25         # seconds of measuring small folders between results


def measure_small(root):
    """(size, directories) as du would find them, the nearest first.

    None if the folder isn't small, or needs du for any other reason."""
    try:
        device = os.lstat(root).st_dev
        size = count = 0
        linked = set()
        directories = [root]
        for directory in directories:   # grows as directories are found
            with os.scandir(directory) as items:
                for item in items:
                    count += 1
                    if count > SMALL_FOLDER:
                        return None
                    info = item.stat(follow_symlinks=False)
                    if info.st_dev != device:
                        return None
                    if stat.S_ISDIR(info.st_mode):
                        directories.append(item.path)
                    elif stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                        if info.st_nlink > 1:
                            if info.st_ino in linked:
                                continue
                            linked.add(info.st_ino)
                        size += info.st_size
    except OSError:
        return None
    return size, directories


def measure_batch(roots):
    """Results for as many of the folders as there is time for, at least one."""
    end = time.monotonic() + BATCH_TIME
    results = []
    for root in roots:
        results.append(measure_small(root))
        if time.monotonic() > end:
            break
    return results


def pack(results):
    """Results as bytes: the size and directories, each ended by a NUL, or "large"
    for None, and another NUL after every result. Python's json is slow to load."""
    return b"".join(
        b"large\0\0" if result is None else
        b"%d\0%s\0\0" % (result[0], b"\0".join(map(os.fsencode, result[1])))
        for result in results)


def unpack(data):
    results = []
    for record in data.split(b"\0\0")[:-1]:
        size, *directories = record.split(b"\0")
        results.append(None if size == b"large" else
                       (int(size), [os.fsdecode(path) for path in directories]))
    return results


# The rest is only for Nautilus. Leaving it out makes the helper start faster.
if __name__ == "__main__":
    sys.stdout.buffer.write(pack(measure_batch(sys.argv[1:])))
    sys.exit()

import json  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
from collections import Counter  # noqa: E402

from gi.repository import Gio, GLib, GObject, Nautilus  # noqa: E402

__version__ = "1.1.0"

# All extensions share these names, and the provider class's name, so they must
# be unique. COLUMN is saved in the user's settings: changing it hides the column.
COLUMN = "FolderSize::total"
ATTRIBUTE = "folder_size_nautilus_total"

MAX_JOBS = min(os.cpu_count() or 1, 8)   # du processes at once on a disk
FEW = 16                  # with no more folders than this, du does them all
MAX_BATCH = 512           # folders checked for being small at once
START_DELAY = 10          # milliseconds for a folder's requests to come together
MIN_INTERVAL = 2          # seconds before a folder may be measured again...
MAX_INTERVAL = 120        # ...and the longest such wait
COST_FACTOR = 20          # in between: this many times what the last scan took
SCAN_TIMEOUT = 600        # give up on a process after this many seconds
TIMEOUT_INTERVAL = 3600   # and don't retry it for this long
MAX_ENTRIES = 4096        # results remembered
SAVE_DELAY = 3            # seconds from a new result to writing it to disk
WATCH_DEPTH = 3           # levels inside a folder that can be watched for changes
MAX_WATCHES = 512         # directories watched in all...
MAX_FOLDER_WATCHES = 32   # ...and for one folder
ECHO_TIME = 3             # Nautilus reacts to a new result for up to this long

PENDING, UNKNOWN, NOT_MEASURED = "…", "?", "—"

# Real disks. One of these mounted inside a folder is added to its total.
DISK_FS = frozenset(
    "bcachefs btrfs exfat ext2 ext3 ext4 f2fs fuseblk hfsplus jfs msdos ntfs ntfs3 "
    "reiserfs vfat xfs zfs".split())
# Also safe to measure when opened directly. Anything else (network shares,
# /proc and so on) could hang or give nonsense, so is never touched.
LOCAL_FS = DISK_FS | frozenset(
    "ecryptfs fuse.cryfs fuse.encfs fuse.gocryptfs fuse.mergerfs iso9660 overlay "
    "ramfs squashfs tmpfs udf".split())

# Nautilus sorts extension columns by comparing the text byte by byte. These
# characters are invisible and in ascending byte order, so a fixed-width number
# written with them in front of the text makes the column sort by real size.
_DIGITS = "\u2061\u2062\u2063\u2064"
_KEY_LENGTH = 30


def sort_key(size):
    return "".join(_DIGITS[size >> shift & 3]
                   for shift in range(2 * (_KEY_LENGTH - 1), -1, -2))


def format_total(size, partial=False):
    return sort_key(size) + ("≥ " if partial else "") + GLib.format_size(size)


class Mounts:
    """The mount table. Read from /proc, so a dead network share can't block it."""

    TTL = 5

    def __init__(self, source="/proc/self/mountinfo", sys_block="/sys/dev/block"):
        self._source = source
        self._sys = sys_block
        self._disks = {}
        self._read_at = None
        self._table = {}

    def _mounts(self):
        now = time.monotonic()
        if self._read_at is None or now - self._read_at > self.TTL:
            with open(self._source, "rb") as source:
                self._table = self._parse(source.read())
            self._read_at = now
            self._disks.clear()
        return self._table

    @staticmethod
    def _parse(data):
        table = {}
        for line in data.splitlines():
            left, _, right = line.partition(b" - ")
            fields = left.split()
            device, root, point = fields[2:5]
            point = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), point)
            fstype, source = right.split()[:2]
            fstype = fstype.decode()
            # Btrfs subvolumes share a device but hold different files. On other
            # filesystems a second mount of a device is the same files again.
            identity = (device, root) if fstype == "btrfs" else device
            table[os.fsdecode(point)] = (fstype, identity, device.decode(),
                                         os.fsdecode(source))
        return table

    def _find(self, path):
        table = self._mounts()
        while path not in table and path != "/":
            path = os.path.dirname(path)
        return table.get(path, ("unknown", None, "", ""))

    def is_local(self, path):
        return self._find(path)[0] in LOCAL_FS

    def disk(self, path):
        """(name, spinning) of the disk that holds path."""
        _, _, device, source = self._find(path)
        if device not in self._disks:
            self._disks[device] = self._look_up_disk(device, source)
        return self._disks[device]

    def _look_up_disk(self, device, source):
        folder = os.path.realpath(f"{self._sys}/{device}")
        if not os.path.exists(folder) and source.startswith("/dev/"):
            # Btrfs makes up a device number, so go by the name.
            try:
                number = os.stat(source).st_rdev
            except OSError:
                return device, False
            folder = os.path.realpath(f"{self._sys}/{os.major(number)}:{os.minor(number)}")
        if os.path.exists(folder + "/partition"):
            folder = os.path.dirname(folder)
        try:
            with open(folder + "/queue/rotational", encoding="ascii") as file:
                return folder, file.read().strip() == "1"
        except OSError:
            return device, False

    def disks_inside(self, path):
        """Mount points below path whose files its own filesystem doesn't hold."""
        prefix = path.rstrip("/") + "/"
        seen = {self._find(path)[1]}
        found = []
        for point, (fstype, identity, *_) in self._mounts().items():
            if (point.startswith(prefix) and point != path
                    and fstype in DISK_FS and identity not in seen):
                seen.add(identity)
                found.append(point)
        return found


class SavedSizes:
    """The last known sizes, so that a folder seen before shows one at once."""

    def __init__(self, path=None):
        self._path = path or os.path.join(
            GLib.get_user_cache_dir(), "folder-size-nautilus", "sizes.json")
        self._sizes = self._load()
        self._timer = 0

    def _load(self):
        try:
            with open(self._path, encoding="utf-8") as file:
                return {path: (int(size), bool(partial))
                        for path, (size, partial) in json.load(file).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def get(self, path):
        return self._sizes.get(path)

    def set(self, path, total):
        if self._sizes.pop(path, None) != total and not self._timer:
            self._timer = GLib.timeout_add_seconds(SAVE_DELAY, self._save)
        if total is not None:
            self._sizes[path] = total   # last, so the oldest are dropped first
        while len(self._sizes) > MAX_ENTRIES:
            del self._sizes[next(iter(self._sizes))]

    def _save(self):
        self._timer = 0
        try:
            os.makedirs(os.path.dirname(self._path), mode=0o700, exist_ok=True)
        except OSError as error:
            print(f"folder_size: cannot save sizes: {error}")
            return GLib.SOURCE_REMOVE
        Gio.File.new_for_path(self._path).replace_contents_bytes_async(
            GLib.Bytes.new(json.dumps(self._sizes).encode()), None, False,
            Gio.FileCreateFlags.PRIVATE | Gio.FileCreateFlags.REPLACE_DESTINATION,
            None, self._saved)
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _saved(file, result):
        try:
            file.replace_contents_finish(result)
        except GLib.Error as error:
            print(f"folder_size: cannot save sizes: {error.message}")


class Entry:
    """What is known about one folder."""

    def __init__(self, path, total=None):
        self.path = path
        self.parent = os.path.dirname(path)
        self.text = format_total(*total) if total else None   # last result
        self.next_scan = 0     # not measured again before this time
        self.changed = False   # changed while being measured
        self.timer = 0
        self.refs = []         # weak references to the Nautilus file objects
        self.monitors = {}     # directories in it being watched for changes
        self.covered = False   # every change in it would be noticed

    def add_file(self, file):
        self.refs = [ref for ref in self.refs if ref() not in (None, file)]
        self.refs.append(file.weak_ref())

    def files(self):
        return [file for file in (ref() for ref in self.refs)
                if file is not None and not file.is_gone()
                and file.get_location().get_path() == self.path]

    def watch(self, directories, on_change):
        for path in self.monitors.keys() - set(directories):
            self.monitors.pop(path).cancel()
        for path in directories:
            if path not in self.monitors:
                try:
                    monitor = Gio.File.new_for_path(path).monitor_directory(
                        Gio.FileMonitorFlags.NONE, None)
                except GLib.Error:
                    return   # gone, or out of watches: refreshing still works
                monitor.connect("changed", lambda *_args: on_change(self))
                self.monitors[path] = monitor

    def unwatch(self):
        self.watch([], None)
        self.covered = False


def _command_prefix():
    """Run at idle priority, and end if Nautilus exits."""
    # Not nice: the one in Ubuntu 26.04 rejects names that aren't valid UTF-8.
    prefix = []
    for command in (["setpriv", "--pdeathsig", "TERM"], ["chrt", "--idle", "0"],
                    ["ionice", "-c", "3"]):
        if shutil.which(command[0]):
            prefix += command
    return prefix


class Disk:
    """Folders on one disk that are waiting, and what is running on it."""

    def __init__(self, spinning):
        self.spinning = spinning
        self.unchecked = {}    # may be small
        self.large = {}        # need du
        self.checking = False
        self.measuring = 0


class Job:
    """A running process. on_done gets (out, err), or None if it failed."""

    def __init__(self, command, on_done):
        self.started = time.monotonic()
        self.stopped = False
        self.timed_out = False
        self._on_done = on_done
        launcher = Gio.SubprocessLauncher.new(
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        launcher.setenv("LC_ALL", "C", True)
        self._process = launcher.spawnv(command)
        self._timer = GLib.timeout_add_seconds(SCAN_TIMEOUT, self._time_out)
        self._process.communicate_async(None, None, self._finished)

    def stop(self):
        self.stopped = True
        self._process.force_exit()

    def _time_out(self):
        # Don't wait for it to end: one stuck on a failing disk can't be killed.
        self.timed_out = True
        self._timer = 0
        self._process.force_exit()
        self._on_done(self, None)
        return GLib.SOURCE_REMOVE

    def _finished(self, process, result):
        if self.timed_out:
            return
        GLib.source_remove(self._timer)
        try:
            _, out, err = process.communicate_finish(result)
            output = (out.get_data() or b"", err.get_data() or b"")
        except GLib.Error:
            output = None
        self._on_done(self, output)


class Scanner:
    """Measures folders and passes the results to
    on_result(entry, total, directories, complete).

    total is (size, partial), or None if it is unknown. directories are those inside
    the folder, the nearest first, and complete says whether that is all of them."""

    def __init__(self, mounts, on_result):
        self._mounts = mounts
        self._on_result = on_result
        self._prefix = _command_prefix()
        self._python = shutil.which("python3")
        self._disks = {}
        self._pending = {}     # path: its Disk, for everything waiting or running
        self._running = {}     # path: (entry, Job) for each du
        self._starting = False
        self.priority_parent = None

    @property
    def idle(self):
        return not self._pending

    def busy(self, entry):
        return entry.path in self._pending

    def add(self, entry):
        name, spinning = self._mounts.disk(entry.path)
        if name not in self._disks:
            self._disks[name] = Disk(spinning)
        disk = self._pending[entry.path] = self._disks[name]
        disk.spinning = spinning   # names are reused
        disk.unchecked[entry.path] = entry
        if not self._starting:
            self._starting = True
            GLib.timeout_add(START_DELAY, self._start_all)

    def drop_unwatched(self):
        """Stop work on folders that Nautilus no longer holds."""
        for disk in self._disks.values():
            for stage in (disk.unchecked, disk.large):
                for path in [p for p, e in stage.items() if not e.files()]:
                    del stage[path], self._pending[path]
        for entry, job in self._running.values():
            if not entry.files():
                job.stop()

    def _start_all(self):
        self._starting = False
        for disk in self._disks.values():
            if len(disk.unchecked) <= FEW and not disk.checking:
                disk.large.update(disk.unchecked)
                disk.unchecked.clear()
            self._start(disk)
        return GLib.SOURCE_REMOVE

    def _start(self, disk):
        """Start what may run now. On a spinning disk that is one thing at a time,
        because moving between two places is slower than doing them in turn."""
        if disk.unchecked and not disk.checking and not (disk.spinning and disk.measuring):
            self._check(disk)
        if disk.spinning and disk.checking:
            return
        while disk.large and disk.measuring < (1 if disk.spinning else MAX_JOBS):
            self._measure(disk, self._take(disk.large, 1)[0])

    def _take(self, stage, count):
        """The folder being looked at first, then the latest requests."""
        paths = [path for path, entry in stage.items()
                 if entry.parent == self.priority_parent][:count]
        paths = paths or list(stage)[-count:]
        return [stage.pop(path) for path in paths]

    # Small folders

    def _check(self, disk):
        entries = self._take(disk.unchecked, MAX_BATCH)
        disk.checking = True

        def done(_job, output):
            disk.checking = False
            self._checked(disk, entries, output)
            self._start(disk)

        try:
            if not self._python:
                raise GLib.Error("python3 not found")
            Job([*self._prefix, self._python, "-I", "-S", os.path.abspath(__file__),
                 *(entry.path for entry in entries)], done)
        except GLib.Error:
            done(None, None)

    def _checked(self, disk, entries, output):
        try:
            results = unpack(output[0])
        except (TypeError, ValueError):
            results = []
        results = results or [None] * len(entries)   # it failed: du can do them all
        for entry, result in zip(entries, results):
            if result is None or self._mounts.disks_inside(entry.path):
                disk.large[entry.path] = entry
            else:
                size, directories = result
                self._finish(entry, MIN_INTERVAL, (size, False), directories, True)
        # Those there was no time for go first next time.
        disk.unchecked = {entry.path: entry for entry in entries[len(results):]
                          } | disk.unchecked

    # Large folders

    def _measure(self, disk, entry):
        roots = [entry.path, *self._mounts.disks_inside(entry.path)]
        disk.measuring += 1

        def done(job, output):
            disk.measuring -= 1
            self._running.pop(entry.path, None)
            self._measured(entry, roots, job, output)
            self._start(disk)

        try:
            job = Job([*self._prefix, "du", "-x0", f"--max-depth={WATCH_DEPTH}",
                       "--apparent-size", "--block-size=1", "--", *roots], done)
        except GLib.Error as error:
            print(f"folder_size: cannot run du: {error.message}")
            disk.measuring -= 1
            self._finish(entry, MAX_INTERVAL)
        else:
            self._running[entry.path] = (entry, job)

    def _measured(self, entry, roots, job, output):
        if job.stopped:
            del self._pending[entry.path]
            entry.next_scan = 0
            if entry.files():   # opened again meanwhile
                self.add(entry)
        elif job.timed_out:
            self._finish(entry, TIMEOUT_INTERVAL)
        else:
            took = time.monotonic() - job.started
            self._finish(entry, min(max(took * COST_FACTOR, MIN_INTERVAL), MAX_INTERVAL),
                         *self._read(roots, *(output or (b"", b""))))

    @staticmethod
    def _read(roots, out, err):
        sizes = {}
        for record in out.split(b"\0"):
            if record:
                size, _, path = record.partition(b"\t")
                sizes[os.fsdecode(path)] = int(size)
        if roots[0] not in sizes:
            return None, [], False
        total = sum(sizes.get(root, 0) for root in roots)
        directories = sorted(sizes, key=lambda path: path.count("/"))
        bottom = roots[0].rstrip("/").count("/") + WATCH_DEPTH
        complete = len(roots) == 1 and directories[-1].count("/") < bottom
        return (total, b"Permission denied" in err), directories, complete

    def _finish(self, entry, interval, total=None, directories=(), complete=False):
        del self._pending[entry.path]
        entry.text = format_total(*total) if total else UNKNOWN
        entry.next_scan = time.monotonic() + interval
        self._on_result(entry, total, directories, complete)


class ColumnVisibility:
    """Whether the column is showing, so that nothing is measured for nobody."""

    KEY = "metadata::nautilus-list-view-visible-columns"
    TTL = 1

    def __init__(self, on_change):
        self._viewer = Gio.Settings.new("org.gnome.nautilus.preferences")
        self._columns = Gio.Settings.new("org.gnome.nautilus.list-view")
        self._custom = {}
        self._on_change = on_change
        self._viewer.connect("changed::default-folder-viewer", self._changed)
        self._columns.connect("changed::default-visible-columns", self._changed)

    def _changed(self, *_args):
        self._custom.clear()
        # Let Nautilus finish handling the same change first.
        GLib.idle_add(self._on_change)

    def showing_in(self, folder):
        if self._viewer.get_string("default-folder-viewer") != "list-view":
            return False
        columns = (self._custom_columns(folder)
                   or self._columns.get_strv("default-visible-columns"))
        return COLUMN.lower() in (name.lower() for name in columns)

    def _custom_columns(self, folder):
        now = time.monotonic()
        read_at, columns = self._custom.get(folder, (None, None))
        if read_at is None or now - read_at > self.TTL:
            try:
                info = Gio.File.new_for_path(folder).query_info(
                    self.KEY, Gio.FileQueryInfoFlags.NONE, None)
                columns = info.get_attribute_stringv(self.KEY)
            except GLib.Error:
                columns = None
            if len(self._custom) > 100:
                self._custom.clear()
            self._custom[folder] = (now, columns)
        return columns


class FolderSizeNautilusExtension(GObject.GObject, Nautilus.ColumnProvider,
                                  Nautilus.InfoProvider, Nautilus.MenuProvider):
    def __init__(self):
        super().__init__()
        self._entries = {}
        self._siblings = Counter()   # entries in each parent folder
        self._watched = set()        # entries being watched
        self._folder = None
        self._last_result = float("-inf")
        self._saved = SavedSizes()
        self._mounts = Mounts()
        self._scanner = Scanner(self._mounts, self._show_result)
        self._visibility = ColumnVisibility(self._refresh_folder)

    # Called by Nautilus

    def get_columns(self):
        return [Nautilus.Column(name=COLUMN, attribute=ATTRIBUTE, label="Total Size",
                                description="Size including everything inside folders")]

    def update_file_info(self, file):
        """A file appeared, changed, or was reloaded.

        This answers at once and fills the size in later. The documented way to be
        slow, update_file_info_full, makes Nautilus handle one file at a time and
        holds up every other extension until it finishes."""
        file.add_string_attribute(ATTRIBUTE, self._text_for(file))

    def get_background_items(self, folder):
        """Adds no menu items. Nautilus calls this whenever a folder is opened or
        the selection changes, which is the cue to refresh old sizes.

        It also calls this after a new size is shown. Reacting to that would
        measure the folder for ever, so those calls are ignored."""
        path = folder.get_location().get_path()
        if path != self._folder:
            self._folder = self._scanner.priority_parent = path
            self._scanner.drop_unwatched()
            for entry in list(self._watched):
                if not entry.files():
                    self._unwatch(entry)
            self._refresh_folder()
        elif (self._scanner.idle
              and time.monotonic() - self._last_result > ECHO_TIME):
            self._refresh_folder()
        return []

    # Internal

    def _text_for(self, file):
        path = file.get_location().get_path()
        if file.get_uri_scheme() != "file" or not path:
            return ""
        if not self._mounts.is_local(path):
            return NOT_MEASURED
        try:
            info = os.lstat(path)
        except OSError:
            return UNKNOWN
        if stat.S_ISREG(info.st_mode):
            return format_total(info.st_size)
        if not stat.S_ISDIR(info.st_mode):
            return NOT_MEASURED   # links and devices take no space of their own

        entry = self._entries.get(path)
        if entry is None:
            self._prune()
            entry = self._entries[path] = Entry(path, self._saved.get(path))
            self._siblings[entry.parent] += 1
        entry.add_file(file)
        self._request(entry, changed=True)
        return entry.text or PENDING

    def _in_folder(self, entry):
        """In the open folder, or in one expanded inside it."""
        return self._folder and (entry.parent == self._folder or entry.parent.startswith(
            self._folder.rstrip("/") + "/"))

    def _showing(self, entry):
        return (self._visibility.showing_in(entry.parent)
                or self._in_folder(entry) and self._visibility.showing_in(self._folder))

    def _request(self, entry, changed=False):
        if not self._showing(entry):
            self._unwatch(entry)
            return
        if self._scanner.busy(entry):
            entry.changed = entry.changed or changed
            return
        wait = entry.next_scan - time.monotonic()
        if wait <= 0:
            entry.changed = False
            self._scanner.add(entry)
        elif changed and not entry.timer:
            entry.timer = GLib.timeout_add(int(wait * 1000) + 1, self._retry, entry)

    def _retry(self, entry):
        entry.timer = 0
        if entry.files():
            self._request(entry)
        return GLib.SOURCE_REMOVE

    def _show_result(self, entry, total, directories, complete):
        self._saved.set(entry.path, total)
        # Changes during the scan went unseen unless the watches were there before.
        watched_before = entry.monitors.keys() >= set(directories)
        self._watch(entry, directories)
        entry.covered = bool(total) and complete and watched_before
        self._last_result = time.monotonic()
        for file in entry.files():
            if file.get_string_attribute(ATTRIBUTE) != entry.text:
                file.add_string_attribute(ATTRIBUTE, entry.text)
        if entry.changed:
            entry.changed = False
            self._request(entry, changed=True)

    def _watch(self, entry, directories):
        """Watch as much of the folder as its share of the watches allows."""
        used = sum(len(other.monitors) for other in self._watched if other is not entry)
        share = max(1, min(MAX_FOLDER_WATCHES,
                           MAX_WATCHES // self._siblings[entry.parent]))
        entry.watch(directories[:min(share, MAX_WATCHES - used)],
                    lambda changed: self._request(changed, changed=True))
        if entry.monitors:
            self._watched.add(entry)
        else:
            self._watched.discard(entry)

    def _unwatch(self, entry):
        entry.unwatch()
        self._watched.discard(entry)

    def _refresh_folder(self):
        for entry in list(self._entries.values()):
            if self._in_folder(entry) and not entry.covered and entry.files():
                self._request(entry)
        return GLib.SOURCE_REMOVE

    def _prune(self):
        if len(self._entries) < MAX_ENTRIES:
            return
        for path, entry in list(self._entries.items()):
            if not (entry.timer or self._scanner.busy(entry) or entry.files()):
                self._unwatch(entry)
                del self._entries[path]
                self._siblings[entry.parent] -= 1
            if len(self._entries) < MAX_ENTRIES * 3 // 4:
                return
