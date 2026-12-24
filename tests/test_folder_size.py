"""Unit tests for the parts that need no files or processes."""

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


def test_shares_are_recognised(mounts):
    assert mounts.is_remote("/home/me/nas/deep") and mounts.is_remote("/home/me/cloud")
    assert not any(map(mounts.is_remote, ("/", "/proc/1", "/home/me", "/home/me/nas2")))
    assert mounts.shares_inside("/home") == ["/home/me/nas", "/home/me/cloud"]
    assert mounts.shares_inside("/home/me/nas") == []
    assert mounts.disk("/home/me/nas/x") == ("0:50", True)


def test_each_share_opened_in_nautilus_is_separate(mounts):
    names = {mounts.disk(f"/run/user/1/gvfs/smb-share:server=a,share={name}/x/y")
             for name in "bcb"}
    assert names == {(f"0:70/smb-share:server=a,share={name}", True) for name in "bc"}


def test_disks_inside(mounts):
    # The second mount of sdb1 and the bind mount hold files already counted.
    assert mounts.disks_inside("/home/me") == ["/home/me/My Disk"]
    assert mounts.disks_inside("/home/me/My Disk") == []
    assert mounts.disks_inside("/home/m") == []


def test_btrfs_subvolumes_count_once_each(mounts):
    assert mounts.disks_inside("/data") == ["/data/photos"]


def test_root_includes_other_disks_once(mounts):
    assert mounts.disks_inside("/") == ["/home", "/home/me/My Disk", "/data", "/data/photos"]


def test_spinning_disks_are_recognised(mounts):
    name, spinning = mounts.disk("/etc")
    assert name.endswith("/disk1") and not spinning
    name, spinning = mounts.disk("/home/me/My Disk/x")
    assert name.endswith("/disk3") and spinning
    assert mounts.disk("/data") == ("0:60", False)   # no such device here


def test_results_survive_the_trip_from_the_helper():
    results = [(0, False, ["/a"]), None, (12, True, ["/b\n", "/b\n/c\udcff", "/b\n/ü"]), None]
    assert fs.unpack(fs.pack(results)) == results
    assert fs.unpack(b"") == []


def test_reading_du_output():
    read = fs.Scanner._read_du
    assert read(["/a\nb", "/usb"], (b"10\t/a\nb\x005\t/usb\x00", b"")) == (15, False)
    assert read(["/a"], (b"10\t/a\x00", b"du: x: Permission denied\n")) == (10, True)
    assert read(["/a"], (b"", b"du: cannot access")) is None


@pytest.mark.parametrize("content", ["", "[]", "{", '{"/a": 1}', '{"/a": ["x", 1]}', "null"])
def test_damaged_saved_sizes_are_ignored(tmp_path, content):
    (tmp_path / "sizes.json").write_text(content)
    assert fs.SavedSizes(tmp_path / "sizes.json").get("/a") is None


def test_saved_sizes_drop_the_oldest(tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "MAX_ENTRIES", 2)
    saved = fs.SavedSizes(tmp_path / "sizes.json")
    for path in ("/a", "/b", "/a", "/c"):
        saved.set(path, (1, False))
    assert (saved.get("/a"), saved.get("/b")) == ((1, False), None)
