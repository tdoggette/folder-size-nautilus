import pathlib
import sys

import gi
import pytest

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
