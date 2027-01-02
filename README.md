# Folder sizes for Nautilus

Adds a **Total Size** column to Nautilus (GNOME Files), showing the size of everything
inside each folder.

Working on [show-folder-size-nautilus](https://github.com/doggylover314/show-folder-size-nautilus)?
[What you can use from here](benchmark/README.md#if-you-come-from-show-folder-size-nautilus-start-here).

## Install

On any distribution with Nautilus 43 or later (tried on 43, 46, 48, 50 and 51):

```bash
curl -fsSL https://raw.githubusercontent.com/tdoggette/folder-size-nautilus/main/install.sh | sh
```

Then restart Nautilus, which closes its windows, and switch to list view:

```bash
nautilus -q
```

The [script](install.sh) installs Nautilus's Python bindings if they are missing, which
asks for your password, then copies [one file](folder_size.py) and turns the column on.
It knows `apt`, `dnf`, `pacman`, `zypper` and `xbps`, and prints the command to run on
immutable systems (Fedora Silverblue/Bazzite, openSUSE Aeon) and NixOS; elsewhere, install
the bindings yourself first. It verifies the download's syntax and its SHA-256 checksum when
published. Run it again to update to the latest
[release](https://github.com/tdoggette/folder-size-nautilus/releases); the
[changelog](CHANGELOG.md) says what's new.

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
| `≥ 1.2 GB` | Part of the folder can't be read or isn't included, so the real total may be larger. |
| `…` | Being measured, with no earlier size to show. |
| as in the Size column, such as `12 items` or `—` | Not measured: `/`, a link, a system folder such as `/proc`, anything on a network drive, or a folder on a hard drive with exFAT or FAT. |
| `?` | Measuring failed and no earlier size is known, or the folder has gone. Also for new folders after an update, until you restart Nautilus. |

This is the size of the files' contents, not the disk space they occupy. Other local
disks mounted inside a folder are included, except hard drives with exFAT or FAT, CDs and
DVDs and images of them (ISO and UDF files), SquashFS and EROFS images (such as snaps),
folders kept in memory (`tmpfs`, `ramfs`), network shares, local disks mounted inside an
unmeasured or system folder (such as `tmpfs`, `autofs`, or `/dev`) within it, and whatever else
[can have a server behind it](#limits). Folders containing those (other than system folders such as
`/proc`, `/dev` or `autofs` with nothing else mounted inside them), duplicate or overlapping mounts,
or unmounted Btrfs subvolumes are marked `≥`, without stopping the measured parts from updating by themselves.

## Limits

- **Very large folders.** Changes show by themselves in folders with up to a quarter of the total watch limit
  (at most 4,096 directories including the folder itself). The total limit is 16,384, or a quarter of your system's
  limit if that is lower. Beyond that, click in the folder or press F5.
- **Slow folders.** After a folder was measured it rests before it is measured again, even if you click or
  press F5. The last size stays visible meanwhile, and nothing marks it as old.
  - On an SSD: 2 seconds if measuring took a tenth of a second, 20 seconds if it took 1 second, 2 minutes if it took 6 to 30
    seconds, and beyond that 4 times as long as it took. Large folders are measured by up to 4 processes at once, and
    resting uses the wall-clock time you waited.
  - On a hard drive at least 2 seconds, and 50 times as long as it took, to spare the drive: 50 seconds for 1 second, and an hour for
    72 seconds or more. Only if measuring took over 15 minutes is it longer: 4 times as long as that. So a very large folder that
    keeps changing while you look at it can keep the drive busy for up to a fifth of the time. If other programs
    kept the drive busy meanwhile, that time counts too. The rest goes on while Nautilus is closed, up to 7 days,
    until the drive is unplugged or the computer restarts (except on ZFS or Linux older than 5.15).
  - ZFS doesn't tell which kind of drive it uses. If the computer has a hard drive, it is treated like one.
- **Its own folder.** Where this keeps the sizes, in `~/.cache`, changes show after a click.
- **Renamed folders.** A renamed folder is measured again, so a large one can show `…` for a while (in Nautilus 50 and later the old size stays shown meanwhile).
- **exFAT and FAT on hard drives.** Common on USB drives. Folders there aren't measured and show
  what they do in the Size column: these formats don't tell where on the disk things are, so the drive would have to
  jump for every folder inside. With some older drivers, exFAT and NTFS look the same. Then NTFS is measured only if
  the system says that it is NTFS, which it normally does. On SSDs, memory cards and USB sticks they are measured.
  On FAT, exFAT, and disks using user-space drivers (such as older NTFS or exFAT drivers), Linux can renumber a folder while it is
  being read, so a folder swapped for another while it is being measured isn't caught until the next measurement. Some
  USB cases, and most virtual machines, make an SSD look like a hard drive. Then it is treated like one.
- **Nautilus 50 and thousands of folders on a hard drive.** The first time, Nautilus counts the items in every folder for its
  own Size column before it asks for sizes. For 2,000 folders that took 17 s in our test, and until then the
  column is empty. If you don't need the numbers of items, turn off "Count Number of Files in Folders" in
  Nautilus's preferences: then all sizes showed after 2 s, and the drive has less to do.
- **Busy hard drives.** Other programs get the disk first, if your system's disk scheduler goes by
  priorities. While one keeps it busy without a
  pause, such as a backup, new sizes may not show until that is done.
- **Several windows.** Measuring stops soon after a window is closed or the column is hidden.
  But if one window is in grid view and another shows a list, the folders in
  the grid may be measured too.
- **Grid view.** Sizes are for the list. Nautilus offers Total Size for the text under icons
  too, but nothing shows there.
- **Network drives.** Nothing on them is measured, however they are connected, and you see the same as
  in the Size column. If the number of items in such a folder changes, it may take F5 to show here. That is on purpose, as one person's
  folder sizes would be work for a server that others need too. The same goes for folders that
  can have a server behind them without saying so: those made by mergerfs, overlay, or programs for
  encrypted folders, even if that is your whole home folder. A disk image mounted as if it were a disk —
  whether from a server, as with iSCSI, or from an image file stored on one — can't be told from a real one.
  A disk of your own that is mounted inside a folder on a server isn't measured
  either, as the way to it leads through the server. If the whole system starts from a server, its local disks
  are still measured. If a network drive is connected right over a
  folder that is being measured, it may be asked about a few folders before measuring stops. If your home folder is on a server, so are the extension's own files.
- **Hard links.** If a folder holds a file with more than one name and that file is changed
  through a name outside the folder, the new size shows when you click in the folder. If the
  extra name outside was created after the folder was already scanned, press F5 instead
  (Linux doesn't report new outgoing hard links to the original folder).
- **A second window inside.** If one window is inside a folder that another window shows, its size
  there updates by itself only if there are other folders next to it. Otherwise, click.
- **Other disks.** Other local disks mounted inside a folder (such as another partition or a USB
  drive), non-overlapping bind mounts from outside the folder, Btrfs parts (subvolumes) mounted
  separately or in their natural place inside a parent subvolume (such as `/.snapshots`), and
  folders or files mounted back onto themselves (for example to make them read-only) are each
  counted once. If a disk, folder, or file is mounted a second time inside the same folder, or
  out-of-place mounts overlap (such as a top-level Btrfs mount or a Btrfs subfolder bind-mounted
  elsewhere), the extra mount is skipped and the folder is marked `≥` rather than counting it
  twice or risking a wrong size.
- **Btrfs.** Subvolumes that aren't mounted separately, such as snapshots, aren't counted, and
  folders containing them are marked `≥`.
- **Unreadable folders.** Folders your account can't open — or that contain something it can't open — are marked `≥`.
  Readable folders inside still update by themselves, while changes inside unreadable parts can't be watched
  and show after a click. Rootless container tools such as Podman, Toolbox and Distrobox
  keep files under your home folder belonging to other user IDs, so your home folder usually shows
  `≥` if you use them.

If the column is missing or wrong, run `nautilus -q`, then start `nautilus` from a
terminal: errors from the extension are printed there.

## Compared with the others

These are all the Nautilus extensions for folder sizes that we could find, each as you get it by
following its own instructions, on 30 December 2026.

### What each one is

| | In short | Good if you want |
|---|---|---|
| **This one** (1.4.0; the speeds below are of 1.3.5) | One column and nothing else. Measures while you look at it, keeps it up to date, and spares hard drives and servers | sizes that keep themselves up to date, [within limits](#limits), without setting anything up |
| [show-folder-size-nautilus](https://github.com/doggylover314/show-folder-size-nautilus) (1.2.0) | A column with a lot around it: packages, automatic updates, settings, measuring ahead of time, KDE | an installation without a terminal, updates with the system's, or sizes ready before you look |
| [nautilus-foldersize](https://github.com/kodejeet/nautilus-foldersize) (after 0.2.1) | The size of the folders you select, in the bar at the bottom, and a column | the size of a selection, in grid view too |
| [nautilus-extensions-pack](https://github.com/ihpled/nautilus-extensions-pack) (1.1.0) | One of 15 additions to Nautilus. Writes sizes into its own Size column, next to the number of items | no extra column, in the newest Nautilus, and a quick figure: it stops counting after 2 seconds, and the menu gives the exact size |
| [foldersize](https://github.com/nautilus-extensions/foldersize) (0.4.0) | A column for Nautilus, Caja and Nemo, with settings and an off switch in the menu | the same in several file managers |
| [nautilus-folder-size](https://github.com/Castore1977/nautilus-folder-size) | A small column around `du`, in Italian | something simple, with "measure again" in the menu |
| [nautilus-all-folder-size-calculation](https://github.com/ismdevteam/nautilus-all-folder-size-calculation) (1.2) | A small column in MB | a very small extension to read or build on. For now, subfolders count far too little |

### How they behave

| | What the size is | Sorts by it | When something changes | When you look away | Network drives | Nautilus |
|---|---|---|---|---|---|---|
| **This one** | contents of the files | yes | updates by itself, at any depth | stops | left alone | 43 and later |
| show-folder-size-nautilus | contents of the files | yes | updates by itself: one level deep, and at any depth in folders with up to 32 folders inside | carries on, to have the sizes ready | measured, but not `smb://` | 3.x to 51 |
| nautilus-foldersize | space on the disk | no, by the text: 9 KiB comes after 1 GiB | when you reload | stops | left alone | 43 and later; slow and uneven in 48 in our test |
| nautilus-extensions-pack | contents of the files, up to 2 seconds or 50,000 of them; then `>` | yes | when you reload, after 90 seconds | stops | not measured | 50 and 51 |
| foldersize | contents, and a little for each folder | yes | after an hour, or with "recalculate" in the menu | carries on | measured, `smb://` too | up to 48 |
| nautilus-folder-size | space on the disk | no, by the text | when you reload, after a minute, or with "recalculate" | carries on | measured, but not `smb://` | 43 and later |
| nautilus-all-folder-size-calculation | whole MB, mostly too small | yes | when you reload, if something directly inside was added or removed | Nautilus stands still until it is done | measured, but not `smb://` | 3.38, 43 and 48 |

Where the space on the disk is shown, many small files count for more, and files with holes for less. Neither
is wrong. The last column is what each project says. foldersize doesn't say; it asks for the interface
that Nautilus had up to 48. Hard drives are the biggest difference that
doesn't show in this table: only this one treats them differently from SSDs.
[Each feature next to show-folder-size-nautilus](COMPARISON.md#features-next-to-show-folder-size-nautilus),
the project most like this one, is in a separate file.

### How fast they are

The time from opening a folder until all its sizes show, and the biggest differences in what it costs meanwhile. Best in **bold**.
What this one loses is also listed below the table.
No version of Nautilus runs all of them, so there are two groups; compare within a group.

| | Home folder, SSD | 2,000 small folders, SSD | Home folder, hard drive | Longest freeze, SSD | Hard drive's speed left for others | A change inside shows after, SSD | Extra requests to a server | Memory added |
|---|---|---|---|---|---|---|---|---|
| *Nautilus 48* | | | | *Nautilus alone: 0.2 s* | | | | |
| **This one** | **0.5 s** | 1.5 s | **5 s** | **0.2 s** | **100%** | **0.05 s** | **none** | 31 MB |
| show-folder-size-nautilus | 0.6 s | 2.1 s | 27 s | 0.5 s | 3% | 1 s ¹ | 632 | 20 MB |
| foldersize | 0.7 s | 2.9 s | 27 s | 0.5 s | 3% | not by itself | 260 | 20 MB |
| nautilus-folder-size | 0.6 s | 8.4 s | 27 s | **0.2 s** | 3% | not by itself | 302 | **19 MB** |
| nautilus-foldersize ³ | over 6 s | over 12 s | 32 s | 6.3 s | 87% | not by itself | **none** | 23 MB |
| nautilus-all-folder-size-calculation ² | 0.8 s | **1.4 s** | 29 s | 1.1 s | 49% | not by itself | 352 | **19 MB** |
| *Nautilus 50* | | | | *Nautilus alone: 0.2 s* | | | | |
| **This one** | **0.5 s** | 1.4 s | **4 s** | **0.2 s** | **100%** | **0.04 s** | **none** | 32 MB |
| show-folder-size-nautilus | 0.6 s | 1.9 s | 28 s | 0.5 s | 4% | 1 s ¹ | 632 | **22 MB** |
| nautilus-foldersize | 1.8 s | about 2 minutes ⁴ | 31 s | **0.2 s** | 18% | not by itself | **none** | 29 MB |
| nautilus-extensions-pack | 1.1 s | **1.1 s** ⁵ | 8 s ⁵ | **0.2 s** | 56% | not by itself | 80 | 24 MB |

¹ One level down. In a folder with 130 folders inside, it didn't notice a change 12 levels down.
<br>² It measures inside Nautilus without starting anything, which is quick for small folders; on the hard drive Nautilus
stood still for all of the 29 s. It adds up subfolders wrongly, so none of the 22 sizes in the home folder was right.
<br>³ It is developed and tested mainly in 50, and does much better there.
<br>⁴ Reckoned: about 220 had shown after 12 s.
<br>⁵ It only measures the rows on the screen, about 200, and stops after 2 seconds each. In the home folder on the
hard drive 2 of the 22 sizes were cut off like that.

All other sizes shown were right.

**Where this one is behind:** on a hard drive, changes can take long to show, as each folder rests after it was
measured. If that took 4 s, a change just after it shows 200 s later, and nothing marks the old size meanwhile.
It shows no sizes on network drives, or on hard drives with exFAT or FAT;
show-folder-size-nautilus, foldersize and nautilus-folder-size do. In Nautilus 48, with every processor core busy, the home folder takes
2.0 s, against 1.0 to 1.5 s for four others. A few huge folders on a hard drive take about 2 s, against 1.4 s for the two fastest. In Nautilus 48, the first
size in the home folder on a hard drive showed after 0.6 s, against 0.3 to 0.4 s for three others. It uses the most
memory, 32 MB against 19 to 29, and in the 1.3.5 measurements for big folders about twice the processor time of the thriftiest, as it
looked at each folder twice to be sure that nothing changed meanwhile.

The home folder has 81,000 files in 22 folders. The hard drive is **simulated**, and how long it takes depends on
how scattered the files are: on another disk made in the same way this one took 12 s, and
show-folder-size-nautilus 36. "Extra requests" is what a network drive with a few folders got asked beyond what
Nautilus asks without any extension. They are the price of showing sizes there. [All 30 measurements](COMPARISON.md), and
[how to repeat or dispute them](benchmark/README.md).

## Development

Written and reviewed with a mix of AI models (Opus 5.5, Opus 5.6, Sonnet 5.6, Fable 5.2, and Gemini).

`make check` needs `make`, `pytest`, `shellcheck` and the bindings. The tests use real
folders and processes with a stand-in for Nautilus, and run on Debian 13, Ubuntu 24.04
and Ubuntu 26.04. `tests/window.sh` checks in a real Nautilus that sizes stay right, in 43, 46, 48, 50 and 51 on
GitHub. All but 43 were also checked by hand, with a Samba share and a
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
  long as that took, up to an hour. While the helper is paused for a newer request, that doesn't
  count as work. But waiting for a backup to leave it a turn does: it can't be told from a slow
  drive, and a longer rest is right for a busy one. A hard drive mounted inside a folder counts too.
  Failed scans, and hard-drive scans stopped by an inside mount change when no local disk inside
  changed and an earlier size stays shown as `≥` (already `≥` or now marked `≥`), rest in memory
  using elapsed time without saving a stale size or rest to disk; resting hard-drive folders also
  keep resting across non-disk mount changes inside them (just as with file edits during rest).
  Scans interrupted by leaving a folder or hiding the column don't rest.
- **Rests outlive Nautilus.** It ends soon after its last window is closed. Without a saved rest,
  opening a folder again read it all from the drive again. Linux gives each disk a new number when
  it is plugged in, so a rest doesn't count for a drive that was away: another computer may
  have changed it.
- **Closed windows.** Nautilus doesn't tell when a window is closed. A check every second
  ends a helper that nobody is waiting for, so that a USB drive can come to rest.
- **No exFAT or FAT on hard drives.** Linux makes up the inode numbers there, so they say nothing
  about the order on the disk. In a test with 2,000 folders on a simulated drive, no order was
  faster than another, nor were 4 or 8 processes. USB sticks claim to be spinning
  too, but also to be removable, which USB hard drives
  normally don't. That wasn't tried on real ones.
- **Only local filesystems.** Up to 1.3.4, shares were measured politely: one process, rests of up
  to an hour. But a server sees everybody's requests added up, and no client can see those. So now
  only local disks and known read-only or in-memory filesystems (`erofs`, `iso9660`, `squashfs`, `udf`,
  `tmpfs`, `ramfs`) are measured, and unknown ones are not. In a test
  with a share that counts what it is asked, Nautilus asked as much with this as
  without. What is mounted inside a local folder without being a disk
  isn't even asked what it is.
- **Disks inside a folder.** Hidden mounts covered by another mount are ignored by following the
  mount hierarchy, and the remaining mounts inside a folder are planned in one shallowest-first pass
  (widest root first on ties). Separate local disks, disjoint bind mounts, non-overlapping or in-place
  nested Btrfs subvolumes, and folders or files mounted back onto themselves are each counted once; any
  duplicate, overlapping, or unmeasured mount (other than system pseudo-filesystems such as
  `/proc` or empty `autofs` points, unless those have non-system mounts beneath them) marks the
  folder `≥`.
- **What changed meanwhile.** Each level of a folder is watched before the helper reads it,
  so changes that happen during measuring are caught without needing a second full scan.
- **Renamed folders.** Nautilus 50 doesn't tell extensions that a file was renamed, as
  older versions did, so the extension looks for that itself.
- **Links.** A folder can be opened through a link that leads to a share, so links are
  followed first, one step at a time and never into a share. In Fedora's Atomic versions, such as
  Silverblue, the root filesystem itself is an overlay called `composefs` (or `composefs` directly) at `/` and `/home` a link in it, so links there are
  followed too. Those in other overlays aren't, as they can be on a server.
- **inotify directly.** With thousands of directories that needs less time and memory than
  Gio's monitors.
- **`update_file_info`, not `update_file_info_full`.** The documented asynchronous
  method, when it says that work is in progress, makes Nautilus handle one file at a
  time and holds up other extensions.
- **Whether a list is in view.** Nautilus's setting says which view was chosen last, in any
  window, and the other windows keep theirs. But every list view holds a reference to the
  extension's column for as long as it exists, so the extension counts those. If a future
  Nautilus holds them differently, `bench.sh changes` shows it, and GitHub tries that every week in the
  newest Nautilus. But GitHub stops doing so after 60 days without a change to this project, until somebody turns it on again.
- **No GTK access.** Apart from counting who holds the column, only the public extension API is
  used, so changes to Nautilus's
  widgets can't break it.
