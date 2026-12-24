"""peak.py PID SECONDS: the most memory, in MB, that its child processes had at once."""

import glob
import sys
import time


def memory(pid):
    try:
        with open(f"/proc/{pid}/smaps_rollup", encoding="ascii") as file:
            return next(int(line.split()[1]) for line in file if line.startswith("Pss:")) / 1024
    except (OSError, StopIteration):
        return 0


end = time.monotonic() + float(sys.argv[2])
peak = 0
while time.monotonic() < end:
    children = []
    for path in glob.glob(f"/proc/{sys.argv[1]}/task/*/children"):
        with open(path, encoding="ascii") as file:
            children += file.read().split()
    peak = max(peak, sum(map(memory, children)))
    time.sleep(0.01)
print(f"{peak:.1f}")
