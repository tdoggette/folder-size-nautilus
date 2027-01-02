"""A release takes its number from folder_size.py and its text from CHANGELOG.md."""

import os
import re
import subprocess

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(name):
    with open(f"{REPOSITORY}/{name}", encoding="utf-8") as file:
        return file.read()


def notes(version):
    return subprocess.run(["make", "--silent", "notes", f"VERSION={version}"], cwd=REPOSITORY,
                          capture_output=True, text=True, check=False)


def test_the_newest_changelog_entry_is_this_version():
    version = re.search(r'^__version__ = "(.+)"$', read("folder_size.py"), re.M).group(1)
    newest, older = re.findall(r"^## (\S+)", read("CHANGELOG.md"), re.M)[:2]
    assert version == newest
    assert f"| **This one** ({version}; " in read("README.md")
    result = notes(version)
    assert result.returncode == 0 and result.stdout.strip() in read("CHANGELOG.md")
    assert result.stdout.strip() and "\n## " not in result.stdout
    assert notes(older).returncode != 0


def test_public_identifiers_are_unchanged():
    code = read("folder_size.py")
    assert 'COLUMN = "FolderSize::total"' in code
    assert 'ATTRIBUTE = "folder_size_nautilus_total"' in code
    assert "class FolderSizeNautilusExtension(" in code
    assert "column=FolderSize::total" in read("install.sh")

    import types
    import folder_size
    from gi.repository import Nautilus

    cls = folder_size.FolderSizeNautilusExtension
    assert all(issubclass(cls, p) for p in (
        Nautilus.ColumnProvider, Nautilus.InfoProvider, Nautilus.MenuProvider))
    stub = types.SimpleNamespace(_visibility=folder_size.ColumnVisibility(None, lambda: None))
    column = cls.get_columns(stub)[0]
    assert column.props.name == folder_size.COLUMN == "FolderSize::total"
    assert column.props.attribute == folder_size.ATTRIBUTE == "folder_size_nautilus_total"
