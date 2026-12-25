# Folder sizes for Nautilus

Adds a **Total Size** column to Nautilus (GNOME Files), showing the size of everything
inside each folder.

## Install

On any distribution with Nautilus 43 or later:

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
first. Run it again to update.

To remove it:

```bash
curl -fsSL https://raw.githubusercontent.com/tdoggette/folder-size-nautilus/main/install.sh | sh -s -- --uninstall
```

## What it does

- Sorts by real size, folders and files together.
- Updates by itself when something changes, however deep inside, and shows the last
  known size at once after a restart.
- Works only while the column is visible, at low priority, and stops when you leave the
  folder.
- Goes easy on hard drives: it reads files in the order they are stored in, one place at a
  time.
- Measures network shares too, whether mounted (NFS, SMB, sshfs) or opened in Nautilus
  (`smb://`, `sftp://`). Only separate processes touch them, one per share, so a server
  that stops answering doesn't freeze Nautilus.

| Text | Meaning |
|---|---|
| `1.2 GB` | Total size of the files inside. A file with several hard links counts once. |
| `≥ 1.2 GB` | Part of the folder can't be read, so the real total may be larger. |
| `…` | Being measured for the first time. |
| `—` | Not measured: a link or a system folder such as `/proc`. |
| `?` | Measuring failed and no earlier size is known, or the folder has gone. |

This is the size of the files' contents, not the disk space they occupy. Other local
disks mounted inside a folder are included; network shares mounted inside a local one
are not.

## Limits

- At most 16,384 directories are watched for changes, 4,096 of them in any one folder, or
  less if the system allows fewer. For anything beyond that, click in the folder or press
  F5.
- Network shares can't be watched. They are measured again, at most once a minute, when
  you come back to them, click in the folder or press F5.
- A folder that takes long to measure is measured less often: after 20 times as long as
  it took, but 2 minutes are usually enough, or an hour on a share.
- A change made through another name of the same file, a hard link outside the folder,
  shows when you click in the folder.
- With two windows open, the size of a folder that the other window is in only updates by
  itself if there are other folders beside it.
- If two parts of one other disk are mounted inside a folder, only the first is counted.
- Btrfs subvolumes that aren't mounted separately, such as snapshots, aren't counted.

If the column is missing or wrong, run `nautilus -q`, then start `nautilus` from a
terminal: errors from the extension are printed there.

## Compared with show-folder-size-nautilus

[That project](https://github.com/doggylover314/show-folder-size-nautilus) has the same
aim and prompted the live updates and saved sizes here. It does much more around the
column: packages, updates, settings, indexing and KDE. This one is only the column. Below
is its version 1.2.0 next to version 1.3.1 of this one.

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
| 7 | Shares opened in Nautilus, such as `smb://` | yes | no, blank |
| 8 | Shares mounted as folders | yes | yes |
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

Medians of 3 runs in Nautilus 48.0. By the numbers this one is ahead on 20, level on 2 and
behind on 8: 1, 6, 15, 16, 25, 27, 29 and 30. Nobody will notice a difference of less than
0.1 s, and the runs vary by about that much. All sizes shown were right in both.

The rows follow a rule and the folders were new to both programs. Everything needed to
repeat or dispute this, raw results included, is in [benchmark](benchmark/README.md).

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

"Added" and "alone" are compared with Nautilus without an extension. Times count from
opening the folder, with none of its contents in memory except after a restart.

- **Home folder:** 22 folders with 81,000 scattered files, 47 GB in all. **Small
  folders:** 4 to 16 files each.
- **SSD:** a virtual disk with about 34,000 random reads a second.
- **HDD:** simulated. A small program answers each read only after the time a 7,200 rpm
  drive needs to move its head and wait for the platter: 87 random reads and 130 MB a
  second. It is a model, not a real drive.
- **16:** this one lets other programs go first, so it takes longer when they never pause.
- **20 and 21:** made in a folder with 130 directories inside. The other extension waits 1 s
  on purpose, to collect changes. It watches every level in folders with up to 32
  directories, so there it would notice 21 as well. Here it does when the folder is next
  shown.
- **22 and 23:** the other program reads at random for 6 s from when the folder is opened.
  Letting it go first has a price: on the hard drive, 14 of the 22 sizes had shown after
  9 s, against 20 for the other extension. It also depends on the disk's scheduler; this
  was `mq-deadline`.
- **25 to 27:** in the 20 s from when the folder is opened. This one measures every folder
  twice, to be sure that nothing changed before it was watched.
- **30:** separate processes need memory of their own. They keep Nautilus responsive (18).
- **29:** the change is 2 levels down in the same folder as 20 and 21. The other extension
  doesn't notice it, so it has nothing to do.

## Development

`make check` needs `make`, `pytest`, `shellcheck` and the bindings. The tests use real
folders and processes with a stand-in for Nautilus, and run on Debian 13, Ubuntu 24.04
and Ubuntu 26.04. Nautilus 46, 48 and 50 were checked by hand, with a Samba share and a
simulated hard drive. No physical hard drive, NFS server or `sftp://` share has been tried.

- **Sorting.** Nautilus sorts extension columns by comparing their text byte by byte.
  Each size starts with a fixed-width number written in invisible characters.
- **Processes, not threads.** The Python bindings hold Python's global lock while
  Nautilus is idle, which starves threads unless something wakes Nautilus all the time.
  The helper is the same file, run by itself.
- **Order.** The helper goes through each level of a folder in order of inode number,
  which is roughly how a hard drive stores them. `du` goes directory by directory and
  needs several times as long for a folder that has grown over the years.
- **Small folders first.** A quick look at every folder finishes the small ones. The rest
  is shared out in small pieces between up to 4 processes, as one folder often holds
  most of the files.
- **One place at a time on hard drives.** Reading a grown folder in 4 places at once took
  4 times as long on the simulated drive. If the processor turns out to be what is
  slow, because the files are in memory or stored in order, others join in. A newer
  request pauses an older one.
- **Low priority, not idle.** With idle priority for the processor, nothing got measured
  while other programs kept every core busy. For the disk it is idle priority.
- **Dead shares.** A process waiting for one often can't be killed, so nothing more is
  started on that share until it ends. A share inside a local folder is never touched.
- **What changed meanwhile.** Watches can only be set once a folder's directories are
  known. So a folder is measured once more after that, when nothing else is being
  measured, and only then counts as fully watched.
- **Links.** A folder can be opened through a link that leads to a share, so links are
  followed first, one step at a time and never into a share.
- **inotify directly.** With thousands of directories that needs less time and memory than
  Gio's monitors.
- **`update_file_info`, not `update_file_info_full`.** The documented asynchronous
  method, when it says that work is in progress, makes Nautilus handle one file at a
  time and holds up other extensions.
- **No GTK access.** Only the public extension API is used, so changes to Nautilus's
  widgets can't break it.
