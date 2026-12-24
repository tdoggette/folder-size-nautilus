"""peak.py PID SECONDS: the most memory, in MB, that a process and all those that it
started had at once."""

import glob
import sys
import time


def memory(pid):
    """Its proportional share, including all it started."""
    total = 0
    try:
        with open(f"/proc/{pid}/smaps_rollup", encoding="ascii") as file:
            total = next(int(line.split()[1]) for line in file if line.startswith("Pss:")) / 1024
        for path in glob.glob(f"/proc/{pid}/task/*/children"):
            with open(path, encoding="ascii") as file:
                total += sum(map(memory, file.read().split()))
    except (OSError, StopIteration):
        pass   # it has just ended
    return total


end = time.monotonic() + float(sys.argv[2])
peak = 0
while time.monotonic() < end:
    peak = max(peak, memory(sys.argv[1]))
    time.sleep(0.01)
print(f"{peak:.1f}")
