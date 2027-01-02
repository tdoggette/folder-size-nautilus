"""Unit tests for the parts that need no files or processes."""

import os
import random
import sys

import pytest

import folder_size as fs

MOUNTINFO = rb"""1 0 8:1 / / rw - ext4 /dev/sda1 rw
2 1 0:20 / /proc rw - proc proc rw
3 1 8:2 / /home rw shared:1 - ext4 /dev/sda2 rw
4 3 8:3 / /home/me/My\040Disk rw - exfat /dev/sdb1 rw
5 3 0:50 / /home/me/nas rw - nfs4 nas:/x rw
6 3 0:51 / /home/me/cloud rw - fuse.sshfs host: rw
7 3 8:2 /me/src /home/me/bind rw - ext4 /dev/sda2 rw
8 3 8:3 / /home/me/again rw - exfat /dev/sdb1 rw
9 1 7:0 / /snap/core/1 ro - squashfs /dev/loop0 ro
10 1 0:60 /@data /data rw - btrfs /dev/sdc rw
11 10 0:60 /@photos /data/photos rw - btrfs /dev/sdc rw
12 10 0:60 /@data /data/same rw - btrfs /dev/sdc rw
13 1 0:70 / /run/user/1/gvfs rw - fuse.gvfsd-fuse gvfsd-fuse rw
"""


@pytest.fixture
def mounts(tmp_path):
    source = tmp_path / "mountinfo"
    source.write_bytes(MOUNTINFO)
    for device, spinning in (("8:1", 0), ("8:3", 1)):
        disk = tmp_path / f"devices/disk{device[-1]}"
        (disk / "queue").mkdir(parents=True)
        (disk / "queue/rotational").write_text(f"{spinning}\n")
        (disk / "part").mkdir()
        (disk / "part/partition").write_text("1\n")
        (tmp_path / "block").mkdir(exist_ok=True)
        (tmp_path / "block" / device).symlink_to(disk / "part")
    return fs.Mounts(source, tmp_path / "block")


def test_text_sorts_by_size():
    sizes = [0, 1, 999, 1000, 9_000_000, 10_000_000_000, 2 ** 59]
    sizes += [random.randrange(2 ** random.randrange(1, 60)) for _ in range(2000)]
    by_text = sorted(sizes, key=lambda size: fs.format_total(size).encode())
    assert by_text == sorted(sizes)


def test_more_than_fits_sorts_last():
    assert fs.format_total(2 ** 65).encode() >= fs.format_total(2 ** 64 - 1).encode()


def test_placeholders_sort_before_every_size():
    for text in (fs.PENDING, fs.UNKNOWN, fs.NOT_MEASURED, ""):
        assert text.encode() < fs.format_total(0).encode()


def test_partial_total_is_marked_and_still_sorts():
    assert fs.format_total(5000, partial=True).endswith("≥ 5.0\u00a0kB")
    assert fs.format_total(4999).encode() < fs.format_total(5000, True).encode()


@pytest.mark.parametrize("path, local", [
    ("/", True), ("/home/me", True), ("/home/me/My Disk/x", True), ("/data/photos", True),
    ("/proc/1", False), ("/home/me/nas", False), ("/home/me/nas/deep/er", False),
    ("/home/me/cloud/x", False), ("/home/me/nas2", True)])
def test_only_local_disks_are_measured(mounts, path, local):
    assert mounts.is_local(path) is local


def test_links_are_followed_but_not_into_a_share(mounts, monkeypatch):
    links = {"/home/me/a": "nas/x", "/home/me/b": "/home/./me/a/../y", "/c": "home/me",
             "/home/me/round": "round", "/home/me/up": "../../data/photos"}

    def readlink(path):
        assert not path.startswith("/home/me/nas/") and path != "/home/me/nas"
        if path not in links:
            raise OSError
        return links[path]

    monkeypatch.setattr(os, "readlink", readlink)
    for path, real in (("/", "/"), ("/home/me", "/home/me"), ("/c/a/z", "/home/me/nas/x/z"),
                       ("/home/me/b", "/home/me/nas/x"), ("/c/up/z", "/data/photos/z"),
                       ("/home/me/round/z", "/home/me/round/z")):
        assert mounts.real(path) == real
        assert mounts.real(path) == real   # remembered


@pytest.mark.parametrize("root, followed", [
    ("overlay composefs", True), ("overlay composefs:123", True), ("ext4 /dev/sda2", True),
    ("overlay overlayroot", False), ("nfs4 server:/root", False)])   # these can be on a server
def test_home_behind_a_link_in_the_system(tmp_path, monkeypatch, root, followed):
    """Fedora Silverblue and others like it: the system is an overlay, and /home a link."""
    (tmp_path / "mounts").write_text(
        f"1 0 0:30 / / ro - {root} ro\n"
        "2 1 8:3 /root/ostree/deploy/fedora/var /var rw - btrfs /dev/sda3 rw\n"
        "3 2 8:3 /home /var/home rw - btrfs /dev/sda3 rw\n"
        "4 3 0:40 / /var/home/me/merged rw - overlay overlay rw\n")
    links = {"/home": "var/home"}
    asked = []

    def readlink(path):
        asked.append(path)
        if path not in links:
            raise OSError
        return links[path]

    monkeypatch.setattr(os, "readlink", readlink)
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    real = "/var/home/me/x" if followed else "/home/me/x"
    assert mounts.locate("/home/me/x") == real and mounts.is_measured(real) == followed
    assert bool(asked) == followed   # a server isn't asked
    assert not mounts.is_measured("/usr/x") or root.startswith("ext4")
    asked.clear()
    assert mounts.real("/var/home/me/merged/x") == "/var/home/me/merged/x"
    assert not any(path.startswith("/var/home/me/merged") for path in asked)


def test_shares_are_recognised(mounts):
    assert mounts.others_inside("/home") == ["/home/me/nas", "/home/me/cloud"]
    assert mounts.others_inside("/home/me/nas") == []


@pytest.mark.parametrize("fstype", [
    "nfs", "nfs4", "cifs", "smb3", "ceph", "fuse.sshfs", "fuse.rclone", "fuse.gvfsd-fuse", "lustre",
    "autofs", "overlay", "fuse.mergerfs", "fuse.gocryptfs", "ecryptfs", "one of next year"])
def test_only_what_is_known_to_be_a_disk_here_is_measured(tmp_path, fstype):
    """The others are on a server, or can be."""
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:9 / /x rw - {fstype.replace(' ', '_')} server:/x rw\n")
    mounts = fs.Mounts(tmp_path / "mounts")
    assert mounts.is_measured("/y") and not mounts.is_measured("/x/y")
    assert not mounts.is_local("/x") and mounts.disks_inside("/") == []
    assert mounts.others_inside("/") == ["/x"]   # so the helper skips it


def test_exfat_is_left_alone_only_on_a_spinning_disk(mounts, tmp_path):
    assert not mounts.is_measured("/home/me/My Disk/x")
    assert mounts.is_measured("/etc") and mounts.is_measured("/home/me")
    assert mounts.disks_inside("/home/me") == []
    (tmp_path / "devices/disk3/queue/rotational").write_text("0\n")
    mounts._load()
    assert mounts.is_measured("/home/me/My Disk/x")


@pytest.mark.parametrize("found, measured", [("ntfs", True), ("exfat", False), (None, False)])
def test_exfat_by_way_of_fuse_is_left_alone_too(mounts, tmp_path, found, measured):
    """The mount table calls it the same as NTFS, but udev knows."""
    source = mounts._source.name
    with open(source, "wb") as file:
        file.write(MOUNTINFO.replace(b"exfat", b"fuseblk"))
    if found:
        (tmp_path / "b8:3").write_text(f"S:disk/by-id/x\nE:ID_FS_TYPE={found}\nE:ID_FS_USAGE=x\n")
    mounts = fs.Mounts(source, tmp_path / "block", udev=tmp_path)
    disk = "/home/me/My Disk"
    assert mounts.is_measured(disk + "/x") == measured
    assert mounts.disks_inside("/home/me") == ([disk] if measured else [])
    (tmp_path / "devices/disk3/queue/rotational").write_text("0\n")
    mounts._load()
    assert mounts.is_measured(disk + "/x")


def test_a_spinning_disk_mounted_inside_is_spared_too(mounts):
    mounts._source.close()
    source = mounts._source.name
    with open(source, "wb") as file:
        file.write(MOUNTINFO.replace(b"exfat", b"ext4"))
    mounts._source = open(source, "rb")
    mounts._load()
    assert mounts.disk("/home/me")[1] is False
    for path in ("/", "/home", "/home/me", "/home/me/My Disk", "/home/me/My Disk/x"):
        name, spinning = mounts.disk_to_spare(path)
        assert name.endswith("/disk3") and spinning   # so all of these take turns
    assert mounts.disk_to_spare("/etc") == mounts.disk("/etc")


def test_a_disk_mounted_inside_a_share_is_left_alone(tmp_path):
    """The way to it leads through the server. But the system itself may be on anything."""
    (tmp_path / "mounts").write_text(
        "1 0 0:30 / / rw - nfs4 server:/root rw\n"
        "2 1 8:1 / /home rw - ext4 /dev/sda1 rw\n"
        "3 1 0:31 / /net/home rw - nfs4 server:/home rw\n"
        "4 3 0:32 / /net/home/me/.cache rw - tmpfs tmpfs rw\n"
        "5 4 8:2 / /net/home/me/.cache/disk rw - ext4 /dev/sda2 rw\n"
        "6 2 0:33 / /home/auto rw - autofs systemd-1 rw\n"
        "7 6 8:3 / /home/auto/usb rw - ext4 /dev/sda3 rw\n")
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    inside = ["/net/home", "/net/home/me/.cache", "/net/home/me/.cache/disk"]
    for path in ("/", *inside):
        assert not mounts.is_local(path) and not mounts.is_measured(path + "/x")
    assert sorted(mounts.others_inside("/net")) == inside and mounts.disks_inside("/net") == []
    assert mounts.is_measured("/home/x") and mounts.is_measured("/home/auto/usb/x")
    # /home/auto is skipped when measuring /home, so /home/auto/usb isn't reachable from /home.
    assert mounts.disks_inside("/home") == []
    assert mounts.has_unmeasured_inside("/home")
    assert mounts.has_unmeasured_inside("/net")


@pytest.mark.parametrize("removable", [0, 1])
def test_usb_sticks_do_not_spin(mounts, tmp_path, removable):
    (tmp_path / "devices/disk3").rename(tmp_path / "devices/sdb")
    (tmp_path / "block/8:3").unlink()
    (tmp_path / "block/8:3").symlink_to(tmp_path / "devices/sdb/part")
    (tmp_path / "devices/sdb/removable").write_text(f"{removable}\n")
    assert mounts.disk("/home/me/My Disk")[1] == (not removable)
    assert mounts.is_measured("/home/me/My Disk") == removable


