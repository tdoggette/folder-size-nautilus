"""Fill the test disk: make_disk.py MOUNTPOINT TRUTH.json

home   a home folder: 22 visible folders, 100,000 files, 56 GB, created in random
       order so that they end up scattered
many   2,000 folders of 4 to 16 files
large  8 folders of 25,000 files of 1 kB, created in order
files  5,000 files and no folders

Files get their size without their contents being written. TRUTH.json gets the size of
each folder according to du."""

import json
import os
import random
import subprocess
import sys

random.seed(7)
root, truth_file = sys.argv[1:]
plan = {}   # directory: number of files


def tree(top, directories, files, depth):
    made = [top]
    for i in range(directories - 1):
        candidates = [d for d in random.sample(made, min(8, len(made)))
                      if d.count("/") - top.count("/") < depth]
        made.append(f"{random.choice(candidates or [top])}/d{i}")
    for directory in made:
        plan[directory] = 0
    for _ in range(files):
        plan[random.choice(made)] += 1


def make(path, size, allocate=False):
    file = os.open(path, os.O_CREAT | os.O_WRONLY)
    if allocate:
        os.posix_fallocate(file, 0, size)
    else:
        os.ftruncate(file, size)
    os.close(file)


for i in range(2000):
    tree(f"many/folder{i:04}", random.choice([1, 1, 1, 2, 3]), random.randint(4, 16), 2)
tree("home/code", 4500, 40000, 8)
tree("home/.cache", 400, 16000, 3)
tree("home/.local", 700, 6000, 6)
for name, directories, files in (
        ("Pictures", 60, 4000), ("Music", 150, 1800), ("Documents", 90, 900),
        ("Videos", 10, 60), ("Downloads", 25, 400), ("Games", 300, 5000),
        ("backup", 500, 6000)):
    tree("home/" + name, directories, files, 3)
for i in range(14):
    tree(f"home/project{i}", random.randint(1, 20), random.randint(5, 120), 3)

for directory in sorted(plan, key=lambda d: (d.count("/"), random.random())):
    os.makedirs(f"{root}/{directory}")
jobs = [(directory, i) for directory, count in plan.items() for i in range(count)]
random.shuffle(jobs)
scale = 60e9 / len(jobs) / 3.1
for directory, i in jobs:
    make(f"{root}/{directory}/file{i}.dat", max(1, int(random.lognormvariate(0, 1.5) * scale)), True)

for i in range(8):
    for j in range(50):
        directory = f"{root}/large/big{i}/sub{j}"
        os.makedirs(directory)
        for k in range(500):
            make(f"{directory}/f{k}", 1000 + k)
os.makedirs(f"{root}/files")
for k in range(5000):
    make(f"{root}/files/file{k:04}.txt", 1000 + k)

truth = {}
for name in ("home", "many", "large"):
    out = subprocess.check_output(["du", "-s", "--apparent-size", "-B1", "--",
                                   *os.scandir(f"{root}/{name}")], text=True)
    truth[name] = {os.path.basename(path): int(size)
                   for size, path in (line.split("\t") for line in out.splitlines())}
with open(truth_file, "w", encoding="utf-8") as file:
    json.dump(truth, file)
