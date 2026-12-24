# Benchmark

Everything behind the comparison in the [main README](../README.md#performance), so that
anyone can check it, find fault with it or beat it. None of this is installed with the
extension.

If you work on show-folder-size-nautilus, or another extension like these: welcome.
Results that differ, unfair tests and better ideas are all good reasons to
[open an issue](https://github.com/tdoggette/folder-size-nautilus/issues), and a number
here that has become wrong because you got faster is the best one. Everything is MIT
licensed: take what you like.

## Running it

It needs root on a Linux machine you don't mind experimenting on, best a virtual one: it
mounts things, sets up loop devices and empties the disk cache before every measurement.
It also needs `debootstrap`, `gcc`, `pkg-config`, the headers of libfuse3, `fio`, `python3`
and about 3 GB of disk space.

```bash
git clone https://github.com/tdoggette/folder-size-nautilus
git clone https://github.com/doggylover314/show-folder-size-nautilus
cd folder-size-nautilus/benchmark
sudo ./bench.sh setup /var/tmp/bench
sudo ./bench.sh run /var/tmp/bench
```

`run` takes about an hour. `REPEATS=1` makes that about 20 minutes, and `DISKS=ssd` less
still. To measure other versions, point `FOLDER_SIZE` or `SHOW_FOLDER_SIZE` at the
extension's file (`sudo SHOW_FOLDER_SIZE=... ./bench.sh run ...`). To add another
extension, see [products.sh](products.sh).

```bash
sudo ./bench.sh one /var/tmp/bench folder-size-nautilus hdd home full 32   # one measurement
sudo ./bench.sh shares /var/tmp/bench      # network shares
sudo ./bench.sh check /var/tmp/bench       # is the simulated drive behaving?
python3 table.py results/2026-12-24.txt            # the main README's table
python3 table.py --details results/2026-12-24.txt  # with the spread of every measurement
```

Leave the machine alone while it runs. To clean up, delete the directory once nothing in
it is mounted (`mount | grep bench`).

## What is measured

Nautilus 48.0 runs in an Ubuntu 25.04 sandbox on a virtual screen, in list view, with the
column on. Every measurement starts a new Nautilus with new settings and an empty cache of
sizes. The disk cache is emptied, then the programs are read back in, so only the
folders are cold. Products take turns, and every other round goes in reverse order.

| Kind | What it does |
|---|---|
| `full` | Opens the folder and notes when the first, half and all of the sizes show, and the longest time Nautilus's main loop stood still. Then restarts Nautilus (`again`). |
| `cost` | Processor time (`cpu`, in 1/100 s, helper processes included), disk reads, memory (`mem`, in kB, proportional share), inotify watches and size of the saved sizes. |
| `busy` | Random 4 kB reads per second that `fio` gets for 6 s, from 3 s after opening the home folder. |
| `leave` | Disk reads in the 6 s after leaving the folder, 1.5 s having passed. |
| `hidden` | `cost` with the column turned off. |
| `helpers` | The most memory all child processes had at once. |
| `live` | How long a new file 1 and 12 levels down takes to show, in a folder with 130 directories; processor time while a file is changed 10 times a second for 20 s; and then idle for 15 s. |
| `start` | Time until Nautilus's window shows. |
| `sizes` | How many of the sizes shown agree with `du`. |

`shares` checks behaviour rather than speed: a share made by [share.c](share.c) that
answers (`share`), stops answering while its folders are clicked (`dead`) or is mounted
inside a local folder (`inside`), and a Samba server opened as `smb://` that is then
frozen (`smb`). `gap` says whether Nautilus froze with it. `shown` counts files too if the
extension gives them a size.

[make_disk.py](make_disk.py) describes the folders. Two extensions run in `full` and
`live`: the one being measured and [probe.py](probe.py), which watches it. The probe is
left out of the other kinds, because it loads Python by itself and would hide that cost.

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

- **Three runs, one virtual machine, one Nautilus version.** Differences below about
  0.1 s mean nothing.
- **The home folder is invented.** How scattered the files are decides much on a hard
  drive, and ours were created in random order rather than used for years.
- **`busy` depends on the I/O scheduler.** `mq-deadline` honours idle priority. With
  `none` it would do nothing.
- **`live` uses a folder with 130 directories.** show-folder-size-nautilus watches
  folders with up to 32 at every level, so it would see the deep change in a smaller one.
- **Watching costs memory in the kernel** that isn't counted: around 1 kB for each
  directory.
- **We chose what to measure**, before seeing the results of the version measured, but
  knowing both programs. Tell us what is missing.

Mistakes we made, in case they save you time: a probe that kept references to Nautilus's
files made it look as if neither extension stopped after leaving a folder. A "plain"
Nautilus that had the probe in it made both seem to need 2 MB rather than 20. And
show-folder-size-nautilus turns its column on at first start, so to measure with it hidden
the file that says it has done so must be there.

## Results

[results/2026-12-24.txt](results/2026-12-24.txt) has every measurement behind the main
README, with checksums of both extensions. A line is product, disk, folder, kind and
values. `none` is Nautilus without an extension.

[results/2026-12-24-repeat.txt](results/2026-12-24-repeat.txt) is a single round of the
published scripts in a sandbox made from nothing. Everything came out the same way round,
apart from ties. Saved sizes are smaller there only because the folders have shorter paths.
