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
- Updates while you watch, and shows the last known size at once after a restart.
- Works only while the column is visible, at idle priority, and stops when you leave the
  folder.
- Goes easy on hard drives: one scan at a time on each spinning disk.
- Never touches network shares, which could freeze Nautilus.

| Text | Meaning |
|---|---|
| `1.2 GB` | Total size of the files inside. A file with several hard links counts once. |
| `≥ 1.2 GB` | Part of the folder can't be read, so the real total may be larger. |
| `…` | Being measured for the first time. |
| `—` | Not measured: a link, a network share or a system folder such as `/proc`. |
| `?` | Measuring failed or took over 10 minutes. |

This is the size of the files' contents, not the disk space they occupy. Other local
disks mounted inside a folder are included.

## Limits

- Changes are noticed by themselves up to 3 levels inside a folder, in at most 32
  directories of each. For anything deeper, click in the folder or press F5.
- A folder that takes long to measure is measured less often: at most every 2 minutes
  for the largest.
- Btrfs subvolumes that aren't mounted separately, such as snapshots, aren't counted.

If the column is missing or wrong, run `nautilus -q`, then start `nautilus` from a
terminal: errors from the extension are printed there.

## Compared with show-folder-size-nautilus

[That project](https://github.com/doggylover314/show-folder-size-nautilus) is the closest
alternative, and prompted the live updates and saved sizes here. Its version 1.2.0 next
to this one, in Nautilus 48.0:

| | This | show-folder-size-nautilus |
|---|---|---|
| 3,000 tiny folders, time to finish | 1.5 s | 2.9 s |
| The same, longest freeze | 0.09 s | 0.7 s |
| 8 folders of 25,000 files, time to finish | 0.43 s | 0.36 s |
| Slow disk, 600 small or 4 larger folders | same | same |
| Folders measured while the column is hidden | none | all |
| 1 MB file with two hard links | 1 MB | 2 MB, as in Properties |
| Folder that can't be fully read | `≥ 1.0 kB` | `1.0 kB` |
| Files | size shown | blank |
| Network shares mounted as folders | skipped | measured (from its source, not tried) |
| Lines of code in the extension | about 740 | about 2,050 |
| Packages | none | `.deb`, `.rpm` |

Times count from starting Nautilus, which needs 1.1 s for the 3,000 folders with no
extension. They are the median of 4 runs with the files already in memory. The slow disk
was a disk image limited to 120 reads a second. That doesn't imitate the time a real
drive's head takes to move, which is what scanning one folder at a time is meant to save.

## Development

`make check` needs `make`, `pytest`, `shellcheck` and the bindings. The tests use real
folders and processes with a stand-in for Nautilus, and run on Debian 13, Ubuntu 24.04
and Ubuntu 26.04. Nautilus 46, 48 and 50 were checked by hand. No network share or real
hard drive has been tried.

- **Sorting.** Nautilus sorts extension columns by comparing their text byte by byte.
  Each size starts with a fixed-width number written in invisible characters.
- **Processes, not threads.** The Python bindings hold Python's global lock while
  Nautilus is idle, which starves threads.
- **Many small folders.** Starting `du` for each costs more than measuring them. When
  over 16 are waiting, one helper process adds up the small ones together.
- **`update_file_info`, not `update_file_info_full`.** The documented asynchronous
  method makes Nautilus handle one file at a time and holds up other extensions.
- **No GTK access.** Only the public extension API is used, so changes to Nautilus's
  widgets can't break it.
