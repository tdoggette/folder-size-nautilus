# Changelog

What changed for people who use this. The newest version is first. To update, run the
[install command](README.md#install) again. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 1.4.0 (2027-01-02)

### Changed
- Simpler handling of disks mounted inside a folder. Separate local disks, non-overlapping bind mounts,
  Btrfs parts (subvolumes) mounted separately or in their natural place inside a parent subvolume (such as
  `/.snapshots`), and folders or files mounted back onto themselves are each counted once. Any duplicate
  or out-of-place overlapping mount inside the same folder — including a bind mount of a folder or file already
  inside it, an overlapping top-level Btrfs mount, or a broader mount of the same disk — is now skipped and marks the folder
  `≥` rather than counting it twice or risking a wrong size. Hard-drive folders that were resting under an older
  version are measured once more after updating.
- On systems with a hard drive, separate datasets of the same ZFS pool now take turns one at a time instead of being
  measured side by side.
- When mounts change inside a folder that is being measured, the old measurement stops right away. On a hard drive,
  if no local disk inside changed and the folder already has a size that is or becomes `≥` (for example, as
  containers start and stop), it keeps resting instead of waking the drive again; if it has no size yet, or a
  local disk inside is mounted, unmounted, or changed, it measures again.

### Fixed
- Pressing F5 during a folder's rest period now measures the folder once the rest ends instead of being ignored.
- Opening Trash, Recent, or network locations such as `smb://` no longer starts background measurements of
  previously opened local folders, and `/` is never measured.
- Moving a mount over an existing one (including moving a network share onto a local disk) or mounting a disk over
  a folder with other mounts inside it now follows what is actually mounted there, so hidden mounts can't leave
  files out and moved shares are recognised as such.
- A link pointing inside a network share with `..` steps in it no longer drifts back onto an unrelated local folder,
  and non-system mounts inside system folders such as a container's or chroot's `/dev` or `/proc` now mark the
  folder `≥` instead of being left out quietly.
- When a mount changes in a folder reached through a link, the extension notices the new target while measuring or
  once the folder is shown, without reading links on disk while it is idle and out of view; folders that weren't
  measured (such as network drives or exFAT hard drives) refresh properly after their mount changes.
- Repointing a link or mounting another disk over a folder so it no longer exists now shows `?` instead of keeping
  the old exact size or staying stuck on `…`.
- A failed measurement no longer saves an old size or long rest to disk, and resetting a folder's rest no longer
  leaves an older wait timer behind.
- When a mount changes during measuring, later mount changes are still noticed, old exact sizes aren't left showing,
  and hard-drive rest times are still respected.
- After an update, before you restart Nautilus, the running extension no longer keeps checking in the background
  for folders that aren't open, and a renamed folder in Nautilus 50 and later no longer flashes `?` while waiting
  for Nautilus to update its path.
- Running into the extension's own cache folder (`~/.cache/folder-size-nautilus`) or an unreadable folder such as
  `lost+found` no longer stops live updates for deeper readable folders.
- The helper now runs with the same Python interpreter Nautilus uses instead of whichever `python3` comes first on
  `PATH` (fixing NixOS and systems with tools such as `pyenv` or `conda`), and `install.sh` also checks
  `NAUTILUS_4_EXTENSION_DIR` when looking for Nautilus's Python bindings.
- Uninstalling while Nautilus is still running no longer recreates the saved sizes file before Nautilus restarts.
- A previously saved exact size is now marked `≥` as soon as an unmeasured mount is present inside the folder, even
  while the column is hidden.

## 1.3.10 (2027-01-01)

### Fixed
- Folders containing two mounts of the same disk no longer hide unmeasured mounts or a different disk mounted inside
  the second one without marking the total `≥`.
- A disk or Btrfs subvolume mounted inside itself is now skipped so it is counted once instead of being entered
  repeatedly, and folders between the two are marked `≥`. Different Btrfs subvolumes (such as a top-level pool or
  `.snapshots`) and broader mounts of the same disk are no longer mistaken for self-mounts.
- Hard-drive folders that are still resting after a Nautilus restart now notice disks, partitions on the same drive,
  or network shares mounted or unmounted inside them, before or after opening, instead of keeping an exact-looking
  size for up to an hour. Folders that were resting under an older version are measured once more after updating.
- A subfolder swapped for another folder on the same disk while being measured is no longer entered by mistake, except
  on FAT, exFAT, and FUSE disks whose folder numbers can change.
- In Nautilus 50, a renamed folder keeps showing its previous size instead of flashing back to `…` while it is
  measured again.
- Live updates for unrelated folders are no longer needlessly dropped while another folder is being refreshed near the
  watch limit, without slowing Nautilus down when many folders overlap.
- A folder replaced by a regular file or unmeasured mount is no longer queued again when a scan stops or before
  Nautilus refreshes the row.
- Links with a trailing slash are resolved properly, and repeated failures to start the helper no longer hit Python's
  recursion limit inside Nautilus.

### Changed
- Uses less memory and does less work when measuring large folders and checking the mount table.

## 1.3.9 (2027-01-01)

### Fixed
- Replacing a folder or repointing a symlink while it is being measured — even if the helper crashes or the folder is
  replaced with a regular file — no longer shows or saves the old folder's size or resting time under the new entry's
  name, or leaves a replaced folder showing `?`.
- Mounting or unmounting a filesystem inside a folder during a scan or while it rests no longer leaves an exact-looking
  size without `≥` for up to 2 minutes (SSD) or an hour (HDD).
- Folders replaced by a symlink just as they are opened or listed are no longer followed during measurement (directory
  entries are checked relative to the opened directory descriptor); a root folder deleted and recreated on the same
  disk before opening is caught by inode as well as device.
- Mount paths, sources or options containing carriage returns, vertical tabs or form feeds no longer break reading
  the mount table or cause a network share to look local; missing `/` entries no longer raise an error; deep non-cyclic
  symlink chains stop at 40 hops.
- Folders with tens of thousands of direct subdirectories no longer send unbounded watch lists that can stall Nautilus
  before the watch limit applies.
- Unmounting a hard drive from one waiting folder (or mounting one inside another) no longer lets a batch run multiple
  parallel processes on a spinning hard drive, and a non-spinning job no longer starts alongside a spinning job on the
  same disk; very large batches also account for mount lists in their size limit.
- Bind-mounted regular files from another disk no longer hide a mounted directory of the same disk or add a false `≥`;
  separate bind mounts of different folders from the same non-Btrfs disk are each counted; duplicate bind mounts inside
  another mounted disk no longer hide unmeasured mounts beneath them.
- A folder moved away and replaced while resting refreshes promptly on change instead of waiting out the old rest timer.
- A worker process dying unexpectedly (including with a broken pipe) no longer crashes the whole measuring batch; a
  failed subprocess launch releases stale watches.
- `install.sh` now handles `FolderSize::total` case-insensitively when adding or removing the default column, and
  cleans up temporary files if interrupted by `SIGINT`, `SIGTERM` or `SIGHUP`.
- `benchmark/session.sh` rejects an unexpected `≥` and mismatched units on exact-size checks; CI workflows now use
  `actions/checkout@v6`.
- Clarified the README notes on watch limits, minimum hard-drive rest time, Nautilus 50 renames, and Btrfs/bind-mount
  duplicate handling.

## 1.3.8 (2026-12-31)

### Fixed
- A hard drive mounted under `/run/media` (inside `/run`) or `autofs` no longer slows down `/` as if `/` were a hard
  drive, and no longer hides a second mount of the same disk elsewhere in the folder.
- A folder deleted just as measuring began now shows `?` instead of `0 bytes`.
- A symlink loop ending in `..` no longer resolves to its parent folder.
- Unmounting a hard drive while another folder was waiting could leave an earlier scan paused indefinitely.
- Navigating into a folder with the column hidden after expanding a subfolder from another view no longer keeps
  measuring that subfolder, and hiding the column or switching to grid view releases existing watches right away.
- The watch limit could be exceeded when watched folders were deleted or shared across entries.
- Repointing a symlink to an unmeasured folder now releases its watches, and repointing to another local folder
  updates the folder's identity right away.
- After an update before `nautilus -q`, Nautilus no longer retries the helper every 2 seconds or rewrites `sizes.json`.
- A forward clock jump during a failed scan no longer risks a crash or an oversized wait timer.
- Multi-device Btrfs, LVM and RAID arrays now track every underlying drive for saved hard-drive rests; an unreadable
  `removable` attribute no longer hides a spinning disk; escaped mount sources are decoded; `erofs` is recognized.
- On SSDs, the rest time after measuring a large folder now uses wall-clock time instead of adding up up to 4 processes.
- Saved sizes reject damaged boolean or fractional numbers, match the exact cache folder instead of a suffix, and
  serialize overlapping saves.
- Expanding more than 100 folders no longer clears the whole per-folder column cache at once.
- Documentation fixes: `nautilus-foldersize` URL, excluded nested filesystems, watch-limit wording, outbound hard
  links, and Nautilus 48 qualifier for HDD first-size timing.

### Changed
- Each level of a folder is now watched before it is read, removing the second confirming scan on SSDs and hard drives
  and avoiding mixed directory levels across parallel workers.
- Folders containing unmounted Btrfs subvolumes or reachable unmeasured mounts (such as network shares, `tmpfs`,
  `squashfs`, or exFAT/FAT hard drives) are now marked `≥` while still staying fully watched for their measured parts.
- `install.sh` checks the Nautilus version before installing bindings, verifies download syntax and SHA-256 checksums
  when published, reports whether you are already up to date or which versions changed, checks `/usr/local` and NixOS
  binding paths, supports Void Linux (`xbps-install`), and prints the manual command on immutable systems
  (`rpm-ostree`, `transactional-update`, NixOS).
- Releases attach `folder_size.py.sha256`.
- Hardened against future Nautilus changes by guarding GSettings schema lookups, `__grefcount__`, and dead-entry
  watch cleanup.
- Expanded `benchmark/session.sh` with checks for click-refresh on a hard-linked folder, per-folder column metadata,
  and raw sort order.

## 1.3.7 (2026-12-31)

### Fixed
- If a disk was mounted in two places inside a folder, and folders inside it were shown too, that disk could count
  twice in the folder's size, and stay that way.
- After an update, sizes could have been wrong until Nautilus was restarted, if the new version worked differently inside.
  That hasn't happened with this one. From now on nothing is measured until then: sizes already known stay, even if the folder has changed, and new
  folders show `?`. So run `nautilus -q` after each update.
- If the install command was run in a folder that holds a copy of this project, it installed that copy instead of the
  latest release.
- The README says more exactly how long large folders rest on an SSD, and which disks inside a folder aren't counted.

## 1.3.6 (2026-12-30)

### Fixed
- On Fedora Silverblue, Bazzite and others like them, nothing in the home folder was measured since 1.3.5 if it was opened
  as `/home/...`. This was tried with a copy of how disks are set up there, not on such a system.
- On hard drives, a folder could keep an old size many times longer than it should. If another folder was opened while it
  was being measured, the wait for that one counted as work, and the rest afterwards is 50 times as long.
- Measuring backups in which most files are hard links takes less memory.
- exFAT hard drives are also left alone if they are connected by an older driver, which makes them look like NTFS.

### Changed
- Tried on Nautilus 43 and 51 too. Nothing had to be changed for them.
- On hard drives, a folder that took long to measure now rests for an hour, not for up to a week. Only
  if measuring took over 15 minutes is it longer. So old sizes are replaced sooner, and the drive is read more often
  if such a folder keeps changing while you look at it, or you open it again after that. After this update, each folder on a hard drive is measured once more.

## 1.3.5 (2026-12-30)

### Removed
- **Network drives are no longer measured.** One person's folder sizes are work for a server that
  others need too. You see there what Nautilus's own Size column shows. The same goes for folders
  that can have a server behind them without saying so: mergerfs, overlay and encrypted ones,
  and for disks mounted inside a network drive.

### Changed
- On hard drives, large folders go on resting after Nautilus was closed, until the drive is unplugged or the
  computer restarts. In a test, opening a home folder again read a quarter of what it did before.
- Folders on hard drives with exFAT or FAT, and links, show what is in the Size column instead of `—`.
- Hard drives below LVM, encryption, RAID or Btrfs on several drives are recognised and spared. With ZFS,
  which doesn't tell what it uses, that happens if there is a hard drive in the computer.

### Fixed
- An exFAT hard drive or a network drive mounted over a folder that was already known was measured.
- When something was unmounted, the folder below it wasn't measured until F5.
- After opening a folder that was still being measured, those beside it were measured on for nobody.
- A folder with something mounted inside was measured again at every click.
- Damaged or impossible sizes in the saved file could keep the column from working.

## 1.3.4 (2026-12-29)

### Removed
- Folders on hard drives with exFAT or FAT aren't measured any more, as the drive has to jump for each
  folder inside. SSDs, memory cards and USB sticks still are.

### Changed
- Hard drives are spared more: one process reads at a time, and a folder rests 50 times as long as measuring
  it took. Large folders take longer there.

### Fixed
- Measuring went on after its window was closed or the column hidden. It ends in 2 to 3 seconds now.

## 1.3.3 (2026-12-25)

### Fixed
- Sizes stopped updating in one window when another was switched to grid view.

## 1.3.2 (2026-12-25)

### Fixed
- In Nautilus 50, the size of a renamed folder stopped updating, or stayed at `…`.

## 1.3.1 (2026-12-25)

### Fixed
- Sizes that could stay wrong: of a folder that was deleted and made again or replaced by another, of
  one that changed just after it was measured, while it was open, or while the column was hidden, and
  with a second window inside it.
- Nautilus could freeze when programs wrote without a pause, and on leaving a folder with thousands of
  folders.

## 1.3.0 (2026-12-24)

### Changed
- Much faster on hard drives: files are read in about the order in which they are stored.
- Large folders are measured by several processes at once, small ones are finished first.
- The column is right-aligned, like Nautilus's own.
- Uninstalling leaves nothing behind.

### Fixed
- Nautilus froze with more than 4,096 folders in view.
- Nothing was measured while every processor core was busy.
- Sizes could stay wrong after new folders were made during measuring, or after something was mounted.

## 1.2.0 (2026-12-24)

### Added
- Network drives (until 1.3.4).
- Changes show by themselves at any depth, in thousands of folders.

## 1.1.0 (2026-12-24)

### Added
- An installer in one line, and gentler reading from hard drives.

### Fixed
- Names that aren't valid text, on Ubuntu 26.04.

## 1.0.0 (2026-12-24)

- The Total Size column.
