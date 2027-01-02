# SPDX-FileCopyrightText: 2026 tdoggette
# SPDX-License-Identifier: MIT
"""Nautilus extension: a "Total Size" list-view column with recursive folder sizes.

Needs nautilus-python 4 (Nautilus 43 or later).
Install as ~/.local/share/nautilus-python/extensions/folder_size.py, then run
`nautilus -q`. Turn the column on under "Visible Columns" in list view.

Folders are measured by this same file, run as a separate program at low priority, and
only while the column is visible. The last known sizes, with their folders' paths and
resting times on hard drives, are kept in ~/.cache/folder-size-nautilus/sizes.json.
"""

import errno
import marshal
import os
import select
import sys
import time
from itertools import chain
from stat import S_IFDIR, S_IFLNK, S_IFMT, S_IFREG

__version__ = "1.3.10"

FIRST_LOOK = 50           # folders with fewer things inside than this are finished first,
SECOND_LOOK = 500         # and then those with fewer than this
SHARE = 2000              # things a process looks at before it hands back what is left
HAND_OUT = 125            # directories it gets for that: any more mostly come back
REPORT_TIME = 0.04        # seconds between reports of small folders
NICENESS = 10             # other programs first, but still get on if they never pause


class Walk:
    """Adds up a folder like `du --apparent-size` does: files with several names count
    once, and other disks aren't entered, except those in include. Paths in skip are not
    touched at all, not even to ask what they are: that would hang if one is a network
    share that has died.

    It goes level by level, and through each in order of inode number. On a hard drive
    that is several times faster than the order that directories list things in."""

    skip = include = duplicates = frozenset()
    limit = 0            # maximum directories for complete watching
    stable_inodes = True
    parent = os.getppid()
    resumed = 0          # when this process last went on after a pause

    def __init__(self, todo, directories=0):
        self.todo = todo         # (inode number, path, device) of directories, last first
        self.found = []          # the same for the next level, in any order
        self.directories = directories
        self.size = self.count = self.seconds = 0
        self.partial = False     # shown as ≥ (read error or skipped subvolume/mount)
        self.read_error = False  # blocks watching from counting as complete
        self.gone = False        # root disappeared before scandir
        self.root = False        # True only for the starting directory walk
        self.watching = False    # ask Nautilus to watch upcoming levels before scanning
        self.links = {}          # (device, inode): size, of files with several names
        self.counted = {}        # which of those are in size already: see count_links()

    def go(self, limit, descend=True):
        """Go on until limit more things were seen."""
        start = time.monotonic()
        limit += self.count
        while self.count < limit and (self.more() if descend else self.todo):
            self._look_in(*self.todo.pop())
            now = time.monotonic()
            # A pause isn't work. Nobody knows when it began, so the directory that it
            # interrupted counts only from its end.
            self.seconds += max(0, now - max(start, Walk.resumed))
            start = now

    def more(self):
        if not self.todo:
            self.todo, self.found = sorted(self.found, reverse=True), []
        return bool(self.todo)

    def _look_in(self, inode, path, device):
        if os.getppid() != self.parent:
            os._exit(1)   # Nautilus has gone
        is_root, self.root = self.root, False
        self.count += 1
        try:
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as error:
            if is_root and (isinstance(error, (FileNotFoundError, NotADirectoryError))
                            or error.errno == errno.ELOOP):
                self.gone = True
            elif not isinstance(error, FileNotFoundError):
                self.partial = self.read_error = True
            return
        try:
            try:
                info = os.fstat(fd)
                if info.st_dev != device or ((is_root or self.stable_inodes) and info.st_ino != inode):
                    if is_root:
                        self.gone = True
                    elif info.st_dev == device:
                        self.partial = self.read_error = True
                    elif path not in self.duplicates:
                        self.partial = True
                    return
                with os.scandir(fd) as items:
                    items = sorted(items, key=os.DirEntry.inode)
            except OSError as error:
                if is_root and isinstance(error, FileNotFoundError):
                    self.gone = True
                elif not isinstance(error, FileNotFoundError):
                    self.partial = self.read_error = True
                return
            self.count += len(items)
            prefix = path if path.endswith("/") else path + "/"
            size = 0
            for item in items:
                child = prefix + item.name
                if self.skip and child in self.skip:
                    continue
                try:
                    info = os.lstat(item.name, dir_fd=fd)   # item.stat() would keep the answers in memory
                except OSError as error:
                    if not isinstance(error, FileNotFoundError):
                        self.partial = self.read_error = True
                    continue
                kind = S_IFMT(info.st_mode)
                if kind == S_IFREG or kind == S_IFLNK:
                    if info.st_nlink > 1:
                        self.links[info.st_dev, info.st_ino] = info.st_size
                    else:
                        size += info.st_size
                elif kind == S_IFDIR:
                    if info.st_dev == device or child in self.include:
                        self.found.append((info.st_ino, child, info.st_dev))
                        self.directories += 1
                    elif child not in self.duplicates:
                        self.partial = True   # unmounted Btrfs subvolume or other hidden filesystem
            self.size += size
        finally:
            os.close(fd)

    def count_links(self):
        """Add the files with several names to the size, each once.

        There can be millions, as in backups, so those counted are remembered as one bit each,
        in numbers of 256 bits: files made together have inode numbers close together."""
        for (device, inode), size in self.links.items():
            place, bit = device << 64 | inode >> 8, 1 << (inode & 255)
            counted = self.counted.get(place, 0)
            if not counted & bit:
                self.counted[place] = counted | bit
                self.size += size
        self.links.clear()

    def found_out(self):
        """All that another process needs to go on from here."""
        return (self.size, self.partial, self.read_error, self.links, self.seconds,
                self.directories, self.todo, self.found)

    def add(self, size, partial, read_error, links, seconds, directories, todo, found):
        self.size += size
        self.partial |= partial
        self.read_error |= read_error
        self.links.update(links)
        self.count_links()
        self.seconds += seconds
        self.directories += directories
        self.todo += todo
        self.found += found

    def result(self):
        """(size, partial, milliseconds, can be watched completely, directory count) or None.

        It can't if there was a read error, more directories than the limit, or files that
        also have a name somewhere else: a change made through that one goes unnoticed."""
        if self.gone:
            return None
        self.count_links()
        return (self.size, self.partial, int(self.seconds * 1000),
                self.directories <= self.limit and not self.counted and not self.read_error,
                self.directories)


def _watch_walks(watch, items):
    """Ask Nautilus to watch the current todo level of each watching walk."""
    pending = [(index, walk) for index, walk in items if walk.watching and walk.todo]
    if not pending:
        return
    cap = Walk.limit
    request = [(index, [os.fsencode(path) for _, path, _ in walk.todo[-cap:]] if cap else [])
               for index, walk in pending]
    for (_index, walk), keep in zip(pending, watch(request)):
        walk.watching = bool(keep) and len(walk.todo) <= cap


