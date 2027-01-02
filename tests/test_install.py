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
case "$*" in
*.sha256*) exit 22 ;;
*) cp {REPOSITORY}/folder_size.py "$last" ;;
esac
"""


@pytest.fixture
def home(tmp_path):
    """A home folder, with the stand-ins where a shell looks first."""
    (tmp_path / "bin").mkdir()
    for name, script in (("nautilus", "#!/bin/sh\necho 'GNOME nautilus 46.4'\n"),
                         ("gsettings", GSETTINGS), ("curl", CURL)):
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
        installed.write_text('__version__ = "1.0.0"\n')

    (installed.parent / "__pycache__").mkdir()
    (installed.parent / "__pycache__/folder_size.cpython-313.pyc").touch()
    (home / ".cache/folder-size-nautilus").mkdir(parents=True)
    (home / ".cache/folder-size-nautilus/sizes.json").touch()
    assert install(home, "--uninstall", piped=piped).returncode == 0
    assert not files(home)
    assert not (home / ".cache/folder-size-nautilus").exists()
    assert not (home / ".local/share/nautilus-python").exists()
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
    (home / "bin/curl").write_text(
        "#!/bin/sh\nfor last; do :; done\n"
        "case \"$*\" in *.sha256*) exit 22 ;; *) echo oops > \"$last\" ;; esac\n")
    before = files(home)
    result = install(home, piped=True)
    assert result.returncode == 1 and "damaged" in result.stderr
    assert files(home) == before


def test_a_truncated_download_changes_nothing(home, tmp_path_factory):
    install(home)
    before = files(home)
    installed = home / ".local/share/nautilus-python/extensions/folder_size.py"
    original = installed.read_text(encoding="utf-8")
    truncated = tmp_path_factory.mktemp("src") / "truncated.py"
    truncated.write_text(original[:-20], encoding="utf-8")
    (home / "bin/curl").write_text(
        f"#!/bin/sh\nfor last; do :; done\n"
        f"case \"$*\" in *.sha256*) exit 22 ;; *) cp {truncated} \"$last\" ;; esac\n")
    result = install(home, piped=True)
    assert result.returncode == 1 and "damaged" in result.stderr
    assert files(home) == before and installed.read_text(encoding="utf-8") == original


def test_checksum_verification_and_mismatch(home):
    import hashlib
    with open(f"{REPOSITORY}/folder_size.py", "rb") as file:
        digest = hashlib.sha256(file.read()).hexdigest()
    good = home / "good.sha256"
    good.write_text(f"{digest}  folder_size.py\n")
    bad = home / "bad.sha256"
    bad.write_text(f"{'0' * 64}  folder_size.py\n")
    (home / "bin/curl").write_text(
        f"#!/bin/sh\nfor last; do :; done\n"
        f"case \"$*\" in *.sha256*) cp {good} \"$last\" ;; *) cp {REPOSITORY}/folder_size.py \"$last\" ;; esac\n")
    assert install(home, piped=True).returncode == 0
    before = files(home)
    (home / "bin/curl").write_text(
        f"#!/bin/sh\nfor last; do :; done\n"
        f"case \"$*\" in *.sha256*) cp {bad} \"$last\" ;; *) cp {REPOSITORY}/folder_size.py \"$last\" ;; esac\n")
    result = install(home, piped=True)
    assert result.returncode == 1 and "checksum" in result.stderr
    assert files(home) == before


def test_up_to_date_and_updated_messages(home):
    first = install(home)
    assert first.returncode == 0 and "Installed." in first.stdout
    second = install(home)
    assert second.returncode == 0 and "Already up to date" in second.stdout and "nautilus -q" not in second.stdout
    installed = home / ".local/share/nautilus-python/extensions/folder_size.py"
    installed.write_text('__version__ = "1.0.0"\n')
    third = install(home)
    assert third.returncode == 0 and "Updated 1.0.0 to " in third.stdout


@pytest.mark.parametrize("output, allowed", [
    ("GNOME nautilus 42.6", False),
    ("GNOME nautilus 42.6 (build 99)", False),
    ("GNOME nautilus 46.4 (Ubuntu 24.04)", True),
    ("42.6", False)])
def test_nautilus_version_check(home, output, allowed):
    (home / "bin/nautilus").write_text(f"#!/bin/sh\necho '{output}'\n")
    result = install(home)
    if allowed:
        assert result.returncode == 0
    else:
        assert result.returncode == 1 and "43 or later" in result.stderr


@pytest.mark.parametrize("tool, expected", [
    ("rpm-ostree", "rpm-ostree install nautilus-python"),
    ("transactional-update", "transactional-update pkg install python3-nautilus")])
def test_immutable_distros_print_command(home, tool, expected):
    script = f"{REPOSITORY}/install.sh"
    (home / "bin" / tool).write_text("#!/bin/sh\nexit 0\n")
    (home / "bin" / tool).chmod(0o755)
    body = open(script, encoding="utf-8").read().split("install_bindings() {")[1].split("\n}\n")[0]
    helper = subprocess.run(
        ["sh", "-c",
         'fail() { printf "install.sh: %s\\n" "$*" >&2; exit 1; }\n'
         'as_root() { "$@"; }\n' + body + "\n"],
        env={"HOME": str(home), "PATH": f"{home}/bin:/bin:/usr/bin"},
        capture_output=True, text=True, check=False)
    assert helper.returncode == 1 and expected in helper.stderr


def test_install_case_insensitive_column_and_signal_cleanup(home):
    (home / "columns").write_text("['name', 'foldersize::total']\n")
    assert install(home).returncode == 0
    assert (home / "columns").read_text() == "['name', 'foldersize::total']\n"
    assert install(home, "--uninstall").returncode == 0
    assert (home / "columns").read_text() == "['name']\n"

    # Verify signal trap cleans up temp files on SIGTERM under dash/sh.
    import signal
    import time
    (home / "bin/curl").write_text("#!/bin/sh\nsleep 10\n")
    (home / "bin/curl").chmod(0o755)
    with open(f"{REPOSITORY}/install.sh", encoding="utf-8") as script:
        proc = subprocess.Popen(
            ["sh", "-s", "--"],
            stdin=script,
            start_new_session=True,
            env={"HOME": str(home), "PATH": f"{home}/bin:{os.environ['PATH']}"},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    ext_dir = home / ".local/share/nautilus-python/extensions"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not list(ext_dir.glob(".folder_size.*")):
        time.sleep(0.05)
    assert list(ext_dir.glob(".folder_size.*"))
    os.killpg(proc.pid, signal.SIGTERM)
    proc.wait(timeout=5)
    assert list(ext_dir.glob(".folder_size.*")) == []


def test_local_install_does_not_create_checksum_temp_file(home):
    log = home / "mktemp.log"
    (home / "bin/mktemp").write_text(f'#!/bin/sh\necho "$1" >> "{log}"\nexec /bin/mktemp "$@"\n')
    (home / "bin/mktemp").chmod(0o755)
    ext_src = home / "src"
    ext_src.mkdir()
    script_copy = ext_src / "install.sh"
    script_copy.write_text(open(f"{REPOSITORY}/install.sh", encoding="utf-8").read())
    (ext_src / "folder_size.py").write_text(open(f"{REPOSITORY}/folder_size.py", encoding="utf-8").read())
    env = {"HOME": str(home), "PATH": f"{home}/bin:{os.environ['PATH']}"}
    result = subprocess.run(["sh", str(script_copy)], env=env, cwd=home,
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0
    assert "folder_size_sha" not in log.read_text()


def test_has_bindings_checks_nautilus_4_extension_dir(home):
    ext_dir = home / "custom-nautilus-ext"
    ext_dir.mkdir()
    (ext_dir / "libnautilus-python.so").touch()
    fake_root = home / "fake_root"
    fake_root.mkdir()
    body = open(f"{REPOSITORY}/install.sh", encoding="utf-8").read().split(
        "has_bindings() {")[1].split("\n}\n")[0]
    body = body.replace("/usr/", f"{fake_root}/usr/").replace("/run/", f"{fake_root}/run/")
    found = subprocess.run(
        ["sh", "-c", "has_bindings() {" + body + "\n}\nhas_bindings\n"],
        env={"HOME": str(home), "NAUTILUS_4_EXTENSION_DIR": str(ext_dir)},
        capture_output=True, text=True, check=False)
    assert found.returncode == 0
    missing = subprocess.run(
        ["sh", "-c", "has_bindings() {" + body + "\n}\nhas_bindings\n"],
        env={"HOME": str(home), "NAUTILUS_4_EXTENSION_DIR": str(home / "empty")},
        capture_output=True, text=True, check=False)
    assert missing.returncode != 0

