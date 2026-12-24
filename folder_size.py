# SPDX-FileCopyrightText: 2026 tdoggette
# SPDX-License-Identifier: MIT
"""Nautilus extension: a "Total Size" list-view column with recursive folder sizes.

Needs nautilus-python 4 (Nautilus 43 or later) and GNU coreutils.
Install as ~/.local/share/nautilus-python/extensions/folder_size.py, then run
`nautilus -q`. Turn the column on under "Visible Columns" in list view.

Folders are measured by `du`. When there are many, the small ones are added up in batches
by this same file, run as a separate program. Both run at idle priority, one at a time
on a spinning disk or network share, and only while the column is visible. The last known sizes, with
their folders' paths, are kept in ~/.cache/folder-size-nautilus/sizes.json.
"""

import os
import stat
import sys
import time

SMALL_FOLDER = 500        # up to this many things inside, du isn't worth starting
BATCH_TIME = 0.25         # seconds of measuring small folders between results


def measure(root, skip=(), limit=SMALL_FOLDER):
    """(size, partial, directories) as du would find them, the nearest first.

    With a limit, None if there is more inside, or du is needed for another reason.
    Paths in skip are never touched, not even to ask what they are: that would hang
    if one is a network share that has died, and du can't avoid it."""
    size = count = 0
    partial = False
    linked = set()
    try:
        device = os.lstat(root).st_dev
    except OSError:
        return None
    directories = [root]
    for directory in directories:   # grows as directories are found
        try:
            with os.scandir(directory) as items:
                for item in items:
                    count += 1
                    if limit and count > limit:
                        return None
                    if item.path in skip:
                        continue
                    info = item.stat(follow_symlinks=False)
                    if info.st_dev != device:
                        if limit:
                            return None
                    elif stat.S_ISDIR(info.st_mode):
                        directories.append(item.path)
                    elif stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                        if info.st_nlink > 1:
                            if info.st_ino in linked:
                                continue
                            linked.add(info.st_ino)
                        size += info.st_size
        except OSError as error:
            if limit:
                return None
            partial = partial or isinstance(error, PermissionError)
    return size, partial, directories


def list_directories(root, skip, limit):
    """(changed, partial, directories): up to limit directories, the nearest first.
    changed is when something last came or went in one, in nanoseconds. It is partial
    if there are more, or some can't be read."""
    partial = False
    directories = [root]
    try:
        info = os.lstat(root)
    except OSError:
        return None
    device, changed = info.st_dev, info.st_mtime_ns
    for directory in directories:
        try:
            with os.scandir(directory) as items:
                for item in items:
                    if not item.is_dir(follow_symlinks=False) or item.path in skip:
                        continue
                    info = item.stat(follow_symlinks=False)
                    if info.st_dev == device:
                        if len(directories) == limit:
                            return changed, True, directories
                        directories.append(item.path)
                        changed = max(changed, info.st_mtime_ns)
        except OSError:
            partial = True
    return changed, partial, directories


def run_helper(task, limit, skipped, *paths):
    """What this file does when run as a program: results for as many of the folders
    as there is time for, at least one. Without a limit, for all of them."""
    end = time.monotonic() + (BATCH_TIME if int(limit) else float("inf"))
    skip, roots = set(paths[:int(skipped)]), paths[int(skipped):]
    results = []
    for root in roots:
        results.append(list_directories(root, skip, int(limit)) if task == "list" else
                       measure(root, skip, int(limit)))
        if time.monotonic() > end:
            break
    return results


def pack(results):
    """Results as bytes: the size, whether it is partial and the directories, each
    ended by a NUL, and another NUL after every result. Just "none" for None.
    Python's json is slow to load."""
    return b"".join(
        b"none\0\0" if result is None else
        b"%d\0%d\0%s\0\0" % (result[0], result[1], b"\0".join(map(os.fsencode, result[2])))
        for result in results)


def unpack(data):
    results = []
    for record in data.split(b"\0\0")[:-1]:
        size, *rest = record.split(b"\0")
        results.append(None if size == b"none" else
                       (int(size), rest[0] == b"1", [os.fsdecode(path) for path in rest[1:]]))
    return results


