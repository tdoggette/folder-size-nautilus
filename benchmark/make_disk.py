"""Fill the test disk: make_disk.py MOUNTPOINT TRUTH.json SEED

The seed decides how many files each folder has, their sizes and where they end up.

home   a home folder: 22 visible folders, 81,000 files, 47 GB. Folders and files appear in
       random order, with one file in five deleted and written again, so that they end up
       as scattered as in a folder that was used for years
many   2,000 folders of 4 to 16 files, created in random order
large  8 folders of 25,000 files of 1 kB, created in order
files  5,000 files and no folders

Files get their size without their contents being written. TRUTH.json gets the size of
each folder according to du."""

import json
import os
import random
import subprocess
import sys
from collections import defaultdict

root, truth_file, seed = sys.argv[1:]
random.seed(seed)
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

count = sum(plan.values())
scale = 60e9 / count / 3.1
inside = defaultdict(list)
for directory in plan:
    inside[os.path.dirname(directory)].append(directory)
folders = [directory for directory in plan if os.path.dirname(directory) not in plan]
files, written = [], []
while folders or files:
    if folders and (not files or random.random() < 0.08):
        directory = folders.pop(random.randrange(len(folders)))
        os.makedirs(f"{root}/{directory}")
        folders += inside[directory]
        files += [f"{root}/{directory}/file{i}.dat" for i in range(plan[directory])]
        continue
    chosen = random.randrange(len(files))
    files[chosen], files[-1] = files[-1], files[chosen]
    size = max(1, int(random.lognormvariate(0, 1.5) * scale))
    written.append((files.pop(), size))
    make(*written[-1], True)
    if random.random() < 0.2:
        again = random.choice(written)
        os.unlink(again[0])
        make(*again, True)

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
