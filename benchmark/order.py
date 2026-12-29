"""Does the order of reading matter? order.py ORDER FOLDER, on a cold disk.

listed      folder by folder, as directories list things (like GIO and du)
directory   folder by folder, each one sorted by inode number
level       everything at the same depth together, sorted by inode number"""

import os
import sys
import time

order, root = sys.argv[1:]
begin, size, count = time.monotonic(), 0, 0
todo = [(0, root)]
while todo:
    if order == "level":
        now, todo = sorted(todo), []
    else:
        now = [todo.pop()]
    for _, path in now:
        with os.scandir(path) as entries:
            entries = list(entries)
        if order != "listed":
            entries.sort(key=os.DirEntry.inode)
        inside = []
        for entry in entries:
            info = os.lstat(entry.path)
            count += 1
            if entry.is_dir(follow_symlinks=False):
                inside.append((info.st_ino, entry.path))
            else:
                size += info.st_size
        todo += inside if order == "level" else inside[::-1]
print(f"{order}: {time.monotonic() - begin:.1f} s, {count} things, {size} bytes")