class Team:
    """Finishes folders in several processes, or by itself if size is 1."""

    def __init__(self, size):
        self.size = size
        self.workers = []   # for each: (pipe to send work, pipe to get the result, pid)

    def finish(self, walks, watch=None):
        """Yield (index, result) for each (index, walk), and None each time that may take
        a while."""
        new = walks[::-1]
        begun = []     # in the order to finish them
        idle = []      # workers
        working = {}   # pipe to get the result: (worker, index, walk)
        # On multi-worker SSD scans, measure wall-clock time instead of summing worker times.
        base = {index: walk.seconds for index, walk in walks} if self.size > 1 else {}
        active = {}    # index: monotonic time when a worker first became busy on it
        extra = {}     # index: accumulated wall-clock seconds across worker rounds
        while new or begun:
            yield None
            looked_at = {}   # index: walk
            if self.size == 1:
                index, walk, limit = self._choose(new, begun)
                if not walk.todo and walk.found:
                    walk.more()
                    if watch:
                        _watch_walks(watch, [(index, walk)])
                if walk.todo:
                    walk.go(limit, descend=not watch)
                    walk.count_links()
                looked_at[index] = walk
            while 1 < self.size > len(working):
                busy = {other for *_, other in working.values()}
                chosen = self._choose(new, begun, busy, descend=False)
                if not chosen:
                    break
                index, walk, limit = chosen
                if not walk.todo and walk.found:
                    walk.more()
                    if watch:
                        _watch_walks(watch, [(index, walk)])
                if not walk.todo:
                    if not walk.found and walk not in busy:
                        looked_at[index] = walk
                    continue
                if not idle:
                    idle.append(self._add_worker())
                worker = idle.pop()
                share = limit   # of the directories to look in
                if limit > SECOND_LOOK:   # it is large, so leave some for the others
                    share = min(HAND_OUT, -(-len(walk.todo) // self.size))
                try:
                    marshal.dump((limit, walk.todo[-share:], False), worker[0])
                    worker[0].flush()
                except OSError:
                    self._close_worker(worker)
                    del walk.todo[-share:]
                    walk.partial = walk.read_error = True
                    looked_at[index] = walk
                    continue
                del walk.todo[-share:]
                if index not in active:
                    active[index] = time.monotonic()
                working[worker[1]] = worker, index, walk
            for pipe in working and select.select(list(working), [], [])[0]:
                worker, index, walk = working.pop(pipe)
                try:
                    found = marshal.load(pipe)
                except EOFError:
                    self._close_worker(worker)
                    walk.partial = walk.read_error = True
                else:
                    idle.append(worker)
                    walk.add(*found)
                if self.size > 1 and all(walk is not other for *_, other in working.values()):
                    extra[index] = extra.get(index, 0) + max(
                        0, time.monotonic() - active.pop(index))
                looked_at[index] = walk
            for index, walk in looked_at.items():
                if (not walk.todo and not walk.found
                        and all(walk is not other for *_, other in working.values())):
                    if self.size > 1:
                        walk.seconds = base.pop(index, 0) + extra.pop(index, 0)
                    begun.remove((index, walk))
                    yield index, walk.result()
        for worker in list(self.workers):
            self._close_worker(worker)

    def _close_worker(self, worker):
        try:
            worker[0].close()
        except OSError:
            pass
        worker[1].close()
        if worker in self.workers:
            self.workers.remove(worker)
        os.waitpid(worker[2], 0)

    @staticmethod
    def _choose(new, begun, busy=(), descend=True):
        """(index, walk, limit) of what to do next, or None."""
        if new:
            begun.append(new.pop())
            return *begun[-1], SECOND_LOOK
        for index, walk in begun:
            if walk.todo or (walk.found and (descend or walk not in busy)):
                return index, walk, SHARE
        return None

    def _add_worker(self):
        work, send = os.pipe()
        get, answer = os.pipe()
        me = os.getpid()
        pid = os.fork()
        if not pid:
            try:
                Walk.parent = me
                # If this kept the others' pipes open, they couldn't tell when to end.
                for pipe in [send, get, *(pipe.fileno() for worker in self.workers
                                          for pipe in worker[:2])]:
                    os.close(pipe)
                with os.fdopen(work, "rb") as work, os.fdopen(answer, "wb") as answer:
                    while True:
                        limit, todo, descend = marshal.load(work)   # fails when there is no more
                        walk = Walk(todo)
                        walk.go(limit, descend=descend)
                        marshal.dump(walk.found_out(), answer)
                        answer.flush()
            finally:
                os._exit(0)
        os.close(work)
        os.close(answer)
        self.workers.append((os.fdopen(send, "wb"), os.fdopen(get, "rb"), pid))
        return self.workers[-1]


def measure(roots, workers, watch=None, watch_indices=None):
    """Yield (index in roots, result), the small ones first. The result is None if the
    folder is gone. In place of both, None says that the next may take a while, and False
    only that some time has passed."""
    walks = {}
    for index, root in enumerate(roots):
        try:
            info = os.lstat(root)
        except OSError:
            yield index, None
            continue
        if S_IFMT(info.st_mode) != S_IFDIR:
            yield index, None
            continue
        walk = Walk([(info.st_ino, root, info.st_dev)], 1)
        walk.root = True
        walk.watching = watch is not None and (
            watch_indices is None or index in watch_indices)
        walks[index] = walk
    if watch is not None:
        _watch_walks(watch, list(walks.items()))
    # More processes aren't worth starting for one that isn't large.
    limit = FIRST_LOOK if len(walks) > 1 else SECOND_LOOK
    larger = []
    while walks:
        # A level of all folders at a time: going into each folder's own folders before
        # the next one takes a hard drive 3 times as long.
        level = sorted((directory, index) for index, walk in walks.items()
                       for directory in walk.todo)
        for _, index in level:
            walk = walks.get(index)
            if not walk:
                continue
            walk.go(1, descend=False)   # that is this directory, as they are in the same order
            yield False
            if not walk.todo and not walk.found:
                yield index, walks.pop(index).result()
            elif walk.count >= limit:
                larger.append((index, walks.pop(index)))
        moved = []
        for index, walk in walks.items():
            if not walk.todo and walk.found:
                walk.more()
                moved.append((index, walk))
        if watch is not None and moved:
            _watch_walks(watch, moved)
    yield from Team(workers).finish(larger, watch=watch)


def report(results, write):
    """Write results soon after they are found, but small ones that come quickly
    together, as Nautilus has work to do each time."""
    waiting = []
    reported = 0
    for result in chain(results, [None]):
        if result:
            waiting.append(result)
        now = time.monotonic()
        if waiting and (result is None or now - reported > REPORT_TIME):
            write(pack(waiting))
            waiting.clear()
            reported = now


def pack(results):
    return b"".join(len(data).to_bytes(4, "big") + data for data in map(marshal.dumps, results))


def unpack(data):
    """(results, the rest of data): the last result may not be complete yet."""
    results = []
    view = memoryview(data)
    pos = 0
    size = len(view)
    try:
        while size - pos >= 4:
            end = pos + 4 + int.from_bytes(view[pos:pos + 4], "big")
            if size < end:
                break
            results.append(marshal.loads(view[pos + 4:end]))
            pos = end
    finally:
        view.release()
    if isinstance(data, bytearray):
        del data[:pos]
        return results, data
    return results, data[pos:]


def note_pause(*_args):
    """Nautilus lets this process go on: see Scanner._start."""
    Walk.resumed = time.monotonic()


VERSION_MISMATCH = 75


def main(version, limit, workers, skipped, included, duplicated, watch_count, stable, *paths):
    # After an update, Nautilus goes on with the old extension until it is restarted, but this
    # is the new file. If they disagreed about what follows, sizes could be wrong.
    if version != __version__:
        sys.exit(VERSION_MISMATCH)
    os.nice(NICENESS)
    if int(workers) == 1:   # only on a spinning disk are there pauses
        import signal   # this takes a third of the time that Python needs to start
        signal.signal(signal.SIGCONT, note_pause)
    skipped, included = int(skipped), int(included)
    duplicated, watch_count = int(duplicated), int(watch_count)
    Walk.limit = int(limit)
    Walk.stable_inodes = bool(int(stable))
    Walk.skip = frozenset(paths[:skipped])
    end_include = skipped + included
    end_dup = end_include + duplicated
    end_watch = end_dup + watch_count
    Walk.include = frozenset(paths[skipped:end_include])
    Walk.duplicates = frozenset(paths[end_include:end_dup])
    watch_indices = {int(value) for value in paths[end_dup:end_watch]}

    def write(data):
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()

    def watch(request):
        write(pack([(-1, request)]))
        reply = b""
        while len(reply) < len(request):
            chunk = sys.stdin.buffer.read(len(request) - len(reply))
            if not chunk:
                return b"\x00" * len(request)
            reply += chunk
        return reply

    report(measure(paths[end_watch:], int(workers),
                   watch=watch if watch_indices else None,
                   watch_indices=watch_indices), write)


# The rest is only for Nautilus. Leaving it out makes the helper start faster, and so does
# HELPER: Python doesn't save the compiled form of what it runs directly.
HELPER = "import sys; sys.path.append(sys.argv.pop(1)); import folder_size"
if __name__ == "__main__" or sys.argv[:1] == ["-c"]:
    main(*sys.argv[1:])
    sys.exit()

import ctypes  # noqa: E402
import glob  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import re  # noqa: E402
import signal  # noqa: E402
import struct  # noqa: E402

from gi.repository import Gio, GLib, GObject, Nautilus  # noqa: E402

# All extensions share these names, and the provider class's name, so they must
# be unique. COLUMN is saved in the user's settings: changing it hides the column.
COLUMN = "FolderSize::total"
ATTRIBUTE = "folder_size_nautilus_total"

WORKERS = min(os.cpu_count() or 1, 4)   # processes that share the large folders
MAX_JOBS = 2              # more requests than this wait, on a disk that isn't spinning
MAX_BATCH = 2048          # folders for one job...
MAX_BATCH_BYTES = 1 << 20   # ...and what their paths may add up to: Linux has a limit
START_DELAY = 10          # milliseconds for a folder's requests to come together
MIN_INTERVAL = 2          # seconds before a folder may be measured again...
MAX_INTERVAL = 120        # ...and the longest such wait
COST_FACTOR = 20          # in between: this many times what the last scan took
LEAST_FACTOR = 4          # and at least this many times, however long that is
SPINNING_FACTOR = 50      # but this many on a spinning disk, so 2% of the time...
SPINNING_MAX_INTERVAL = 3600   # ...or at most this, unless LEAST_FACTOR makes it more
LONGEST_REST = 7 * 24 * 3600   # saved ones beyond this are damaged. GLib can't wait 50 days
REST_FORMAT = "3"         # 3 includes the mounts around the folder
MAX_ENTRIES = 4096        # results remembered
SAVE_DELAY = 3            # seconds from a new result to writing it to disk...
SAVE_INTERVAL = 60        # ...and at least this long between writes
SOON_INTERVAL = 8         # or this, as Nautilus ends 12 seconds after its last window is closed
MAX_WATCHES = 16384       # directories watched for changes in all...
WATCH_SHARE = 4           # ...but at most one in this many of what the system allows
FOLDER_SHARE = 4          # one folder gets at most one in this many of ours
READ_SIZE = 1 << 19       # bytes of changes to take in at once: 16,384, if names are short
WATCH_PAUSE = 300         # milliseconds between looks at what changed
LOOK_TIME = 1             # seconds between looks at whether anybody can see what is measured
RETURN_LOOKS = 60         # it goes on if the column is back within this many looks
HIDDEN_LOOKS = 2          # after this many looks without the column, measuring stops
TOGETHER = 1              # seconds: scans that have to wait start together this often
RENAME_LOOKS = 7          # how often, with that pause, to look whether Nautilus has renamed files
ECHO_TIME = 3             # Nautilus reacts to a new result for up to this long

PENDING, UNKNOWN, NOT_MEASURED = "…", "?", "—"

# Real disks. One of these mounted inside a folder is added to its total.
DISK_FS = frozenset(
    "bcachefs btrfs exfat ext2 ext3 ext4 f2fs fuseblk hfsplus jfs msdos ntfs ntfs3 "
    "reiserfs vfat xfs zfs".split())
# Also measured when opened directly. Nothing else is, as it may be on a server, where one person's
# measuring is work for everybody's computer: network shares, and what is laid over other folders
# without saying on which disk those are, such as overlay, mergerfs and encrypted folders.
LOCAL_FS = DISK_FS | frozenset("erofs iso9660 ramfs squashfs tmpfs udf".split())
# Kernel pseudo-filesystems: skipped so they are never entered, but not real stored data.
PSEUDO_FS = frozenset(
    "autofs binfmt_misc bpf cgroup cgroup2 configfs debugfs devpts devtmpfs efivarfs "
    "fusectl hugetlbfs mqueue nfsd nsfs pipefs proc pstore rpc_pipefs securityfs "
    "selinuxfs sockfs sysfs tracefs".split())

# These don't let on where on the disk a folder is, so measuring one makes a hard drive jump
# to and fro for each folder inside. They are left alone there.
SCATTERED_FS = frozenset("exfat msdos vfat".split())
# What the mount table calls every disk that a program handles by way of FUSE: NTFS often, but
# exFAT too. NTFS has real inode numbers.
FUSE_DISK, FUSE_ORDERED = "fuseblk", frozenset(["ntfs"])

# Nautilus sorts extension columns by comparing the text byte by byte. These
# characters are invisible and in ascending byte order, so a fixed-width number
# written with them in front of the text makes the column sort by real size.
_DIGITS = "\u2061\u2062\u2063\u2064"
_BYTES = ["".join(_DIGITS[byte >> shift & 3] for shift in (6, 4, 2, 0))
          for byte in range(256)]


def sort_key(size):
    return "".join([_BYTES[byte] for byte in size.to_bytes(8, "big")])


def format_total(size, partial=False):
    size = min(size, 2 ** 64 - 1)   # files with holes can add up to more
    return sort_key(size) + ("≥ " if partial else "") + GLib.format_size(size)


class _SymlinkLoop(Exception):
    """Raised when resolving a symlink cycle so '..' cannot collapse it to a parent."""


class Mounts:
    """The mount table. Read from /proc, so a dead network share can't block it."""

    TTL = 1
    MAX_SYMLINKS = 40

    def __init__(self, source="/proc/self/mountinfo", sys_block="/sys/dev/block",
                 sys_btrfs="/sys/fs/btrfs", udev="/run/udev/data"):
        self.on_change = None
        self._real_at = 0
        self._source = open(source, "rb")
        self._sys = sys_block
        self._sys_btrfs = sys_btrfs
        self._udev = udev
        self._load()
        # This is how the kernel says that something was mounted or unmounted.
        GLib.unix_fd_add_full(GLib.PRIORITY_HIGH, self._source.fileno(),
                              GLib.IOCondition.PRI | GLib.IOCondition.ERR, self._changed)

    def _changed(self, *_args):
        try:
            self._load()
        except (OSError, ValueError) as error:   # try again at the next change
            print(f"folder_size: cannot read the mount table: {error}")
        if self.on_change:
            self.on_change()
        return GLib.SOURCE_CONTINUE

    def _load(self):
        self._source.seek(0)
        self._table = self._parse(self._source.read())
        self._disks = {}
        self._drives = {}
        self._on_disk = {}  # device: the filesystem that udev found on it
        self._spins = None  # not looked yet
        self._found = {}    # directory: its row in the table
        self._real = {}     # directory: where it really is
        self._non_dir = {}  # mount point: whether it is not a directory
        self._inside = {}   # directory, "" for "/": the mounts somewhere inside it, with their rows
        self._self_mounts = {}
        self._plans = {}
        # The way to a disk that is mounted inside a share leads through the server. What the system
        # itself is on doesn't count, nor do autofs, which only mounts things, and /dev.
        for point in sorted(self._table):   # the outer ones come first
            if point == "/":
                continue
            outer = os.path.dirname(point)
            while outer not in self._table and outer != "/":
                outer = os.path.dirname(outer)
            if outer not in self._table:
                continue
            outer_type = self._table[outer][0]
            if outer != "/" and outer_type not in LOCAL_FS | {"autofs", "devtmpfs"}:
                label = outer_type if outer_type.startswith("behind ") else "behind " + outer_type
                self._table[point] = (label, *self._table[point][1:])
            fstype, identity, *_ = self._table[point]
            if fstype in DISK_FS and identity:
                anc = outer
                while anc in self._table:
                    anc_type, anc_id, *_ = self._table[anc]
                    if anc_type not in DISK_FS or not anc_id or anc_id[0] != identity[0]:
                        break
                    rel = os.fsencode(point[len(anc.rstrip("/")):])
                    fs_path = (anc_id[1].rstrip(b"/") + rel) or b"/"
                    same_or_narrower = (
                        identity[1] == anc_id[1] if fstype == "btrfs"
                        else identity[1] == anc_id[1]
                        or identity[1].startswith(anc_id[1].rstrip(b"/") + b"/"))
                    if (same_or_narrower and fs_path != identity[1]
                            and fs_path.startswith(identity[1].rstrip(b"/") + b"/")):
                        self._self_mounts[point] = anc
                        break
                    if anc == "/":
                        break
                    parent = os.path.dirname(anc)
                    while parent not in self._table and parent != "/":
                        parent = os.path.dirname(parent)
                    if parent not in self._table:
                        break
                    parent_type, parent_id, *_ = self._table[parent]
                    if parent_type not in DISK_FS or not parent_id or parent_id[0] != anc_id[0]:
                        break
                    anc_rel = os.fsencode(anc[len(parent.rstrip("/")):])
                    anc_fs_path = (parent_id[1].rstrip(b"/") + anc_rel) or b"/"
                    if anc_fs_path != anc_id[1]:
                        break
                    anc = parent
        for point, row in self._table.items():
            mount, folder = (point, *row), point.rstrip("/")
            while folder:
                folder = folder.rpartition("/")[0]
                self._inside.setdefault(folder, []).append(mount)

    @staticmethod
    def _unescape(raw):
        return re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), raw)

    @classmethod
    def _parse(cls, data):
        table = {}
        for line in data.split(b"\n"):
            if not line:
                continue
            left, sep, right = line.partition(b" - ")
            if not sep:
                continue
            fields = left.split(b" ")
            rfields = right.split(b" ")
            if len(fields) < 5 or len(rfields) < 2:
                continue
            device, root, point = fields[2:5]
            point = cls._unescape(point)
            root = cls._unescape(root)
            fstype, source = rfields[:2]
            source = cls._unescape(source)
            fstype = fstype.decode("ascii", "replace")
            identity = (device, root)
            table[os.fsdecode(point)] = (fstype, identity, device.decode("ascii", "replace"),
                                         os.fsdecode(source))
        return table

    def _find(self, path):
        if path in self._table:
            return self._table[path]
        parent = path.rpartition("/")[0] or "/"
        if parent == path:
            return ("unknown", None, "", "")
        if parent not in self._found:
            self._found[parent] = self._find(parent)
        return self._found[parent]

    def locate(self, path):
        """Where path really is, following links to its folder. The other methods need
        such a path."""
        folder, _, name = path.rpartition("/")
        return os.path.join(self.real(folder or "/"), name)

    def real(self, folder):
        """The same, but also if folder is a link itself.

        This asks nothing of a share, so what is inside one is left as it is."""
        folder = folder.rstrip("/") or "/"
        now = time.monotonic()
        if now - self._real_at > self.TTL:   # links can change
            self._real_at = now
            self._real = {}
        try:
            return self._follow(folder, set(), [0])
        except _SymlinkLoop:
            return folder

    def _follow(self, folder, visiting, hops):
        if folder in self._real or folder == "/":
            return self._real.get(folder, "/")
        if folder in visiting:
            raise _SymlinkLoop(folder)
        visiting.add(folder)
        try:
            parent, _, name = folder.rpartition("/")
            parent = self._follow(parent or "/", visiting, hops)
            real = os.path.join(parent, name)
            if self._may_read_link(real):
                try:
                    target = os.readlink(real)
                except OSError:
                    self._real[folder] = real
                    return real   # not a link
                hops[0] += 1
                if hops[0] > self.MAX_SYMLINKS:
                    raise _SymlinkLoop(folder)
                cur = "/" if target.startswith("/") else parent
                for part in target.split("/"):
                    if part == "..":
                        cur = os.path.dirname(cur)
                    elif part not in ("", "."):
                        cur = self._follow(os.path.join(cur, part), visiting, hops)
                real = cur
            self._real[folder] = real
            return real
        finally:
            visiting.remove(folder)

    def _may_read_link(self, path):
        """Whether that asks nothing of a server. In Fedora's Atomic versions the system is on an
        overlay of that name (or composefs directly), with links to the disks, such as /home.
        Others can be on a server."""
        row = self._find(path)
        return row[0] in LOCAL_FS or (row is self._table.get("/") and (
            row[0] == "composefs" or (row[0] == "overlay" and row[3].startswith("composefs"))))

    def is_local(self, path):
        return self._find(path)[0] in LOCAL_FS

    def is_measured(self, path):
        row = self._find(path)
        return row[0] in LOCAL_FS and not self._scattered(*row)

    def has_stable_inodes(self, path):
        return all(row[0] not in SCATTERED_FS and row[0] != FUSE_DISK
                   for row in self._all_rows(path))

    def _scattered(self, fstype, identity, device, source):
        return ((fstype in SCATTERED_FS or fstype == FUSE_DISK)
                and self._disk(fstype, identity, device, source)[1]
                and not (fstype == FUSE_DISK and self._udev_type(device) in FUSE_ORDERED))

    def _udev_type(self, device):
        """What is on that device as far as udev knows, or None."""
        if device not in self._on_disk:
            try:
                with open(f"{self._udev}/b{device}", encoding="utf-8", errors="replace") as file:
                    found = re.search("^E:ID_FS_TYPE=(.*)$", file.read(), re.MULTILINE)
            except OSError:
                found = None
            self._on_disk[device] = found and found[1]
        return self._on_disk[device]

    def is_mounted(self, path):
        return path in self._table

    def _mounts_inside(self, path):
        return self._inside.get(path.rstrip("/"), [])

    def around(self, path):
        """Everything about mounts that matters for path."""
        return self._find(path), self._mounts_inside(path)

    def others_inside(self, path):
        """What is mounted there without being a disk. It isn't even asked what it is: that could be
        work for a server, and if that has died, it never answers."""
        return [point for point, fstype, *_ in self._mounts_inside(path)
                if fstype not in DISK_FS]

    def has_unmeasured_inside(self, path):
        """Whether something reachable inside path is omitted from its total."""
        return self._mount_plan(path)[3]

    def disk(self, path):
        """(name, spinning) of the disk that holds path."""
        return self._disk(*self._find(path))

    def _all_rows(self, path):
        return [self._find(path), *(self._find(point) for point in self.disks_inside(path))]

    def _all_disks(self, path):
        return [self.disk(path), *map(self.disk, self.disks_inside(path))]

    def disk_to_spare(self, path):
        """The same, but if a spinning disk is mounted inside path, that one."""
        disks = self._all_disks(path)
        return next((disk for disk in disks if disk[1]), disks[0])

    def plugged_in(self, path):
        """Names the time that all physical disks of path, and those reachable inside, were plugged
        in, or None. Linux numbers disks as they come, and starts again with the computer."""
        try:
            with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as file:
                boot = file.read().strip()
            folders = set()
            for fstype, _identity, device, source in self._all_rows(path):
                drives = self._drives_of(device, source)
                if not drives:
                    return None   # as with ZFS
                for name, _ in drives:
                    if not name.startswith("/"):
                        return None
                    folders.add(name)
            names = [boot]
            for name in sorted(folders):
                with open(name + "/diskseq", encoding="ascii") as file:
                    names.append(str(int(file.read())))
        except (OSError, ValueError):
            return None
        return " ".join(names)

    def _disk(self, fstype, _identity, device, source):
        if device not in self._disks:
            drives = self._drives_of(device, source)
            self._disks[device] = self._to_spare(drives) or (
                device, fstype in DISK_FS and self._any_spins())
        return self._disks[device]

    def _drives_of(self, device, source):
        """All known underlying physical drives (folder, spinning) for a device."""
        if device not in self._drives:
            self._drives[device] = self._look_up_drives(device, source)
        return self._drives[device]

    def _look_up_drives(self, device, source):
        folder = os.path.realpath(f"{self._sys}/{device}")
        if not os.path.exists(folder) and source.startswith("/dev/"):
            # Btrfs makes up a device number, so go by the name.
            try:
                number = os.stat(source).st_rdev
            except OSError:
                return []
            folder = os.path.realpath(f"{self._sys}/{os.major(number)}:{os.minor(number)}")
        drives = self._all_drives(folder)
        for other in glob.glob(f"{self._sys_btrfs}/*/devices/{os.path.basename(folder)}"):
            for member in glob.glob(os.path.dirname(other) + "/*"):
                drives += self._all_drives(os.path.realpath(member))
        return list(dict.fromkeys(drives))

    @staticmethod
    def _to_spare(drives):
        """A spinning one of these, if there is one."""
        return max(filter(None, drives), key=lambda drive: drive[1], default=None)

    def _all_drives(self, folder):
        """All physical drives below a folder in /sys, through LVM, encryption or RAID."""
        if os.path.exists(folder + "/partition"):
            folder = os.path.dirname(folder)
        try:
            slaves = sorted(os.listdir(folder + "/slaves"))
        except OSError:
            slaves = []
        below = []
        for name in slaves:
            below += self._all_drives(os.path.realpath(f"{folder}/slaves/{name}"))
        if below:
            return below
        try:
            with open(folder + "/queue/rotational", encoding="ascii") as file:
                spinning = file.read().strip() == "1"
        except OSError:
            return []
        if spinning and os.path.basename(folder).startswith("sd"):
            try:
                with open(folder + "/removable", encoding="ascii") as file:
                    spinning = file.read().strip() != "1"   # a USB stick: they claim to spin
            except OSError:
                pass
        return [(folder, spinning)]

    def _any_spins(self):
        """ZFS, for one, doesn't tell which drives it uses. Then all are spared if one spins."""
        if self._spins is None:
            self._spins = self._look_for_spinning()
        return self._spins

    def _look_for_spinning(self):
        try:
            drives = [os.path.realpath(f"{self._sys}/{name}") for name in os.listdir(self._sys)]
        except OSError:
            return False
        return any(os.path.exists(drive + "/device")
                   and not os.path.basename(drive).startswith("sr")   # not for DVDs
                   and (self._to_spare(self._all_drives(drive)) or (0, False))[1]
                   for drive in drives)

    def _is_non_dir_mount(self, point, fstype):
        if fstype not in DISK_FS:
            return False
        if point not in self._non_dir:
            try:
                self._non_dir[point] = S_IFMT(os.lstat(point).st_mode) != S_IFDIR
            except OSError:
                self._non_dir[point] = False
        return self._non_dir[point]

    @staticmethod
    def _mount_order(mount):
        identity = mount[2]
        return (len(identity[1]) if identity else 0, mount[0].count("/"))

    @staticmethod
    def _same_as_own(fstype, identity, own):
        return identity == own if fstype == "btrfs" else bool(own) and identity[0] == own[0]

    @staticmethod
    def _parent_identity(point, mounts, own):
        best_len, best_id = -1, own
        for other, _fstype, other_id, *_ in mounts:
            if len(other) > best_len and point.startswith(other.rstrip("/") + "/"):
                best_len, best_id = len(other), other_id
        return best_id

    @staticmethod
    def _covered_by(fstype, identity, point, seen):
        prefix = point.rstrip("/") + "/"
        if fstype == "btrfs":
            return any(seen_id == identity and not (seen_point and seen_point.startswith(prefix))
                       for seen_id, seen_point in seen)
        dev, root = identity
        return any(d == dev and (r == root or root.startswith(r.rstrip(b"/") + b"/"))
                   and not (seen_point and seen_point.startswith(prefix))
                   for (d, r), seen_point in seen)

    def _mount_point(self, path):
        cur = path.rstrip("/") or "/"
        while cur not in self._table and cur != "/":
            cur = os.path.dirname(cur)
        return cur if cur in self._table else None

    def _compute_plan(self, path, mounts, mp_P, fstype_P, own):
        """(included, duplicates, self_mounts, unmeasured) reachable below path."""
        fs_P = None
        if (mp_P is not None and isinstance(own, tuple) and len(own) == 2
                and isinstance(own[1], bytes)):
            rel_P = os.fsencode(path.rstrip("/")[len(mp_P.rstrip("/")):])
            fs_P = (own[1].rstrip(b"/") + rel_P) or b"/"
        own_effective = (own[0], fs_P) if fs_P is not None else own
        own_seen = {(own_effective, None)} if own_effective else set()

        def covers_path(fstype, identity):
            if fs_P is None or not identity or identity[0] != own[0]:
                return False
            if fstype == "btrfs":
                return identity[1] == own[1] and fs_P != own[1]
            return fs_P != identity[1] and fs_P.startswith(identity[1].rstrip(b"/") + b"/")

        fixed_blocked = {point.rstrip("/") + "/" for point, fstype, *_ in mounts
                         if fstype not in DISK_FS}
        for point, fstype, identity, *where in mounts:
            if (fstype in DISK_FS and not any(point.startswith(p) for p in fixed_blocked)
                    and self._scattered(fstype, identity, *where)
                    and not self._is_non_dir_mount(point, fstype)):
                fixed_blocked.add(point.rstrip("/") + "/")
        ordered = sorted(mounts, key=self._mount_order)
        dup_blocked = set()
        for _ in range(len(ordered) + 1):
            seen = set(own_seen)
            blocked = fixed_blocked | dup_blocked
            new_dup = set()
            for point, fstype, identity, *where in ordered:
                if (fstype not in DISK_FS or any(point.startswith(prefix) for prefix in blocked)
                        or self._is_non_dir_mount(point, fstype)
                        or self._scattered(fstype, identity, *where)):
                    continue
                if point in self._self_mounts:
                    new_dup.add(point.rstrip("/") + "/")
                    continue
                if self._same_as_own(fstype, identity, self._parent_identity(point, mounts, own)):
                    seen.add((identity, point))
                    continue
                if covers_path(fstype, identity) or self._covered_by(fstype, identity, point, seen):
                    new_dup.add(point.rstrip("/") + "/")
                else:
                    seen.add((identity, point))
            if new_dup == dup_blocked:
                break
            dup_blocked = new_dup
        blocked = fixed_blocked | dup_blocked
        seen = set(own_seen)
        raw_own_seen = {(own, None)} if own else set()
        included, duplicates, self_mounts = set(), set(), set()
        unmeasured = False
        for point, fstype, identity, *where in ordered:
            if (fstype not in DISK_FS or any(point.startswith(prefix) for prefix in blocked)
                    or self._is_non_dir_mount(point, fstype)
                    or self._scattered(fstype, identity, *where)):
                continue
            if point in self._self_mounts:
                duplicates.add(point)
                self_mounts.add(point)
                if not self._covered_by(fstype, identity, point, seen):
                    unmeasured = True
            elif self._same_as_own(fstype, identity, self._parent_identity(point, mounts, own)):
                if self._covered_by(fstype, identity, point, seen | raw_own_seen):
                    duplicates.add(point)
                    seen.add((identity, point))
                else:
                    seen.add((identity, point))
                    included.add(point)
            elif covers_path(fstype, identity):
                duplicates.add(point)
                unmeasured = True
            elif self._covered_by(fstype, identity, point, seen):
                duplicates.add(point)
            else:
                seen.add((identity, point))
                included.add(point)
        autofs = []
        if not unmeasured:
            for point, fstype, identity, *where in mounts:
                if fstype.startswith("behind ") or any(point.startswith(p) for p in fixed_blocked):
                    continue
                if self._is_non_dir_mount(point, fstype):
                    continue
                if fstype not in DISK_FS:
                    if fstype == "autofs":
                        autofs.append(point.rstrip("/") + "/")
                    elif fstype not in PSEUDO_FS:
                        unmeasured = True
                        break
                elif self._scattered(fstype, identity, *where):
                    unmeasured = True
                    break
                elif (any(point.startswith(p) for p in dup_blocked)
                      and not self._covered_by(fstype, identity, point, seen)):
                    unmeasured = True
                    break
        if not unmeasured and autofs:
            unmeasured = any(
                fstype not in PSEUDO_FS and not fstype.startswith("behind ")
                and any(point.startswith(prefix) for prefix in autofs)
                for point, fstype, *_ in mounts)
        return ([point for point, *_ in mounts if point in included],
                [point for point, *_ in mounts if point in duplicates],
                [point for point, *_ in mounts if point in self_mounts],
                unmeasured)

    def _mount_plan(self, path):
        mounts = self._mounts_inside(path)
        if not mounts:
            return [], [], [], False
        own_row = self._find(path)
        fstype_P, own = own_row[0], own_row[1]
        mp_P = self._mount_point(path)
        key = (path.rstrip("/"), mp_P, fstype_P, own, tuple(mounts))
        plan = self._plans.get(key)
        if plan is None:
            plan = self._compute_plan(path, mounts, mp_P, fstype_P, own)
            self._plans[key] = plan
        return plan

    def disks_inside(self, path):
        """Mount points reachable below path whose files its own filesystem doesn't hold."""
        return self._mount_plan(path)[0]

    def duplicate_disks_inside(self, path):
        """Mount points reachable below path whose files are already counted elsewhere."""
        return self._mount_plan(path)[1]

    def self_mounts_inside(self, path):
        """Same-device mounts nested inside an ancestor mount they duplicate."""
        return self._mount_plan(path)[2]


