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
NEVER = float("inf")


def read(path):
    """{(disk, set, kind, name, product): [values]}"""
    values = defaultdict(list)
    with open(path, encoding="utf-8") as file:
        for line in file:
            match = re.match(r"(\S+) (ssd|hdd) (\w+) (\w+) (.*)", line)
            if not match or line.startswith("#"):
                continue
            product, disk, name, kind, rest = match.groups()
            if rest.startswith("{"):
                data = json.loads(rest)
                found = {**data["t"], "gap": data["gap"]}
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
    """(disk, what, format, measurement, added): the 40 rows. Added to what Nautilus
    needs without an extension: True, or the measurement of that if it is another."""

    def alone(form, *key):
        found = values.get((*key, NONE))
        return f" (alone: {form(statistics.median(found))})" if found else ""

    small = "2,000 small folders"
    for disk in ("ssd", "hdd"):
        for what, key in (
                ("Home folder: first size", ("home", "full", "first")),
                ("Home folder: half the sizes", ("home", "full", "half")),
                ("Home folder: all sizes", ("home", "full", "all")),
                ("Home folder: all, after restarting Nautilus", ("home", "again", "all")),
                (f"{small}: all sizes", ("many", "full", "all")),
                (f"{small}: all, after restarting Nautilus", ("many", "again", "all")),
                ("8 folders of 25,000 files: all sizes", ("large", "full", "all")),
                ("Home folder: longest freeze", ("home", "full", "gap")),
                (f"{small}: longest freeze", ("many", "full", "gap"))):
            if key[2] == "gap":
                what += alone(seconds, disk, *key)
            yield disk, what, seconds, (disk, *key), None
        key = (disk, "home", "busy", "other")
        yield (disk, "Another program's reads per second meanwhile" + alone(number, *key),
               number, key, None)
        for name, what in (("home", "Home folder"), ("many", small)):
            yield (disk, f"{what}: processor time added", processor,
                   (disk, name, "cost", "cpu"), True)
        yield (disk, "Disk reads in the 6 s after leaving the home folder", number,
               (disk, "home", "leave", "after"), None)
        yield (disk, "Disk reads added with the column hidden", number,
               (disk, "home", "hidden", "reads"), (disk, "home", "cost", "reads"))
    megabytes = "{:.0f} MB".format
    for what, form, key, added in (
            ("5,000 plain files: processor time added", processor,
             ("files", "cost", "cpu"), True),
            (f"{small}, column hidden: processor time added", processor,
             ("many", "hidden", "cpu"), ("ssd", "many", "cost", "cpu")),
            ("A file inside changing 10 times a second for 20 s: processor time added",
             processor, ("live", "live", "busycpu"), True),
            ("Idle for 15 s: processor time added", processor,
             ("live", "live", "idlecpu"), True),
            ("Home folder: memory added", lambda kb: megabytes(kb / 1024),
             ("home", "cost", "mem"), True),
            (f"{small}: memory added", lambda kb: megabytes(kb / 1024),
             ("many", "cost", "mem"), True),
            ("Helper processes: most memory at once", megabytes,
             ("many", "helpers", "peak"), None),
            ("Time for a change 1 level down to show", seconds,
             ("live", "live", "shallow delay"), None),
            ("Time for a change 12 levels down to show", seconds,
             ("live", "live", "deep delay"), None),
            ("Home folder: directories watched", number, ("home", "cost", "watches"), True),
            (f"{small}: saved sizes on disk", lambda size: f"{size / 1000:.0f} kB",
             ("many", "cost", "cache"), None),
            ("Nautilus start-up time added", seconds, ("x", "start", "t"), True)):
        yield "any", what, form, ("ssd", *key), added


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
            cells.append(form(max(0, value - median(base, NONE)) if base else value))
        disk = "Any" if disk == "any" else disk.upper()
        print(f"| {index} | {disk} | {what} |", " | ".join(cells), "|")


def details(values):
    for key in sorted(values):
        found = values[key]
        print(*key, f"| {statistics.median(found):g} [{min(found):g} to {max(found):g}]")


def sizes(truth_file, name, texts_file):
    """Shown sizes have two digits or more, so allow for the rounding of those."""
    with open(truth_file, encoding="utf-8") as file:
        truth = json.load(file)[name]
    with open(texts_file, encoding="utf-8") as file:
        texts = json.load(file)
    units = {"bytes": 1, "byte": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9}
    right = 0
    for path, text in texts.items():
        shown, unit = re.match(r"([\d.,]+)\W*(\w+)", text).groups()
        off = abs(float(shown) * units[unit] - truth[path.rpartition("/")[2]])
        right += off <= max(units[unit] * 0.051, 1)
    print(f"right={right} wrong={len(texts) - right}")


if __name__ == "__main__":
    if sys.argv[1] == "--sizes":
        sizes(*sys.argv[2:])
    elif sys.argv[1] == "--details":
        details(read(sys.argv[2]))
    else:
        table(read(sys.argv[1]))
