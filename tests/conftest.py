import pathlib
import sys

import os

import gi
import pytest
from gi.repository import GLib

versions = gi.Repository.get_default().enumerate_versions("Nautilus")
gi.require_version("Nautilus", max(versions, default="4.0"))
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

import folder_size  # noqa: E402


@pytest.fixture
def real_files():
    """GitHub runs the tests in containers, whose files are on an overlay. That isn't measured
    otherwise, so tests with a mount table of their own must not use this."""
    with pytest.MonkeyPatch.context() as patch:   # its own, as some tests undo theirs halfway
        patch.setattr(folder_size, "LOCAL_FS", folder_size.LOCAL_FS | {"overlay"})
        yield


@pytest.fixture(autouse=True)
def close_fds(monkeypatch):
    """Remove GLib sources and close Mounts/Watches file descriptors after each test."""
    sources, all_mounts, all_watches = [], [], []
    add_fd = GLib.unix_fd_add_full
    add_timeout = GLib.timeout_add
    add_timeout_s = GLib.timeout_add_seconds
    add_idle = GLib.idle_add
    mounts_init = folder_size.Mounts.__init__
    watches_init = folder_size.Watches.__init__

    def track(fn):
        def wrapper(*args, **kwargs):
            sid = fn(*args, **kwargs)
            sources.append(sid)
            return sid
        return wrapper

    def spy_mounts(self, *args, **kwargs):
        mounts_init(self, *args, **kwargs)
        all_mounts.append(self)

    def spy_watches(self, *args, **kwargs):
        watches_init(self, *args, **kwargs)
        all_watches.append(self)

    monkeypatch.setattr(GLib, "unix_fd_add_full", track(add_fd))
    monkeypatch.setattr(GLib, "timeout_add", track(add_timeout))
    monkeypatch.setattr(GLib, "timeout_add_seconds", track(add_timeout_s))
    monkeypatch.setattr(GLib, "idle_add", track(add_idle))
    monkeypatch.setattr(folder_size.Mounts, "__init__", spy_mounts)
    monkeypatch.setattr(folder_size.Watches, "__init__", spy_watches)
    yield
    ctx = GLib.MainContext.default()
    for sid in sources:
        if ctx.find_source_by_id(sid):
            GLib.source_remove(sid)
    for mounts in all_mounts:
        if not mounts._source.closed:
            mounts._source.close()
    for watches in all_watches:
        if watches._fd >= 0:
            try:
                os.close(watches._fd)
            except OSError:
                pass
            watches._fd = -1


@pytest.fixture(autouse=True)
def fail_on_callback_exceptions():
    """PyGObject swallows exceptions raised in GLib callbacks; turn them into test failures."""
    errors = []
    orig_hook = sys.excepthook

    def hook(exc_type, exc_value, exc_tb):
        errors.append((exc_type, exc_value))
        orig_hook(exc_type, exc_value, exc_tb)

    sys.excepthook = hook
    try:
        yield
    finally:
        sys.excepthook = orig_hook
    if errors:
        summary = ", ".join(f"{t.__name__}: {v}" for t, v in errors)
        pytest.fail(f"uncaught callback exception(s): {summary}")

