#!/bin/sh
# Installs the Total Size column for Nautilus, for the current user.
#
#   sh install.sh              install or update
#   sh install.sh --uninstall  remove
#
# It installs Nautilus's Python bindings if they are missing (this asks for your
# password), copies one file, and turns the column on.
set -eu

url=https://github.com/tdoggette/folder-size-nautilus/releases/latest/download/folder_size.py
case ${XDG_DATA_HOME-} in /*) data_home=$XDG_DATA_HOME ;; *) data_home=$HOME/.local/share ;; esac
case ${XDG_CACHE_HOME-} in /*) cache_home=$XDG_CACHE_HOME ;; *) cache_home=$HOME/.cache ;; esac
folder=$data_home/nautilus-python/extensions
cache=$cache_home/folder-size-nautilus
column=FolderSize::total

fail() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

version_of() {
    sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$1" 2>/dev/null | head -n 1
}

check_nautilus_version() {
    version=$(nautilus --version 2>/dev/null | sed -n 's/^[^0-9]*\([0-9][0-9]*\).*/\1/p' | head -n 1)
    if [ -n "$version" ] && [ "$version" -lt 43 ]; then
        fail "this needs Nautilus 43 or later (found $version)"
    fi
}

has_bindings() {
    [ -n "${NAUTILUS_4_EXTENSION_DIR-}" ] && [ -e "$NAUTILUS_4_EXTENSION_DIR/libnautilus-python.so" ] && return 0
    for file in /usr/lib*/nautilus/extensions-4/libnautilus-python.so \
                /usr/lib/*/nautilus/extensions-4/libnautilus-python.so \
                /usr/local/lib*/nautilus/extensions-4/libnautilus-python.so \
                /usr/local/lib/*/nautilus/extensions-4/libnautilus-python.so \
                /run/current-system/sw/lib/nautilus/extensions-4/libnautilus-python.so; do
        [ -e "$file" ] && return 0
    done
    return 1
}

as_root() {
    if [ "$(id -u)" = 0 ]; then "$@"
    elif command -v sudo >/dev/null; then sudo "$@"
    else fail "run this as root, then try again: $*"
    fi
}

install_bindings() {
    if command -v rpm-ostree >/dev/null; then
        fail "on this system, run: rpm-ostree install nautilus-python (then reboot and try again)"
    elif command -v transactional-update >/dev/null; then
        fail "on this system, run: sudo transactional-update pkg install python3-nautilus (then reboot and try again)"
    elif [ -e /etc/NIXOS ]; then
        fail "on NixOS, add pkgs.nautilus-python to your configuration and try again"
    elif command -v apt-get >/dev/null; then
        echo "Installing Nautilus's Python bindings..."
        as_root apt-get install -y python3-nautilus
    elif command -v dnf >/dev/null; then
        echo "Installing Nautilus's Python bindings..."
        as_root dnf install -y nautilus-python
    elif command -v pacman >/dev/null; then
        echo "Installing Nautilus's Python bindings..."
        as_root pacman -S --needed --noconfirm nautilus-python
    elif command -v zypper >/dev/null; then
        echo "Installing Nautilus's Python bindings..."
        as_root zypper --non-interactive install python3-nautilus
    elif command -v xbps-install >/dev/null; then
        echo "Installing Nautilus's Python bindings..."
        as_root xbps-install -y nautilus-python
    else fail "install the package called nautilus-python or python3-nautilus, then try again"
    fi
}

download() {
    if command -v curl >/dev/null; then curl -fsSL "$1" -o "$2"
    else wget -qO "$2" "$1"
    fi
}

# Adds the column to the list view, or removes it. $1 is "add" or "remove".
set_column() {
    command -v gsettings >/dev/null || return 0
    columns=$(gsettings get org.gnome.nautilus.list-view default-visible-columns) || return 0
    lower=$(printf '%s\n' "$columns" | LC_ALL=C tr '[:upper:]' '[:lower:]')
    lower_col=$(printf '%s\n' "$column" | LC_ALL=C tr '[:upper:]' '[:lower:]')
    case $1:$lower in
        add:*"'$lower_col'"*) return 0 ;;
        add:*"[]") columns="['$column']" ;;
        add:*"']") columns="${columns%]}, '$column']" ;;
        remove:*"'$lower_col'"*)
            col_re="[Ff][Oo][Ll][Dd][Ee][Rr][Ss][Ii][Zz][Ee]::[Tt][Oo][Tt][Aa][Ll]"
            columns=$(printf '%s\n' "$columns" | sed "s/, *'$col_re'//g; s/'$col_re', *//g; s/'$col_re'//g") ;;
        *) return 0 ;;
    esac
    gsettings set org.gnome.nautilus.list-view default-visible-columns "$columns" || true
}

case ${1-} in
    "") ;;
    --uninstall)
        rm -f "$folder/folder_size.py" "$folder"/__pycache__/folder_size.*.pyc "$cache/sizes.json"
        # These stay if anything else is in them.
        rmdir "$folder/__pycache__" "$folder" "$(dirname -- "$folder")" "$cache" 2>/dev/null || true
        set_column remove
        echo "Removed. To finish, restart Nautilus, which closes its windows: nautilus -q"
        exit ;;
    *) fail "unknown option: $1" ;;
esac

command -v nautilus >/dev/null || fail "Nautilus (GNOME Files) isn't installed"
check_nautilus_version
has_bindings || install_bindings
has_bindings || fail "this needs Nautilus 43 or later"

mkdir -p "$folder"
new=
checksum=
trap 'rm -f ${new:+"$new"} ${checksum:+"$checksum"}' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
new=$(mktemp "$folder/.folder_size.XXXXXX")
local=$(dirname -- "$0")/folder_size.py
# When this is piped into sh, whatever is in the current folder has nothing to do with it.
if [ "$(basename -- "$0")" = install.sh ] && [ -f "$local" ]; then
    cp -- "$local" "$new"
else
    download "$url" "$new" || fail "download failed"
    if command -v sha256sum >/dev/null; then
        checksum=$(mktemp "$folder/.folder_size_sha.XXXXXX")
        if download "$url.sha256" "$checksum" 2>/dev/null; then
            expected=$(awk 'NR == 1 { sub(/\r$/, ""); print $1 }' "$checksum")
            actual=$(sha256sum "$new" | awk '{ print $1 }')
            if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then
                fail "the download checksum didn't match"
            fi
        fi
    fi
fi
grep -q '^class FolderSizeNautilusExtension' "$new" || fail "the download is damaged"
if command -v python3 >/dev/null; then
    python3 -c 'import ast, sys; ast.parse(open(sys.argv[1], "rb").read())' "$new" 2>/dev/null ||
        fail "the download is damaged"
fi

target=$folder/folder_size.py
new_ver=$(version_of "$new")
old_ver=$(version_of "$target")
if [ -f "$target" ] && cmp -s "$new" "$target"; then
    set_column add
    printf 'Already up to date (%s).\n' "${new_ver:-unknown}"
    exit 0
fi

chmod 644 "$new"
mv "$new" "$target"
set_column add

if [ -n "$old_ver" ] && [ -n "$new_ver" ] && [ "$old_ver" != "$new_ver" ]; then
    printf 'Updated %s to %s. To finish, restart Nautilus, which closes its windows: nautilus -q\n' "$old_ver" "$new_ver"
else
    echo "Installed. To finish, restart Nautilus, which closes its windows: nautilus -q"
    echo "Then switch to list view to see the Total Size column."
fi