class SavedSizes:
    """The last known sizes, so that a folder seen before shows one at once.

    For a folder on a spinning disk also until when it rests, as Nautilus ends when its last
    window is closed: (seconds since the computer started, which folder that was)."""

    def __init__(self, path=None):
        self._path = path or os.path.join(
            GLib.get_user_cache_dir(), "folder-size-nautilus", "sizes.json")
        # Exact path of its folder, also if a link leads there
        self.folder = frozenset(os.path.dirname(path)
                                for path in (str(self._path), os.path.realpath(self._path)))
        self._sizes = self._load()
        self._timer = 0
        self._soon = False   # whether that is before Nautilus can have ended
        self._saved_at = float("-inf")
        self._writing = False
        self._dirty = False

    def _load(self):
        try:
            with open(self._path, encoding="utf-8") as file:
                return {path: (size, partial, *rest)
                        for path, (size, partial, *rest) in json.load(file).items()
                        if (isinstance(size, int) and not isinstance(size, bool)
                            and isinstance(partial, bool) and 0 <= size < 2 ** 64)}
        except (OSError, ValueError, TypeError, AttributeError, OverflowError):
            return {}

    def get(self, path):
        return self._sizes[path][:2] if path in self._sizes else None

    def rest(self, path):
        """What set() was given, or ()."""
        rest = self._sizes.get(path, ())[2:]
        return rest if [type(value) for value in rest] == [float, str] else ()

    def set(self, path, total, rest=(), soon=False):
        total = total and (*total, *rest)
        soon = soon and not self._soon
        if self._sizes.pop(path, None) != total and (soon or not self._timer):
            interval = SAVE_INTERVAL
            if soon:
                self._soon, interval = True, min(SOON_INTERVAL, SAVE_INTERVAL)
                if self._timer:
                    GLib.source_remove(self._timer)
            wait = max(SAVE_DELAY, self._saved_at + interval - time.monotonic())
            self._timer = GLib.timeout_add_seconds(int(wait), self._save)
        if total is not None:
            self._sizes[path] = total   # last, so the oldest are dropped first
        while len(self._sizes) > MAX_ENTRIES:
            del self._sizes[next(iter(self._sizes))]

    def _save(self):
        self._timer = 0
        self._soon = False
        if self._writing:
            self._dirty = True
            return GLib.SOURCE_REMOVE
        self._saved_at = time.monotonic()
        try:
            os.makedirs(os.path.dirname(self._path), mode=0o700, exist_ok=True)
        except OSError as error:
            print(f"folder_size: cannot save sizes: {error}")
            return GLib.SOURCE_REMOVE
        self._writing = True
        self._dirty = False
        Gio.File.new_for_path(self._path).replace_contents_bytes_async(
            GLib.Bytes.new(json.dumps(self._sizes).encode()), None, False,
            Gio.FileCreateFlags.PRIVATE | Gio.FileCreateFlags.REPLACE_DESTINATION,
            None, self._written)
        return GLib.SOURCE_REMOVE

    def _written(self, file, result):
        self._writing = False
        try:
            file.replace_contents_finish(result)
        except GLib.Error as error:
            print(f"folder_size: cannot save sizes: {error.message}")
        if self._dirty and not self._timer:
            self._dirty = False
            self._save()


