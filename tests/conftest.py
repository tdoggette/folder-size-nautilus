import pathlib
import sys

import gi

versions = gi.Repository.get_default().enumerate_versions("Nautilus")
gi.require_version("Nautilus", max(versions, default="4.0"))
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

import folder_size  # noqa: E402

# GitHub runs the tests in containers, whose files are on this. It isn't measured otherwise.
folder_size.LOCAL_FS |= {"overlay"}