def test_a_disk_that_is_plugged_in_again_is_told_apart(mounts, tmp_path):
    number = tmp_path / "devices/disk3/diskseq"
    assert mounts.plugged_in("/home/me/My Disk/x") is None   # an older Linux
    number.write_text("7\n")
    before = mounts.plugged_in("/home/me/My Disk/x")
    assert before.endswith(" 7") and mounts.plugged_in("/home/me") is None   # nor for one inside
    (tmp_path / "devices/disk1/diskseq").write_text("1\n")
    assert mounts.plugged_in("/etc").endswith(" 1") and len(before) > 30   # with which start of the computer
    number.write_text("8\n")
    assert mounts.plugged_in("/home/me/My Disk/x") != before
    assert mounts.plugged_in("/home/me/nas/x") is None


def test_the_drive_below_lvm_or_encryption_counts(mounts, tmp_path):
    disk = tmp_path / "devices/dm-0"
    (disk / "queue").mkdir(parents=True)
    (disk / "queue/rotational").write_text("0\n")
    (disk / "slaves").mkdir()
    (disk / "slaves/part").symlink_to(tmp_path / "devices/disk3/part")
    (tmp_path / "block/8:1").unlink()
    (tmp_path / "block/8:1").symlink_to(disk)
    assert mounts.disk("/etc") == mounts.disk("/home/me/My Disk") == (
        str(tmp_path / "devices/disk3"), True)


def test_btrfs_on_several_drives_spares_the_spinning_one(mounts, tmp_path):
    devices = tmp_path / "btrfs/some-id/devices"
    devices.mkdir(parents=True)
    for name, part in (("disk1", "part"), ("disk3", "part")):
        (devices / name).symlink_to(tmp_path / "devices" / name / part)
    (tmp_path / "devices/disk1/disk1").symlink_to("part")
    (tmp_path / "block/8:1").unlink()
    (tmp_path / "devices/disk1/part").rename(tmp_path / "devices/disk1/sda1")
    (devices / "disk1").rename(devices / "sda1")
    (devices / "sda1").unlink()
    (devices / "sda1").symlink_to(tmp_path / "devices/disk1/sda1")
    (tmp_path / "block/8:1").symlink_to(tmp_path / "devices/disk1/sda1")
    mounts._sys_btrfs = str(tmp_path / "btrfs")
    assert mounts.disk("/etc") == (str(tmp_path / "devices/disk3"), True)


@pytest.mark.parametrize("spins", [True, False])
def test_all_is_spared_if_nobody_knows_the_drive(tmp_path, spins):
    """As with ZFS. But files in memory aren't on any."""
    for number, (name, value) in enumerate((("nvme0n1", 0), ("sda", int(spins)), ("sr0", 1))):
        disk = tmp_path / "devices" / name
        (disk / "queue").mkdir(parents=True)
        (disk / "device").mkdir()
        (disk / "removable").write_text("0\n")
        (disk / "queue/rotational").write_text(f"{value}\n")
        (tmp_path / "block").mkdir(exist_ok=True)
        (tmp_path / "block" / f"8:{number}").symlink_to(disk)
    (tmp_path / "mounts").write_text("1 0 0:30 / / rw - zfs pool/root rw\n"
                                     "2 1 0:31 / /tmp rw - tmpfs tmpfs rw\n")
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.disk("/x")[1] == spins and not mounts.disk("/tmp/x")[1]
    assert mounts.plugged_in("/x") is None


def test_mounts_inside_do_not_depend_on_a_slash_at_the_end(mounts):
    for path in ("/", "/home", "/home/me"):
        assert mounts.around(path)[1] == mounts.around(path + "/")[1] != []
    assert mounts.around("/home/me/nas") == (("/home/me/nas", mounts._table["/home/me/nas"]), [])


def test_disks_inside(mounts, tmp_path):
    (tmp_path / "devices/disk3/queue/rotational").write_text("0\n")   # as it has exFAT
    # The second mount of sdb1 and the bind mount hold files already counted.
    assert mounts.disks_inside("/home/me") == ["/home/me/My Disk"]
    assert mounts.disks_inside("/home/me/My Disk") == []
    assert mounts.disks_inside("/home/m") == []


def test_btrfs_subvolumes_count_once_each(mounts):
    assert mounts.disks_inside("/data") == ["/data/photos"]


def test_root_includes_other_disks_once(mounts, tmp_path):
    (tmp_path / "devices/disk3/queue/rotational").write_text("0\n")
    assert mounts.disks_inside("/") == ["/home", "/home/me/My Disk", "/data", "/data/photos"]


def test_spinning_disks_are_recognised(mounts):
    name, spinning = mounts.disk("/etc")
    assert name.endswith("/disk1") and not spinning
    name, spinning = mounts.disk("/home/me/My Disk/x")
    assert name.endswith("/disk3") and spinning
    assert mounts.disk("/data") == ("0:60", False)   # no such device here


def test_results_survive_the_trip_from_the_helper():
    results = [(0, None), (1, (12, True, 5, False, b"/b\n\0/b\n/c\xff"))]
    data = fs.pack(results)
    assert fs.unpack(data) == (results, b"")
    assert fs.unpack(data[:-1]) == (results[:1], data[len(fs.pack(results[:1])):-1])
    assert fs.unpack(b"") == ([], b"")


@pytest.mark.parametrize("content", [
    "", "[]", "{", '{"/a": 1}', '{"/a": ["x", 1]}', '{"/a": [Infinity, false]}',
    '{"/a": [-1, false]}', '{"/a": [1e30, false]}', "null"])
def test_damaged_saved_sizes_are_ignored(tmp_path, content):
    (tmp_path / "sizes.json").write_text(content)
    assert fs.SavedSizes(tmp_path / "sizes.json").get("/a") is None


@pytest.mark.parametrize("rest", ["", ", 1", ', null, "x"', ', "x", 1.5', ', 1.5, "x", 2', ', 1.5, "x"'])
def test_saved_sizes_with_a_strange_rest_are_kept(tmp_path, rest):
    """1.3.4 and older saved none."""
    (tmp_path / "sizes.json").write_text(f'{{"/a": [7, false{rest}]}}')
    saved = fs.SavedSizes(tmp_path / "sizes.json")
    assert saved.get("/a") == (7, False)
    assert saved.rest("/a") == ((1.5, "x") if rest == ', 1.5, "x"' else ())


def test_saved_sizes_drop_the_oldest(tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "MAX_ENTRIES", 2)
    saved = fs.SavedSizes(tmp_path / "sizes.json")
    for path in ("/a", "/b", "/a", "/c"):
        saved.set(path, (1, False))
    assert (saved.get("/a"), saved.get("/b")) == ((1, False), None)


def test_disk_behind_tmpfs_does_not_throttle_root_or_hide_direct_mount(tmp_path):
    """A USB HDD under /run/media is skipped when measuring /, and must not hide a direct mount."""
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:30 / /run rw - tmpfs tmpfs rw\n"
        "3 2 8:2 / /run/media/me/hdd rw - ext4 /dev/sdb1 rw\n"
        "4 1 8:2 / /mnt/direct rw - ext4 /dev/sdb1 rw\n")
    for dev, spin in (("8:1", 0), ("8:2", 1)):
        disk = tmp_path / f"devices/d{dev[-1]}"
        (disk / "queue").mkdir(parents=True)
        (disk / "queue/rotational").write_text(f"{spin}\n")
        (tmp_path / "block").mkdir(exist_ok=True)
        (tmp_path / "block" / dev).symlink_to(disk)
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.disks_inside("/") == ["/mnt/direct"]
    # Also when no direct mount exists: /run (tmpfs) blocks /run/media/me/hdd from throttling /.
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:30 / /run rw - tmpfs tmpfs rw\n"
        "3 2 8:2 / /run/media/me/hdd rw - ext4 /dev/sdb1 rw\n")
    mounts._load()
    assert mounts.disks_inside("/") == []
    assert mounts.disk_to_spare("/")[1] is False
    assert mounts.has_unmeasured_inside("/")
    assert mounts.is_measured("/run/media/me/hdd/x")
    assert mounts.disks_inside("/run/media/me") == ["/run/media/me/hdd"]


def test_duplicate_disks_and_pseudo_fs_do_not_flag_unmeasured(mounts, tmp_path):
    (tmp_path / "devices/disk3/queue/rotational").write_text("0\n")
    mounts._load()
    assert mounts.skipped_disks_inside("/home/me") == ["/home/me/bind", "/home/me/again"]
    assert mounts.has_unmeasured_inside("/home/me")   # because of nas and cloud
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /src /d/bind rw - ext4 /dev/sda1 rw\n"
        "3 1 0:20 / /d/proc rw - proc proc rw\n"
        "4 1 0:21 / /d/auto rw - autofs systemd-1 rw\n")
    plain = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert plain.disks_inside("/d") == ["/d/bind"]
    assert plain.skipped_disks_inside("/d") == []
    assert not plain.has_unmeasured_inside("/d")
    assert plain.skipped_disks_inside("/") == ["/d/bind"]
    assert plain.has_unmeasured_inside("/") is True


def test_symlink_loop_with_parent_does_not_escape(mounts, monkeypatch):
    links = {"/a/link": "/a/link/..", "/m/s": "t", "/m/t": "../m/s/..",
             "/b/link": "self/..", "/b/self": "self"}

    def readlink(path):
        if path not in links:
            raise OSError
        return links[path]

    monkeypatch.setattr(os, "readlink", readlink)
    assert mounts.real("/a/link") == "/a/link"
    assert mounts.real("/m/s") == "/m/s"
    assert mounts.real("/b/link") == "/b/link"


def test_direct_composefs_root_and_erofs(tmp_path, monkeypatch):
    (tmp_path / "mounts").write_text(
        "1 0 0:30 / / ro - composefs composefs ro\n"
        "2 1 8:1 / /var/home rw - ext4 /dev/sda1 rw\n"
        "3 1 7:1 / /mnt/img ro - erofs /dev/loop1 ro\n")
    links = {"/home": "var/home"}
    monkeypatch.setattr(os, "readlink", lambda path: links[path] if path in links else (_ for _ in ()).throw(OSError()))
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.locate("/home/me/x") == "/var/home/me/x"
    assert mounts.is_local("/mnt/img/x") and mounts.is_measured("/mnt/img/x")