class Entry:
    """What is known about one folder."""

    def __init__(self, path, total=None):
        self.path = path
        self.parent = os.path.dirname(path)
        self.shown_in = None   # the open folder it was last seen in, if it was expanded there
        self.real = path       # the same, but not through links
        self.identity = None   # its device and inode number
        self.total = total     # the last result: (size, partial), or None
        self.text = format_total(*total) if total else None
        self.measured_at = 0   # when the last scan began, monotonic nanoseconds
        self.next_scan = 0     # not measured again before this time
        self.busy = False      # waiting to be measured, or being measured
        self.changed = False   # changed since that began
        self.timer = 0
        self.refs = []         # weak references to the Nautilus file objects
        self.mounts = None     # what was mounted there and inside when last measured
        self.partial_mount = False   # whether a reachable unmeasured mount was inside at start
        self.watches = set()   # inotify's numbers for the directories being watched
        self.all_watched = False   # every directory in it is
        self.directories = 0   # how many it had then
        self.covered = False   # and was when last measured, so no change goes unseen
        self.left_alone = False   # something is mounted there that isn't measured
        self.generation = 0
        self.rest_checked = False

    def add_file(self, file):
        self.drop_file(file)
        self.refs.append(file.weak_ref())

    def files(self):
        return [file for file in (ref() for ref in self.refs)
                if file is not None and not file.is_gone()
                and file.get_location().get_path() == self.path]

    def renamed_files(self):
        return [file for file in (ref() for ref in self.refs)
                if file is not None and not file.is_gone()
                and file.get_location().get_path() != self.path]

    def drop_file(self, file):
        self.refs = [ref for ref in self.refs if ref() not in (None, file)]


