"""Can a thread that measures with GIO give way to other programs? priority.py idle|normal FOLDER
I/O priority belongs to a thread, and what GIO reads for it counts as that thread's."""

import ctypes
import os
import platform
import sys
import threading
import time

from gi.repository import Gio

IOPRIO_SET = {"x86_64": 251, "aarch64": 30, "riscv64": 30}[platform.machine()]
IDLE = 3 << 13


def measure():
    if sys.argv[1] == "idle":   # 1, 0: this thread
        assert ctypes.CDLL(None, use_errno=True).syscall(IOPRIO_SET, 1, 0, IDLE) == 0
    begin = time.monotonic()
    result = Gio.File.new_for_path(sys.argv[2]).measure_disk_usage(
        Gio.FileMeasureFlags.APPARENT_SIZE, None, None)
    print(f"{sys.argv[1]}: measured {result[1]} bytes in {time.monotonic() - begin:.1f} s", flush=True)


threading.Thread(target=measure, daemon=True).start()
time.sleep(float(os.environ.get("SECONDS_", "60")))