def test_plugged_in_tracks_all_drives_in_array(tmp_path):
    (tmp_path / "mounts").write_text("1 0 9:0 / / rw - ext4 /dev/md0 rw\n")
    md = tmp_path / "devices/md0"
    (md / "slaves").mkdir(parents=True)
    for idx, (name, spin, seq) in enumerate((("sda", 0, 1), ("sdb", 1, 2))):
        drive = tmp_path / "devices" / name
        (drive / "queue").mkdir(parents=True)
        (drive / "queue/rotational").write_text(f"{spin}\n")
        (drive / "diskseq").write_text(f"{seq}\n")
        (md / "slaves" / name).symlink_to(drive)
    (tmp_path / "block").mkdir()
    (tmp_path / "block/9:0").symlink_to(md)
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    before = mounts.plugged_in("/x")
    assert before and before.endswith(" 1 2")
    (tmp_path / "devices/sda/diskseq").write_text("9\n")   # the SSD member was replugged
    assert mounts.plugged_in("/x") != before


def test_unreadable_removable_keeps_spinning_and_sr_basename(tmp_path):
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:30 / /z rw - zfs pool rw\n")
    # Put drive under a path containing "/sriov/" so substring "/sr" would false-match.
    drive = tmp_path / "sriov/sda"
    (drive / "queue").mkdir(parents=True)
    (drive / "device").mkdir()
    (drive / "queue/rotational").write_text("1\n")   # no removable file
    (tmp_path / "block").mkdir()
    (tmp_path / "block/8:1").symlink_to(drive)
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.disk("/x")[1] is True
    assert mounts.disk("/z/x")[1] is True


def test_mount_source_is_unescaped():
    table = fs.Mounts._parse(rb"1 0 0:60 /@a\040b /data rw - btrfs /dev/my\040disk rw")
    assert table["/data"][3] == "/dev/my disk"
    assert table["/data"][1] == (b"0:60", b"/@a b")


@pytest.mark.parametrize("content", [
    '{"/a": [true, false]}', '{"/a": [1.5, false]}', '{"/a": [10, "false"]}',
    '{"/a": [10, 1]}'])
def test_saved_sizes_reject_bool_and_float_values(tmp_path, content):
    (tmp_path / "sizes.json").write_text(content)
    assert fs.SavedSizes(tmp_path / "sizes.json").get("/a") is None


def test_saved_sizes_folder_matches_exact_directory(tmp_path):
    cache = tmp_path / ".cache/folder-size-nautilus/sizes.json"
    saved = fs.SavedSizes(cache)
    assert str(cache.parent) in saved.folder
    assert "/other/.cache/folder-size-nautilus" not in saved.folder


def test_scattered_and_duplicate_mounts_block_descendants(tmp_path):
    for dev, spin in (("8:1", 0), ("8:2", 0), ("8:3", 1), ("8:4", 1)):
        disk = tmp_path / f"devices/d{dev[-1]}"
        (disk / "queue").mkdir(parents=True)
        (disk / "queue/rotational").write_text(f"{spin}\n")
        (tmp_path / "block").mkdir(exist_ok=True)
        (tmp_path / "block" / dev).symlink_to(disk)
    # Case 1: duplicate 8:2 contains 8:4 HDD, while 8:4 is also mounted deeper directly.
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /d/first rw - ext4 /dev/sdb1 rw\n"
        "3 1 8:2 / /d/second rw - ext4 /dev/sdb1 rw\n"
        "4 3 8:4 / /d/second/sub rw - ext4 /dev/sdd1 rw\n"
        "5 1 8:4 / /d/a/b/direct rw - ext4 /dev/sdd1 rw\n")
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.disks_inside("/d") == ["/d/first", "/d/a/b/direct"]
    assert mounts.skipped_disks_inside("/d") == ["/d/second"]
    assert mounts.has_unmeasured_inside("/d") is True
    # Case 2: scattered exFAT HDD contains 8:4 HDD, while 8:4 is also mounted deeper directly.
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:3 / /d/exfat rw - exfat /dev/sdc1 rw\n"
        "3 2 8:4 / /d/exfat/sub rw - ext4 /dev/sdd1 rw\n"
        "4 1 8:4 / /d/a/b/direct rw - ext4 /dev/sdd1 rw\n")
    mounts._load()
    assert mounts.disks_inside("/d") == ["/d/a/b/direct"]
    assert mounts.has_unmeasured_inside("/d")


def test_measure_regular_file_returns_none(tmp_path):
    file = tmp_path / "f"
    file.write_bytes(b"hello")
    assert list(fs.measure([str(file)], 1)) == [(0, None)]


def test_non_disk_mount_under_autofs_is_unmeasured(tmp_path):
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:40 / /mnt/auto rw - autofs systemd-1 rw\n"
        "3 2 0:41 / /mnt/auto/server rw - nfs4 server:/export rw\n")
    (tmp_path / "block").mkdir()
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.has_unmeasured_inside("/mnt")
    assert mounts.has_unmeasured_inside("/mnt/auto")
    (tmp_path / "mounts").write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:40 / /mnt/auto rw - autofs systemd-1 rw\n")
    mounts._load()
    assert not mounts.has_unmeasured_inside("/mnt")
    assert not mounts.has_unmeasured_inside("/mnt/auto")


def test_walk_does_not_follow_symlink_replaced_after_lstat(tmp_path, monkeypatch):
    root = tmp_path / "root"
    sub = root / "sub"
    outside = tmp_path / "outside"
    sub.mkdir(parents=True)
    outside.mkdir()
    (outside / "secret").write_bytes(b"x" * 10_000)

    # Subdir replaced by symlink between lstat and open/scandir.
    real_lstat = os.lstat

    def fake_lstat(path, *args, **kwargs):
        result = real_lstat(path, *args, **kwargs)
        if os.fspath(path) == "sub" and kwargs.get("dir_fd") is not None:
            sub.rmdir()
            sub.symlink_to(outside)
        return result

    monkeypatch.setattr(os, "lstat", fake_lstat)
    info = real_lstat(root)
    walk = fs.Walk([(info.st_ino, str(root), info.st_dev)], 1)
    walk.root = True
    walk.limit = 100
    walk.go(100)
    assert walk.size == 0 and walk.partial is True and walk.read_error is True

    # Directory replaced by symlink right after os.scandir(fd) must still stat original dir via dir_fd.
    real_dir = tmp_path / "real_dir"
    moved_dir = tmp_path / "moved_dir"
    real_dir.mkdir()
    (real_dir / "item").write_bytes(b"a" * 10)
    (outside / "item").write_bytes(b"b" * 9999)
    monkeypatch.setattr(os, "lstat", real_lstat)
    real_scandir = os.scandir

    def swap_after_scandir(fd):
        cm = real_scandir(fd)
        if real_dir.exists() and not real_dir.is_symlink():
            real_dir.rename(moved_dir)
            real_dir.symlink_to(outside)
        return cm

    monkeypatch.setattr(os, "scandir", swap_after_scandir)
    dinfo = real_lstat(real_dir)
    walk_swap = fs.Walk([(dinfo.st_ino, str(real_dir), dinfo.st_dev)], 1)
    walk_swap.root = True
    walk_swap.limit = 100
    walk_swap.go(100)
    assert walk_swap.size == 10 and not walk_swap.partial and not walk_swap.read_error
    monkeypatch.setattr(os, "scandir", real_scandir)

    # Root itself replaced by symlink.
    root_link = tmp_path / "root_link"
    root_link.symlink_to(outside)
    walk_root = fs.Walk([(info.st_ino, str(root_link), info.st_dev)], 1)
    walk_root.root = True
    walk_root.go(100)
    assert walk_root.gone is True and walk_root.size == 0


def test_watch_walks_caps_level_paths_and_bytearray_unpack(monkeypatch):
    monkeypatch.setattr(fs.Walk, "limit", 2)
    walk = fs.Walk([(1, "/a", 1), (2, "/b", 1), (3, "/c", 1)])
    walk.watching = True
    seen = []

    def watch(request):
        seen.extend(request)
        return b"\x01" * len(request)

    fs._watch_walks(watch, [(0, walk)])
    assert len(seen) == 1 and len(seen[0][1]) == 2
    assert walk.watching is False

    buf = bytearray(fs.pack([(0, "one"), (1, "two")]))
    partial = buf[:-2]
    results, rest = fs.unpack(partial)
    assert results == [(0, "one")]
    assert rest is partial and isinstance(rest, bytearray)
    partial.extend(buf[-2:])
    results2, rest2 = fs.unpack(partial)
    assert results2 == [(1, "two")] and rest2 == bytearray()


def test_mounts_parse_cr_vt_ff_and_nested_behind(tmp_path):
    raw = (
        b"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        b"2 1 0:40 / /mnt/a\x0bb rw - nfs4 srv:/e\rc rw\n"
        b"3 1 0:41 / /mnt/f\x0cg rw - nfs4 srv:/f rw\n"
        b"4 1 8:2 / /mnt/x\ry rw - ext4 /dev/sdb1 rw\n"
        b"5 2 8:3 / /mnt/a\x0bb/d1 rw - ext4 /dev/sdc1 rw\n"
        b"6 5 8:4 / /mnt/a\x0bb/d1/d2 rw - ext4 /dev/sdd1 rw\n"
    )
    table = fs.Mounts._parse(raw)
    assert "/mnt/a\x0bb" in table and "/mnt/a" not in table
    assert "/mnt/f\x0cg" in table
    assert "/mnt/x\ry" in table
    (tmp_path / "mounts").write_bytes(raw)
    (tmp_path / "block").mkdir()
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert not mounts.is_local("/mnt/a\x0bb")
    assert not mounts.is_local("/mnt/f\x0cg")
    assert mounts.is_local("/mnt/x\ry")
    assert mounts._table["/mnt/a\x0bb/d1/d2"][0] == "behind nfs4"


def test_mounts_follow_caps_deep_non_cyclic_symlink_chain(tmp_path):
    prev = tmp_path / "real"
    prev.mkdir()
    for i in range(50):
        link = tmp_path / f"l{i}"
        link.symlink_to(prev)
        prev = link
    (tmp_path / "mounts").write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    (tmp_path / "block").mkdir()
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    # Must not raise RecursionError and must stop at MAX_SYMLINKS.
    resolved = mounts.real(str(prev))
    assert isinstance(resolved, str)


