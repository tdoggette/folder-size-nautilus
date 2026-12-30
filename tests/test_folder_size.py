"""Unit tests for the parts that need no files or processes."""

import os
import random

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
                       ("/home/me/b", "/home/me/nas/y"), ("/c/up/z", "/data/photos/z"),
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
    assert mounts.disks_inside("/home") == ["/home/auto/usb"]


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
    assert mounts.around("/home/me/nas") == (mounts._table["/home/me/nas"], [])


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
