# Folder sizes for Nautilus

Adds a **Total Size** column to Nautilus (GNOME Files), showing the size of everything
inside each folder.

Working on [show-folder-size-nautilus](https://github.com/doggylover314/show-folder-size-nautilus)?
[What you can use from here](benchmark/README.md#if-you-come-from-show-folder-size-nautilus-start-here).

## Install

On any distribution with Nautilus 43 or later (tried on 46, 48 and 50):

```bash
curl -fsSL https://raw.githubusercontent.com/tdoggette/folder-size-nautilus/main/install.sh | sh
```

Then restart Nautilus, which closes its windows, and switch to list view:

```bash
nautilus -q
```

The [script](install.sh) installs Nautilus's Python bindings if they are missing, which
asks for your password, then copies [one file](folder_size.py) and turns the column on.
It knows `apt`, `dnf`, `pacman` and `zypper`; elsewhere, install the bindings yourself
first. Run it again to update; the [changelog](CHANGELOG.md) says what's new.

To remove it:

```bash
curl -fsSL https://raw.githubusercontent.com/tdoggette/folder-size-nautilus/main/install.sh | sh -s -- --uninstall
```

## What it does

- Sorts by real size, folders and files together.
- Updates by itself when something changes, however deep inside, within the limits below, and shows the last
  known size at once after a restart.
- Works only while the column is visible, at low priority, and stops when you leave the
  folder, close the window or hide the column.
- Goes easy on hard drives: it reads in about the order in which things are stored, to
  keep the drive from jumping back and forth. That was tried on a simulated drive only.
- Leaves network drives alone. Nobody who looks after a server will notice that you have this.
  There it shows what Nautilus's own Size column does.

| Text | Meaning |
|---|---|
| `1.2 GB` | Total size of the files inside. A file with several hard links counts once. |
| `≥ 1.2 GB` | Part of the folder can't be read, so the real total may be larger. |
| `…` | Being measured for the first time. |
| as in the Size column, such as `12 items` or `—` | Not measured: a link, a system folder such as `/proc`, anything on a network drive, or a folder on a hard drive with exFAT or FAT. |
| `?` | Measuring failed and no earlier size is known, or the folder has gone. |

This is the size of the files' contents, not the disk space they occupy. Other local
disks mounted inside a folder are included; network shares mounted inside a local one
are not.

## Limits

- **Very large folders.** Changes show by themselves in folders with up to 4,096
  directories inside, and 16,384 in all, or fewer if your system allows fewer. Beyond
  that, click in the folder or press F5.
- **Slow folders.** The longer a folder takes to measure, the longer it rests before it is
  measured again, even if you click or press F5. If it took a tenth of a second, that is 2
  seconds; if it took 1 second, 20 seconds; if it took 6 to 30 seconds, 2 minutes. Beyond
  that it is 4 times as long as it took. On a hard drive it is always 50 times as long, to
  spare the drive: 50 seconds for 1 second, and a week at most. That goes on while Nautilus is closed, until the
  drive is unplugged or the computer restarts. The last size stays visible meanwhile, and
  nothing marks it as old. Computers
  that have a hard drive and ZFS treat ZFS like a hard drive, as it doesn't tell which one it uses.
- **Its own folder.** Where this keeps the sizes, in `~/.cache`, changes show after a click.
- **Renamed folders.** A renamed folder is measured again, so a large one can show `…` for a while.
- **exFAT and FAT on hard drives.** Common on USB drives. Folders there aren't measured and show
  what they do in the Size column: these formats don't tell where on the disk things are, so the drive would have to
  jump for every folder inside. On SSDs, memory cards and USB sticks they are measured. Some
  USB cases make an SSD look like a hard drive. Then it is treated like one.
- **Busy hard drives.** Other programs get the disk first, if your system's disk scheduler goes by
  priorities. While one keeps it busy without a
  pause, such as a backup, new sizes may not show until that is done.
- **Several windows.** Measuring stops soon after a window is closed or the column is hidden.
  But if one window is in grid view and another shows a list, the folders in
  the grid may be measured too.
- **Grid view.** Sizes are for the list. Nautilus offers Total Size for the text under icons
  too, but nothing shows there.
- **Network drives.** Nothing on them is measured, however they are connected, and you see the same as
  in the Size column. That is on purpose, as one person's
  folder sizes would be work for a server that others need too. The same goes for folders that
  can have a server behind them without saying so: those made by mergerfs, overlay, or programs for
  encrypted folders, even if that is your whole home folder. A disk image that a server provides as if it were a disk, as with iSCSI,
  can't be told from a real one. If the number of items in a folder there changes, it may take F5 to
  show in this column. If your home folder is on a server, so are the extension's own two small
  files.
- **Hard links.** If a file also has a name outside the folder and is changed through that
  one, the new size shows when you click in the folder.
- **Two windows.** If one window is inside a folder that another window shows, its size
  there updates by itself only if there are other folders next to it. Otherwise, click.
- **Other disks.** If two parts of the same disk are mounted inside a folder, only the
  first is counted.
- **Btrfs.** Subvolumes that aren't mounted separately, such as snapshots, aren't counted.

If the column is missing or wrong, run `nautilus -q`, then start `nautilus` from a
terminal: errors from the extension are printed there.

## Compared with show-folder-size-nautilus

[That project](https://github.com/doggylover314/show-folder-size-nautilus) has the same
aim and prompted the live updates and saved sizes here. It does much more around the
column: packages, updates, settings, indexing and KDE. This one is only the column. Below
is its version 1.2.0 next to version 1.3.1 of this one. Since then only 1.3.2 to
1.3.5 have come out. They fix sizes of renamed folders in Nautilus 50, sizes with several
windows open, and measuring for closed windows. 1.3.5 also stops measuring
shares (rows 7 and 8). 1.3.4 and 1.3.5 spare hard drives more,
which makes it slower there: row 12 took about 2.2 s in two runs, so that one is now behind.
Their development version has caught up with many small folders and does rows 2 and 6 of the
features too. The tables will be redone when it is released.

### Features

| | | This | show-folder-size-nautilus |
|---|---|---|---|
| | **The column** | | |
| 1 | Sorts by real size | yes | yes |
| 2 | Sizes of files in the same column | yes | no, as Nautilus's Size column has them |
| 3 | Updates while you watch | any depth, up to 4,096 directories in a folder and 16,384 in all | any depth in folders with up to 32 directories, otherwise the top level |
| 4 | Shows the last known sizes after a restart | up to 4,096 | up to 1,000,000, adjustable |
| 5 | File with several hard links | counted once, like `du` | counted for each link, like Properties |
| 6 | Folder that can't be fully read | marked `≥` | not marked |
| 7 | Shares opened in Nautilus, such as `smb://` | as in the Size column, on purpose | no, blank |
| 8 | Shares mounted as folders | as in the Size column, on purpose | yes |
| 9 | Share mounted inside a local folder | left out | included |
| 10 | Other disks mounted inside a folder | included | included |
| | **How it works** | | |
| 11 | Where the measuring is done | separate processes at low priority | 4 threads inside Nautilus, starting no other programs |
| 12 | Hard drives | read in stored order, one place at a time | no special handling |
| 13 | When you leave the folder | stops | carries on and saves the results |
| 14 | While the column is hidden | measures nothing | still measures and saves the results |
| | **Only in show-folder-size-nautilus** | | |
| 15 | Measuring your home folder at login, so that sizes are ready | no | yes, with the packages; can be turned off |
| 16 | Measuring whole drives ahead of time | no | yes, with a command or a window |
| 17 | Faster folder sizes in KDE's Dolphin | no | yes, on Fedora, with a patched Dolphin |
| 18 | Packages to open and install without a terminal | no | `.deb` and `.rpm` |
| 19 | Updates along with the system's | no, run the install command again | yes, from its own signed repositories |
| 20 | Installs for all users at once | no | yes, with the packages |
| 21 | Settings, in a window or a file | none | where sizes are saved, or not at all; sorting by size; login indexing |
| 22 | Taking over sizes saved by an older version | no | yes |
| 23 | Log for finding problems | errors only | yes, can be turned on |
| 24 | A list of everything it writes and where | short | detailed |
| | **Installing** | | |
| 25 | Nautilus versions | 43 and later; tried on 46, 48 and 50 | 3.x to 51; tried on 46 and 51 |
| 26 | Installing from a terminal | one command, on any distribution | a package, or a script on any distribution |
| 27 | What gets installed | one file in your home folder | the extension, two programs, a login entry and a package source; or just one file |
| 28 | Uninstalling | also removes the column and saved sizes | leaves the column ticked and the saved sizes |

### Performance

Each number is the middle one of 3 runs in Nautilus 48.0. 1.3.1 of this one is ahead on 20 rows,
level on 2 and behind on 8: 1, 6, 15, 16, 25, 27, 29 and 30. Differences of less than about
0.1 s mean little, as the runs vary by that much. All sizes shown were right in both.

The rows were chosen by a rule, and the test folders were new to both programs. Everything
needed to repeat or dispute this, raw results included, is in
[benchmark](benchmark/README.md).

| | Disk | | This | show-folder-size-nautilus |
|---|---|---|---|---|
| 1 | SSD | Home folder: first size | 0.26 s | 0.24 s |
| 2 | SSD | Home folder: all sizes | 0.65 s | 0.80 s |
| 3 | SSD | 2,000 small folders: first size | 2.33 s | 3.71 s |
| 4 | SSD | 2,000 small folders: all sizes | 2.44 s | 3.71 s |
| 5 | SSD | 8 folders of 25,000 files: first size | 0.44 s | 0.50 s |
| 6 | SSD | 8 folders of 25,000 files: all sizes | 0.87 s | 0.70 s |
| 7 | HDD | Home folder: first size | 0.41 s | 0.41 s |
| 8 | HDD | Home folder: all sizes | 4.70 s | 27.9 s |
| 9 | HDD | 2,000 small folders: first size | 2.92 s | 4.33 s |
| 10 | HDD | 2,000 small folders: all sizes | 3.33 s | 4.33 s |
| 11 | HDD | 8 folders of 25,000 files: first size | 0.81 s | 1.12 s |
| 12 | HDD | 8 folders of 25,000 files: all sizes | 1.40 s | 1.55 s |
| 13 | SSD | Home folder: all, after restarting Nautilus | 0.23 s | 0.25 s |
| 14 | SSD | 2,000 small folders: all, after restarting Nautilus | 1.80 s | 3.17 s |
| 15 | SSD | 8 folders of 25,000 files: all, after restarting Nautilus | 0.21 s | 0.20 s |
| 16 | SSD | Home folder: all sizes while every processor core is busy | 2.49 s | 1.35 s |
| 17 | SSD | Home folder: longest freeze (alone: 0.05 s) | 0.06 s | 0.06 s |
| 18 | SSD | 2,000 small folders: longest freeze (alone: 0.21 s) | 0.23 s | 0.84 s |
| 19 | SSD | 8 folders of 25,000 files: longest freeze (alone: 0.07 s) | 0.06 s | 0.07 s |
| 20 | SSD | Time for a change 1 level down to show | 0.04 s | 1.04 s |
| 21 | SSD | Time for a change 12 levels down to show | 0.04 s | never |
| 22 | SSD | Home folder: reads per second left for another program (alone: 33,703) | 34,463 | 32,848 |
| 23 | HDD | Home folder: reads per second left for another program (alone: 87) | 86 | 4 |
| 24 | HDD | Disk reads in the 6 s after leaving the home folder | 0 | 1,143 |
| 25 | SSD | Home folder: processor time added | 0.86 s | 0.50 s |
| 26 | SSD | 2,000 small folders: processor time added | 0.77 s | 2.62 s |
| 27 | SSD | 8 folders of 25,000 files: processor time added | 1.82 s | 1.04 s |
| 28 | SSD | 2,000 small folders, column hidden: processor time added | 0.25 s | 2.49 s |
| 29 | SSD | A file inside changing 10 times a second for 20 s: processor time added | 0.31 s | 0.02 s |
| 30 | SSD | Home folder: most memory added, helper processes included | 32 MB | 20 MB |

"Alone" is Nautilus without an extension, and "added" is what an extension needs on top of
that. Times count from opening the folder. Except after a restart, nothing in it had been
read before.

- **Home folder:** 22 folders with 81,000 scattered files, 47 GB in all. **Small
  folders:** 4 to 16 files each.
- **SSD:** a virtual disk with about 34,000 random reads a second.
- **HDD:** simulated. A small program answers each read only after the time a 7,200 rpm
  drive needs to move its head and wait for the platter: 87 random reads and 130 MB a
  second. It is a model, not a real drive.
- **Row 16:** this one lets other programs go first, so it takes longer when they never
  pause.
- **Rows 20 and 21:** the change is made in a folder with 130 directories inside. The other
  extension waits 1 s on purpose, to collect changes. It watches all levels only in folders
  with up to 32 directories, where it would notice 21 as well. In this one it notices it
  when the folder is next shown.
- **Rows 22 and 23:** another program reads at random for 6 s from when the folder is
  opened. Letting it go first has a price: on the hard drive, 14 of the 22 sizes had shown
  after 9 s, against 20 for the other extension. The result also depends on how Linux
  shares out the disk; this was with the `mq-deadline` scheduler.
- **Rows 25 to 27:** counted for 20 s from when the folder is opened. This one measures every
  folder twice, to catch what changed before it was watching.
- **Row 29:** the file is 2 levels down in the folder of rows 20 and 21. The other extension
  doesn't notice the change, so it has nothing to do.
- **Row 30:** this one uses separate processes, which need memory of their own. They keep
  Nautilus responsive (row 18).

## Development

`make check` needs `make`, `pytest`, `shellcheck` and the bindings. The tests use real
folders and processes with a stand-in for Nautilus, and run on Debian 13, Ubuntu 24.04
and Ubuntu 26.04. Nautilus 46, 48 and 50 were checked by hand, with a Samba share and a
simulated hard drive. No NFS server has been tried, and no physical hard drive
but one with exFAT, which is left alone since 1.3.4.

- **Sorting.** Nautilus sorts extension columns by comparing their text byte by byte.
  Each size starts with a fixed-width number written in invisible characters.
- **Processes, not threads.** The Python bindings hold Python's global lock while
  Nautilus is idle, which starves threads unless something wakes Nautilus all the time.
  The helper is the same file, run by itself.
- **Order.** The helper goes through each level of a folder in order of inode number,
  which is roughly how a hard drive stores them. Going directory
  by directory, as `du` does, took 31 to 35 s on the simulated drive for a folder that has
  grown over the years, and this took 4 s.
- **Small folders first.** A quick look at every folder finishes the small ones. The rest
  is shared out in small pieces between up to 4 processes, as one folder often holds
  most of the files.
- **One place at a time on hard drives.** Reading a grown folder in 4 places at once took
  4 times as long on the simulated drive. A newer request pauses an older one.
- **Low priority, not idle.** With idle priority for the processor, nothing got measured
  while other programs kept every core busy.
- **Hard drives come before speed.** At idle priority a helper may get nothing at all while a
  backup is writing. That is on purpose: a normal priority made the drive jump between the two
  and nearly halved the backup's speed. For the same reason folders on a
  hard drive are read by one process at a time, and each folder then rests for 50 times as
  long as that took. A hard drive mounted inside a folder counts too.
- **Rests outlive Nautilus.** It ends soon after its last window is closed. Without a saved rest,
  opening a folder again read it all from the drive again. Linux gives each disk a new number when
  it is plugged in, so a rest doesn't count for a drive that was away: another computer may
  have changed it.
- **Closed windows.** Nautilus doesn't tell when a window is closed. The same look every second
  ends a helper that nobody is waiting for, so that a USB drive can come to rest.
- **No exFAT or FAT on hard drives.** Linux makes up the inode numbers there, so they say nothing
  about the order on the disk. In a test with 2,000 folders on a simulated drive, no order was
  faster than another, nor were 4 or 8 processes. USB sticks claim to be spinning
  too, but also to be removable, which USB hard drives
  normally don't. That wasn't tried on real ones.
- **Only disks in this computer.** Up to 1.3.4, shares were measured politely: one process, rests of up
  to an hour. But a server sees everybody's requests added up, and no client can see those. So now
  only filesystems known to be on a local disk are measured, and unknown ones are not. In a test
  with a share that counts what it is asked, Nautilus asked as much with this as
  without. What is mounted inside a local folder without being a disk
  isn't even asked what it is.
- **What changed meanwhile.** Watches can only be set once a folder's directories are
  known. So a folder is measured once more after that, when nothing else is being
  measured, and only then counts as fully watched.
- **Renamed folders.** Nautilus 50 doesn't tell extensions that a file was renamed, as
  older versions did, so the extension looks for that itself.
- **Links.** A folder can be opened through a link that leads to a share, so links are
  followed first, one step at a time and never into a share.
- **inotify directly.** With thousands of directories that needs less time and memory than
  Gio's monitors.
- **`update_file_info`, not `update_file_info_full`.** The documented asynchronous
  method, when it says that work is in progress, makes Nautilus handle one file at a
  time and holds up other extensions.
- **Whether a list is in view.** Nautilus's setting says which view was chosen last, in any
  window, and the other windows keep theirs. But every list view holds a reference to the
  extension's column for as long as it exists, so the extension counts those. If a future
  Nautilus holds them differently, `bench.sh changes` shows it.
- **No GTK access.** Apart from counting who holds the column, only the public extension API is
  used, so changes to Nautilus's
  widgets can't break it.