def test_disjoint_bind_mounts_and_regular_file_bind_mounts(tmp_path, monkeypatch):
    for dev, spin in (("8:1", 0), ("8:2", 1)):
        disk = tmp_path / f"devices/d{dev[-1]}"
        (disk / "queue").mkdir(parents=True)
        (disk / "queue/rotational").write_text(f"{spin}\n")
        (tmp_path / "block").mkdir(exist_ok=True)
        (tmp_path / "block" / dev).symlink_to(disk)

    reg = tmp_path / "a_file"
    reg.write_bytes(b"hello")
    d1 = tmp_path / "d1"
    d2 = tmp_path / "d2"
    sub = d1 / "sub"
    sub.mkdir(parents=True)
    d2.mkdir()

    (tmp_path / "mounts").write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 /file {reg} rw - ext4 /dev/sdb1 rw\n"
        f"3 1 8:2 /dir1 {d1} rw - ext4 /dev/sdb1 rw\n"
        f"4 1 8:2 /dir1/sub {sub} rw - ext4 /dev/sdb1 rw\n"
        f"5 1 8:2 /dir2 {d2} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.disks_inside(str(tmp_path)) == [str(reg), str(d1), str(d2)]
    assert mounts.skipped_disks_inside(str(tmp_path)) == []
    assert not mounts.has_unmeasured_inside(str(tmp_path))

    # Without _is_non_dir_mount, an exFAT HDD regular-file bind mount is conservatively skipped >=.
    (tmp_path / "mounts").write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 /big.bin {reg} rw - exfat /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside(str(tmp_path)) is True


def test_team_finish_survives_dead_worker_eof(tmp_path, monkeypatch):
    import io

    walk = fs.Walk([(1, str(tmp_path), 1)], 1)
    team = fs.Team(2)
    r_fd, w_fd = os.pipe()
    os.close(w_fd)   # immediate EOF
    send_pipe = io.BytesIO()
    recv_pipe = os.fdopen(r_fd, "rb")
    dead_worker = (send_pipe, recv_pipe, 12345)
    team.workers.append(dead_worker)
    waited = []
    monkeypatch.setattr(os, "waitpid", lambda pid, opts: waited.append(pid) or (pid, 0))
    monkeypatch.setattr(team, "_add_worker", lambda: dead_worker)
    results = [item for item in team.finish([(0, walk)]) if item is not None]
    assert waited == [12345]
    assert len(results) == 1
    index, (_size, partial, _ms, complete, _dirs) = results[0]
    assert index == 0 and partial is True and complete is False


def test_team_finish_survives_dead_worker_broken_pipe(tmp_path, monkeypatch):
    walk = fs.Walk([(1, str(tmp_path), 1)], 1)
    team = fs.Team(2)
    sr_fd, sw_fd = os.pipe()
    os.close(sr_fd)   # real broken pipe on flush and close
    rr_fd, rw_fd = os.pipe()
    os.close(rw_fd)
    dead_worker = (os.fdopen(sw_fd, "wb"), os.fdopen(rr_fd, "rb"), 54321)
    team.workers.append(dead_worker)
    waited = []
    monkeypatch.setattr(os, "waitpid", lambda pid, opts: waited.append(pid) or (pid, 0))
    monkeypatch.setattr(team, "_add_worker", lambda: dead_worker)
    results = [item for item in team.finish([(0, walk)]) if item is not None]
    assert waited == [54321]
    assert len(results) == 1
    index, (_size, partial, _ms, complete, _dirs) = results[0]
    assert index == 0 and partial is True and complete is False


def test_walk_closes_fds_and_checks_root_device(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    for i in range(60):
        d = root / f"d{i}"
        d.mkdir()
        (d / "f").write_bytes(b"x")
    before = len(os.listdir("/proc/self/fd"))
    info = os.lstat(root)
    walk = fs.Walk([(info.st_ino, str(root), info.st_dev)], 1)
    walk.root = True
    walk.go(1000)
    after = len(os.listdir("/proc/self/fd"))
    assert after - before < 10
    assert walk.size == 60

    bad = fs.Walk([(info.st_ino, str(root), info.st_dev + 1)], 1)
    bad.root = True
    bad.go(10)
    assert bad.gone is True and bad.result() is None

    bad_ino = fs.Walk([(info.st_ino + 1, str(root), info.st_dev)], 1)
    bad_ino.root = True
    bad_ino.go(10)
    assert bad_ino.gone is True and bad_ino.result() is None


def test_tmpfs_file_bind_mount_reports_unmeasured_and_autofs_skips_lstat(tmp_path, monkeypatch):
    reg = tmp_path / "file"
    reg.write_bytes(b"hello")
    (tmp_path / "block").mkdir()
    (tmp_path / "mounts").write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:50 /f {reg} rw - tmpfs tmpfs rw\n"
    )
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.has_unmeasured_inside(str(tmp_path)) is True

    auto = tmp_path / "auto"
    child = auto / "target"
    (tmp_path / "mounts").write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 0:60 / {auto} rw - autofs - rw\n"
        f"3 2 8:2 / {child} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    called = []
    real_lstat = os.lstat

    def spy_lstat(path, *args, **kwargs):
        called.append(os.fspath(path))
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", spy_lstat)
    assert mounts.has_unmeasured_inside(str(tmp_path)) is True
    assert not any(p.startswith(str(auto)) for p in called)


def test_out_of_order_bind_mounts_do_not_double_count(tmp_path):
    disk = tmp_path / "devices/d2"
    (disk / "queue").mkdir(parents=True)
    (disk / "queue/rotational").write_text("0\n")
    (tmp_path / "block").mkdir()
    (tmp_path / "block/8:2").symlink_to(disk)

    d1 = tmp_path / "d1"
    sub = tmp_path / "sub"
    d1.mkdir()
    sub.mkdir()
    # /dir1/sub appears BEFORE /dir1 in mountinfo
    (tmp_path / "mounts").write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 /dir1/sub {sub} rw - ext4 /dev/sdb1 rw\n"
        f"3 1 8:2 /dir1 {d1} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.disks_inside(str(tmp_path)) == [str(d1)]
    assert mounts.skipped_disks_inside(str(tmp_path)) == [str(sub)]


def test_nested_duplicate_bind_mount_does_not_hide_unmeasured(tmp_path):
    view = tmp_path / "view"
    a = view / "a"
    x = a / "x"
    secret = x / "secret"
    secret.mkdir(parents=True)
    (tmp_path / "block").mkdir()
    (tmp_path / "mounts").write_text(
        f"1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 /dir1 {a} rw - ext4 /dev/sdb1 rw\n"
        f"3 2 8:2 /dir1 {x} rw - ext4 /dev/sdb1 rw\n"
        f"4 3 0:50 / {secret} rw - nfs4 srv:/exp rw\n"
    )
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert mounts.has_unmeasured_inside(str(view)) is True


def test_mounts_load_without_root_entry_does_not_crash(tmp_path):
    (tmp_path / "block").mkdir()
    (tmp_path / "mounts").write_text("2 1 8:2 / /mnt/data rw - ext4 /dev/sdb1 rw\n")
    mounts = fs.Mounts(tmp_path / "mounts", tmp_path / "block")
    assert "/mnt/data" in mounts._table


def test_sibling_duplicate_mount_does_not_hide_unmeasured_or_unique_disk(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    # Layout 1: unique disk 8:4 mounted only under sibling duplicate /d/second.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /d/first rw - ext4 /dev/sdb1 rw\n"
        "3 1 8:2 / /d/second rw - ext4 /dev/sdb1 rw\n"
        "4 3 8:4 / /d/second/usb rw - ext4 /dev/sdd1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.disks_inside("/d") == ["/d/first"]
    assert mounts.skipped_disks_inside("/d") == ["/d/second"]
    assert mounts.has_unmeasured_inside("/d") is True

    # Layout 2: nfs4 share mounted only under sibling duplicate /d/second.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /d/first rw - ext4 /dev/sdb1 rw\n"
        "3 1 8:2 / /d/second rw - ext4 /dev/sdb1 rw\n"
        "4 3 0:50 / /d/second/nas rw - nfs4 srv:/exp rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/d") is True

    # Layout 3: duplicate /d/second marks >= even with only pseudo-fs proc underneath.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /d/first rw - ext4 /dev/sdb1 rw\n"
        "3 1 8:2 / /d/second rw - ext4 /dev/sdb1 rw\n"
        "4 3 0:20 / /d/second/proc rw - proc proc rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/d") is True

    # Layout 4: disk 8:4 mounted under skipped duplicate /d/second conservatively marks >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /d/first rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:4 / /d/first/usb rw - ext4 /dev/sdd1 rw\n"
        "4 1 8:2 / /d/second rw - ext4 /dev/sdb1 rw\n"
        "5 4 8:4 / /d/second/usb rw - ext4 /dev/sdd1 rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/d") is True


def test_self_nested_same_device_mounts_and_inplace_bind_mounts(tmp_path):
    (tmp_path / "block").mkdir()
    inplace = tmp_path / "srv/app"
    inplace.mkdir(parents=True)
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 / /mnt/root rw - ext4 /dev/sda1 rw\n"
        f"3 1 8:1 {inplace} {inplace} rw - ext4 /dev/sda1 rw\n"
        "4 1 0:60 /@data /data rw - btrfs /dev/sdc rw\n"
        "5 4 0:60 /@data /data/same rw - btrfs /dev/sdc rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.skipped_disks_inside("/data") == ["/data/same"]
    skipped_root = mounts.skipped_disks_inside("/")
    assert "/mnt/root" in skipped_root
    assert str(inplace) not in skipped_root


def test_walk_catches_non_root_inode_mismatch(tmp_path, monkeypatch):
    root = tmp_path / "root"
    a = root / "a"
    moved_a = tmp_path / "moved_a"
    outside = tmp_path / "outside"
    (a / "b").mkdir(parents=True)
    (a / "b/file").write_bytes(b"x" * 10)
    (outside / "b").mkdir(parents=True)
    (outside / "b/big").write_bytes(b"y" * 10_000)

    real_open = os.open

    def swap_dir_before_open(path, flags, *args, **kwargs):
        if os.fspath(path) == str(a) and a.exists() and not moved_a.exists():
            a.rename(moved_a)
            outside.rename(a)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_dir_before_open)
    info = os.lstat(root)
    walk = fs.Walk([(info.st_ino, str(root), info.st_dev)], 1)
    walk.root = True
    walk.go(100)
    assert walk.size == 0
    assert walk.partial is True
    assert walk.read_error is True

    # Intermediate-directory symlink swap between listing a/b and opening a/b must not escape.
    root2 = tmp_path / "root2"
    a2 = root2 / "a"
    moved_a2 = tmp_path / "moved_a2"
    outside2 = tmp_path / "outside2"
    (a2 / "b").mkdir(parents=True)
    (a2 / "b/file").write_bytes(b"x" * 10)
    (outside2 / "b").mkdir(parents=True)
    (outside2 / "b/big").write_bytes(b"y" * 10_000)

    def swap_to_symlink_before_child_open(path, flags, *args, **kwargs):
        if os.fspath(path) == str(a2 / "b") and a2.exists() and not a2.is_symlink():
            a2.rename(moved_a2)
            a2.symlink_to(outside2)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_to_symlink_before_child_open)
    info2 = os.lstat(root2)
    walk2 = fs.Walk([(info2.st_ino, str(root2), info2.st_dev)], 1)
    walk2.root = True
    walk2.go(100)
    assert walk2.size == 0
    assert walk2.partial is True
    assert walk2.read_error is True


