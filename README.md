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
- Works only while the column is visible, at idle priority, and stops when you leave the
  folder.
- Goes easy on hard drives: one scan at a time on each spinning disk.
- Measures network shares too, whether mounted (NFS, SMB, sshfs) or opened in Nautilus
  (`smb://`, `sftp://`). Only separate processes touch them, one per share, so a server
  that stops answering doesn't freeze Nautilus.

| Text | Meaning |
|---|---|
| `1.2 GB` | Total size of the files inside. A file with several hard links counts once. |
| `≥ 1.2 GB` | Part of the folder can't be read, so the real total may be larger. |
| `…` | Being measured for the first time. |
| `—` | Not measured: a link or a system folder such as `/proc`. |
| `?` | Measuring failed or took over 10 minutes. It is tried again after an hour. |

This is the size of the files' contents, not the disk space they occupy. Other local
disks mounted inside a folder are included; network shares mounted inside a local one
are not.

## Limits

- At most 16,384 directories are watched for changes, shared between the folders in
  view, or a quarter of the system's limit if that is less. For anything beyond that,
  click in the folder or press F5.
- Network shares can't be watched. They are measured again, at most once a minute, when
  you come back to them, click in the folder or press F5.
- A folder that takes long to measure is measured less often: at most every 2 minutes
  for the largest, or every hour on a share.
- Btrfs subvolumes that aren't mounted separately, such as snapshots, aren't counted.

If the column is missing or wrong, run `nautilus -q`, then start `nautilus` from a
terminal: errors from the extension are printed there.

## Compared with show-folder-size-nautilus

