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

| Distribution | Bindings |
|---|---|
| Debian, Ubuntu | `sudo apt install python3-nautilus` |
| Fedora | `sudo dnf install nautilus-python` |
| Arch | `sudo pacman -S python-nautilus` |

Then, in a copy of this repository:

```bash
make install
```

```bash
nautilus -q
```

The second command restarts Nautilus and closes its windows. In list view, open the
view options menu, choose **Visible Columns** and tick **Total Size**.

`make uninstall` removes it. The remembered sizes are in
`~/.cache/folder-size-nautilus`, which is safe to delete.

## What the column shows

| Text | Meaning |
|---|---|
| `1.2 GB` | Total size of the files inside. A file with several hard links counts once. |
| `≥ 1.2 GB` | Part of the folder can't be read, so the real total may be larger. |
| `…` | Being measured for the first time. |
| `—` | Not measured: a link, a network share or a system folder such as `/proc`. |
| `?` | Measuring failed or took over 10 minutes. |

This is the size of the files' contents, as in Nautilus's Properties, not the disk
space they occupy. Other local disks mounted inside a folder are included.

## Limits

- Changes are noticed by themselves up to 3 levels inside a folder, in at most 32
  directories of each. For anything deeper, click in the folder or press F5.
- A folder that takes long to measure is measured less often: at most every 2 minutes
  for the largest.
- Btrfs subvolumes that aren't mounted separately, such as snapshots, aren't counted.

## Testing

`make check` needs `pytest` and the bindings above. The tests use real folders and a
real `du`, with a stand-in for Nautilus itself.

Sorting, refreshing, cancelling and a folder of 3,000 subfolders were also checked by
hand in Nautilus 48.0, before live updates and remembered sizes were added. Those two
have only been tested by `make check`.

If the column is missing or wrong, run `nautilus -q`, then start `nautilus` from a
terminal: errors from the extension are printed there.

## Design notes

- **Sorting.** Nautilus sorts extension columns by comparing their text byte by byte.
  Each size starts with a fixed-width number written in invisible characters.
- **Processes, not threads.** The Python bindings hold Python's global lock while
  Nautilus is idle, which starves threads. `du` runs as a separate process instead.
- **`update_file_info`, not `update_file_info_full`.** The documented asynchronous
  method makes Nautilus handle one file at a time and holds up other extensions.
- **No GTK access.** Only the public extension API is used, so changes to Nautilus's
  widgets can't break it.

## Alternatives

[show-folder-size-nautilus](https://github.com/doggylover314/show-folder-size-nautilus)
is the closest: it has `.deb` and `.rpm` packages, and its live updates and saved sizes
prompted the ones here. From reading its 1.2.0 source, it differs in measuring folders
while the column is hidden, following mounts into network shares, and counting each hard
link separately.
