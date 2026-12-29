"""A second Nautilus extension that watches what the one being tested shows.

Looks at the column every 40 ms (100 ms for many folders, or $P_EVERY) and writes to $P_OUT when the
first, half and all of the $P_N folders in $P_F had a size, and the longest time that
Nautilus's main loop didn't run ("gap"). With $P_LIVE, logs every change of that one
folder's text instead."""

import gc
import json
import os
import time

from gi.repository import GLib, GObject, Nautilus

ATTRIBUTE, FOLDER, OUT = (os.environ[name] for name in ("P_ATTRIBUTE", "P_F", "P_OUT"))
COUNT, LIVE = int(os.environ["P_N"]), os.environ.get("P_LIVE")
TICK = 0.02
EVERY = int(os.environ.get("P_EVERY") or (40 if COUNT < 100 else 100)) // 20   # ticks
# What an extension may use as a sort key.
INVISIBLE = "\u2060\u2061\u2062\u2063\u2064"


class ZzProbe(GObject.GObject, Nautilus.InfoProvider):
    def __init__(self):
        super().__init__()
        self.files = {}   # weak references: holding a file would look like it is in view
        self.opened = self.last = self.shown = None
        self.gap = self.ticks = 0
        self.times = {}
        GLib.timeout_add(int(TICK * 1000), self.tick)

    def update_file_info(self, file):
        path = file.get_location().get_path()
        if path and os.path.dirname(path) == FOLDER:
            self.files[path] = file.weak_ref()

    def tick(self):
        now = time.monotonic()
        if self.opened is None:
            if not os.path.exists(OUT + ".opened"):
                return True
            with open(OUT + ".opened", encoding="ascii") as file:
                self.opened = float(file.read())
        else:
            self.gap = max(self.gap, now - self.last - TICK)
        self.ticks += 1
        if LIVE:
            self.look_at_one(now)
        elif self.files and self.ticks % EVERY == 0:
            self.look_at_all(now)
        self.last = time.monotonic()
        return True

    @staticmethod
    def own_size_column():
        """{path: text} for nautilus-extensions-pack, which writes into the cells of Nautilus's own
        column, and only those on the screen. A text only if it is from there."""
        for thing in gc.get_objects():
            if hasattr(type(thing), "_bind_label_for_item"):
                return {cell["path"]: cell["label"].get_text() if cell["last_applied"] else ""
                        for cell in thing._bound_labels.values()}
        return {}

    def look_at_one(self, now):
        # By where it is now: Nautilus 50 doesn't tell when a file is renamed.
        files = (ref() for ref in self.files.values())
        file = next((file for file in files if file and not file.is_gone()
                     and file.get_location().get_path() == LIVE), None)
        text = file and file.get_string_attribute(ATTRIBUTE)
        if ATTRIBUTE == "own-size-column":
            text = self.own_size_column().get(LIVE)
        if text != self.shown:
            self.shown = text
            with open(OUT + ".live", "a", encoding="utf-8") as log:
                log.write(f"{now} {text}\n")

    def look_at_all(self, now):
        files = {path: ref() for path, ref in self.files.items()}
        texts = {path: (file.get_string_attribute(ATTRIBUTE) or "").lstrip(INVISIBLE)
                 for path, file in files.items() if file}
        count = COUNT
        if ATTRIBUTE == "own-size-column":
            texts = self.own_size_column()
            count = len(texts) or 1
        done = sum(any(map(str.isdigit, text)) for text in texts.values())
        before = len(self.times)
        for name, wanted in (("first", 1), ("half", count // 2 or 1), ("all", count)):
            if done >= wanted and name not in self.times:
                self.times[name] = round(now - self.opened, 3)
        if self.ticks % 25 == 0 or len(self.times) > before:
            self.write("", {"t": self.times, "gap": round(self.gap, 3), "shown": done})
        if "all" in self.times and len(self.times) > before:
            self.write(".texts", texts)

    @staticmethod
    def write(suffix, data):
        with open(OUT + ".new", "w", encoding="utf-8") as file:
            json.dump(data, file)
        os.rename(OUT + ".new", OUT + suffix)
