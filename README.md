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

## Compared with the others

These are all the Nautilus extensions for folder sizes that we could find, each as you get it by
following its own instructions, on 29 December 2026.

### What each one is

| | In short | Good if you want |
|---|---|---|
| **This one** (1.3.5) | One column and nothing else. Measures while you look at it, keeps it up to date, and spares hard drives and servers | sizes that stay right by themselves, without looking after anything |
| [show-folder-size-nautilus](https://github.com/doggylover314/show-folder-size-nautilus) (1.2.0) | A column with a lot around it: packages, automatic updates, settings, measuring ahead of time, KDE | an installation without a terminal, updates with the system's, or sizes ready before you look |
| [nautilus-foldersize](https://github.com/kodejeet/nautilus-extensions) (after 0.2.1) | The size of the folders you select, in the bar at the bottom, and a column | the size of a selection |
| [nautilus-extensions-pack](https://github.com/ihpled/nautilus-extensions-pack) | One of 15 additions to Nautilus. Writes sizes into its own Size column, next to the number of items | no extra column, in the newest Nautilus, and don't mind that it stops counting after 2 seconds |
| [foldersize](https://github.com/nautilus-extensions/foldersize) (0.4.0) | A column for Nautilus, Caja and Nemo, with settings and an off switch in the menu | the same in several file managers |
| [nautilus-folder-size](https://github.com/Castore1977/nautilus-folder-size) | A small column around `du`, in Italian | something simple, with "measure again" in the menu |
| [nautilus-all-folder-size-calculation](https://github.com/ismdevteam/nautilus-all-folder-size-calculation) (1.2) | A small column in MB | nothing for now: it leaves out most of what is in subfolders |

### How they behave

@@BEHAVE@@

### How fast they are

@@SPEED@@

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
