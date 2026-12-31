# Changelog

What changed for people who use this. The newest version is first. To update, run the
[install command](README.md#install) again. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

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
