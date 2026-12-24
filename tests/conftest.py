import pathlib
import sys

import gi

gi.require_version("Nautilus", "4.0")
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