# The rest is only for Nautilus. Leaving it out makes the helper start faster.
if __name__ == "__main__":
    sys.stdout.buffer.write(pack(run_helper(*sys.argv[1:])))
    sys.exit()

import ctypes  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
import struct  # noqa: E402
from collections import Counter  # noqa: E402

from gi.repository import Gio, GLib, GObject, Nautilus  # noqa: E402

__version__ = "1.2.0"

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
REMOTE_INTERVAL = 60      # the same two for network shares, where a scan is
REMOTE_MAX_INTERVAL = 3600   # work for another computer too
SCAN_TIMEOUT = 600        # give up on a process after this many seconds
CHECK_TIMEOUT = 20        # or on one that looks at small folders or lists directories
TIMEOUT_INTERVAL = 3600   # and don't retry it for this long
MAX_ENTRIES = 4096        # results remembered
SAVE_DELAY = 3            # seconds from a new result to writing it to disk
MAX_WATCHES = 16384       # directories watched for changes in all...
WATCH_SHARE = 4           # ...but at most one in this many of what the system allows
WATCH_PAUSE = 300         # milliseconds between looks at what changed
CLOCK_LAG = 10_000_000    # nanoseconds that file times can be behind the clock
ECHO_TIME = 3             # Nautilus reacts to a new result for up to this long

PENDING, UNKNOWN, NOT_MEASURED = "…", "?", "—"

# Real disks. One of these mounted inside a folder is added to its total.
DISK_FS = frozenset(
    "bcachefs btrfs exfat ext2 ext3 ext4 f2fs fuseblk hfsplus jfs msdos ntfs ntfs3 "
    "reiserfs vfat xfs zfs".split())
# Also safe to measure when opened directly.
LOCAL_FS = DISK_FS | frozenset(
    "ecryptfs fuse.cryfs fuse.encfs fuse.gocryptfs fuse.mergerfs iso9660 overlay "
    "ramfs squashfs tmpfs udf".split())

# On another computer, which may be slow or never answer. Only separate processes
# touch these, so that Nautilus can't freeze. Anything else, such as /proc, is not
# measured at all.
REMOTE_FS = frozenset(
    "9p afs ceph cifs coda gfs2 lustre ncpfs nfs nfs4 ocfs2 orangefs smb3 smbfs "
    "vboxsf virtiofs".split())
REMOTE_SCHEMES = frozenset("afp dav davs ftp ftpis ftps nfs sftp smb".split())

# Nautilus sorts extension columns by comparing the text byte by byte. These
# characters are invisible and in ascending byte order, so a fixed-width number
# written with them in front of the text makes the column sort by real size.
_DIGITS = "\u2061\u2062\u2063\u2064"
_BYTES = ["".join(_DIGITS[byte >> shift & 3] for shift in (6, 4, 2, 0))
          for byte in range(256)]


def sort_key(size):
    return "".join([_BYTES[byte] for byte in size.to_bytes(8, "big")])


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
        self._found = {}    # directory: its row in the table
        self._inner = []    # the mounts that matter when they are inside a folder

    def _mounts(self):
        now = time.monotonic()
        if self._read_at is None or now - self._read_at > self.TTL:
            with open(self._source, "rb") as source:
                self._table = self._parse(source.read())
            self._read_at = now
            self._disks.clear()
            self._found.clear()
            self._inner = [(point, *row) for point, row in self._table.items()
                           if row[0] in DISK_FS or self._remote(row[0])]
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
        if path in table:
            return table[path]
        parent = path.rpartition("/")[0] or "/"
        if parent == path:
            return ("unknown", None, "", "")
        if parent not in self._found:
            self._found[parent] = self._find(parent)
        return self._found[parent]

    def is_local(self, path):
        return self._find(path)[0] in LOCAL_FS

    def is_remote(self, path):
        return self._remote(self._find(path)[0])

    @staticmethod
    def _remote(fstype):
        # Programs can offer any kind of filesystem as "fuse.something".
        return fstype in REMOTE_FS or fstype.startswith("fuse.") and fstype not in LOCAL_FS

    def _inside(self, path):
        self._mounts()
        prefix = path.rstrip("/") + "/"
        return [mount for mount in self._inner
                if mount[0].startswith(prefix) and mount[0] != path]

    def shares_inside(self, path):
        return [point for point, fstype, *_ in self._inside(path) if self._remote(fstype)]

    def disk(self, path):
        """(name, one_at_a_time) of the disk or share that holds path."""
        fstype, _, device, source = self._find(path)
        if self._remote(fstype):
            if fstype == "fuse.gvfsd-fuse":   # one mount for all shares Nautilus opened
                device += "/" + path[path.find("/gvfs/") + 6:].partition("/")[0]
            return device, True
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
        seen = {self._find(path)[1]}
        found = []
        for point, fstype, identity, *_ in self._inside(path):
            if fstype in DISK_FS and identity not in seen:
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
        self.measured_at = 0   # when the last scan began, in nanoseconds since 1970
        self.next_scan = 0     # not measured again before this time
        self.changed = False   # changed while being measured
        self.timer = 0
        self.refs = []         # weak references to the Nautilus file objects
        self.watches = set()   # inotify's numbers for the directories being watched
        self.all_watched = False   # every directory in it is
        self.covered = False   # and was when last measured, so no change goes unseen

    def add_file(self, file):
        self.refs = [ref for ref in self.refs if ref() not in (None, file)]
        self.refs.append(file.weak_ref())

    def files(self):
        return [file for file in (ref() for ref in self.refs)
                if file is not None and not file.is_gone()
                and file.get_location().get_path() == self.path]


