# Benchmark

Everything behind the comparison in the [main README](../README.md#compared-with-the-others)
and the [full comparison](../COMPARISON.md), so that anyone can check it, find fault with it or beat it. None of this is installed with the
extension.

If you work on show-folder-size-nautilus, or another extension like these: welcome.
Results that differ, unfair tests and better ideas are all good reasons to
[open an issue](https://github.com/tdoggette/folder-size-nautilus/issues), and a number
here that has become wrong because you got faster is the best one. Everything is MIT
licensed: take what you like.

### If you come from show-folder-size-nautilus, start here

About your `main` at `d66c71d`, read and run on 28 December 2026. Most useful first. Raw figures are in
[results/1.3.4-checks.txt](results/1.3.4-checks.txt); all are from few runs on a **simulated**
drive.

| Idea | What it gave here | What it takes in your code |
|---|---|---|
| **Sort a whole level, not one directory** (the question in `show-folder-size-index`) | Home folder, cold hard drive: 35 s as listed, 31 s sorted by directory, **4 s** by level. [order.py](order.py) has all three | In the indexer: finish one depth of the tree before the next, and sort all of it by inode number. The extension can't, as GIO picks the order itself; that would need your own walk outside Nautilus's process |
| **Idle disk priority for each worker thread** | Another program gets 84 to 86 reads a second instead of 45; alone it gets 86. GIO's reads count as the thread's. [priority.py](priority.py) | One system call at the start of each thread, no process. The catch: while something else keeps the drive busy, sizes may not come at all |
| **Stop while the column is hidden** | Row 28 of the [full table](../COMPARISON.md#in-nautilus-48) | You check for lists, but not whether one shows the column: `default-visible-columns`, and for single folders `metadata::nautilus-list-view-visible-columns`. See `ColumnVisibility` in `folder_size.py` |
| **Stop when a folder is left or its window closed** | Row 24. Nautilus doesn't tell of a closed window, so we look once a second whether its file objects still exist | A cancellable for `measure_disk_usage`, and weak references in `_rows`: strong ones keep the objects alive |

If you stop measurements, make sure that something remembers them. Ours stayed at "…" when a folder was
renamed meanwhile, when the column came back without a signal, and when a second window
went inside the folder. `tests/test_behaviour.py` has a test for each.

For your tracker, [drive.sh](drive.sh) runs any command on the simulated drive that your notes say
is missing. On exFAT, Linux makes up inode numbers and changes them for files it has forgotten.

**What we took from you:** no code this time. You have caught up with many small folders and lead
on them on the hard drive; we lead after a restart and in freezes. Your `main` also
shows sizes under icons, which we leave out. You found that choosing it in Nautilus's menu shows nothing,
as that saves the column's name. A way around that worked here in 46, 48 and 50: give each file the
text under that name too, and look for both names in the setting. The published tables compare
releases, so they will change when you release.

## Running it

It needs root on a Linux machine you don't mind experimenting on, best a virtual one: it
mounts things, sets up loop devices and empties the disk cache before every measurement.
It also needs `debootstrap`, `gcc`, `pkg-config`, the headers of libfuse3, `fio`, `python3`,
`losetup`, `mkfs.ext4`, coreutils 9.2 or later and about 3 GB of disk space.

```bash
git clone https://github.com/tdoggette/folder-size-nautilus
cd folder-size-nautilus/benchmark
sudo ./bench.sh fetch   # the other extensions, in the versions of the results, next to folder-size-nautilus
sudo ./bench.sh setup /var/tmp/bench
sudo ./bench.sh run /var/tmp/bench
```

`run` takes about 25 minutes for each extension, or a third of that with `REPEATS=1`. `SEED=anything`
with `setup` makes different folders. In Nautilus 50 use
`PRODUCTS="folder-size-nautilus show-folder-size-nautilus nautilus-foldersize nautilus-extensions-pack"`.
Without it, those that work in 48 are measured. `PRODUCTS="folder-size-nautilus foldersize"` measures only those,
and `EXTENSIONS=/some/folder` puts the others there. To measure other versions, change the commit in
[products.sh](products.sh), or point `FOLDER_SIZE` or
`SHOW_FOLDER_SIZE` at the extension's file
(`sudo SHOW_FOLDER_SIZE=... ./bench.sh run ...`). To add another
extension, see [products.sh](products.sh) too.

```bash
sudo ./bench.sh one /var/tmp/bench folder-size-nautilus hdd home full 40   # one measurement
sudo ./bench.sh shares /var/tmp/bench      # network shares
sudo ./bench.sh changes /var/tmp/bench     # does a size stay right while things change?
sudo ./bench.sh check /var/tmp/bench       # is the simulated drive behaving?
python3 table.py results/1.3.5-nautilus-48.txt            # a table of the full comparison
python3 table.py --details results/1.3.5-nautilus-48.txt  # with the spread of every measurement
```

For other programs, `drive.sh` gives any command the same folders on the simulated drive:

```bash
sudo ./drive.sh /var/tmp/bench "python3 $PWD/order.py level mnt/home"
```

For another Nautilus, put `SUITE=noble` (46), `SUITE=resolute` (50) or `SUITE=stonking` (51) in front of `setup`,
with another directory. Run one at a time.

If `debootstrap` can't find Ubuntu 25.04, put
`MIRROR=http://old-releases.ubuntu.com/ubuntu` in front of `setup`.

Leave the machine alone while it runs. To clean up, delete the directory once nothing in
it is mounted (`mount | grep bench`).

## What is measured

The 30 rows follow a rule, so that nobody picks them:

1. What a user waits for: the first and the last size, for every kind of folder, on both
   disks; then, on the SSD, the last size after a restart and on a busy machine, the longest
   freeze, and live changes.
2. What it costs: the speed left for other programs, on both disks; reads after leaving, on
   the hard drive, as everything is done before that on the SSD; and, on the SSD, processor
   time for every kind of folder, while hidden and while something keeps changing, and
   memory.

The folders are new to all programs. They are made from a seed, and the published runs use
the ID of the last commit that changed `folder_size.py` before 1.3.5, which is also the default. No version had
been measured on those disks before.

Nautilus 48.0 runs in an Ubuntu 25.04 sandbox, and 50.0 in one with 26.04, on a virtual screen, in list view, with the
column on. Every measurement starts a new Nautilus with new settings and an empty cache of
sizes. The disk cache is emptied, then the programs are read back in, so only the
folders are cold. Products take turns, and every other round goes in reverse order.
Only nautilus-foldersize in 48 was measured by itself, after the others.

| Kind | What it does |
|---|---|
| `full` | Opens the folder and notes when the first, half and all of the sizes show, and the longest time Nautilus's main loop stood still. Then restarts Nautilus (`again`), at least 15 s after opening the folder, so that all have saved their sizes. The disk cache isn't emptied for that. |
| `loaded` | `full` while a loop runs on every processor core. |
| `cost` | Processor time in 20 s (`cpu`, in 1/100 s, helper processes included) and disk reads. |
| `busy` | Random 4 kB reads per second that `fio` gets for 6 s, from when the home folder is opened. |
| `leave` | Disk reads in the 6 s after leaving the folder, 1.5 s having passed. |
| `hidden` | `cost` with the column turned off. |
| `memory` | The most memory, in MB, that Nautilus and all its helper processes had at once (proportional share). |
| `live` | How long a new file 1 and 12 levels down takes to show, in a folder with 130 directories; processor time while a file is changed 10 times a second for 20 s. |
| `close`, `hide` | Not in the run. Disk reads after the window is closed or the column hidden while measuring: in the first 2.2 s, and in the 20 s `after`. With the folder `live`, something keeps writing to it. |
| `reopen` | Not in the run. Disk reads when the folder is opened `again`, after the last window was closed, Nautilus ended and the disk cache was emptied. |
| `sizes` | How many of the sizes shown agree with `du`. |

`shares` checks behaviour rather than speed: a share made by [share.c](share.c) that answers
(`share`), stops answering while its folders are clicked (`dead`) or is mounted inside a local folder
(`inside`), and a Samba server opened as `smb://` that is then frozen (`smb`). `server_was_asked`
counts the requests that reached the first three: compare it with `none`, which is Nautilus alone. `gap`
says whether Nautilus froze with it. `shown` counts files too if the extension gives them a
size.

[make_disk.py](make_disk.py) makes the folders:

- **home:** 22 visible folders with 81,000 files and 47 GB, half of it in one. Folders and
  files are created in random order and one file in five is replaced, so that they end up
  scattered like in a folder that has been used for years.
- **many:** 2,000 folders of 4 to 16 files, created in random order.
- **large:** 8 folders of 25,000 files of 1 kB, stored in order.

Two extensions run where times are measured: the one being tested and
[probe.py](probe.py), which watches it. The probe is left out where cost is measured,
because it loads Python by itself and would hide that.

**The SSD** is a loop device on the machine's own disk, so it is only as fast as that.
**The HDD** is [hdd.c](hdd.c): a FUSE filesystem with one file, on which a loop device is
made. It holds back every answer for as long as a 1 TB, 7,200 rpm drive would take:

- 1 ms to the next track and up to 15.1 ms across the disk, with the square root of the
  distance, then however long the platter needs to turn to the right place.
- 157 MB/s once there. It reads on after each request into a cache of 16 segments.
- Of up to 32 waiting requests it takes the one it can reach first.

It gives about 89 random reads a second one at a time, 200 with 32 waiting, and 130 MB/s
in order. It doesn't model outer tracks being faster, writing, or any real drive's
firmware.

## What to be careful about

- **Three runs, one virtual machine.** Differences below about
  0.1 s mean nothing.
- **The folders are invented.** How scattered the files are decides much on a hard
  drive.
- **`busy` depends on the I/O scheduler.** `mq-deadline` honours idle priority. With
  `none` it would do nothing.
- **`live` uses a folder with 130 directories.** show-folder-size-nautilus watches
  folders with up to 32 at every level, so it would see the deep change in a smaller one.
- **The probe runs inside Nautilus**, in the same Python as show-folder-size-nautilus's
  threads. Looking 5 times less often changed their time for the 2,000 small folders from
  2.04 to 2.10 s, so it doesn't seem to matter.
- **`one` doesn't warm up.** The first time it includes compiling the extensions.
- **Watching costs memory in the kernel** that isn't counted: around 1 kB for each
  directory.

Pitfalls, in case they save you time:

- Restarting Nautilus before show-folder-size-nautilus has saved its sizes makes it look
  slower after a restart than it is. Hence the 15 s above.
- A probe that kept references to Nautilus's files made it look as if neither extension
  stopped after leaving a folder.
- A "plain" Nautilus that had the probe in it made both seem to need 2 MB rather than 20.
- show-folder-size-nautilus turns its column on at first start, so to measure with it
  hidden the file that says it has done so must be there.

## Results

| | |
|---|---|
| [1.3.5-nautilus-48.txt](results/1.3.5-nautilus-48.txt), [1.3.5-nautilus-50.txt](results/1.3.5-nautilus-50.txt) | Every measurement behind the comparison, with checksums of all extensions |
| [1.3.5-shares.txt](results/1.3.5-shares.txt) | What `shares` showed for all of them |
| [1.3.4-checks.txt](results/1.3.4-checks.txt) | Behind the note to show-folder-size-nautilus above |
| [1.3.1.txt](results/1.3.1.txt) | The comparison before this one, with show-folder-size-nautilus only |

A line is product, disk, folder, kind and values. `none` is Nautilus without an extension.
