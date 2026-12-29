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


def test_shares_are_recognised(mounts):
    assert mounts.is_remote("/home/me/nas/deep") and mounts.is_remote("/home/me/cloud")
    assert not any(map(mounts.is_remote, ("/", "/proc/1", "/home/me", "/home/me/nas2")))
    assert mounts.shares_inside("/home") == ["/home/me/nas", "/home/me/cloud"]
    assert mounts.shares_inside("/home/me/nas") == []
    assert mounts.disk("/home/me/nas/x") == ("0:50", False)


def test_each_share_opened_in_nautilus_is_separate(mounts):
    names = {mounts.disk(f"/run/user/1/gvfs/smb-share:server=a,share={name}/x/y")
             for name in "bcb"}
    assert names == {(f"0:70/smb-share:server=a,share={name}", False) for name in "bc"}


def test_exfat_is_left_alone_only_on_a_spinning_disk(mounts, tmp_path):
    assert mounts.is_too_scattered("/home/me/My Disk/x")
    assert not mounts.is_too_scattered("/etc") and not mounts.is_too_scattered("/home/me")
    assert mounts.disks_inside("/home/me") == []
    (tmp_path / "devices/disk3/queue/rotational").write_text("0\n")
    mounts._load()
    assert not mounts.is_too_scattered("/home/me/My Disk/x")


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


@pytest.mark.parametrize("removable", [0, 1])
def test_usb_sticks_do_not_spin(mounts, tmp_path, removable):
    (tmp_path / "devices/disk3").rename(tmp_path / "devices/sdb")
    (tmp_path / "block/8:3").unlink()
    (tmp_path / "block/8:3").symlink_to(tmp_path / "devices/sdb/part")
    (tmp_path / "devices/sdb/removable").write_text(f"{removable}\n")
    assert mounts.disk("/home/me/My Disk")[1] == (not removable)
    assert mounts.is_too_scattered("/home/me/My Disk") == (not removable)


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
