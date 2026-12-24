"""Whether the column is showing, with Nautilus's real settings, but kept in memory."""

import os

os.environ["GSETTINGS_BACKEND"] = "memory"

import pytest  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

import folder_size as fs  # noqa: E402

FOLDER = "/some/folder"


@pytest.fixture
def custom(monkeypatch):
    """The columns that Nautilus has saved for each folder."""
    columns = {}

    class File:
        def __init__(self, path):
            self.path = path

        def query_info(self, key, _flags, _cancellable):
            if self.path not in columns:
                raise GLib.Error("no such file")
            info = Gio.FileInfo()
            info.set_attribute_stringv(key, columns[self.path])
            return info

        def query_info_async(self, _key, _flags, _priority, _cancellable, done, data):
            GLib.idle_add(done, self, None, data)

        def query_info_finish(self, _result):
            return self.query_info(fs.ColumnVisibility.KEY, None, None)

    monkeypatch.setattr(fs.Gio.File, "new_for_path", File)
    return columns


@pytest.fixture
def settings():
    if not Gio.SettingsSchemaSource.get_default().lookup("org.gnome.nautilus.list-view", True):
        pytest.skip("Nautilus isn't installed")
    viewer = Gio.Settings.new("org.gnome.nautilus.preferences")
    columns = Gio.Settings.new("org.gnome.nautilus.list-view")
    viewer.set_string("default-folder-viewer", "list-view")
    columns.set_strv("default-visible-columns", ["name", fs.COLUMN])
    return viewer, columns


def handle_events():
    while GLib.MainContext.default().iteration(False):
        pass


def test_settings_decide(settings, custom):
    viewer, columns = settings
    changes = []
    visibility = fs.ColumnVisibility(fs.Mounts(), lambda: changes.append(1))
    assert visibility.showing_in(FOLDER)
    columns.set_strv("default-visible-columns", ["name"])
    handle_events()
    assert not visibility.showing_in(FOLDER) and changes
    columns.set_strv("default-visible-columns", ["name", fs.COLUMN.lower()])
    assert visibility.showing_in(FOLDER)
    viewer.set_string("default-folder-viewer", "icon-view")
    assert not visibility.showing_in(FOLDER)


def test_a_folder_can_have_its_own_columns(settings, custom, monkeypatch):
    custom[FOLDER] = ["name", "size"]
    visibility = fs.ColumnVisibility(fs.Mounts(), lambda: None)
    assert not visibility.showing_in(FOLDER)
    assert visibility.showing_in("/some/other")
    custom[FOLDER] = ["name", fs.COLUMN]
    monkeypatch.setattr(fs.ColumnVisibility, "TTL", -1)
    assert visibility.showing_in(FOLDER)


def test_a_share_is_asked_without_waiting(settings, custom, monkeypatch):
    custom[FOLDER] = ["name", "size"]
    monkeypatch.setattr(fs.Mounts, "is_remote", lambda *_args: True)
    changes = []
    visibility = fs.ColumnVisibility(fs.Mounts(), lambda: changes.append(1))
    assert visibility.showing_in(FOLDER)   # by the general settings, so far
    handle_events()
    assert changes and not visibility.showing_in(FOLDER)
