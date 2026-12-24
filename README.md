# Folder sizes for Nautilus

Adds a **Total Size** column to list view in Nautilus (GNOME Files), showing the
size of everything inside each folder. KDE's Dolphin can do this; Nautilus only
shows how many items a folder has.

- Sorts by real size, folders and files together.
- Updates while you watch, and shows the last known size at once after a restart.
- Measures only while the column is visible, at idle priority, and stops when you
  leave the folder.
- Never touches network shares, which could freeze Nautilus.

## Install

Needs Nautilus 43 or later, its Python bindings and GNU coreutils.

| Distribution | What to install |
|---|---|
| Debian, Ubuntu | `sudo apt install git make python3-nautilus` |
| Fedora | `sudo dnf install git make nautilus-python` |
| Arch | `sudo pacman -S git make python-nautilus` |

```bash
git clone https://github.com/tdoggette/folder-size-nautilus.git
```

```bash
make -C folder-size-nautilus install
```

```bash
nautilus -q
```

The last command restarts Nautilus and closes its windows. In list view, open the
view options menu, choose **Visible Columns** and tick **Total Size**.

To update, run `git -C folder-size-nautilus pull`, then the last two commands again.
`make -C folder-size-nautilus uninstall` removes it. The remembered sizes are in
`~/.cache/folder-size-nautilus`, which is safe to delete.

## What the column shows

| Text | Meaning |
|---|---|
| `1.2 GB` | Total size of the files inside. A file with several hard links counts once. |
| `≥ 1.2 GB` | Part of the folder can't be read, so the real total may be larger. |
| `…` | Being measured for the first time. |
| `—` | Not measured: a link, a network share or a system folder such as `/proc`. |
| `?` | Measuring failed or took over 10 minutes. |

This is the size of the files' contents, not the disk space they occupy. Other local disks mounted inside a folder are included.

## Limits

- Changes are noticed by themselves up to 3 levels inside a folder, in at most 32
  directories of each. For anything deeper, click in the folder or press F5.
- A folder that takes long to measure is measured less often: at most every 2 minutes
  for the largest.
- Btrfs subvolumes that aren't mounted separately, such as snapshots, aren't counted.

## Testing

`make check` needs `pytest` and the bindings above. The tests use real folders and a
real `du`, with a stand-in for Nautilus itself.

Sorting, live updates, remembered sizes, stopping when you leave and a folder of 3,000
subfolders were also checked in Nautilus 48.0. Network shares were not: only the code
that recognises them is tested, with a made-up mount table.

If the column is missing or wrong, run `nautilus -q`, then start `nautilus` from a
terminal: errors from the extension are printed there.

## Design notes

- **Sorting.** Nautilus sorts extension columns by comparing their text byte by byte.
  Each size starts with a fixed-width number written in invisible characters.
- **Processes, not threads.** The Python bindings hold Python's global lock while
  Nautilus is idle, which starves threads. `du` runs as a separate process instead.
- **Small folders.** Starting a process costs more than adding up a tiny folder, so
  those with up to 100 things inside are added up directly, one at a time between
  Nautilus's other work.
- **`update_file_info`, not `update_file_info_full`.** The documented asynchronous
  method makes Nautilus handle one file at a time and holds up other extensions.
- **No GTK access.** Only the public extension API is used, so changes to Nautilus's
  widgets can't break it.

## Alternatives

[show-folder-size-nautilus](https://github.com/doggylover314/show-folder-size-nautilus)
is the closest: it has `.deb` and `.rpm` packages, and its live updates and saved sizes
prompted the ones here. Version 1.2.0 next to this one, in Nautilus 48.0:

| | This | show-folder-size-nautilus |
|---|---|---|
| 3,000 tiny folders, time to finish | 1.5 s | 2.9 s |
| The same, longest freeze | 0.07 s | 0.7 s |
| 8 folders of 25,000 files, time to finish | 0.45 s | 0.40 s |
| Folders measured while the column is hidden | none | all |
| 1 MB file with two hard links | 1 MB | 2 MB, as in Properties |
| Folder that can't be fully read | `≥ 1.0 kB` | `1.0 kB` |
| Files | size shown | blank |
| Network shares mounted as folders | skipped | measured (from its source, not tried) |
| Packages | none | `.deb`, `.rpm` |

Times count from starting Nautilus, which needs 1.0 s for the 3,000 folders with no
extension. They are the median of 4 runs with the files already in memory; the freeze is
the longest wait for Nautilus to answer in 4 runs, 2 of them with nothing in memory. The
disk was an SSD-class virtual one; a spinning disk wasn't tried.