def test_mounts_real_resolves_symlink_with_trailing_slash(mounts, monkeypatch):
    links = {"/home/me/link": "/data/photos"}

    def readlink(path):
        if path not in links:
            raise OSError
        return links[path]

    monkeypatch.setattr(os, "readlink", readlink)
    assert mounts.real("/home/me/link/") == "/data/photos"


def test_btrfs_overlapping_and_ext4_broader_and_self_mounts(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"

    # Btrfs Fedora/Arch layout: subvol=@ at / and subvolid=5 at /mnt/pool.
    mounts_file.write_text(
        "1 0 0:30 /@ / rw - btrfs /dev/sda2 rw\n"
        "2 1 0:30 / /mnt/pool rw - btrfs /dev/sda2 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.skipped_disks_inside("/") == ["/mnt/pool"]
    assert mounts.disks_inside("/") == []
    assert mounts.has_unmeasured_inside("/") is True
    assert mounts.skipped_disks_inside("/mnt") == ["/mnt/pool"]
    assert mounts.has_unmeasured_inside("/mnt") is True

    # OpenSUSE Btrfs layout: /@/.snapshots/1/snapshot at / and /@/.snapshots at /.snapshots.
    mounts_file.write_text(
        "1 0 0:30 /@/.snapshots/1/snapshot / rw - btrfs /dev/sda2 rw\n"
        "2 1 0:30 /@/.snapshots /.snapshots rw - btrfs /dev/sda2 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/") == ["/.snapshots"]
    assert mounts.disks_inside("/") == []
    assert mounts.has_unmeasured_inside("/") is True
    assert mounts.has_unmeasured_inside("/.snapshots") is False

    # Non-Btrfs broader mount: /home is /home and /home/me/disk-root is / -> skipped and >=.
    mounts_file.write_text(
        "1 0 8:1 /home /home rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 / /home/me/disk-root rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/home") == ["/home/me/disk-root"]
    assert mounts.disks_inside("/home") == []
    assert mounts.has_unmeasured_inside("/home") is True

    # Intermediate folder viewing self-mount marks >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 / /mnt/root rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/") == ["/mnt/root"]
    assert mounts.has_unmeasured_inside("/") is True
    assert mounts.skipped_disks_inside("/mnt") == ["/mnt/root"]
    assert mounts.has_unmeasured_inside("/mnt") is True

    # Btrfs same subvolume mounted under a subfolder marks intermediate folder >=.
    mounts_file.write_text(
        "1 0 0:60 /@data /data rw - btrfs /dev/sdc rw\n"
        "2 1 0:60 /@data /data/sub/same rw - btrfs /dev/sdc rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/data") == ["/data/sub/same"]
    assert mounts.has_unmeasured_inside("/data") is True
    assert mounts.has_unmeasured_inside("/data/sub") is True

    # Bind mount of outside dir inside a self-mount marks >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /d /d/a rw - ext4 /dev/sda1 rw\n"
        "3 2 8:1 /other /d/a/b rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/d") is True


def test_walk_allows_non_root_inode_change_when_inodes_unstable(mounts, tmp_path, monkeypatch):
    assert mounts.has_stable_inodes("/home/me/My Disk") is False
    assert mounts.has_stable_inodes("/etc") is True

    root = tmp_path / "root"
    sub = root / "a"
    sub.mkdir(parents=True)
    (sub / "file").write_bytes(b"z" * 100)
    real_fstat = os.fstat
    sub_info = os.lstat(sub)

    def fake_fstat(fd):
        info = real_fstat(fd)
        if info.st_ino == sub_info.st_ino and info.st_dev == sub_info.st_dev:
            return os.stat_result((
                info.st_mode,
                info.st_ino + 999,
                info.st_dev,
                info.st_nlink,
                info.st_uid,
                info.st_gid,
                info.st_size,
                info.st_atime,
                info.st_mtime,
                info.st_ctime,
            ))
        return info

    monkeypatch.setattr(os, "fstat", fake_fstat)
    monkeypatch.setattr(fs.Walk, "stable_inodes", False, raising=False)
    info = os.lstat(root)
    walk = fs.Walk([(info.st_ino, str(root), info.st_dev)], 1)
    walk.root = True
    walk.go(100)
    assert walk.size == 100
    assert walk.partial is False
    assert walk.read_error is False


def test_bind_mount_of_own_disk_inside_other_disk(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"

    # Non-overlapping bind mount of /home inside /mnt/usb viewed from /mnt.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /mnt/usb rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:1 /home /mnt/usb/home rw - ext4 /dev/sda1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.disks_inside("/mnt") == ["/mnt/usb", "/mnt/usb/home"]
    assert mounts.has_unmeasured_inside("/mnt") is False
    assert mounts.disks_inside("/") == ["/mnt/usb"]
    assert mounts.skipped_disks_inside("/") == ["/mnt/usb/home"]
    assert mounts.has_unmeasured_inside("/") is True

    # Ancestor of /mnt mounted inside another disk under /mnt.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /mnt/usb rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:1 / /mnt/usb/root rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/mnt") == ["/mnt/usb"]
    assert "/mnt/usb/root" in mounts.skipped_disks_inside("/mnt")
    assert mounts.has_unmeasured_inside("/mnt") is True
    assert mounts.has_unmeasured_inside("/") is True

    # Descendant of /mnt mounted inside another disk under /mnt.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /mnt/usb rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:1 /mnt/sub /mnt/usb/sub rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/mnt") == ["/mnt/usb"]
    assert mounts.skipped_disks_inside("/mnt") == ["/mnt/usb/sub"]
    assert mounts.has_unmeasured_inside("/mnt") is True

    # Btrfs ancestor subvolume mounted inside another disk under /data/sub.
    mounts_file.write_text(
        "1 0 0:60 /@data /data rw - btrfs /dev/sdc rw\n"
        "2 1 8:2 / /data/sub/usb rw - ext4 /dev/sdb1 rw\n"
        "3 2 0:60 /@data /data/sub/usb/data rw - btrfs /dev/sdc rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/data/sub") == ["/data/sub/usb"]
    assert mounts.has_unmeasured_inside("/data/sub") is True
    assert mounts.has_unmeasured_inside("/data") is True


def test_chained_inplace_bind_mount_does_not_hide_self_mount(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /d/a /d/a rw - ext4 /dev/sda1 rw\n"
        "3 2 8:1 /d /d/a/b rw - ext4 /dev/sda1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.skipped_disks_inside("/d") == ["/d/a/b"]
    assert mounts.has_unmeasured_inside("/d") is True
    assert mounts.skipped_disks_inside("/d/a") == ["/d/a/b"]
    assert mounts.has_unmeasured_inside("/d/a") is True
    assert mounts.skipped_disks_inside("/") == ["/d/a/b"]
    assert mounts.has_unmeasured_inside("/") is True

    # Non-in-place bind mount /x = /d/a: /x/b = /d overlaps /x and must be skipped with >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /d/a /x rw - ext4 /dev/sda1 rw\n"
        "3 2 8:1 /d /x/b rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/") == ["/x"]
    assert mounts.skipped_disks_inside("/x") == ["/x/b"]
    assert mounts.has_unmeasured_inside("/x") is True


def test_overlapping_and_cyclic_mounts_are_skipped_conservatively(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"

    # (a) Btrfs subfolder bind self-mount must be skipped.
    mounts_file.write_text(
        "1 0 0:26 /@home /home rw - btrfs /dev/sda2 rw\n"
        "2 1 0:26 /@home/alice/docs /home/alice/docs/loop rw - btrfs /dev/sda2 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.skipped_disks_inside("/home/alice/docs") == ["/home/alice/docs/loop"]
    assert mounts.disks_inside("/home/alice/docs") == []

    # (b) Duplicate bind mounts of same subfolder on Btrfs and ext4 skip the second copy.
    mounts_file.write_text(
        "1 0 0:26 /@home /home rw - btrfs /dev/sda2 rw\n"
        "2 1 0:26 /@home/bob/data /home/alice/b1 rw - btrfs /dev/sda2 rw\n"
        "3 1 0:26 /@home/bob/data /home/alice/b2 rw - btrfs /dev/sda2 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/home/alice") == ["/home/alice/b2"]

    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /other /a/b1 rw - ext4 /dev/sda1 rw\n"
        "3 1 8:1 /other /a/b2 rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/a") == ["/a/b1"]
    assert mounts.skipped_disks_inside("/a") == ["/a/b2"]

    # (c) Btrfs ancestor subfolder via foreign disk marks >= and skips.
    mounts_file.write_text(
        "1 0 0:60 /@home /home rw - btrfs /dev/sda2 rw\n"
        "2 1 8:2 / /home/a/b/usb rw - ext4 /dev/sdb1 rw\n"
        "3 2 0:60 /@home/a /home/a/b/usb/a rw - btrfs /dev/sda2 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/home/a/b") == ["/home/a/b/usb"]
    assert mounts.skipped_disks_inside("/home/a/b") == ["/home/a/b/usb/a"]
    assert mounts.has_unmeasured_inside("/home/a/b") is True

    # (d) 2-hop mutual bind cycle skips inner mount without entering it.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /b /a/to_b rw - ext4 /dev/sda1 rw\n"
        "3 2 8:1 /a /a/to_b/to_a rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/a") == ["/a/to_b"]
    assert mounts.skipped_disks_inside("/a") == ["/a/to_b/to_a"]

    # (e) 5-mount cross-nested oscillation case terminates cleanly with no silent omission.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 /x /view/a rw - ext4 /dev/sdb1 rw\n"
        "3 1 8:3 /y /view/b rw - ext4 /dev/sdc1 rw\n"
        "4 2 8:3 / /view/a/c rw - ext4 /dev/sdc1 rw\n"
        "5 3 8:2 / /view/b/d rw - ext4 /dev/sdb1 rw\n"
        "6 1 8:4 / /view/e rw - ext4 /dev/sdd1 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/view") == ["/view/a", "/view/b", "/view/e"]
    assert mounts.skipped_disks_inside("/view") == ["/view/a/c", "/view/b/d"]
    assert mounts.has_unmeasured_inside("/view") is True


def test_walk_never_enters_same_device_mount_in_skip(tmp_path):
    root = tmp_path / "root"
    dup = root / "dup"
    dup.mkdir(parents=True)
    (root / "a").write_bytes(b"x" * 100)
    (dup / "b").write_bytes(b"y" * 500)
    info = os.lstat(root)
    old_skip = fs.Walk.skip
    try:
        fs.Walk.skip = frozenset([str(dup)])
        walk = fs.Walk([(info.st_ino, str(root), info.st_dev)], 1)
        walk.root = True
        walk.go(100)
        assert walk.size == 100
        assert walk.partial is False
    finally:
        fs.Walk.skip = old_skip


def test_btrfs_overlapping_bind_mounts_are_skipped_with_partial(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"

    # (a) ext4 /home with two overlapping Btrfs mounts (deeper mount has wider root).
    mounts_file.write_text(
        "1 0 8:1 / /home rw - ext4 /dev/sda1 rw\n"
        "2 1 0:60 /@data/sub /home/b rw - btrfs /dev/sdb rw\n"
        "3 1 0:60 /@data /home/dir/a rw - btrfs /dev/sdb rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.disks_inside("/home") == ["/home/b"]
    assert mounts.skipped_disks_inside("/home") == ["/home/dir/a"]
    assert mounts.has_unmeasured_inside("/home") is True

    # (b) Btrfs /home (/@home) with the same two overlapping mounts on a different device.
    mounts_file.write_text(
        "1 0 0:26 /@home /home rw - btrfs /dev/sda2 rw\n"
        "2 1 0:60 /@data/sub /home/b rw - btrfs /dev/sdb rw\n"
        "3 1 0:60 /@data /home/dir/a rw - btrfs /dev/sdb rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/home") == ["/home/b"]
    assert mounts.skipped_disks_inside("/home") == ["/home/dir/a"]
    assert mounts.has_unmeasured_inside("/home") is True

    # (c) Non-root Btrfs mount /mnt/sub (/@data/sub) with parent /@data mounted inside.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:60 /@data/sub /mnt/sub rw - btrfs /dev/sdb rw\n"
        "3 2 0:60 /@data /mnt/sub/parent rw - btrfs /dev/sdb rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/mnt/sub") == []
    assert mounts.skipped_disks_inside("/mnt/sub") == ["/mnt/sub/parent"]
    assert mounts.has_unmeasured_inside("/mnt/sub") is True

    # (d) Btrfs / with in-place /c (/@/c) and /c/b (/@) queried at /c.
    mounts_file.write_text(
        "1 0 0:30 /@ / rw - btrfs /dev/sda2 rw\n"
        "2 1 0:30 /@/c /c rw - btrfs /dev/sda2 rw\n"
        "3 2 0:30 /@ /c/b rw - btrfs /dev/sda2 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/c") == []
    assert mounts.skipped_disks_inside("/c") == ["/c/b"]
    assert mounts.has_unmeasured_inside("/c") is True


def test_btrfs_inplace_subvolume_under_pool_is_not_double_counted(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"

    # Fedora/Arch: /@ at /, top-level / at /mnt/pool, and /@ mounted in place at /mnt/pool/@.
    mounts_file.write_text(
        "1 0 0:30 /@ / rw - btrfs /dev/sda2 rw\n"
        "2 1 0:30 / /mnt/pool rw - btrfs /dev/sda2 rw\n"
        "3 2 0:30 /@ /mnt/pool/@ rw - btrfs /dev/sda2 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.disks_inside("/") == []
    assert mounts.skipped_disks_inside("/") == ["/mnt/pool"]
    assert mounts.has_unmeasured_inside("/") is True
    assert mounts.disks_inside("/mnt") == []
    assert mounts.skipped_disks_inside("/mnt") == ["/mnt/pool"]
    assert mounts.has_unmeasured_inside("/mnt") is True
    assert mounts.disks_inside("/mnt/pool") == ["/mnt/pool/@"]
    assert mounts.skipped_disks_inside("/mnt/pool") == []
    assert mounts.has_unmeasured_inside("/mnt/pool") is False

    # openSUSE: booted snapshot mounted in place under /.snapshots.
    mounts_file.write_text(
        "1 0 0:30 /@/.snapshots/1/snapshot / rw - btrfs /dev/sda2 rw\n"
        "2 1 0:30 /@/.snapshots /.snapshots rw - btrfs /dev/sda2 rw\n"
        "3 2 0:30 /@/.snapshots/1/snapshot /.snapshots/1/snapshot rw - btrfs /dev/sda2 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/") == []
    assert mounts.skipped_disks_inside("/") == ["/.snapshots"]
    assert mounts.has_unmeasured_inside("/") is True
    assert mounts.disks_inside("/.snapshots") == ["/.snapshots/1/snapshot"]
    assert mounts.skipped_disks_inside("/.snapshots") == []
    assert mounts.has_unmeasured_inside("/.snapshots") is False

    # Non-root Btrfs: /home/pool (/@data) is included; overlapping /home/sub (/@data/sub)
    # is skipped with >=, while in-place /home/pool/sub is included once where it sits.
    mounts_file.write_text(
        "1 0 8:1 / /home rw - ext4 /dev/sda1 rw\n"
        "2 1 0:60 /@data /home/pool rw - btrfs /dev/sdb rw\n"
        "3 1 0:60 /@data/sub /home/sub rw - btrfs /dev/sdb rw\n"
        "4 2 0:60 /@data/sub /home/pool/sub rw - btrfs /dev/sdb rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/home") == ["/home/pool", "/home/pool/sub"]
    assert mounts.skipped_disks_inside("/home") == ["/home/sub"]
    assert mounts.has_unmeasured_inside("/home") is True

    # Regular-dir Btrfs bind mount at / (not a subvolume) with pool at /mnt/pool is skipped >=.
    mounts_file.write_text(
        "1 0 0:30 /@/regular_dir / rw - btrfs /dev/sda2 rw\n"
        "2 1 0:30 / /mnt/pool rw - btrfs /dev/sda2 rw\n"
        "3 2 0:30 /@ /mnt/pool/@ rw - btrfs /dev/sda2 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside("/") == []
    assert mounts.skipped_disks_inside("/") == ["/mnt/pool"]
    assert mounts.has_unmeasured_inside("/") is True


def test_common_distro_mount_tables(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    cases = [
        # Ubuntu/Debian with /run, snap, and host-hunspell bind mount.
        (
            "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            "2 1 0:25 / /run rw - tmpfs tmpfs rw\n"
            "3 1 7:1 / /snap/firefox/1 rw - squashfs /dev/loop1 ro\n"
            "4 1 8:1 /usr/share/hunspell /var/snap/firefox/common/host-hunspell rw - ext4 /dev/sda1 rw\n"
            "5 1 8:2 / /home rw - ext4 /dev/sda2 rw\n",
            [("/home", False, []), ("/home/me", False, []),
             ("/var", False, ["/var/snap/firefox/common/host-hunspell"]),
             ("/usr", False, [])],
            [("/var", "/var/snap/firefox/common/host-hunspell")],
        ),
        # Fedora Workstation (Btrfs root + home + /run).
        (
            "1 0 0:30 /root / rw - btrfs /dev/nvme0n1p3 rw\n"
            "2 1 0:30 /home /home rw - btrfs /dev/nvme0n1p3 rw\n"
            "3 1 0:25 / /run rw - tmpfs tmpfs rw\n"
            "4 1 8:1 / /boot rw - ext4 /dev/nvme0n1p2 rw\n",
            [("/home", False, []), ("/home/me", False, []), ("/var", False, []),
             ("/boot", False, []), ("/usr", False, [])],
            [],
        ),
        # openSUSE Tumbleweed/Leap (booted snapshot, /.snapshots, /var, /home, /usr/local, efi).
        (
            "1 0 0:30 /@/.snapshots/1/snapshot / rw - btrfs /dev/sda2 rw\n"
            "2 1 0:30 /@/.snapshots /.snapshots rw - btrfs /dev/sda2 rw\n"
            "3 1 0:30 /@/var /var rw - btrfs /dev/sda2 rw\n"
            "4 1 0:30 /@/home /home rw - btrfs /dev/sda2 rw\n"
            "5 1 0:30 /@/usr/local /usr/local rw - btrfs /dev/sda2 rw\n"
            "6 1 0:30 /@/boot/grub2/x86_64-efi /boot/grub2/x86_64-efi rw - btrfs /dev/sda2 rw\n"
            "7 1 0:25 / /run rw - tmpfs tmpfs rw\n",
            [("/.snapshots", False, []), ("/home", False, []), ("/var", False, []),
             ("/usr", False, ["/usr/local"]),
             ("/boot", False, ["/boot/grub2/x86_64-efi"])],
            [],
        ),
        # Arch Btrfs (@, @home, @pkg, @log).
        (
            "1 0 0:30 /@ / rw - btrfs /dev/sda2 rw\n"
            "2 1 0:30 /@home /home rw - btrfs /dev/sda2 rw\n"
            "3 1 0:30 /@pkg /var/cache/pacman/pkg rw - btrfs /dev/sda2 rw\n"
            "4 1 0:30 /@log /var/log rw - btrfs /dev/sda2 rw\n"
            "5 1 0:25 / /run rw - tmpfs tmpfs rw\n",
            [("/home", False, []), ("/home/me", False, []),
             ("/var", False, ["/var/cache/pacman/pkg", "/var/log"]), ("/usr", False, [])],
            [],
        ),
        # Fedora Silverblue (composefs / + /var/home).
        (
            "1 0 0:20 / / ro - overlay composefs ro\n"
            "2 1 0:30 /root /sysroot rw - btrfs /dev/sda3 rw\n"
            "3 1 0:30 /root/ostree/deploy/fedora/var /var rw - btrfs /dev/sda3 rw\n"
            "4 3 0:30 /home /var/home rw - btrfs /dev/sda3 rw\n"
            "5 1 0:25 / /run rw - tmpfs tmpfs rw\n",
            [("/var/home", False, []), ("/var/home/me", False, [])],
            [],
        ),
        # NixOS (/nix/store in-place bind mount stays exact).
        (
            "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            "2 1 8:1 /nix/store /nix/store ro - ext4 /dev/sda1 ro\n"
            "3 1 0:25 / /run rw - tmpfs tmpfs rw\n",
            [("/nix", False, []), ("/nix/store", False, []), ("/home", False, [])],
            [("/nix", "/nix/store")],
        ),
    ]
    for table, checks, not_skipped in cases:
        mounts_file.write_text(table)
        mounts = fs.Mounts(mounts_file, tmp_path / "block")
        for path, expected_unmeasured, expected_disks in checks:
            assert mounts.has_unmeasured_inside(path) is expected_unmeasured, (path, table)
            assert mounts.disks_inside(path) == expected_disks, (path, table)
        for path, mount in not_skipped:
            assert mount not in mounts.skipped_disks_inside(path), (path, mount)


def test_zfs_datasets_group_by_pool_name(tmp_path):
    block = tmp_path / "block"
    drive = tmp_path / "devices/sda"
    (drive / "queue").mkdir(parents=True)
    (drive / "device").mkdir()
    (drive / "queue/rotational").write_text("1\n")
    block.mkdir()
    (block / "8:0").symlink_to(drive)
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 0:42 / / rw - zfs rpool/ROOT/ubuntu rw\n"
        "2 1 0:43 / /home rw - zfs rpool/USERDATA/home rw\n"
        "3 1 0:44 / /tank rw - zfs tank/data rw\n"
    )
    mounts = fs.Mounts(mounts_file, block)
    assert mounts.disk("/") == ("zfs:rpool", True)
    assert mounts.disk("/home") == ("zfs:rpool", True)
    assert mounts.disk("/tank") == ("zfs:tank", True)


def test_covered_file_bind_mount_and_shadowed_covering_source(tmp_path):
    (tmp_path / "block").mkdir()
    data = tmp_path / "data"
    inside_file = data / "f"
    bound_file = data / "f_copy"
    outside_file = tmp_path / "outside"
    data.mkdir()
    inside_file.write_bytes(b"abc")
    bound_file.write_bytes(b"abc")
    outside_file.write_bytes(b"xyz")

    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:1 {inside_file} {bound_file} rw - ext4 /dev/sda1 rw\n"
        f"3 1 8:2 /ext {outside_file} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert str(bound_file) in mounts.skipped_disks_inside(str(data))
    assert str(outside_file) not in mounts.skipped_disks_inside(str(tmp_path))
    assert mounts.has_unmeasured_inside(str(data)) is True

    # Shadowed covering source: /data/x has sdc mounted over it, so bind /data/y -> sdb:/x
    # is skipped with >= rather than undercounting sdb:/x with an exact total.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /data rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:3 / /data/x rw - ext4 /dev/sdc1 rw\n"
        "4 2 8:2 /x /data/y rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/data") == ["/data/y"]
    assert mounts.has_unmeasured_inside("/data") is True

    # Shadowed descendant of covering source: /data/x/sub covered by sdc, /data/y -> sdb:/x.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /data rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:3 / /data/x/sub rw - ext4 /dev/sdc1 rw\n"
        "4 2 8:2 /x /data/y rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/data") is True

    # Shadowed ancestor of covering source: /data/x covered by sdc, /data/y -> sdb:/x/sub.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /data rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:3 / /data/x rw - ext4 /dev/sdc1 rw\n"
        "4 2 8:2 /x/sub /data/y rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/data") is True

    # proc or autofs shadowing the covering source also marks >=.
    for shadow_type, shadow_src in (("proc", "proc"), ("autofs", "systemd-1")):
        mounts_file.write_text(
            "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            "2 1 8:2 / /data rw - ext4 /dev/sdb1 rw\n"
            f"3 2 0:20 / /data/dir rw - {shadow_type} {shadow_src} rw\n"
            "4 2 8:2 /dir /data/raw_dir rw - ext4 /dev/sdb1 rw\n"
        )
        mounts._load()
        assert mounts.skipped_disks_inside("/data") == ["/data/raw_dir"]
        assert mounts.has_unmeasured_inside("/data") is True


def test_file_bind_mount_edge_cases(tmp_path):
    (tmp_path / "block").mkdir()
    a = tmp_path / "a"
    a.mkdir()
    f = a / "f"
    f_copy = a / "f_copy"
    f1 = a / "f1"
    f2 = a / "f2"
    sub_dir = a / "sub"
    dup_dir = a / "dup"
    dup_file = dup_dir / "f_in_dup"
    for p in (f, f_copy, f1, f2):
        p.write_bytes(b"hello")
    sub_dir.mkdir()
    dup_dir.mkdir()
    dup_file.write_bytes(b"world")

    mounts_file = tmp_path / "mounts"
    # (1) In-place read-only file bind mount on ext4 and Btrfs is NOT skipped (exact).
    for fstype, dev, root_prefix in (("ext4", "8:1", ""), ("btrfs", "0:30", "/@")):
        mounts_file.write_text(
            f"1 0 {dev} {root_prefix or '/'} / rw - {fstype} /dev/sda1 rw\n"
            f"2 1 {dev} {root_prefix}{f} {f} ro - {fstype} /dev/sda1 ro\n"
        )
        mounts = fs.Mounts(mounts_file, tmp_path / "block")
        assert str(f) not in mounts.skipped_disks_inside(str(a))
        assert mounts.has_unmeasured_inside(str(a)) is False

    # (2) Btrfs same-disk file bind mount IS skipped with >=.
    mounts_file.write_text(
        "1 0 0:30 /@ / rw - btrfs /dev/sda1 rw\n"
        f"2 1 0:30 /@{f} {f_copy} rw - btrfs /dev/sda1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.skipped_disks_inside(str(a)) == [str(f_copy)]
    assert mounts.has_unmeasured_inside(str(a)) is True

    # (3a) Two bind mounts of the same outside file skip the second copy with >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 /ext/file {f1} rw - ext4 /dev/sdb1 rw\n"
        f"3 1 8:2 /ext/file {f2} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside(str(a)) == [str(f2)]
    assert mounts.has_unmeasured_inside(str(a)) is True

    # (3b) Same-depth dir mount wins over file bind mount (skipped with >=); shallower file bind
    # mount + deeper dir mount of same disk skips the deeper dir with >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 /ext/file {f1} rw - ext4 /dev/sdb1 rw\n"
        f"3 1 8:2 /ext {sub_dir} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.disks_inside(str(a)) == [str(sub_dir)]
    assert mounts.skipped_disks_inside(str(a)) == [str(f1)]
    assert mounts.has_unmeasured_inside(str(a)) is True

    deep_sub = a / "nested/sub"
    deep_sub.mkdir(parents=True)
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:2 /ext/file {f1} rw - ext4 /dev/sdb1 rw\n"
        f"3 1 8:2 /ext {deep_sub} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside(str(a)) == [str(deep_sub)]
    assert mounts.has_unmeasured_inside(str(a)) is True

    # (4) File bind mount inside a skipped duplicate directory marks >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        f"2 1 8:1 {a} {dup_dir} rw - ext4 /dev/sda1 rw\n"
        f"3 2 8:2 /ext/file {dup_file} rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside(str(a)) is True

    # (5) Atomically replaced bind-mount source (Linux mountinfo appends //deleted) marks >=.
    for suffix in ("//deleted", "\\040(deleted)"):
        mounts_file.write_text(
            "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            f"2 1 8:1 {f}{suffix} {f_copy} rw - ext4 /dev/sda1 rw\n"
        )
        mounts._load()
        assert mounts.skipped_disks_inside(str(a)) == [str(f_copy)]
        assert mounts.has_unmeasured_inside(str(a)) is True


def test_mount_parse_respects_mount_tree_visibility(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    # mount --move: older nfs4 (line 1) was moved onto newer ext4 (line 2), so parent_id is 2.
    mounts_file.write_text(
        "3 2 0:50 / /mnt/share rw - nfs4 server:/export rw\n"
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /mnt/share rw - ext4 /dev/sdb1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.is_local("/mnt/share") is False

    # Overmounted parent (both sibling parent_id=1 and child parent_id=2) drops hidden submounts.
    for over_parent in (1, 2):
        mounts_file.write_text(
            "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
            "2 1 8:2 / /mnt/x rw - ext4 /dev/sdb1 rw\n"
            "3 2 0:20 / /mnt/x/hidden_proc rw - proc proc rw\n"
            f"4 {over_parent} 8:3 / /mnt/x rw - ext4 /dev/sdc1 rw\n"
        )
        mounts._load()
        assert "/mnt/x/hidden_proc" not in mounts._table
        assert mounts._table["/mnt/x"][2] == "8:3"

    # Sibling prefix mount on same parent hides earlier submount under that prefix.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /mnt/p/sub rw - ext4 /dev/sdb1 rw\n"
        "3 1 8:3 / /mnt/p rw - ext4 /dev/sdc1 rw\n"
    )
    mounts._load()
    assert "/mnt/p/sub" not in mounts._table
    assert mounts._table["/mnt/p"][2] == "8:3"


def test_root_entry_parent_is_empty():
    assert fs.Entry("/").parent == ""


def test_overlapping_self_bind_mounts_mark_unmeasured(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    # Narrower onto broader: mount --bind /box/a/b /box/a
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /box/a/b /box/a rw - ext4 /dev/sda1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.skipped_disks_inside("/box") == ["/box/a"]
    assert mounts.has_unmeasured_inside("/box") is True

    # Broader onto narrower: mount --bind /box/a /box/a/b
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:1 /box/a /box/a/b rw - ext4 /dev/sda1 rw\n"
    )
    mounts._load()
    assert mounts.skipped_disks_inside("/box") == ["/box/a/b"]
    assert mounts.has_unmeasured_inside("/box") is True


def test_non_pseudo_mount_under_devtmpfs_marks_unmeasured(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:5 / /chroot/dev rw - devtmpfs devtmpfs rw\n"
        "3 2 0:25 / /chroot/dev/shm rw - tmpfs tmpfs rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.has_unmeasured_inside("/chroot") is True

    # Only pseudo-fs (devpts) under devtmpfs does not mark >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:5 / /chroot/dev rw - devtmpfs devtmpfs rw\n"
        "3 2 0:26 / /chroot/dev/pts rw - devpts devpts rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/chroot") is False


def test_follow_does_not_escape_non_local_mount_with_dotdot(tmp_path, monkeypatch):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:50 / /mnt/share rw - nfs4 server:/export rw\n"
        "3 1 0:40 / /mnt/auto rw - autofs systemd-1 rw\n"
        "4 3 8:2 / /mnt/auto/local rw - ext4 /dev/sdb1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    links = {
        "/home/alice/escape": "/mnt/share/link_dir/../../../home/alice/Documents",
        "/home/alice/auto_local": "/mnt/auto/local/docs",
    }

    def fake_readlink(path):
        if path in links:
            return links[path]
        raise OSError

    monkeypatch.setattr(os, "readlink", fake_readlink)
    resolved = mounts.real("/home/alice/escape")
    assert resolved.startswith("/mnt/share")
    assert mounts.is_local(resolved) is False
    assert mounts.real("/home/alice/auto_local") == "/mnt/auto/local/docs"
    assert mounts.is_local("/mnt/auto/local/docs") is True


def test_parse_handles_chroot_top_level_sibling_overmounts(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    # Two top-level rows sharing missing parent_id 99: sibling prefix hides earlier submount.
    mounts_file.write_text(
        "10 99 8:2 / /chroot/sub rw - ext4 /dev/sdb1 rw\n"
        "11 99 8:3 / /chroot rw - ext4 /dev/sdc1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert "/chroot/sub" not in mounts._table
    assert mounts._table["/chroot"][2] == "8:3"


def test_non_pseudo_submounts_under_proc_and_sys_mark_unmeasured(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    # Non-pseudo tmpfs mask or ext4 disk under /chroot/proc and /chroot/sys must mark >=.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:20 / /chroot/proc rw - proc proc rw\n"
        "3 2 0:21 / /chroot/proc/acpi rw - tmpfs tmpfs rw\n"
        "4 1 0:22 / /chroot/sys rw - sysfs sysfs rw\n"
        "5 4 8:2 / /chroot/sys/data rw - ext4 /dev/sdb1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts._table["/chroot/proc/acpi"][0] == "tmpfs"
    assert mounts._table["/chroot/sys/data"][0] == "ext4"
    assert mounts.has_unmeasured_inside("/chroot") is True

    # Nested pseudo-filesystems under /chroot/proc and /chroot/sys stay exact.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:20 / /chroot/proc rw - proc proc rw\n"
        "3 2 0:21 / /chroot/proc/sys/fs/binfmt_misc rw - binfmt_misc binfmt_misc rw\n"
        "4 1 0:22 / /chroot/sys rw - sysfs sysfs rw\n"
        "5 4 0:23 / /chroot/sys/fs/cgroup rw - cgroup2 cgroup2 rw\n"
    )
    mounts._load()
    assert mounts.has_unmeasured_inside("/chroot") is False

    # A pseudo-fs behind a network share keeps its children labelled "behind nfs4".
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:50 / /mnt/nfs rw - nfs4 server:/export rw\n"
        "3 2 0:20 / /mnt/nfs/proc rw - proc proc rw\n"
        "4 3 8:2 / /mnt/nfs/proc/disk rw - ext4 /dev/sdb1 rw\n"
    )
    mounts._load()
    assert mounts._table["/mnt/nfs/proc/disk"][0] == "behind nfs4"
    assert mounts.is_local("/mnt/nfs/proc/disk") is False


def test_parse_keeps_submount_of_winning_overmount_and_scales(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /mnt rw - ext4 /dev/sdb1 rw\n"
        "3 2 8:3 / /mnt/old_sub rw - ext4 /dev/sdc1 rw\n"
        "4 1 8:4 / /mnt rw - ext4 /dev/sdd1 rw\n"
        "5 4 8:5 / /mnt/new_sub rw - ext4 /dev/sde1 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts._table["/mnt"][2] == "8:4"
    assert "/mnt/old_sub" not in mounts._table
    assert mounts._table["/mnt/new_sub"][2] == "8:5"

    # Many sibling mounts directly under "/" parse quickly with linear-time visible_kids.
    lines = ["1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"]
    for i in range(2, 502):
        lines.append(f"{i} 1 7:{i} / /snap/pkg{i}/1 ro - squashfs /dev/loop{i} ro\n")
    mounts_file.write_text("".join(lines))
    mounts._load()
    assert len(mounts._table) == 501


def test_follow_dotdot_under_autofs_local_and_non_root_composefs(tmp_path, monkeypatch):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 0:40 / /mnt/auto rw - autofs systemd-1 rw\n"
        "3 2 8:2 / /mnt/auto/local rw - ext4 /dev/sdb1 rw\n"
        "4 1 0:50 / /mnt/comp ro - overlay composefs ro\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    asked = []
    links = {
        "/home/alice/in_local": "/mnt/auto/local/sub/../docs",
        "/home/alice/up_to_auto": "/mnt/auto/local/../../home/alice",
        "/mnt/comp/link": "/home/alice/target",
    }

    def fake_readlink(path):
        asked.append(path)
        if path in links:
            return links[path]
        raise OSError

    monkeypatch.setattr(os, "readlink", fake_readlink)
    assert mounts.real("/home/alice/in_local") == "/mnt/auto/local/docs"
    # Stopping at non-readable autofs avoids escaping into /home/alice via lexical "..".
    resolved = mounts.real("/home/alice/up_to_auto")
    assert resolved == "/mnt/auto"
    assert "/mnt/auto" not in asked
    # Non-root overlay composefs is not trusted for readlink.
    assert mounts.real("/mnt/comp/link") == "/mnt/comp/link"
    assert "/mnt/comp/link" not in asked


def test_around_includes_mount_point_for_same_root_overmounts(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /home rw - ext4 /dev/sda2 rw\n"
        "3 2 8:2 /sub /home/me/box/sub/bind rw - ext4 /dev/sda2 rw\n"
    )
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    before_mnt = mounts.around("/home/me/mnt")
    before_sub = mounts.around("/home/me/box/sub")
    assert mounts._mount_plan("/home/me/box/sub") == (["/home/me/box/sub/bind"], [], False)

    # Mount the same (8:2, /) over both child /home/me/mnt and ancestor /home/me/box.
    mounts_file.write_text(
        "1 0 8:1 / / rw - ext4 /dev/sda1 rw\n"
        "2 1 8:2 / /home rw - ext4 /dev/sda2 rw\n"
        "3 2 8:2 / /home/me/mnt rw - ext4 /dev/sda2 rw\n"
        "4 2 8:2 / /home/me/box rw - ext4 /dev/sda2 rw\n"
        "5 4 8:2 /sub /home/me/box/sub/bind rw - ext4 /dev/sda2 rw\n"
    )
    mounts._load()
    assert mounts.around("/home/me/mnt") != before_mnt
    assert mounts.around("/home/me/box/sub") != before_sub
    assert mounts._mount_plan("/home/me/box/sub") == ([], ["/home/me/box/sub/bind"], True)


def test_disk_mounts_excludes_disks_shadowed_by_non_disk_mount():
    mounts = (
        ("/", ("ext4", (b"8:1", b"/"), "8:1", "/dev/sda1")),
        [
            ("/hdd/dir/sub", "tmpfs", (b"0:20", b"/"), "0:20", "tmpfs"),
            ("/hdd/dir/sub/usb", "ext4", (b"8:2", b"/"), "8:2", "/dev/sdb1"),
            ("/hdd/dir/other", "ext4", (b"8:3", b"/"), "8:3", "/dev/sdc1"),
        ],
    )
    assert fs.FolderSizeNautilusExtension._disk_mounts(mounts) == {
        ("/hdd/dir/other", "ext4", (b"8:3", b"/"))
    }


def test_walk_catches_non_root_device_mismatch_as_read_error(tmp_path, monkeypatch):
    sub = tmp_path / "d/sub"
    sub.mkdir(parents=True)
    (sub / "f").write_bytes(b"x" * 1000)
    real_fstat = os.fstat

    class FakeStat:
        def __init__(self, info, dev):
            self.st_dev = dev
            self.st_ino = info.st_ino
            self.st_mode = info.st_mode

    # Return a different st_dev when fstat() runs on the opened subdir fd.
    target_ino = os.lstat(sub).st_ino
    monkeypatch.setattr(os, "fstat", lambda fd: (
        FakeStat(info, info.st_dev + 1) if (info := real_fstat(fd)).st_ino == target_ino else info))
    res = list(fs.measure([str(tmp_path / "d")], 1))
    _, (size, partial, _ms, complete, _dirs) = [item for item in res if isinstance(item, tuple)][0]
    assert size == 0
    assert partial is True
    assert complete is False


def test_mounts_changed_skips_callback_when_load_fails(tmp_path, monkeypatch):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text("1 0 8:1 / / rw - ext4 /dev/sda1 rw\n")
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    called = []
    mounts.on_change = lambda: called.append(1)

    orig_load = mounts._load
    monkeypatch.setattr(mounts, "_load", lambda: (_ for _ in ()).throw(OSError("boom")))
    assert mounts._changed() == fs.GLib.SOURCE_CONTINUE
    assert called == []

    monkeypatch.setattr(mounts, "_load", lambda: (_ for _ in ()).throw(ValueError("bad")))
    assert mounts._changed() == fs.GLib.SOURCE_CONTINUE
    assert called == []

    monkeypatch.setattr(mounts, "_load", orig_load)
    assert mounts._changed() == fs.GLib.SOURCE_CONTINUE
    assert called == [1]


def test_scanner_prefers_base_prefix_python_and_falls_back_to_path(tmp_path, monkeypatch):
    fake_prefix = tmp_path / "sys_python"
    bin_dir = fake_prefix / "bin"
    bin_dir.mkdir(parents=True)
    ver_name = f"python{sys.version_info[0]}.{sys.version_info[1]}"
    ver_py = bin_dir / ver_name
    ver_py.write_text("#!/bin/sh\n")
    ver_py.chmod(0o755)
    fallback_py = str(tmp_path / "path_python3")
    monkeypatch.setattr(sys, "base_prefix", str(fake_prefix))
    monkeypatch.setattr(
        fs.GLib, "find_program_in_path",
        lambda name: fallback_py if name == "python3" else None)
    mounts_file = tmp_path / "no_mounts"
    mounts_file.write_text("")
    mounts = fs.Mounts(mounts_file, tmp_path / "no_sys")
    scanner = fs.Scanner(mounts, lambda _e: True, lambda _e: None, lambda *_a: None)
    assert scanner._command[0] == str(ver_py)

    # Remove versioned executable; falls back to python3 in base_prefix/bin.
    ver_py.unlink()
    plain_py = bin_dir / "python3"
    plain_py.write_text("#!/bin/sh\n")
    plain_py.chmod(0o755)
    scanner = fs.Scanner(mounts, lambda _e: True, lambda _e: None, lambda *_a: None)
    assert scanner._command[0] == str(plain_py)

    # Remove both; falls back to PATH lookup.
    plain_py.unlink()
    scanner = fs.Scanner(mounts, lambda _e: True, lambda _e: None, lambda *_a: None)
    assert scanner._command[0] == fallback_py


def test_zfs_snapshot_source_groups_with_pool(tmp_path):
    (tmp_path / "block").mkdir()
    mounts_file = tmp_path / "mounts"
    mounts_file.write_text(
        "1 0 0:30 / / rw - zfs rpool/ROOT rw\n"
        "2 1 0:31 / /snap rw - zfs rpool@backup rw\n")
    mounts = fs.Mounts(mounts_file, tmp_path / "block")
    assert mounts.disk("/")[0] == mounts.disk("/snap")[0] == "zfs:rpool"


def test_saved_sizes_skips_save_when_extension_file_missing(tmp_path, monkeypatch):
    cache_file = tmp_path / "cache" / "sizes.json"
    saved = fs.SavedSizes(str(cache_file))
    saved._sizes = {"/d": [100, False]}
    monkeypatch.setattr(fs, "__file__", str(tmp_path / "uninstalled_folder_size.py"))
    assert saved._save() == fs.GLib.SOURCE_REMOVE
    assert not cache_file.exists()
    assert not cache_file.parent.exists()


