"""Whether the column is showing, with Nautilus's real settings, but kept in memory."""

import os

os.environ["GSETTINGS_BACKEND"] = "memory"

import pytest  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

import folder_size as fs  # noqa: E402

FOLDER = "/some/folder"
pytestmark = pytest.mark.usefixtures("real_files")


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


class FakeNautilus:
    """Holds columns like Nautilus: it asks once and keeps the answer, and each list view
    holds them too."""

    def __init__(self, extension):
        self.extension = extension
        self.columns = None

    def list_view(self):
        if not self.columns:
            self.columns = self.hold(self.extension.get_columns())
        return self.hold(self.columns)

    @staticmethod
    def hold(columns):
        store = Gio.ListStore()
        for column in columns:
            store.append(column)
        return store


def test_a_list_stays_in_view_when_another_window_changes_to_the_grid(settings, custom,
                                                                      tmp_path, monkeypatch):
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(tmp_path))
    viewer, columns = settings
    extension = fs.FolderSizeNautilusExtension()
    visibility, nautilus = extension._visibility, FakeNautilus(extension)
    first, second = nautilus.list_view(), nautilus.list_view()
    second.remove_all()
    viewer.set_string("default-folder-viewer", "icon-view")
    assert visibility.showing_in(FOLDER)
    columns.set_strv("default-visible-columns", ["name"])
    assert not visibility.showing_in(FOLDER)
    columns.set_strv("default-visible-columns", ["name", fs.COLUMN])
    assert visibility.showing_in(FOLDER)
    first.remove_all()   # the last list is closed, or becomes a grid too
    assert not visibility.showing_in(FOLDER)
    third = nautilus.list_view()
    assert visibility.showing_in(FOLDER) and third


def test_only_grids_show_nothing(settings, custom, tmp_path, monkeypatch):
    monkeypatch.setattr(GLib, "get_user_cache_dir", lambda: str(tmp_path))
    settings[0].set_string("default-folder-viewer", "icon-view")
    extension = fs.FolderSizeNautilusExtension()
    assert not extension._visibility.showing_in(FOLDER)
    captions = FakeNautilus.hold(extension.get_columns())   # Nautilus 50 asks for its settings
    assert not extension._visibility.showing_in(FOLDER) and captions


def test_a_folder_can_have_its_own_columns(settings, custom, monkeypatch):
    custom[FOLDER] = ["name", "size"]
    visibility = fs.ColumnVisibility(fs.Mounts(), lambda: None)
    assert not visibility.showing_in(FOLDER)
    assert visibility.showing_in("/some/other")
    custom[FOLDER] = ["name", fs.COLUMN]
    monkeypatch.setattr(fs.ColumnVisibility, "TTL", -1)
    assert visibility.showing_in(FOLDER)


def test_a_share_is_not_asked_for_its_columns(settings, custom, monkeypatch):
    """A local disk can be mounted inside one."""
    custom[FOLDER] = ["name", "size"]
    monkeypatch.setattr(fs.Mounts, "is_local", lambda *_args: False)
    assert fs.ColumnVisibility(fs.Mounts(), lambda: None).showing_in(FOLDER)


def test_missing_schema_or_key_fails_safe(settings, custom, monkeypatch):
    monkeypatch.setattr(Gio.SettingsSchemaSource, "get_default", staticmethod(lambda: None))
    visibility = fs.ColumnVisibility(fs.Mounts(), lambda: None)
    assert not visibility.showing_in(FOLDER)


def test_missing_grefcount_falls_back_to_setting(settings, custom, monkeypatch):
    viewer, _columns = settings
    viewer.set_string("default-folder-viewer", "icon-view")
    visibility = fs.ColumnVisibility(fs.Mounts(), lambda: None)
    real_getattr = getattr

    def hide_refcount(obj, name, *default):
        if obj is visibility.column and name == "__grefcount__":
            return default[0] if default else None
        return real_getattr(obj, name, *default)

    monkeypatch.setattr("builtins.getattr", hide_refcount)
    assert not visibility.showing_in(FOLDER)
    viewer.set_string("default-folder-viewer", "list-view")
    assert visibility.showing_in(FOLDER)


def test_custom_columns_evict_oldest_instead_of_clearing(settings, custom):
    visibility = fs.ColumnVisibility(fs.Mounts(), lambda: None)
    for index in range(105):
        custom[f"/f/{index}"] = ["name", "size"]
        visibility._custom_columns(f"/f/{index}")
    assert len(visibility._custom) == 100
    assert "/f/0" not in visibility._custom and "/f/104" in visibility._custom