class Watches:
    """Watches directories for changes. This uses inotify directly, because each of
    Gio's monitors costs far more time and memory.

    on_change(entry, directories_changed) is called for each folder with changes."""

    LIMIT_FILE = "/proc/sys/fs/inotify/max_user_watches"
    MODIFY, MOVED_FROM, MOVED_TO, CREATE, DELETE = 0x2, 0x40, 0x80, 0x100, 0x200
    MOVE_SELF = 0x800
    OVERFLOW, IGNORED, ONLYDIR, DONT_FOLLOW = 0x4000, 0x8000, 0x1000000, 0x2000000
    EXCL_UNLINK, ISDIR = 0x4000000, 0x40000000
    MASK = (MODIFY | MOVED_FROM | MOVED_TO | CREATE | DELETE | MOVE_SELF
            | ONLYDIR | DONT_FOLLOW | EXCL_UNLINK)
    EVENT = struct.Struct("iIII")

    def __init__(self, on_change):
        self._on_change = on_change
        self._owners = {}   # inotify's number: the entries it is for, usually one
        self._active_kept = {}
        self._fd = -1
        self.limit = 0
        try:
            self._libc = ctypes.CDLL(None)
            self._libc.inotify_init1.argtypes = [ctypes.c_int]
            self._libc.inotify_init1.restype = ctypes.c_int
            self._libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
            self._libc.inotify_add_watch.restype = ctypes.c_int
            self._libc.inotify_rm_watch.argtypes = [ctypes.c_int, ctypes.c_int]
            self._libc.inotify_rm_watch.restype = ctypes.c_int
            self._fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
            with open(self.LIMIT_FILE, encoding="ascii") as file:
                limit = min(MAX_WATCHES, int(file.read()) // WATCH_SHARE)
        except (OSError, AttributeError, ValueError) as error:
            if self._fd >= 0:
                os.close(self._fd)
                self._fd = -1
            print(f"folder_size: cannot watch for changes: {error}")
            return
        if self._fd >= 0 and limit > 0:
            self.limit = limit
            self._wait()
        elif self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    def __len__(self):
        return len(self._owners)

    def _reclaimable(self, entry, kept):
        return sum(self._owners.get(number) == (entry,) for number in entry.watches - kept)

    def watch_more(self, entry, directories, kept, max_dirs):
        """Add watches for directories into kept without dropping entry's existing ones yet.
        True if every directory was watched within max_dirs and self.limit."""
        if not self.limit:
            return False
        self._active_kept[entry] = kept
        reclaimable = self._reclaimable(entry, kept)
        total_reclaimable = None
        complete = True
        for path in directories:
            if len(kept) >= max_dirs:
                complete = False
                break
            number = self._libc.inotify_add_watch(self._fd, os.fsencode(path), self.MASK)
            if number < 0:
                complete = False   # gone, or out of watches: refreshing still works
                continue
            if number in kept and entry in self._owners.get(number, ()):
                continue
            if number not in self._owners:
                if len(self._owners) - reclaimable >= self.limit:
                    self._libc.inotify_rm_watch(self._fd, number)
                    complete = False
                    break
            elif number in entry.watches and number not in kept:
                if self._owners.get(number) == (entry,):
                    if len(self._owners) - reclaimable >= self.limit:
                        complete = False
                        break
                    reclaimable -= 1
                    if total_reclaimable is not None:
                        total_reclaimable -= 1
            elif len(self._owners[number]) == 1 and entry not in self._owners[number]:
                other = self._owners[number][0]
                if other in self._active_kept and number not in self._active_kept[other]:
                    if total_reclaimable is None:
                        total_reclaimable = sum(
                            self._reclaimable(owner, active_kept)
                            for owner, active_kept in self._active_kept.items())
                    if len(self._owners) - total_reclaimable >= self.limit:
                        complete = False
                        break
                    total_reclaimable -= 1
            kept.add(number)
            entry.watches.add(number)
            owners = self._owners.get(number, ())
            if entry not in owners:
                self._owners[number] = (*owners, entry)
        return complete

    def keep(self, entry, kept):
        """Release every watch of entry that isn't in kept. True if all of kept stayed live."""
        self._active_kept.pop(entry, None)
        valid = entry.watches & kept
        for number in entry.watches - kept:
            owners = [owner for owner in self._owners.pop(number, ()) if owner is not entry]
            if owners:
                self._owners[number] = tuple(owners)
            else:
                self._libc.inotify_rm_watch(self._fd, number)
        entry.watches = valid
        return kept <= valid

    def watch(self, entry, directories):
        """Watch these and no others. True if that worked for all of them."""
        if not directories:
            self.keep(entry, set())
            return True
        kept = set()
        complete = self.watch_more(entry, directories, kept, self.limit)
        self.keep(entry, kept)
        return complete

    def _wait(self):
        GLib.unix_fd_add_full(GLib.PRIORITY_LOW, self._fd, GLib.IOCondition.IN, self._read)
        return GLib.SOURCE_REMOVE

    def _read(self, *_args):
        # A busy folder must not keep Nautilus awake, so this pauses.
        GLib.timeout_add(WATCH_PAUSE, self._wait)
        changed = {}   # entry: whether directories came or went
        try:
            # Only once: programs that write a lot can add more faster than this takes them.
            data = os.read(self._fd, READ_SIZE)
        except OSError:
            data = b""
        position = 0
        while position < len(data):
            number, mask, _, length = self.EVENT.unpack_from(data, position)
            position += self.EVENT.size + length
            if mask & self.OVERFLOW:   # some were lost, so anything may have changed
                changed.update((entry, True) for owners in self._owners.values()
                               for entry in owners)
                continue
            directories_changed = mask & (self.ISDIR | self.MOVE_SELF | self.IGNORED)
            # A directory that was renamed keeps its number. So this can be from before the entry
            # with the new name watched it, which only costs that one another scan.
            for entry in self._owners.get(number, ()):
                changed[entry] = changed.get(entry) or bool(directories_changed)
            if mask & self.IGNORED:   # it was deleted or unmounted
                for owner in self._owners.pop(number, ()):
                    owner.watches.discard(number)
        for entry, directories_changed in changed.items():
            self._on_change(entry, directories_changed)
        return GLib.SOURCE_REMOVE


class Job:
    """Measures folders in a separate process. on_watch(job, request) handles
    watch-before-scan requests, on_result(job, index, entry, result) gets each result as
    it comes, and on_end(job) what is left in job.entries, once the process has ended."""

    def __init__(self, command, entries, on_watch, on_result, on_end, watching=None,
                 spinning=False):
        self.entries = dict(enumerate(entries))   # those without a result yet
        self.stopped = False
        self.paused = False
        self.spinning = spinning
        self.exit_status = None
        self.hidden_looks = 0   # looks in a row at which nobody could see its results
        self.watching = set(watching) if watching is not None else set()
        self.watches = {index: set() for index in self.watching}
        self.watch_ok = {index: True for index in self.watching}
        self.first_level = set(self.watching)
        self.generations = {index: entry.generation for index, entry in enumerate(entries)}
        self._on_watch = on_watch
        self._on_result = on_result
        self._on_end = on_end
        self._data = bytearray()
        self._pending_write = bytearray()
        self._writing = False
        self._in_flight = b""
        self._process = Gio.Subprocess.new(
            command,
            Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE
            | Gio.SubprocessFlags.STDERR_SILENCE)
        self._read()

    def stop(self):
        """This has no effect while it waits for a disk that doesn't answer."""
        self.stopped = True
        self._pending_write.clear()
        self._process.force_exit()

    def pause(self):
        self.paused = True
        self._process.send_signal(signal.SIGSTOP)

    def resume(self):
        self.paused = False
        self._process.send_signal(signal.SIGCONT)

    def _read(self):
        self._process.get_stdout_pipe().read_bytes_async(
            1 << 16, GLib.PRIORITY_DEFAULT, None, self._got)

    def _write(self, reply):
        if reply:
            self._pending_write.extend(reply)
            if not self._writing:
                self._flush_write()

    def _flush_write(self):
        pipe = self._process.get_stdin_pipe()
        if self.stopped or not (pipe and self._pending_write):
            self._writing = False
            return
        self._writing = True
        self._in_flight = bytes(self._pending_write)
        self._pending_write.clear()
        pipe.write_bytes_async(
            GLib.Bytes.new(self._in_flight), GLib.PRIORITY_DEFAULT, None, self._wrote)

    def _wrote(self, pipe, result):
        self._writing = False
        try:
            written = pipe.write_bytes_finish(result)
        except GLib.Error:
            self._pending_write.clear()
            return
        if written <= 0:
            self._pending_write.clear()
            return
        if written < len(self._in_flight):
            self._pending_write[:0] = self._in_flight[written:]
        if self._pending_write:
            self._flush_write()

    def _got(self, pipe, result):
        try:
            data = pipe.read_bytes_finish(result).get_data()
        except GLib.Error:
            data = None
        if not data:
            self._process.wait_async(None, self._ended)
            return
        self._read()
        if not self.stopped:
            self._data.extend(data)
            results, self._data = unpack(self._data)
            for index, found in results:
                if self.stopped:   # by the last one
                    break
                if index == -1:
                    self._write(self._on_watch(self, found))
                else:
                    self._on_result(self, index, self.entries.pop(index), found)

    def _ended(self, process, result):
        process.wait_finish(result)
        self.exit_status = process.get_exit_status() if process.get_if_exited() else -1
        self._on_end(self)


class Disk:
    """What is waiting for and running on one disk."""

    def __init__(self, name=""):
        self.name = name
        self.waiting = {}   # path: entry
        self.jobs = []


class Scanner:
    """Measures folders and passes the results to
    on_result(entry, directories, complete, watch_state, stale=False), having set entry.total.

    directories is the number of directories found, and complete says whether watching
    covered all of them."""

    def __init__(self, mounts, visible, request, on_result, on_watch=None, on_outdated=None,
                 on_abort=None, on_reap=None):
        self.max_directories = 0
        self._mounts = mounts
        self._visible = visible   # whether any window may show the size of an entry
        self._request = request   # measures an entry if it is shown and has rested
        self._interrupted = {}    # path: entry, not measured because the column was hidden
        self._return_looks = 0    # still to come, for those
        self._on_result = on_result
        self._on_watch = on_watch or (lambda _job, request: b"\x00" * len(request))
        self._on_outdated = on_outdated
        self._on_abort = on_abort
        self._on_reap = on_reap
        self._outdated = False
        self._disks = {}
        self._starting = False
        self._looking = False
        self._command = [GLib.find_program_in_path("python3") or "python3", "-I", "-S", "-c",
                         HELPER, os.path.dirname(os.path.abspath(__file__))]
        for name, *options in (
                ("ionice", "-c", "idle"),   # leave the disk to other programs
                ("setpriv", "--pdeathsig", "KILL")):   # end when Nautilus does, even if paused
            program = GLib.find_program_in_path(name)
            if program:
                self._command[:0] = [program, *options]

    def add(self, entry):
        if self._outdated:
            entry.busy = False
            if self._on_outdated:
                self._on_outdated(entry)
            return
        entry.busy = True
        name, _ = self._mounts.disk_to_spare(entry.real)
        self._disks.setdefault(name, Disk(name)).waiting[entry.path] = entry
        if not self._starting:
            self._starting = True
            GLib.timeout_add(START_DELAY, self._start_all)

    def at_work(self, entry):
        """Whether anything is being measured on the disk that holds entry."""
        disk = self._disks.get(self._mounts.disk_to_spare(entry.real)[0])
        return bool(disk and disk.jobs)

    def drop_unused(self):
        """Stop work on folders that Nautilus no longer holds."""
        for disk in self._disks.values():
            for entry in [entry for entry in disk.waiting.values() if not entry.files()]:
                del disk.waiting[entry.path]
                entry.busy = False
            for job in disk.jobs:
                if not any(entry.files() for entry in job.entries.values()):
                    job.stop()

    def _look(self):
        """Nautilus doesn't say when a window is closed or shows other columns, and a disk
        must not be kept busy for nobody."""
        self._looking = False
        for job in [job for disk in self._disks.values() for job in disk.jobs]:
            if any(map(self._wanted, job.entries.values())):
                job.hidden_looks = 0
            else:   # not at once: while Nautilus changes a view there may be none
                job.hidden_looks += 1
                if job.hidden_looks >= HIDDEN_LOOKS and not job.stopped:
                    job.stop()
            self._looking |= not job.stopped
        if self._on_reap:
            self._on_reap()
        self._go_on()
        self._looking |= bool(self._interrupted)
        return self._looking

    def _go_on(self):
        """Ask for what was interrupted, if the column is back: Nautilus doesn't always tell.
        This gives up after a while. Then it takes a click."""
        visible = set()   # folders whose contents are
        for path, entry in list(self._interrupted.items()):
            if entry.parent in visible or self._visible(entry):
                visible.add(entry.parent)
                if self._has_files(entry) and not entry.covered:
                    self._request(entry)
                    if not (entry.busy or entry.timer or entry.left_alone):
                        continue   # it is only the open folder now
                del self._interrupted[path]
        self._return_looks -= 1
        if self._return_looks <= 0 or not any(map(self._has_files, self._interrupted.values())):
            self._interrupted.clear()   # the window may be closed

    def _keep_looking(self):
        if not self._looking:
            self._looking = True
            GLib.timeout_add(int(LOOK_TIME * 1000), self._look)

    def _interrupt(self, entry):
        entry.busy = False
        if not entry.left_alone and self._has_files(entry):
            self._interrupted[entry.path] = entry
            self._return_looks = RETURN_LOOKS
            self._keep_looking()

    @staticmethod
    def _has_files(entry):
        """Also if its folder was renamed: what comes of measuring it brings that to light."""
        return bool(entry.files() or entry.renamed_files())

    def _wanted(self, entry):
        return (not entry.left_alone and self._has_files(entry)
                and self._mounts.is_measured(entry.real)   # something can be mounted meanwhile
                and self._visible(entry))

    def _start_all(self):
        self._starting = False
        for disk in list(self._disks.values()):
            self._start(disk)
        return GLib.SOURCE_REMOVE

    def _drop_outdated(self, entries):
        for entry in entries:
            entry.busy = False
            if self._on_abort:
                self._on_abort(entry)
            if self._on_outdated:
                self._on_outdated(entry)

    def _can_start(self, disk, entries):
        spinning = any(self._mounts.disk_to_spare(entry.real)[1] for entry in entries)
        if not spinning and (len(disk.jobs) >= MAX_JOBS or any(job.spinning for job in disk.jobs)):
            return None
        # Multi-worker jobs cannot be safely paused by SIGSTOP on the leader PID alone.
        if spinning and any(not job.spinning for job in disk.jobs):
            return None
        return spinning

    def _start(self, disk):
        """Start what is waiting, if it may run now.

        On a spinning disk only the latest job runs and the others are paused: moving
        between two places is slower than doing them in turn."""
        while True:
            if self._outdated:
                entries = list(disk.waiting.values())
                disk.waiting.clear()
                self._drop_outdated(entries)
                return
            entries = []
            moved = False
            for entry in list(disk.waiting.values()):
                if len(entries) == MAX_BATCH:
                    break
                if not self._wanted(entry):
                    del disk.waiting[entry.path]
                    self._interrupt(entry)
                    continue
                target, _ = self._mounts.disk_to_spare(entry.real)
                if target != disk.name:
                    del disk.waiting[entry.path]
                    self._disks.setdefault(target, Disk(target)).waiting[entry.path] = entry
                    moved = True
                    continue
                entries.append(entry)
            if moved and not self._starting:
                self._starting = True
                GLib.timeout_add(START_DELAY, self._start_all)
            if not entries:
                return
            while (len(entries) > 1
                   and sum(len(os.fsencode(entry.real)) for entry in entries) > MAX_BATCH_BYTES):
                entries = entries[:len(entries) // 2]
            if self._can_start(disk, entries) is None:
                return
            entries, include, duplicates = self._fit_together(entries)
            skip = set()
            for entry in entries:
                skip.update(self._mounts.others_inside(entry.real))
                skip.update(self._mounts.self_mounts_inside(entry.real))
            while (len(entries) > 1 and sum(len(os.fsencode(p)) for p in (
                    *skip, *include, *duplicates, *(entry.real for entry in entries))) > MAX_BATCH_BYTES):
                entries = entries[:len(entries) // 2]
                entries, include, duplicates = self._fit_together(entries)
                skip = set()
                for entry in entries:
                    skip.update(self._mounts.others_inside(entry.real))
                    skip.update(self._mounts.self_mounts_inside(entry.real))
            spinning = self._can_start(disk, entries)
            if spinning is None:
                return
            for entry in entries:
                del disk.waiting[entry.path]
                entry.measured_at = time.monotonic_ns()
                entry.mounts = self._mounts.around(entry.real)
                entry.partial_mount = self._mounts.has_unmeasured_inside(entry.real)

            watching = [index for index, entry in enumerate(entries) if not entry.all_watched]
            stable = all(self._mounts.has_stable_inodes(entry.real) for entry in entries)

            def on_result(job, index, entry, result):
                state = ((job.watches[index], job.watch_ok[index])
                         if index in job.watching else None)
                stale = entry.generation != job.generations[index]
                if result:
                    self._finish(entry, *result, watch_state=state, stale=stale)
                else:   # it is gone
                    self._finish(entry, None, watch_state=state, stale=stale)

            def on_end(job):
                disk.jobs.remove(job)
                if disk.jobs and disk.jobs[-1].paused:
                    disk.jobs[-1].resume()
                self._ended(job)
                self._start(disk)

            command = [*self._command, __version__,
                       str(self.max_directories), "1" if spinning else str(WORKERS),
                       str(len(skip)), str(len(include)), str(len(duplicates)), str(len(watching)),
                       "1" if stable else "0",
                       *skip, *include, *duplicates, *map(str, watching),
                       *(entry.real for entry in entries)]
            try:
                job = Job(command, entries, self._on_watch, on_result, on_end,
                          watching=watching, spinning=spinning)
            except GLib.Error as error:
                print(f"folder_size: cannot measure: {error.message}")
                for entry in entries:
                    entry.busy = False
                    if self._on_abort:
                        self._on_abort(entry)
                    self._fail(entry)
                continue
            if spinning and disk.jobs:
                disk.jobs[-1].pause()
            disk.jobs.append(job)
            self._keep_looking()
            if spinning:
                return

    def _fit_together(self, entries):
        """(those of entries that one helper can measure, disks to include, duplicate disks).

        It enters those disks for all of its folders. But if one is mounted twice inside a
        folder, only the first counts there, while a folder around just the second needs that
        one. They can't be measured together, so the outer one waits: it can take far longer."""
        chosen, include, exclude, duplicates = [], set(), set(), set()
        for entry in sorted(entries, key=lambda entry: len(entry.real), reverse=True):
            disks = set(self._mounts.disks_inside(entry.real))
            dups = set(self._mounts.duplicate_disks_inside(entry.real))
            others = {point for point, *_ in self._mounts.around(entry.real)[1]} - disks
            if not (disks & exclude or others & include):
                chosen.append(entry)
                include |= disks
                exclude |= others
                duplicates |= dups
        return chosen, include, duplicates

    def _ended(self, job):
        if job.exit_status == VERSION_MISMATCH:
            self._outdated = True
            self._interrupted.clear()
            self._drop_outdated(job.entries.values())
            for disk in self._disks.values():
                entries = list(disk.waiting.values())
                disk.waiting.clear()
                self._drop_outdated(entries)
            return
        for index, entry in list(job.entries.items()):
            entry.busy = False
            if self._on_abort:
                self._on_abort(entry)
            if not job.stopped:
                if entry.generation != job.generations[index]:
                    self._finish(entry, None, stale=True)
                else:
                    self._fail(entry)
                continue
            entry.next_scan = 0
            if self._wanted(entry):   # opened again meanwhile
                self.add(entry)
            else:
                self._interrupt(entry)

    def _fail(self, entry):
        """That says nothing about the folder, so keep its size, but not as up to date."""
        entry.all_watched = False
        took = max(0, time.monotonic_ns() - entry.measured_at) // 10 ** 6
        self._finish(entry, *entry.total or (None, False), took)

    def _finish(self, entry, size, partial=False, milliseconds=0, complete=False,
                directories=0, watch_state=None, stale=False):
        entry.busy = False
        if stale:
            entry.next_scan = 0
            self._on_result(entry, 0, False, watch_state, True)
            return
        took = milliseconds / 1000
        entry.next_scan = time.monotonic() + max(
            MIN_INTERVAL, min(took * COST_FACTOR, MAX_INTERVAL), took * LEAST_FACTOR,
            min(took * SPINNING_FACTOR, SPINNING_MAX_INTERVAL)
            if self._mounts.disk_to_spare(entry.real)[1] else 0)
        if size is None:
            entry.total = None
        else:
            entry.total = (size, partial or entry.partial_mount)
        self._on_result(entry, directories, complete, watch_state)


class ColumnVisibility:
    """Whether the column is showing, so that nothing is measured for nobody."""

    KEY = "metadata::nautilus-list-view-visible-columns"
    TTL = 1
    OTHER_HOLDERS = 2   # of the column, besides list views: this and Nautilus's list of columns

    def __init__(self, mounts, on_change):
        self.column = Nautilus.Column(
            name=COLUMN, attribute=ATTRIBUTE, label="Total Size", xalign=1.0,
            description="Size including everything inside folders")
        self._mounts = mounts
        self._viewer = self._settings("org.gnome.nautilus.preferences", "default-folder-viewer")
        self._columns = self._settings("org.gnome.nautilus.list-view", "default-visible-columns")
        self._custom = {}      # folder: (when read, columns)
        self._on_change = on_change
        if self._viewer and self._columns:
            self._viewer.connect("changed::default-folder-viewer", self._changed)
            self._columns.connect("changed::default-visible-columns", self._changed)

    @staticmethod
    def _settings(schema_id, key):
        source = Gio.SettingsSchemaSource.get_default()
        schema = source.lookup(schema_id, True) if source else None
        if schema is None or not schema.has_key(key):
            return None
        return Gio.Settings.new(schema_id)

    def _changed(self, *_args):
        self._custom.clear()
        # Let Nautilus finish handling the same change first.
        GLib.idle_add(self._on_change)

    def _has_list(self):
        """Whether any window may have a list view.

        The setting is only what was chosen last, in any window: the others keep the view
        they have. But each list view holds the column for as long as it exists."""
        return (self._viewer.get_string("default-folder-viewer") == "list-view"
                or getattr(self.column, "__grefcount__", 0) > self.OTHER_HOLDERS)

    def showing_in(self, folder):
        if not (self._viewer and self._columns and self._has_list()):
            return False
        columns = (self._custom_columns(folder)
                   or self._columns.get_strv("default-visible-columns"))
        return COLUMN.lower() in (name.lower() for name in columns)

    def _custom_columns(self, folder):
        now = time.monotonic()
        read_at, columns = self._custom.get(folder, (None, None))
        if read_at is not None and now - read_at <= self.TTL:
            return columns
        if not self._mounts.is_local(self._mounts.real(folder)):   # it may never answer
            return None
        try:
            return self._store(folder, Gio.File.new_for_path(folder).query_info(
                self.KEY, Gio.FileQueryInfoFlags.NONE, None))
        except GLib.Error:
            return self._store(folder, None)

    def _store(self, folder, info):
        columns = info.get_attribute_stringv(self.KEY) if info else None
        if folder in self._custom:
            del self._custom[folder]
        while len(self._custom) >= 100:
            del self._custom[next(iter(self._custom))]
        self._custom[folder] = (time.monotonic(), columns)
        return columns


class FolderSizeNautilusExtension(GObject.GObject, Nautilus.ColumnProvider,
                                  Nautilus.InfoProvider, Nautilus.MenuProvider):
    def __init__(self):
        super().__init__()
        self._entries = {}
        self._folder = None
        self._prune_at = MAX_ENTRIES
        self._last_result = float("-inf")
        self._looks = 0   # still to come, for renamed files
        self._saved = SavedSizes()
        self._mounts = Mounts()
        self._mounts.on_change = self._mounts_changed
        self._scanner = Scanner(self._mounts, self._visible, self._request,
                                self._show_result, on_watch=self._watch_level,
                                on_outdated=self._show_outdated,
                                on_abort=self._unwatch,
                                on_reap=lambda: self._reap_watches(skip_busy=True))
        self._watches = Watches(self._changed)
        self._scanner.max_directories = self._watches.limit // FOLDER_SHARE
        self._visibility = ColumnVisibility(self._mounts, self._refresh_all)

    # Called by Nautilus

    def get_columns(self):
        return [self._visibility.column]   # always the same, so that its holders can be counted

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
        location = folder and folder.get_location()
        path = location and location.get_path()
        if path != self._folder:
            self._folder = path
            self._reap_watches()
            self._refresh_folder()
        elif time.monotonic() - self._last_result > ECHO_TIME:
            self._refresh_folder()
        return []

    # Internal

    def _abandon(self, path, file):
        entry = self._entries.get(path)
        if entry is not None:
            entry.generation += 1
            entry.identity = None
            entry.total = entry.text = None
            entry.left_alone = True
            entry.drop_file(file)
            self._unwatch(entry)

    def _text_for(self, file):
        path = file.get_location().get_path()
        if not path or file.get_uri_scheme() != "file":
            return self._text_of_nautilus(file)
        real = self._mounts.locate(path)
        if ((path in self._entries or self._mounts.is_mounted(real))
                and not self._mounts.is_measured(real)):
            # To notice when what is mounted there goes away
            if path not in self._entries:
                self._prune()
            entry = self._entries.setdefault(path, Entry(path, self._saved.get(path)))
            if not entry.left_alone:
                entry.generation += 1
                self._unwatch(entry)
            entry.real, entry.mounts, entry.left_alone = real, self._mounts.around(real), True
            entry.add_file(file)
        if not self._mounts.is_local(real):
            return self._text_of_nautilus(file)
        try:
            info = os.lstat(real)
        except OSError:
            self._abandon(path, file)
            return UNKNOWN
        if S_IFMT(info.st_mode) == S_IFREG:
            self._abandon(path, file)
            return format_total(info.st_size)
        # Links and devices take no space of their own.
        if S_IFMT(info.st_mode) != S_IFDIR or not self._mounts.is_measured(real):
            if self._mounts.is_measured(real):
                self._abandon(path, file)
            return self._text_of_nautilus(file)
        identity = info.st_dev, info.st_ino

        entry = self._entries.get(path)
        if entry is None:
            self._prune()
            entry = self._entries[path] = Entry(path, self._saved.get(path))
        if (entry.real, entry.identity) != (real, identity):
            if entry.identity:   # another folder has taken its place
                self._look_for_renamed()
                entry.total = entry.text = None
            entry.generation += 1
            self._unwatch(entry)
            entry.real, entry.identity = real, identity
            entry.next_scan = 0
        entry.left_alone = False
        if not entry.rest_checked:
            entry.rest_checked = True
            self._go_on_resting(entry)
        if entry.mounts is None and not entry.busy:
            entry.mounts = self._mounts.around(entry.real)
        if (entry.total and not entry.total[1]
                and self._mounts.has_unmeasured_inside(entry.real)):
            entry.total = (entry.total[0], True)
            entry.text = format_total(*entry.total)
            entry.next_scan = 0
            for other in entry.files():
                if other is not file and other.get_string_attribute(ATTRIBUTE) != entry.text:
                    other.add_string_attribute(ATTRIBUTE, entry.text)
                    self._last_result = time.monotonic()
        entry.add_file(file)
        self._request(entry, changed=True)
        return entry.text or PENDING

    @staticmethod
    def _text_of_nautilus(file):
        """What its own Size column shows, for all that isn't measured here: the size of a file,
        and how many items are in a folder. Nautilus has that ready, or says "—" if it doesn't
        count them, as on network drives. It calls extensions after counting."""
        text = file.get_string_attribute("size")
        # The longest number in "1.2 kB (1,234 bytes)" or "12 items", however it is written
        numbers = re.findall(r"\d(?:[^\w()]{0,2}\d)*", file.get_string_attribute("size_detail") or "")
        digits = max((re.sub(r"\D", "", number) for number in numbers), key=len, default="")
        return sort_key(min(int(digits), 2 ** 64 - 1)) + text if text and digits else NOT_MEASURED

    def _in_folder(self, entry):
        """In the open folder, or in one expanded inside it."""
        return self._folder and (entry.parent == self._folder or entry.parent.startswith(
            self._folder.rstrip("/") + "/"))

    def _is_open(self, entry):
        """The open folder, or one above it."""
        return bool(self._folder) and f"{self._folder}/".startswith(entry.path.rstrip("/") + "/")

    def _showing(self, entry):
        # Nautilus keeps the open folder itself and those above it, but doesn't show them,
        # unless another window does. Then it also keeps what is beside them.
        if self._is_open(entry) and not any(
                other.parent == entry.parent and other is not entry and other.files()
                for other in self._entries.values()):
            return False
        return self._visible(entry)

    def _visible(self, entry):
        """The same, but True if it may only be the open folder or one above it. That is no
        reason to throw away what has been measured so far."""
        if self._in_folder(entry):
            entry.shown_in = None if entry.parent == self._folder else self._folder
        elif self._is_open(entry):
            beside = [other for other in self._entries.values()
                      if other.parent == entry.parent and other is not entry]
            if not any(other.files() for other in beside) and any(map(self._is_there, beside)):
                return False   # Nautilus let go of those, so no window shows them or this
        return (self._visibility.showing_in(entry.parent)
                or bool(entry.shown_in) and self._visibility.showing_in(entry.shown_in))

    def _request(self, entry, changed=False):
        if not self._showing(entry):
            self._unwatch(entry)
            return False
        if entry.busy:
            entry.changed = entry.changed or changed
            return
        real = self._mounts.locate(entry.path)
        if real != entry.real:   # a link leads elsewhere now
            entry.generation += 1
            entry.total = entry.text = None
            self._unwatch(entry)
            entry.real, entry.identity = real, None
            entry.next_scan = 0
        now = time.monotonic()
        if entry.next_scan <= now:
            if not self._mounts.is_measured(real):   # or something else was mounted there
                self._unwatch(entry)
                if not entry.left_alone:
                    entry.generation += 1
                    entry.left_alone = True
                    for file in entry.files():
                        file.invalidate_extension_info()   # Nautilus will ask again
                return
            if entry.identity is None:
                try:
                    info = os.lstat(real)
                except OSError:
                    pass
                else:
                    if S_IFMT(info.st_mode) != S_IFDIR:
                        if not entry.left_alone:
                            entry.generation += 1
                            entry.left_alone = True
                            for file in entry.files():
                                file.invalidate_extension_info()
                        return
                    entry.identity = (info.st_dev, info.st_ino)
            entry.changed = entry.left_alone = False
            self._scanner.add(entry)
        elif not entry.timer:
            self._wait(entry, entry.next_scan - now)

    def _wait(self, entry, seconds):
        # Those that end at about the same time do so together, to be measured in one go.
        seconds = max(0, min(seconds, LONGEST_REST))
        end = math.ceil((time.monotonic() + seconds) / TOGETHER) * TOGETHER
        wait = max(0, min(int((end - time.monotonic()) * 1000) + 1, LONGEST_REST * 1000))
        entry.timer = GLib.timeout_add(wait, self._retry, entry)

    def _retry(self, entry):
        entry.timer = 0
        self._follow_renamed(entry)
        if entry.files() and not entry.covered:   # it may have been measured meanwhile
            self._request(entry)
        return GLib.SOURCE_REMOVE

    def _watch_level(self, job, request):
        """Watch each level before the helper reads it, so nothing changes in between."""
        replies = bytearray()
        for index, raw_paths in request:
            entry = job.entries.get(index)
            if (entry is None or index not in job.watching or entry.left_alone
                    or not self._showing(entry)
                    or entry.mounts != self._mounts.around(entry.real)):
                if entry is not None and index in job.watching:
                    job.watch_ok[index] = False
                replies.append(0)
                continue
            paths = [os.fsdecode(raw) for raw in raw_paths]
            # Saving sizes changes the folder they are in. If that led to another measurement,
            # and that to saving, it would never end. So a click is needed there.
            others = [path for path in paths if path not in self._saved.folder]
            if len(others) != len(paths):
                job.watch_ok[index] = False
            first_level = index in job.first_level
            job.first_level.discard(index)
            ok = self._watches.watch_more(
                entry, others, job.watches[index], self._scanner.max_directories)
            if first_level and not self._is_there(entry):
                self._look_for_renamed()
                ok = False
                self._watches.keep(entry, set())
                job.watches[index].clear()
                real = self._mounts.locate(entry.path)
                entry.generation += 1
                if not self._mounts.is_measured(real):
                    entry.identity = None
                    entry.total = entry.text = None
                    entry.left_alone = True
                    for file in entry.files():
                        file.invalidate_extension_info()
                else:
                    try:
                        info = os.lstat(real)
                    except OSError:
                        info = None
                    if info is not None and S_IFMT(info.st_mode) != S_IFDIR:
                        entry.identity = None
                        entry.total = entry.text = None
                        entry.left_alone = True
                        for file in entry.files():
                            file.invalidate_extension_info()
                    else:
                        if real == entry.real:
                            entry.identity = (info.st_dev, info.st_ino) if info else None
                        entry.total = entry.text = None
                        entry.next_scan = 0
                        entry.changed = True
            job.watch_ok[index] &= ok
            replies.append(1 if job.watch_ok[index] else 0)
        return bytes(replies)

    def _show_outdated(self, entry):
        """After an update until Nautilus restarts: keep old sizes, show ? for new ones."""
        if entry.total is None and not entry.left_alone:
            entry.text = UNKNOWN
            for file in entry.files():
                if file.get_string_attribute(ATTRIBUTE) != UNKNOWN:
                    file.add_string_attribute(ATTRIBUTE, UNKNOWN)
                    self._last_result = time.monotonic()

    def _show_result(self, entry, directories, complete, watch_state=None, stale=False):
        if entry.left_alone:   # something was mounted there meanwhile
            entry.changed = False
            return
        mounts_changed = entry.mounts != self._mounts.around(entry.real)
        if stale or mounts_changed:
            entry.next_scan = 0
            self._unwatch(entry)
            if (mounts_changed and entry.total and not entry.total[1]
                    and self._mounts.has_unmeasured_inside(entry.real)):
                entry.total = (entry.total[0], True)
                entry.text = format_total(*entry.total)
                for file in entry.files():
                    if file.get_string_attribute(ATTRIBUTE) != entry.text:
                        file.add_string_attribute(ATTRIBUTE, entry.text)
                        self._last_result = time.monotonic()
            self._follow_renamed(entry)
            if not entry.files():
                self._maybe_renamed(entry)
                self._scanner.drop_unused()
                return
            entry.changed = False
            self._request(entry, changed=True)
            return
        rest = self._rest_to_save(entry)
        self._saved.set(entry.path, entry.total, rest,
                        bool(rest) and entry.next_scan - time.monotonic() > SAVE_INTERVAL)
        if watch_state is not None:
            kept, watch_ok = watch_state
            still_live = self._watches.keep(entry, kept)
            entry.all_watched = (watch_ok and still_live and complete and not entry.changed
                                 and bool(entry.total) and bool(directories))
            entry.directories = directories
        elif not complete or directories != entry.directories:
            entry.all_watched = False
        entry.covered = entry.all_watched and not entry.changed and bool(entry.total)
        entry.text = format_total(*entry.total) if entry.total else UNKNOWN
        self._follow_renamed(entry)
        if not entry.total:   # perhaps because of that
            self._look_for_renamed()
        files = entry.files()
        if not files:
            self._maybe_renamed(entry)
            self._unwatch(entry)
            self._scanner.drop_unused()
            return
        for file in files:
            if file.get_string_attribute(ATTRIBUTE) != entry.text:
                file.add_string_attribute(ATTRIBUTE, entry.text)
                self._last_result = time.monotonic()
        if not self._showing(entry):
            self._unwatch(entry)
        if entry.changed:
            entry.changed = False
            self._request(entry, changed=True)

    def _rest_to_save(self, entry):
        """What _go_on_resting needs to know, or () if that isn't worth it."""
        seconds = entry.next_scan - time.monotonic()
        if (not (entry.total and entry.identity) or seconds <= MIN_INTERVAL
                or not self._mounts.disk_to_spare(entry.real)[1]):
            return ()
        plugged_in = self._mounts.plugged_in(entry.real)
        return (self._since_boot() + seconds, self._which(entry, plugged_in)) if plugged_in else ()

    def _go_on_resting(self, entry):
        """As it did when Nautilus ended, if this is still the same folder, and its disk has
        been here all the time: another computer may have changed what is on it."""
        until, which = self._saved.rest(entry.path) or (0, "")
        seconds = until - self._since_boot()
        if (0 < seconds < LONGEST_REST and entry.identity
                and which == self._which(entry, self._mounts.plugged_in(entry.real))):
            entry.next_scan = time.monotonic() + seconds

    @staticmethod
    def _since_boot():
        return time.clock_gettime(time.CLOCK_BOOTTIME)   # nobody sets this one

    def _which(self, entry, plugged_in):
        own, inside = self._mounts.around(entry.real)
        summary = [
            row if row[1] in DISK_FS else (
                row[0], row[1],
                row[2][1] if isinstance(row[2], tuple) and len(row[2]) > 1 else row[2],
                row[4])
            for row in sorted(inside)]
        digest = hashlib.sha256(
            repr((own, summary)).encode("utf-8", "surrogateescape")).hexdigest()[:16]
        return " ".join(map(str, (REST_FORMAT, plugged_in, *entry.identity, digest)))

    def _mounts_changed(self):
        for entry in list(self._entries.values()):
            mounts = self._mounts.around(entry.real)
            if entry.mounts not in (None, mounts):
                entry.mounts = None if entry.busy else mounts   # for _show_result
                entry.generation += 1
                entry.next_scan = 0
                self._unwatch(entry)
                if not self._showing(entry):
                    if entry.total and not entry.total[1]:
                        entry.total = entry.text = None
                    continue
                if (entry.total and not entry.total[1] and not entry.left_alone
                        and self._mounts.has_unmeasured_inside(entry.real)):
                    entry.total = (entry.total[0], True)
                    entry.text = format_total(*entry.total)
                for file in entry.files():
                    file.invalidate_extension_info()   # Nautilus will ask again

    def _changed(self, entry, directories_changed):
        if directories_changed:
            entry.all_watched = False   # so the new ones get watched too
        if directories_changed and not self._is_there(entry):
            self._look_for_renamed()
            entry.generation += 1
            entry.identity = None
            entry.total = entry.text = None
            entry.next_scan = 0
            self._unwatch(entry)
        if not entry.files():
            self._maybe_renamed(entry)
            self._unwatch(entry)
            return
        entry.covered = False
        self._request(entry, changed=True)

    def _unwatch(self, entry):
        self._watches.watch(entry, [])
        entry.all_watched = entry.covered = False
        if entry.busy:
            entry.changed = True
        if entry.timer and not entry.files() and not entry.renamed_files():
            GLib.source_remove(entry.timer)
            entry.timer = 0

    def _reap_watches(self, skip_busy=False):
        for entry in self._entries.values():
            if entry.watches and not entry.files() and not (skip_busy and entry.busy):
                if entry.renamed_files():
                    self._maybe_renamed(entry)
                self._unwatch(entry)

    def _follow_renamed(self, entry):
        """Nautilus 50 doesn't call update_file_info for a file that was renamed."""
        for file in entry.renamed_files():
            now = self._entries.get(file.get_location().get_path())
            if now and file in now.files():   # an older Nautilus, which did tell
                entry.drop_file(file)
                continue
            text = self._text_for(file)
            if text == UNKNOWN:   # renamed again, and Nautilus is yet to find out
                continue
            entry.drop_file(file)
            current = file.get_string_attribute(ATTRIBUTE)
            has_size = bool(current) and not entry.left_alone and current[0] in _DIGITS
            if text != PENDING or not has_size:   # else the old size will do for now
                file.add_string_attribute(ATTRIBUTE, text)

    def _follow_all_renamed(self):
        for entry in list(self._entries.values()):
            self._follow_renamed(entry)

    def _maybe_renamed(self, entry):
        """It has no files, perhaps because it was renamed, and others with it."""
        self._look_for_renamed()
        if entry.renamed_files() and not entry.timer:   # it may get its old name back
            self._wait(entry, MIN_INTERVAL)

    def _is_there(self, entry):
        """Whether the same local folder still has this path."""
        if (self._mounts.locate(entry.path) != entry.real   # it may lead to a share now
                or not self._mounts.is_local(entry.real)):
            return False
        try:
            info = os.lstat(entry.real)
        except OSError:
            return False
        return S_IFMT(info.st_mode) == S_IFDIR and (info.st_dev, info.st_ino) == entry.identity

    def _look_for_renamed(self):
        """Do that for all folders in a while, as Nautilus may find out later than this."""
        if not self._looks:
            GLib.timeout_add(WATCH_PAUSE, self._look)
        self._looks = RENAME_LOOKS

    def _look(self):
        self._follow_all_renamed()
        self._looks -= 1
        return self._looks > 0

    def _refresh_folder(self):
        self._refresh(self._in_folder)

    def _refresh_all(self):
        """The column may have come into view or been hidden in other windows too."""
        for entry in list(self._entries.values()):
            if entry.watches and not self._showing(entry):
                self._unwatch(entry)
        self._refresh(lambda _entry: True)
        return GLib.SOURCE_REMOVE

    def _refresh(self, chosen):
        self._follow_all_renamed()
        self._scanner.drop_unused()
        hidden = set()
        for entry in list(self._entries.values()):
            if chosen(entry) and not entry.covered and entry.files():
                if not entry.shown_in and entry.parent in hidden:
                    self._unwatch(entry)
                elif (self._request(entry) is False
                      and not entry.shown_in and not self._is_open(entry)):
                    hidden.add(entry.parent)

    def _prune(self):
        if len(self._entries) < self._prune_at:
            return
        for path, entry in list(self._entries.items()):
            if not (entry.timer or entry.busy or entry.files() or entry.renamed_files()):
                self._unwatch(entry)
                del self._entries[path]
        # If most are in use, looking at all of them again for each new one is slow.
        self._prune_at = max(MAX_ENTRIES, 2 * len(self._entries))
