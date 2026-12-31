"""Runs install.sh in an empty home folder, with stand-ins for gsettings and curl."""

import os
import subprocess

import pytest

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GSETTINGS = """#!/bin/sh
case $1 in
get) cat "$HOME/columns" ;;
set) echo "$4" > "$HOME/columns" ;;
esac
"""
CURL = f"""#!/bin/sh
for last; do :; done
cp {REPOSITORY}/folder_size.py "$last"
"""


@pytest.fixture
def home(tmp_path):
    """A home folder, with the stand-ins where a shell looks first."""
    (tmp_path / "bin").mkdir()
    for name, script in (("nautilus", "#!/bin/sh\n"), ("gsettings", GSETTINGS), ("curl", CURL)):
        (tmp_path / "bin" / name).write_text(script)
        (tmp_path / "bin" / name).chmod(0o755)
    (tmp_path / "columns").write_text("['name', 'size']\n")
    return tmp_path


def install(home, *args, piped=False):
    env = {"HOME": str(home), "PATH": f"{home}/bin:{os.environ['PATH']}"}
    script = f"{REPOSITORY}/install.sh"
    with open(script, encoding="utf-8") as file:
        return subprocess.run(
            ["sh", "-s", "--", *args] if piped else ["sh", script, *args], env=env,
            stdin=file if piped else None, cwd=home, capture_output=True, text=True, check=False)


def files(home):
    return sorted(str(path.relative_to(home)) for path in home.rglob("*")
                  if path.is_file() and path.parent.name != "bin" and path.name != "columns")


@pytest.mark.parametrize("piped", [False, True])
def test_installing_updating_and_removing(home, piped):
    installed = home / ".local/share/nautilus-python/extensions/folder_size.py"
    for _ in range(2):
        assert install(home, piped=piped).returncode == 0
        assert files(home) == [str(installed.relative_to(home))]
        with open(f"{REPOSITORY}/folder_size.py", encoding="utf-8") as file:
            assert installed.read_text(encoding="utf-8") == file.read()
        assert (home / "columns").read_text() == "['name', 'size', 'FolderSize::total']\n"
        installed.write_text("an old version")

    (installed.parent / "__pycache__").mkdir()
    (installed.parent / "__pycache__/folder_size.cpython-313.pyc").touch()
    (home / ".cache/folder-size-nautilus").mkdir(parents=True)
    (home / ".cache/folder-size-nautilus/sizes.json").touch()
    assert install(home, "--uninstall", piped=piped).returncode == 0
    assert not files(home)
    assert not (home / ".cache/folder-size-nautilus").exists()
    assert (home / "columns").read_text() == "['name', 'size']\n"


def test_only_the_file_next_to_the_script_is_used(home):
    """Not one that happens to be in the current folder, if the script comes from curl."""
    installed = home / ".local/share/nautilus-python/extensions/folder_size.py"
    (home / "install.sh").touch()
    (home / "folder_size.py").write_text("class FolderSizeNautilusExtension: 0\n")
    assert install(home, piped=True).returncode == 0
    assert installed.read_text(encoding="utf-8") != (home / "folder_size.py").read_text()


def test_removing_leaves_other_extensions(home):
    other = home / ".local/share/nautilus-python/extensions/other.py"
    other.parent.mkdir(parents=True)
    other.touch()
    install(home)
    install(home, "--uninstall")
    assert files(home) == [str(other.relative_to(home))]


@pytest.mark.parametrize("before, added, removed", [
    ("['FolderSize::total']", "['FolderSize::total']", "[]"),
    ("@as []", "['FolderSize::total']", "[]"),
    ("['FolderSize::total', 'size']", "['FolderSize::total', 'size']", "['size']")])
def test_other_columns_are_kept(home, before, added, removed):
    (home / "columns").write_text(before + "\n")
    install(home)
    assert (home / "columns").read_text() == added + "\n"
    install(home, "--uninstall")
    assert (home / "columns").read_text() == removed + "\n"


def test_a_damaged_download_changes_nothing(home):
    install(home)
    (home / "bin/curl").write_text("#!/bin/sh\nfor last; do :; done\necho oops > \"$last\"\n")
    before = files(home)
    result = install(home, piped=True)
    assert result.returncode == 1 and "damaged" in result.stderr
    assert files(home) == before
