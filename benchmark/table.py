"""Turns results.txt into the README's table.

table.py RESULTS             the table of medians
table.py --details RESULTS   every measurement: median, lowest and highest
table.py --sizes TRUTH SET TEXTS   how many sizes shown agree with du (for bench.sh)
"""

import json
import re
import statistics
import sys
from collections import defaultdict

NONE = "none"
NEVER = UNFINISHED = float("inf")


def read(path):
    """{(disk, set, kind, name, product): [values]}"""
    values = defaultdict(list)
    with open(path, encoding="utf-8") as file:
        for line in file:
            match = re.match(r"(\S+) (ssd|hdd) (\w+) (\w+) (.*)", line)
            if not match or line.startswith("#"):
                continue
            product, disk, name, kind, rest = match.groups()
            if rest.startswith("{") or not rest:   # nothing: Nautilus was stuck
                # What a run didn't get to counts as longer than all others.
                data = json.loads(rest or '{"t": {}, "gap": Infinity}')
                found = {"first": UNFINISHED, "all": UNFINISHED, **data["t"], "gap": data["gap"]}
                found.pop("v", None)
            else:
                where = re.match(r"(shallow|deep) ", rest)
                prefix = where[1] + " " if where else ""
                found = {prefix + key: NEVER if value == "never" else float(value)
                         for key, value in re.findall(r"(\w+)=([\d.]+|never)", rest)}
            for key, value in found.items():
                values[disk, name, kind, key, product].append(value)
    return values


def seconds(value):
    return "never" if value == NEVER else f"{value:.2f} s" if value < 10 else f"{value:.1f} s"


def processor(value):
    return f"{value / 100:.2f} s"


def number(value):
    return f"{value:,.0f}"


def rows(values):
    """(disk, what, format, measurement, added): the 30 rows. What a user waits for comes
    first, for every kind of folder on both disks, then what it costs. Added to what
    Nautilus needs without an extension: True, or the measurement of that if it is
    another."""

    def alone(form, *key):
        found = values.get((*key, NONE))
        return f" (alone: {form(statistics.median(found))})" if found else ""

    folders = (("home", "Home folder"), ("many", "2,000 small folders"),
               ("large", "8 folders of 25,000 files"))
    for disk in ("ssd", "hdd"):
        for name, folder in folders:
            yield disk, f"{folder}: first size", seconds, (disk, name, "full", "first"), None
            yield disk, f"{folder}: all sizes", seconds, (disk, name, "full", "all"), None
    for name, folder in folders:
        yield ("ssd", f"{folder}: all, after restarting Nautilus", seconds,
               ("ssd", name, "again", "all"), None)
    yield ("ssd", "Home folder: all sizes while every processor core is busy", seconds,
           ("ssd", "home", "loaded", "all"), None)
    for name, folder in folders:
        key = ("ssd", name, "full", "gap")
        yield "ssd", f"{folder}: longest freeze" + alone(seconds, *key), seconds, key, None
    yield ("ssd", "Time for a change 1 level down to show", seconds,
           ("ssd", "live", "live", "shallow delay"), None)
    yield ("ssd", "Time for a change 12 levels down to show", seconds,
           ("ssd", "live", "live", "deep delay"), None)
    for disk in ("ssd", "hdd"):
        key = (disk, "home", "busy", "other")
        yield (disk, "Home folder: reads per second left for another program"
               + alone(number, *key), number, key, None)
    yield ("hdd", "Disk reads in the 6 s after leaving the home folder", number,
           ("hdd", "home", "leave", "after"), None)
    for name, folder in folders:
        yield ("ssd", f"{folder}: processor time added", processor,
               ("ssd", name, "cost", "cpu"), True)
    yield ("ssd", "2,000 small folders, column hidden: processor time added", processor,
           ("ssd", "many", "hidden", "cpu"), ("ssd", "many", "cost", "cpu"))
    yield ("ssd", "A file inside changing 10 times a second for 20 s: processor time added",
           processor, ("ssd", "live", "live", "busycpu"), True)
    yield ("ssd", "Home folder: most memory added, helper processes included",
           "{:.0f} MB".format, ("ssd", "home", "memory", "peak"), True)


def table(values):
    products = list(dict.fromkeys(key[-1] for key in values if key[-1] != NONE))

    def median(key, product):
        return statistics.median(values[(*key, product)])

    print("| | Disk | |", " | ".join(products), "|")
    print("|---|---|---|" + "---|" * len(products))
    for index, (disk, what, form, key, added) in enumerate(rows(values), 1):
        cells = []
        for product in products:
            base = (key if added is True else added)
            if (*key, product) not in values or base and (*base, NONE) not in values:
                cells.append("not measured")
                continue
            value = median(key, product)
            if value == UNFINISHED and key[1] != "live":
                cells.append("not finished")
                continue
            cells.append(form(max(0, value - median(base, NONE)) if base else value))
        print(f"| {index} | {disk.upper()} | {what} |", " | ".join(cells), "|")


def details(values):
    for key in sorted(values):
        found = values[key]
        print(*key, f"| {statistics.median(found):g} [{min(found):g} to {max(found):g}]")


def sizes(truth_file, name, texts_file, megabyte=1e6):
    """Shown sizes are rounded, or cut off, so allow for one more or less of the last digit.
    The truth is what make_disk.py wrote, or the output of du."""
    with open(truth_file, encoding="utf-8") as file:
        if truth_file.endswith(".json"):
            truth = json.load(file)[name]
        else:
            truth = {path.rpartition("/")[2]: int(size)
                     for size, path in (line.rstrip("\n").split("\t") for line in file)}
    with open(texts_file, encoding="utf-8") as file:
        texts = json.load(file)
    units = {"bytes": 1, "byte": 1, "B": 1, "kB": 1e3, "KB": 1e3, "MB": float(megabyte), "GB": 1e9,
             "KiB": 2 ** 10, "MiB": 2 ** 20, "GiB": 2 ** 30}
    right = 0
    for path, text in texts.items():
        size = re.search(r"([\d.,]+)\W*(\w+)", text)
        if not size:
            continue   # it says that it failed
        shown, unit = size.groups()
        off = abs(float(shown) * units[unit] - truth[path.rpartition("/")[2]])
        right += off <= units[unit] * 10.0 ** -len(shown.partition(".")[2]) * 1.01
    print(f"right={right} wrong={len(texts) - right}")


if __name__ == "__main__":
    if sys.argv[1] == "--sizes":
        sizes(*sys.argv[2:])
    elif sys.argv[1] == "--details":
        details(read(sys.argv[2]))
    else:
        table(read(sys.argv[1]))
