# The full comparison

The [main README](README.md#compared-with-the-others) says what matters most about each extension for
folder sizes. This has the rest: all measurements, and each feature next to the project most like this one.

Versions are what you get by following each project's own instructions on 30 December 2026; the exact ones are in
[products.sh](benchmark/products.sh). Everything needed to repeat or dispute the numbers is in
[benchmark](benchmark/README.md). If your project is here and something is wrong or has
become better, please [say so](https://github.com/tdoggette/folder-size-nautilus/issues).

## Measurements

Each number is the middle one of 3 runs. Differences of less than about 0.1 s mean little, as the runs vary by that
much. The 30 rows were chosen by [a rule](benchmark/README.md#what-is-measured). The test folders were
new to all of them.

"Alone" is Nautilus without an extension, and "added" is what an extension needs on top of
that. Times count from opening the folder. Except after a restart, nothing in it had been
read before.

### In Nautilus 48

| | Disk | | This one | show-folder-size-nautilus | foldersize | nautilus-folder-size | nautilus-all-folder-size-calculation | nautilus-foldersize |
|---|---|---|---|---|---|---|---|---|
| 1 | SSD | Home folder: first size | 0.20 s | 0.17 s | 0.18 s | 0.21 s | 0.84 s | 1.63 s |
| 2 | SSD | Home folder: all sizes | 0.49 s | 0.63 s | 0.67 s | 0.62 s | 0.84 s | not finished |
| 3 | SSD | 2,000 small folders: first size | 1.37 s | 2.06 s | 1.64 s | 1.22 s | 1.37 s | 9.18 s |
| 4 | SSD | 2,000 small folders: all sizes | 1.52 s | 2.06 s | 2.87 s | 8.45 s | 1.37 s | not finished |
| 5 | SSD | 8 folders of 25,000 files: first size | 0.29 s | 0.34 s | 0.42 s | 0.35 s | 1.26 s | 1.80 s |
| 6 | SSD | 8 folders of 25,000 files: all sizes | 0.54 s | 0.50 s | 0.49 s | 0.48 s | 1.26 s | 3.35 s |
| 7 | HDD | Home folder: first size | 0.62 s | 0.32 s | 0.37 s | 0.37 s | 29.3 s | 1.95 s |
| 8 | HDD | Home folder: all sizes | 4.64 s | 27.3 s | 27.0 s | 27.3 s | 29.3 s | 32.3 s |
| 9 | HDD | 2,000 small folders: first size | 2.02 s | 1.96 s | 2.14 s | 1.92 s | 3.72 s | 8.52 s |
| 10 | HDD | 2,000 small folders: all sizes | 2.73 s | 3.19 s | 4.67 s | 9.32 s | 3.72 s | not finished |
| 11 | HDD | 8 folders of 25,000 files: first size | 0.82 s | 1.00 s | 1.42 s | 0.99 s | 2.06 s | 2.23 s |
| 12 | HDD | 8 folders of 25,000 files: all sizes | 1.87 s | 1.36 s | 1.78 s | 1.36 s | 2.06 s | 4.87 s |
| 13 | SSD | Home folder: all, after restarting Nautilus | 0.17 s | 0.17 s | 0.30 s | 0.28 s | 0.35 s | not finished |
| 14 | SSD | 2,000 small folders: all, after restarting Nautilus | 1.11 s | 2.33 s | 3.20 s | not finished | 1.06 s | not finished |
| 15 | SSD | 8 folders of 25,000 files: all, after restarting Nautilus | 0.17 s | 0.16 s | 0.30 s | 0.22 s | 0.59 s | 5.08 s |
| 16 | SSD | Home folder: all sizes while every processor core is busy | 2.03 s | 1.04 s | 1.01 s | 1.28 s | 1.52 s | not finished |
| 17 | SSD | Home folder: longest freeze (alone: 0.05 s) | 0.04 s | 0.04 s | 0.05 s | 0.04 s | 0.69 s | 0.34 s |
| 18 | SSD | 2,000 small folders: longest freeze (alone: 0.16 s) | 0.18 s | 0.53 s | 0.45 s | 0.17 s | 0.20 s | 6.26 s |
| 19 | SSD | 8 folders of 25,000 files: longest freeze (alone: 0.05 s) | 0.04 s | 0.04 s | 0.04 s | 0.05 s | 1.06 s | 0.34 s |
| 20 | SSD | Time for a change 1 level down to show | 0.05 s | 1.04 s | never | never | never | never |
| 21 | SSD | Time for a change 12 levels down to show | 0.04 s | never | never | never | never | never |
| 22 | SSD | Home folder: reads per second left for another program (alone: 42,949) | 44,321 | 43,837 | 44,179 | 43,642 | 42,542 | 40,106 |
| 23 | HDD | Home folder: reads per second left for another program (alone: 89) | 89 | 3 | 3 | 3 | 44 | 77 |
| 24 | HDD | Disk reads in the 6 s after leaving the home folder | 0 | 1,191 | 1,187 | 1,183 | 1,221 | 0 |
| 25 | SSD | Home folder: processor time added | 0.68 s | 0.36 s | 0.52 s | 0.41 s | 0.45 s | 10.93 s |
| 26 | SSD | 2,000 small folders: processor time added | 0.72 s | 1.47 s | 1.61 s | 9.16 s | 0.20 s | 5.66 s |
| 27 | SSD | 8 folders of 25,000 files: processor time added | 1.47 s | 0.80 s | 1.11 s | 0.84 s | 1.01 s | 7.96 s |
| 28 | SSD | 2,000 small folders, column hidden: processor time added | 0.14 s | 1.33 s | 1.35 s | 6.72 s | 0.18 s | 1.87 s |
| 29 | SSD | A file inside changing 10 times a second for 20 s: processor time added | 0.20 s | 0.00 s | 0.01 s | 0.00 s | 0.00 s | 1.02 s |
| 30 | SSD | Home folder: most memory added, helper processes included | 31 MB | 20 MB | 20 MB | 19 MB | 19 MB | 23 MB |

Next to show-folder-size-nautilus, this one is ahead on 16 rows, level on 3 (13, 17 and 19) and behind on 11: 1, 6, 7, 9, 12,
15, 16, 25, 27, 29 and 30. In rows 1, 5, 6, 9, 15 and 22 the difference is too small to
mean anything; that leaves 14 ahead and 7 behind.

nautilus-foldersize is developed and tested mainly in 50, and does much better there. In 48 it varied from run to
run: all sizes in the home folder came once within the 6 s of row 2 and twice not, and one of the three times with 2,000 folders on
the SSD nothing showed. It was measured after the others, on the same disks. nautilus-extensions-pack doesn't load in 48.

### In Nautilus 50

| | Disk | | This one | show-folder-size-nautilus | nautilus-foldersize | nautilus-extensions-pack |
|---|---|---|---|---|---|---|
| 1 | SSD | Home folder: first size | 0.23 s | 0.18 s | 0.38 s | 0.48 s |
| 2 | SSD | Home folder: all sizes | 0.48 s | 0.63 s | 1.76 s | 1.12 s |
| 3 | SSD | 2,000 small folders: first size | 1.28 s | 1.94 s | 1.19 s | 1.08 s |
| 4 | SSD | 2,000 small folders: all sizes | 1.44 s | 1.94 s | not finished | 1.08 s |
| 5 | SSD | 8 folders of 25,000 files: first size | 0.26 s | 0.31 s | 0.67 s | 0.47 s |
| 6 | SSD | 8 folders of 25,000 files: all sizes | 0.55 s | 0.47 s | 1.51 s | 1.53 s |
| 7 | HDD | Home folder: first size | 0.49 s | 0.53 s | 0.51 s | 0.79 s |
| 8 | HDD | Home folder: all sizes | 3.93 s | 27.5 s | 30.8 s | 8.10 s |
| 9 | HDD | 2,000 small folders: first size | 17.3 s | 17.1 s | 17.2 s | 10.0 s |
| 10 | HDD | 2,000 small folders: all sizes | 17.6 s | 19.3 s | not finished | 10.0 s |
| 11 | HDD | 8 folders of 25,000 files: first size | 0.87 s | 0.97 s | 1.14 s | 0.78 s |
| 12 | HDD | 8 folders of 25,000 files: all sizes | 2.04 s | 1.30 s | 2.22 s | 2.32 s |
| 13 | SSD | Home folder: all, after restarting Nautilus | 0.14 s | 0.16 s | 1.53 s | 0.46 s |
| 14 | SSD | 2,000 small folders: all, after restarting Nautilus | 0.88 s | 2.12 s | not finished | 0.90 s |
| 15 | SSD | 8 folders of 25,000 files: all, after restarting Nautilus | 0.16 s | 0.14 s | 1.01 s | 0.86 s |
| 16 | SSD | Home folder: all sizes while every processor core is busy | 1.98 s | 1.15 s | 1.88 s | 1.99 s |
| 17 | SSD | Home folder: longest freeze (alone: 0.03 s) | 0.01 s | 0.01 s | 0.09 s | 0.03 s |
| 18 | SSD | 2,000 small folders: longest freeze (alone: 0.18 s) | 0.19 s | 0.54 s | 0.19 s | 0.20 s |
| 19 | SSD | 8 folders of 25,000 files: longest freeze (alone: 0.02 s) | 0.02 s | 0.01 s | 0.10 s | 0.02 s |
| 20 | SSD | Time for a change 1 level down to show | 0.04 s | 1.04 s | never | never |
| 21 | SSD | Time for a change 12 levels down to show | 0.04 s | never | never | never |
| 22 | SSD | Home folder: reads per second left for another program (alone: 42,047) | 42,754 | 42,097 | 42,035 | 43,728 |
| 23 | HDD | Home folder: reads per second left for another program (alone: 89) | 89 | 4 | 16 | 50 |
| 24 | HDD | Disk reads in the 6 s after leaving the home folder | 0 | 1,229 | 0 | 0 |
| 25 | SSD | Home folder: processor time added | 0.64 s | 0.36 s | 0.30 s | 0.54 s |
| 26 | SSD | 2,000 small folders: processor time added | 0.59 s | 1.64 s | 0.33 s | 0.09 s |
| 27 | SSD | 8 folders of 25,000 files: processor time added | 1.40 s | 0.81 s | 0.72 s | 1.14 s |
| 28 | SSD | 2,000 small folders, column hidden: processor time added | 0.02 s | 1.49 s | 0.07 s | 0.09 s |
| 29 | SSD | A file inside changing 10 times a second for 20 s: processor time added | 0.17 s | 0.00 s | 0.02 s | 1.29 s |
| 30 | SSD | Home folder: most memory added, helper processes included | 32 MB | 22 MB | 29 MB | 24 MB |

Next to show-folder-size-nautilus, this one is ahead on 18 rows here, level on 1 (17) and behind on 11: 1, 6, 9, 12, 15, 16, 19,
25, 27, 29 and 30. In rows 1, 5, 6, 7, 13, 15, 19 and 22 the difference is too small to
mean anything; that leaves 14 ahead and 7 behind.

foldersize doesn't load in Nautilus 50. The other two of the first table do, but weren't measured there.

### Notes

- **Home folder:** 22 folders with 81,000 scattered files, 47 GB in all. **Small
  folders:** 4 to 16 files each.
- **SSD:** a virtual disk with about 42,000 random reads a second.
- **HDD:** simulated. A small program answers each read only after the time a 7,200 rpm
  drive needs to move its head and wait for the platter: about 89 random reads and 130 MB a
  second. It is a model, not a real drive.
- **Right or not:** every size shown agreed with what the extension says it means, but for
  nautilus-all-folder-size-calculation (right for none of the 22 folders at home, none of the 8 large and 1,303 of the 2,000 small
  ones) and nautilus-extensions-pack, which cut off 2 of the 22 at home on the hard drive after its 2 seconds, and
  says so with a `>`.
- **nautilus-extensions-pack** measures only the rows on the screen. With 2,000 folders that is about 200, so its rows 3, 4, 9,
  10, 14, 18, 26 and 28 are for a tenth of the work.
- **nautilus-all-folder-size-calculation** measures inside Nautilus, which stands still meanwhile. On the hard drive
  that took about 29 s, and Nautilus had to be killed after rows 23 and 24. It also had to be killed once with nautilus-foldersize in 48, with the
  2,000 folders on the SSD. The rows for freezes are on the SSD.
- **"Not finished":** in most of the runs, not all sizes had shown when the test ended: after 6 s in row 2, 12 s in rows 4 and 16,
  40 s in row 10, and 5 s in rows 13 and 14. Most show later. A run that didn't finish counts as slower than all that did.
- **Rows 9 and 10 in Nautilus 50:** Nautilus itself needs those 17 s. It first counts the items in all 2,000 folders for its Size column,
  and only then asks extensions. nautilus-extensions-pack doesn't wait for all of that. With the counting turned off in
  Nautilus's preferences, all sizes showed after 1.7 s with this one, 2.5 s with show-folder-size-nautilus and 1.0 s with
  nautilus-extensions-pack; nautilus-foldersize had shown about 380 after 20 s. On another disk made in the same way
  nautilus-extensions-pack took 2.2 to 2.9 s with the counting on, not 10. Both are at the end of the
  [results for 50](benchmark/results/1.3.5-nautilus-50.txt).
- **Row 8** varies a lot with where the files happened to end up on the disk. The two tables use different disks. On one
  made earlier this one took 12 s, and show-folder-size-nautilus 36 (both at the end of the
  [results for 48](benchmark/results/1.3.5-nautilus-48.txt)).
- **Row 12:** this one reads a hard drive with one process, to spare it. The others use 2 to 10 at a time.
- **Row 16:** this one lets other programs go first, so it takes longer when they never
  pause.
- **Rows 20 and 21:** the change is made in a folder with 130 directories inside. show-folder-size-nautilus
  waits 1 s on purpose, to collect changes. It watches all levels only in folders
  with up to 32 directories, where it would notice 21 as well. In a folder of this size, it notices the change
  12 levels down when the folder is next shown. "Never" is within 4 s; the others notice when the folder is opened or reloaded.
- **Rows 22 and 23:** another program reads at random for 6 s from when the folder is
  opened. Letting it go first has a price: on a busy hard drive, sizes take longer to show. The result also depends on how Linux
  shares out the disk; this was with the `mq-deadline` scheduler.
- **Rows 25 to 27:** counted for 20 s from when the folder is opened. In the 1.3.5 measurements this one measured every
  folder twice, to catch what changed before it was watching.
- **Row 29:** the file is 2 levels down in the folder of rows 20 and 21. An extension that doesn't notice the change
  has nothing to do.
- **Row 30:** this one uses separate processes, which need memory of their own. They keep
  Nautilus responsive (row 18).

## Network drives

How often a small share was asked something in 5 seconds with its folder open, in the same test for all
([what came out](benchmark/results/1.3.5-shares.txt)). The second column is a share mounted inside a local folder.

| | The share's folder open | Mounted inside a folder in view |
|---|---|---|
| *Nautilus 48 alone* | 478 | 3 |
| **This one** | 478 | 3 |
| show-folder-size-nautilus | 1,110 | 622 |
| foldersize | 738 | 4 |
| nautilus-folder-size | 780 | 4 |
| nautilus-all-folder-size-calculation | 830 | 378 |
| nautilus-foldersize | 478 | 4 |
| *Nautilus 50 alone* | 77 | 3 |
| **This one** | 77 | 3 |
| show-folder-size-nautilus | 709 | 622 |
| nautilus-foldersize | 77 | 4 |
| nautilus-extensions-pack | 157 | 4 |

The share is a small stand-in for `sshfs`, not a real server. None of them froze Nautilus when it stopped answering.

## Features next to show-folder-size-nautilus

[That project](https://github.com/doggylover314/show-folder-size-nautilus) prompted the live updates and saved sizes here. It
does much more around the column: packages, updates, settings, indexing and KDE. This one is only the column.
Below is its version 1.2.0. Its development version has caught up with many small folders, and has rows 2 and 6 too.

| | | This | show-folder-size-nautilus |
|---|---|---|---|
| | **The column** | | |
| 1 | Sorts by real size | yes | yes |
| 2 | Sizes of files in the same column | yes | no, as Nautilus's Size column has them |
| 3 | Updates while you watch | any depth, up to 16,384 directories in all (or a quarter of your system's limit if that is lower), and a quarter of that per folder (including itself) | any depth in folders with up to 32 directories, otherwise the top level |
| 4 | Shows the last known sizes after a restart | up to 4,096 | up to 1,000,000, adjustable |
| 5 | File with several hard links | counted once, like `du` | counted for each link, like Properties |
| 6 | Folder that can't be fully read | marked `≥` | not marked |
| 7 | Shares opened in Nautilus, such as `smb://` | not measured, shows what the Size column does | not measured, blank |
| 8 | Shares mounted as folders | not measured, shows what the Size column does | measured |
| 9 | Share mounted inside a local folder | left out, not asked anything | included |
| 10 | Other disks mounted inside a folder | included, each once (except exFAT/FAT hard drives); duplicates and overlaps left out and marked `≥` | included |
| | **How it works** | | |
| 11 | Where the measuring is done | separate processes at low priority | 4 threads inside Nautilus, starting no other programs |
| 12 | Hard drives | read in stored order, one place at a time, at idle priority; then the folder rests for 50 times as long, mostly up to an hour. exFAT and FAT are left alone | no special handling; measures exFAT and FAT too |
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
| 25 | Nautilus versions | 43 and later; tried on 43, 46, 48, 50 and 51 | 3.x to 51; tried on 46 and 51 |
| 26 | Installing from a terminal | one command, on any distribution | a package, or a script on any distribution |
| 27 | What gets installed | one file in your home folder | the extension, two programs, a login entry and a package source; or just one file |
| 28 | Uninstalling | also removes the default column and saved sizes (per-folder column choices stay) | leaves the column ticked and the saved sizes |
