import pathlib
import sys

import gi

versions = gi.Repository.get_default().enumerate_versions("Nautilus")
gi.require_version("Nautilus", max(versions, default="4.0"))
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