class Watches:
    """Watches directories for changes. This uses inotify directly, because each of
    Gio's monitors costs far more time and memory.

    on_change(entry, directories_changed) is called for each folder with changes."""

    LIMIT_FILE = "/proc/sys/fs/inotify/max_user_watches"
    MODIFY, MOVED_FROM, MOVED_TO, CREATE, DELETE = 0x2, 0x40, 0x80, 0x100, 0x200
    OVERFLOW, IGNORED, ONLYDIR, DONT_FOLLOW = 0x4000, 0x8000, 0x1000000, 0x2000000
    EXCL_UNLINK, ISDIR = 0x4000000, 0x40000000
    MASK = (MODIFY | MOVED_FROM | MOVED_TO | CREATE | DELETE
            | ONLYDIR | DONT_FOLLOW | EXCL_UNLINK)
    EVENT = struct.Struct("iIII")

    def __init__(self, on_change):
        self._on_change = on_change
        self._owners = {}   # inotify's number: the entries it is for, usually one
        self.limit = 0
        try:
            self._libc = ctypes.CDLL(None)
            self._fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            with open(self.LIMIT_FILE, encoding="ascii") as file:
                limit = min(MAX_WATCHES, int(file.read()) // WATCH_SHARE)
        except (OSError, AttributeError, ValueError) as error:
            print(f"folder_size: cannot watch for changes: {error}")
            return
        if self._fd >= 0:
            self.limit = limit
            self._wait()

    def __len__(self):
        return len(self._owners)

    def watch(self, entry, directories):
        """Watch these and no others. True if that worked for all of them."""
        numbers = set()
        room = max(0, self.limit - len(self._owners) + len(entry.watches))
        complete = len(directories) <= room
        for path in directories[:room]:
            number = self._libc.inotify_add_watch(self._fd, os.fsencode(path), self.MASK)
            if number < 0:
                complete = False   # gone, or out of watches: refreshing still works
                continue
            numbers.add(number)
            owners = self._owners.get(number, ())
            if entry not in owners:
                self._owners[number] = (*owners, entry)
        for number in entry.watches - numbers:
            owners = [owner for owner in self._owners.pop(number, ()) if owner is not entry]
            if owners:
                self._owners[number] = tuple(owners)
            else:
                self._libc.inotify_rm_watch(self._fd, number)
        entry.watches = numbers
        return complete

    def _wait(self):
        GLib.unix_fd_add_full(GLib.PRIORITY_LOW, self._fd, GLib.IOCondition.IN, self._read)
        return GLib.SOURCE_REMOVE

    def _read(self, *_args):
        changed = {}   # entry: whether directories came or went
        while True:
            try:
                data = os.read(self._fd, 1 << 16)
            except OSError:
                break
            position = 0
            while position < len(data):
                number, mask, _, length = self.EVENT.unpack_from(data, position)
                position += self.EVENT.size + length
                if mask & self.OVERFLOW:   # some were lost, so anything may have changed
                    changed = {entry: True for owners in self._owners.values()
                               for entry in owners}
                elif mask & self.IGNORED:
                    self._owners.pop(number, None)
                else:
                    for entry in self._owners.get(number, ()):
                        changed[entry] = changed.get(entry) or bool(mask & self.ISDIR)
        for entry, directories_changed in changed.items():
            self._on_change(entry, directories_changed)
        # A busy folder must not keep Nautilus awake.
        GLib.timeout_add(WATCH_PAUSE, self._wait)
        return GLib.SOURCE_REMOVE


def _command_prefix():
    """Run at idle priority, and end if Nautilus exits."""
    # Not nice: the one in Ubuntu 26.04 rejects names that aren't valid UTF-8.
    prefix = []
    for command in (["setpriv", "--pdeathsig", "TERM"], ["chrt", "--idle", "0"],
                    ["ionice", "-c", "3"]):
        if GLib.find_program_in_path(command[0]):
            prefix += command
    return prefix


class Disk:
    """Folders on one disk or share that are waiting, and what is running on it."""

    def __init__(self, one_at_a_time):
        self.one_at_a_time = one_at_a_time
        self.unchecked = {}    # may be small
        self.large = {}        # need du
        self.unlisted = {}     # measured, but the directories in them aren't known
        self.helping = False   # the helper process is running
        self.measuring = 0
        self.stuck = 0         # processes given up on that haven't ended


class Job:
    """A running process. on_done gets (out, err), or None if it failed. When it has
    taken too long that is before it ends, and then on_end is called when it does."""

    def __init__(self, command, timeout, on_done, on_end):
        self.started = time.monotonic()
        self.stopped = False
        self.timed_out = False
        self._on_done = on_done
        self._on_end = on_end
        launcher = Gio.SubprocessLauncher.new(
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        launcher.setenv("LC_ALL", "C", True)
        self._process = launcher.spawnv(command)
        self._timer = GLib.timeout_add_seconds(timeout, self._time_out)
        self._process.communicate_async(None, None, self._finished)

    def stop(self):
        self.stopped = True
        self._process.force_exit()

    def _time_out(self):
        # Don't wait for it to end: one stuck on a dead share or disk can't be killed.
        self.timed_out = True
        self._timer = 0
        self._process.force_exit()
        self._on_done(self, None)
        return GLib.SOURCE_REMOVE

    def _finished(self, process, result):
        if self.timed_out:
            self._on_end()
            return
        GLib.source_remove(self._timer)
        try:
            _, out, err = process.communicate_finish(result)
            output = (out.get_data() or b"", err.get_data() or b"")
        except GLib.Error:
            output = None
        self._on_done(self, output)


class Scanner:
    """Measures folders and passes the results to on_result(entry, total, directories).

    total is (size, partial), or None if it is unknown. directories are all those in
    the folder, or None if they aren't known. After list_directories(entry, limit),
    on_listed(entry, directories, complete) gets up to that many, and on_missed(entry)
    is called if something changed since the folder was measured."""

    def __init__(self, mounts, on_result, on_listed, on_missed):
        self._mounts = mounts
        self._on_result = on_result
        self._on_listed = on_listed
        self._on_missed = on_missed
        self._prefix = _command_prefix()
        self._python = GLib.find_program_in_path("python3")
        self._disks = {}
        self._pending = {}     # path: its Disk, for everything waiting or running
        self._running = {}     # path: (entry, Job) for each large folder
        self._starting = False
        self.priority_parent = None

    @property
    def idle(self):
        return not self._pending

    def busy(self, entry):
        return entry.path in self._pending

    def add(self, entry):
        disk = self._pending[entry.path] = self._disk(entry)
        disk.unchecked[entry.path] = entry
        disk.unlisted.pop(entry.path, None)
        if not self._starting:
            self._starting = True
            GLib.timeout_add(START_DELAY, self._start_all)

    def list_directories(self, entry, limit):
        disk = self._disk(entry)
        disk.unlisted[entry.path] = (entry, limit)
        self._start(disk)

    def _disk(self, entry):
        name, one_at_a_time = self._mounts.disk(entry.path)
        disk = self._disks.setdefault(name, Disk(one_at_a_time))
        disk.one_at_a_time = one_at_a_time   # names are reused
        return disk

    def drop_unwatched(self):
        """Stop work on folders that Nautilus no longer holds."""
        for disk in self._disks.values():
            for stage in (disk.unchecked, disk.large):
                for path in [p for p, e in stage.items() if not e.files()]:
                    del stage[path], self._pending[path]
            disk.unlisted = {path: item for path, item in disk.unlisted.items()
                             if item[0].files()}
        for entry, job in self._running.values():
            if not entry.files():
                job.stop()

    def _start_all(self):
        self._starting = False
        for disk in self._disks.values():
            if len(disk.unchecked) <= FEW and not disk.helping:
                disk.large.update(disk.unchecked)
                disk.unchecked.clear()
            self._start(disk)
        return GLib.SOURCE_REMOVE

    def _start(self, disk):
        """Start what may run now. On a spinning disk that is one thing at a time,
        because moving between two places is slower than doing them in turn.

        If a process can't be stopped, the disk or share isn't answering. Starting
        more would only add to the pile, so wait until that one ends."""
        if disk.stuck:
            return
        alone = disk.one_at_a_time
        if disk.unchecked and not disk.helping and not (alone and disk.measuring):
            self._check(disk)
        while (disk.large and disk.measuring < (1 if alone else MAX_JOBS)
               and not (alone and disk.helping)):
            self._measure(disk, self._take(disk.large, 1)[0])
        # Last, as it only finds what to watch.
        if disk.unlisted and not (disk.helping or disk.measuring or disk.unchecked):
            self._list(disk)

    def _take(self, stage, count):
        """The folder being looked at first, then the latest requests."""
        paths = [path for path, entry in stage.items()
                 if entry.parent == self.priority_parent][:count]
        paths = paths or list(stage)[-count:]
        return [stage.pop(path) for path in paths]

    def _run(self, disk, command, timeout, on_done):
        def ended():
            disk.stuck -= 1
            self._start(disk)

        def done(job, output):
            if job.timed_out:
                disk.stuck += 1
            on_done(job, output)
            self._start(disk)

        return Job([*self._prefix, *command], timeout, done, ended)

    def _help(self, disk, task, limit, paths, on_done, timeout=CHECK_TIMEOUT):
        """Run this file as a program."""
        if not self._python:
            raise GLib.Error("python3 not found")
        skip = {point for path in paths for point in self._mounts.shares_inside(path)}
        return self._run(disk, [self._python, "-I", "-S", os.path.abspath(__file__), task,
                                str(limit), str(len(skip)), *skip, *paths], timeout, on_done)

    @staticmethod
    def _results(output):
        try:
            return unpack(output[0])
        except (IndexError, TypeError, ValueError):
            return []

    # Small folders

    def _check(self, disk):
        entries = self._take(disk.unchecked, MAX_BATCH)

        def done(_job, output):
            disk.helping = False
            self._checked(disk, entries, self._results(output))

        disk.helping = True
        try:
            self._help(disk, "measure", SMALL_FOLDER, [entry.path for entry in entries], done)
        except GLib.Error:
            done(None, None)

    def _checked(self, disk, entries, results):
        results = results or [None] * len(entries)   # it failed: du can do them all
        for entry, result in zip(entries, results):
            if result is None or self._mounts.disks_inside(entry.path):
                disk.large[entry.path] = entry
            else:
                size, partial, directories = result
                self._finish(entry, (size, partial), directories)
        # Those there was no time for go first next time.
        disk.unchecked = {entry.path: entry for entry in entries[len(results):]
                          } | disk.unchecked

    # What to watch in large ones

    def _list(self, disk):
        limit = next(iter(disk.unlisted.values()))[1]
        entries = [entry for entry, own in disk.unlisted.values() if own == limit][:MAX_BATCH]
        for entry in entries:
            del disk.unlisted[entry.path]

        def done(_job, output):
            disk.helping = False
            results = self._results(output)
            for entry, result in zip(entries, results):
                if result:
                    self._on_listed(entry, result[2], not result[1])
                    if result[0] >= entry.measured_at:
                        self._on_missed(entry)
            if results:
                disk.unlisted.update({entry.path: (entry, limit)
                                      for entry in entries[len(results):]})

        disk.helping = True
        try:
            self._help(disk, "list", limit, [entry.path for entry in entries], done)
        except GLib.Error:
            done(None, None)

    # Large folders

    def _measure(self, disk, entry):
        roots = [entry.path, *self._mounts.disks_inside(entry.path)]
        shares = self._mounts.shares_inside(entry.path)
        disk.measuring += 1
        entry.measured_at = time.time_ns() - CLOCK_LAG

        def done(job, output):
            disk.measuring -= 1
            self._running.pop(entry.path, None)
            read = self._read_helper if shares else self._read_du
            self._measured(entry, job, read(roots, output or (b"", b"")))

        try:
            if shares:
                job = self._help(disk, "measure", 0, roots, done, SCAN_TIMEOUT)
            else:
                job = self._run(disk, ["du", "-xs0", "--apparent-size", "--block-size=1",
                                       "--", *roots], SCAN_TIMEOUT, done)
        except GLib.Error as error:
            print(f"folder_size: cannot measure: {error.message}")
            disk.measuring -= 1
            self._finish(entry, wait=MAX_INTERVAL)
        else:
            self._running[entry.path] = (entry, job)

    def _measured(self, entry, job, total):
        if job.stopped:
            del self._pending[entry.path]
            entry.next_scan = 0
            if entry.files():   # opened again meanwhile
                self.add(entry)
        elif job.timed_out:
            self._finish(entry, wait=TIMEOUT_INTERVAL)
        else:
            self._finish(entry, total, took=time.monotonic() - job.started)

    @staticmethod
    def _read_du(roots, output):
        sizes = {}
        for record in output[0].split(b"\0"):
            if record:
                size, _, path = record.partition(b"\t")
                sizes[os.fsdecode(path)] = int(size)
        if roots[0] not in sizes:
            return None
        return sum(sizes.values()), b"Permission denied" in output[1]

    def _read_helper(self, _roots, output):
        results = self._results(output)
        if not results or not results[0]:
            return None
        return sum(result[0] for result in results if result), any(
            result[1] for result in results if result)

    def _finish(self, entry, total=None, directories=None, took=0, wait=None):
        """wait is how long until it may be measured again, or None to go by what this
        scan took."""
        del self._pending[entry.path]
        if wait is None:
            shortest, longest = ((REMOTE_INTERVAL, REMOTE_MAX_INTERVAL)
                                 if self._mounts.is_remote(entry.path) else
                                 (MIN_INTERVAL, MAX_INTERVAL))
            wait = min(max(took * COST_FACTOR, shortest), longest)
        entry.next_scan = time.monotonic() + wait
        entry.text = format_total(*total) if total else UNKNOWN
        self._on_result(entry, total, directories)


class ColumnVisibility:
    """Whether the column is showing, so that nothing is measured for nobody."""

    KEY = "metadata::nautilus-list-view-visible-columns"
    TTL = 1

    def __init__(self, mounts, on_change):
        self._mounts = mounts
        self._viewer = Gio.Settings.new("org.gnome.nautilus.preferences")
        self._columns = Gio.Settings.new("org.gnome.nautilus.list-view")
        self._custom = {}      # folder: (when read, columns)
        self._reading = set()  # folders on shares, whose answer may never come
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
        if read_at is not None and now - read_at <= self.TTL or folder in self._reading:
            return columns
        location = Gio.File.new_for_path(folder)
        if self._mounts.is_remote(folder):
            self._reading.add(folder)
            location.query_info_async(self.KEY, Gio.FileQueryInfoFlags.NONE,
                                      GLib.PRIORITY_DEFAULT, None, self._read, folder)
            return columns
        try:
            return self._store(folder, location.query_info(
                self.KEY, Gio.FileQueryInfoFlags.NONE, None))
        except GLib.Error:
            return self._store(folder, None)

    def _read(self, location, result, folder):
        self._reading.discard(folder)
        before = self._custom.get(folder, (None, None))[1]
        try:
            info = location.query_info_finish(result)
        except GLib.Error:
            info = None
        if self._store(folder, info) != before:
            self._on_change()

    def _store(self, folder, info):
        columns = info.get_attribute_stringv(self.KEY) if info else None
        if len(self._custom) > 100:
            self._custom.clear()
        self._custom[folder] = (time.monotonic(), columns)
        return columns


class FolderSizeNautilusExtension(GObject.GObject, Nautilus.ColumnProvider,
                                  Nautilus.InfoProvider, Nautilus.MenuProvider):
    def __init__(self):
        super().__init__()
        self._entries = {}
        self._siblings = Counter()   # entries in each parent folder
        self._folder = None
        self._last_result = float("-inf")
        self._saved = SavedSizes()
        self._mounts = Mounts()
        self._scanner = Scanner(self._mounts, self._show_result, self._watch,
                                lambda entry: self._changed(entry, False))
        self._watches = Watches(self._changed)
        self._visibility = ColumnVisibility(self._mounts, self._refresh_folder)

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
            for entry in self._entries.values():
                if entry.watches and not entry.files():
                    self._unwatch(entry)
            self._refresh_folder()
        elif (self._scanner.idle
              and time.monotonic() - self._last_result > ECHO_TIME):
            self._refresh_folder()
        return []

    # Internal

    def _text_for(self, file):
        path = file.get_location().get_path()
        scheme = file.get_uri_scheme()
        if not path or scheme != "file" and scheme not in REMOTE_SCHEMES:
            return ""
        if self._mounts.is_local(path):
            try:
                info = os.lstat(path)
            except OSError:
                return UNKNOWN
            if stat.S_ISREG(info.st_mode):
                return format_total(info.st_size)
            if not stat.S_ISDIR(info.st_mode):
                return NOT_MEASURED   # links and devices take no space of their own
        elif self._mounts.is_remote(path):
            # Go by what Nautilus knows: asking the share could freeze it.
            if file.get_file_type() == Gio.FileType.REGULAR:
                return self._remote_file_size(file)
            if file.get_file_type() != Gio.FileType.DIRECTORY:
                return NOT_MEASURED
        else:
            return NOT_MEASURED

        entry = self._entries.get(path)
        if entry is None:
            self._prune()
            entry = self._entries[path] = Entry(path, self._saved.get(path))
            self._siblings[entry.parent] += 1
        entry.add_file(file)
        self._request(entry, changed=True)
        return entry.text or PENDING

    @staticmethod
    def _remote_file_size(file):
        """From Nautilus's own text, such as "1.2 kB (1,234 bytes)" or "12 bytes"."""
        numbers = re.findall(r"\d+", (file.get_string_attribute("size_detail") or ""
                                      ).rpartition("(")[2])
        return format_total(int("".join(numbers))) if numbers else UNKNOWN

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

    def _show_result(self, entry, total, directories):
        self._saved.set(entry.path, total)
        entry.covered = entry.all_watched and not entry.changed and bool(total)
        self._last_result = time.monotonic()
        files = entry.files()
        for file in files:
            if file.get_string_attribute(ATTRIBUTE) != entry.text:
                file.add_string_attribute(ATTRIBUTE, entry.text)
        if total and files and not entry.all_watched and not self._mounts.is_remote(entry.path):
            if directories is None:
                self._scanner.list_directories(entry, self._share(entry))
            else:
                self._watch(entry, directories, not total[1])
        if entry.changed:
            entry.changed = False
            self._request(entry, changed=True)

    def _share(self, entry):
        """How many directories in a folder may be watched. Most have few, so any may
        have a quarter of all watches, while they last."""
        limit = self._watches.limit
        return max(1, limit // 4, limit // self._siblings[entry.parent])

    def _watch(self, entry, directories, complete):
        """Watch these, which complete says is all of them.

        Something may have changed since the folder was measured. So it only counts
        as covered once it has been measured again."""
        if not entry.files():
            return   # closed meanwhile
        share = self._share(entry)
        entry.all_watched = (
            self._watches.watch(entry, directories[:share])
            and complete and len(directories) <= share
            and not self._mounts.disks_inside(entry.path)
            and not self._mounts.shares_inside(entry.path))

    def _changed(self, entry, directories_changed):
        if directories_changed:
            entry.all_watched = False   # so the new ones get watched too
        entry.covered = False
        self._request(entry, changed=True)

    def _unwatch(self, entry):
        self._watches.watch(entry, [])
        entry.all_watched = entry.covered = False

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