[That project](https://github.com/doggylover314/show-folder-size-nautilus) is the closest
alternative, and prompted the live updates and saved sizes here. This is its version
1.2.0 next to version 1.2.0 of this one.

### Features

| | | This | show-folder-size-nautilus |
|---|---|---|---|
| 1 | Sorts by real size | yes | yes |
| 2 | Sizes of files in the same column | yes | no, blank |
| 3 | Updates while you watch | any depth, up to 16,384 directories | any depth in folders with up to 32 directories, otherwise the top level |
| 4 | Shows the last known sizes after a restart | the latest 4,096 | the latest 1,000,000 |
| 5 | Measures ahead of time | no | yes: at login, or whole drives on request |
| 6 | Shares opened in Nautilus, such as `smb://` | yes | no |
| 7 | Shares mounted as folders | yes | yes |
| 8 | Share mounted inside a local folder | left out | included |
| 9 | Other disks mounted inside a folder | included | included |
| 10 | File with several hard links | counted once, like `du` | counted for each link, like Properties |
| 11 | Folder that can't be fully read | marked `≥` | not marked |
| 12 | While the column is hidden | does nothing | still measures |
| 13 | When you leave the folder | stops | finishes what it started |
| 14 | Where the work is done | separate processes at idle priority | threads inside Nautilus |
| 15 | Spinning disks | one scan at a time | treated like any other |
| 16 | Nautilus versions | 43 and later; tried on 46, 48 and 50 | 3.x to 51 by its README; used on 46 |
| 17 | Installing | one command | `.deb`, `.rpm` or script |
| 18 | Updating | run the command again | automatic with the packages |
| 19 | Settings | none | config file and a setup window |
| 20 | Uninstalling | also removes the column and saved sizes | leaves the column ticked |

### Performance

Medians of 3 runs in Nautilus 48.0, with none of the folders in memory. This one is
behind on 1, 3, 11, 15, 21, 29, 31, 35 and 38; most of the rest it leads or ties.
Everything needed to repeat or dispute this, raw results included, is in
[benchmark](benchmark/README.md).

| | Disk | | This | show-folder-size-nautilus |
|---|---|---|---|---|
| 1 | SSD | Home folder: first size | 0.27 s | 0.21 s |
| 2 | SSD | Home folder: half the sizes | 0.27 s | 0.27 s |
| 3 | SSD | Home folder: all sizes | 0.73 s | 0.67 s |
| 4 | SSD | Home folder: all, after restarting Nautilus | 0.17 s | 0.22 s |
| 5 | SSD | 2,000 small folders: all sizes | 1.64 s | 2.27 s |
| 6 | SSD | 2,000 small folders: all, after restarting Nautilus | 1.00 s | 2.05 s |
| 7 | SSD | 8 folders of 25,000 files: all sizes | 0.53 s | 0.53 s |
| 8 | SSD | Home folder: longest freeze (alone: 0.05 s) | 0.04 s | 0.04 s |
| 9 | SSD | 2,000 small folders: longest freeze (alone: 0.16 s) | 0.17 s | 0.55 s |
| 10 | SSD | Another program's reads per second meanwhile (alone: 36,985) | 37,937 | 37,768 |
| 11 | SSD | Home folder: processor time added | 0.46 s | 0.35 s |
| 12 | SSD | 2,000 small folders: processor time added | 0.27 s | 1.38 s |
| 13 | SSD | Disk reads in the 6 s after leaving the home folder | 0 | 0 |
| 14 | SSD | Disk reads added with the column hidden | 0 | 5,922 |
| 15 | HDD | Home folder: first size | 1.31 s | 1.07 s |
| 16 | HDD | Home folder: half the sizes | 1.54 s | 3.83 s |
| 17 | HDD | Home folder: all sizes | 28.2 s | 28.3 s |
| 18 | HDD | Home folder: all, after restarting Nautilus | 0.16 s | 0.21 s |
| 19 | HDD | 2,000 small folders: all sizes | 2.36 s | 2.73 s |
| 20 | HDD | 2,000 small folders: all, after restarting Nautilus | 0.98 s | 1.92 s |
| 21 | HDD | 8 folders of 25,000 files: all sizes | 1.75 s | 1.35 s |
| 22 | HDD | Home folder: longest freeze (alone: 0.04 s) | 0.05 s | 0.04 s |
| 23 | HDD | 2,000 small folders: longest freeze (alone: 0.14 s) | 0.15 s | 0.50 s |
| 24 | HDD | Another program's reads per second meanwhile (alone: 89) | 88 | 12 |
| 25 | HDD | Home folder: processor time added | 0.73 s | 0.78 s |
| 26 | HDD | 2,000 small folders: processor time added | 0.47 s | 1.33 s |
| 27 | HDD | Disk reads in the 6 s after leaving the home folder | 0 | 1,176 |
| 28 | HDD | Disk reads added with the column hidden | 0 | 2,262 |
| 29 | Any | 5,000 plain files: processor time added | 0.17 s | 0.12 s |
| 30 | Any | 2,000 small folders, column hidden: processor time added | 0.00 s | 1.29 s |
| 31 | Any | A file inside changing 10 times a second for 20 s: processor time added | 0.15 s | 0.02 s |
| 32 | Any | Idle for 15 s: processor time added | 0.03 s | 0.01 s |
| 33 | Any | Home folder: memory added | 19 MB | 20 MB |
| 34 | Any | 2,000 small folders: memory added | 24 MB | 26 MB |
| 35 | Any | Helper processes: most memory at once | 8 MB | 0 MB |
| 36 | Any | Time for a change 1 level down to show | 0.03 s | 1.04 s |
| 37 | Any | Time for a change 12 levels down to show | 0.03 s | never |
| 38 | Any | Home folder: directories watched | 5,389 | 199 |
| 39 | Any | 2,000 small folders: saved sizes on disk | 104 kB | 132 kB |
| 40 | Any | Nautilus start-up time added | 0.00 s | 0.00 s |

"Added" and "alone" are compared with Nautilus without an extension. Times count from
opening the folder. Differences under about 0.1 s are within the spread of the runs.

- **Home folder:** 22 folders with 100,000 scattered files, 56 GB in all. **Small
  folders:** 4 to 16 files each.
- **SSD:** a virtual disk with about 37,000 random reads a second.
- **HDD:** simulated. A small program answers each read only after the time a 7,200 rpm
  drive needs to move its head and wait for the platter: 89 random reads and 130 MB a
  second. It is a model, not a real drive.
- **Another program:** it reads at random during the home folder's scan. Whether idle
  priority helps it depends on the disk's scheduler; this was `mq-deadline`.
- **Changes:** made in a folder with 130 directories inside. In 31 the other extension
  doesn't notice the change, so it has nothing to do.
- **Where this one is slower or uses more:** separate processes take time to start and
  need their own memory, but keep Nautilus responsive and other programs fast (9, 23,
  24). One scan at a time on hard drives loses when files are stored in order (21) and
  wins when they are scattered (16). More watches are what make deep changes show (37).

## Development

`make check` needs `make`, `pytest`, `shellcheck` and the bindings. The tests use real
folders and processes with a stand-in for Nautilus, and run on Debian 13, Ubuntu 24.04
and Ubuntu 26.04. Nautilus 46, 48 and 50 were checked by hand, with a Samba share and a
simulated hard drive. No physical hard drive, NFS server or `sftp://` share has been tried.

- **Sorting.** Nautilus sorts extension columns by comparing their text byte by byte.
  Each size starts with a fixed-width number written in invisible characters.
- **Processes, not threads.** The Python bindings hold Python's global lock while
  Nautilus is idle, which starves threads.
- **Many small folders.** Starting `du` for each costs more than measuring them. When
  over 16 are waiting, one helper process adds up the small ones together.
- **One scan at a time on hard drives.** On the simulated drive, 2 to 8 at once took as
  long for a whole home folder, and showed half its sizes 1 to 2 seconds later.
- **Dead shares.** A process waiting for one often can't be killed, so nothing more is
  started on that share until it ends. `du` hangs on a dead share anywhere inside a
  folder, even an excluded one, so folders with a share inside are measured by the
  helper, which never touches it.
- **inotify directly.** Gio's directory monitors cost too much time and memory to have
  thousands of them.
- **`update_file_info`, not `update_file_info_full`.** The documented asynchronous
  method makes Nautilus handle one file at a time and holds up other extensions.
- **No GTK access.** Only the public extension API is used, so changes to Nautilus's
  widgets can't break it.
