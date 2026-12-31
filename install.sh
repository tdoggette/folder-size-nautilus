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
folder=${XDG_DATA_HOME:-$HOME/.local/share}/nautilus-python/extensions
cache=${XDG_CACHE_HOME:-$HOME/.cache}/folder-size-nautilus
column=FolderSize::total

fail() { echo "install.sh: $*" >&2; exit 1; }

has_bindings() {
    for file in /usr/lib*/nautilus/extensions-4/libnautilus-python.so \
                /usr/lib/*/nautilus/extensions-4/libnautilus-python.so; do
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
    echo "Installing Nautilus's Python bindings..."
    if command -v apt-get >/dev/null; then as_root apt-get install -y python3-nautilus
    elif command -v dnf >/dev/null; then as_root dnf install -y nautilus-python
    elif command -v pacman >/dev/null; then as_root pacman -S --needed --noconfirm nautilus-python
    elif command -v zypper >/dev/null; then as_root zypper --non-interactive install python3-nautilus
    else fail "install the package called nautilus-python or python3-nautilus, then try again"
    fi
}

# Adds the column to the list view, or removes it. $1 is "add" or "remove".
set_column() {
    command -v gsettings >/dev/null || return 0
    columns=$(gsettings get org.gnome.nautilus.list-view default-visible-columns) || return 0
    case $1:$columns in
        add:*"'$column'"*) return 0 ;;
        add:*"[]") columns="['$column']" ;;
        add:*"']") columns="${columns%]}, '$column']" ;;
        remove:*"'$column'"*)
            columns=$(echo "$columns" | sed "s/, '$column'//; s/'$column', //; s/'$column'//") ;;
        *) return 0 ;;
    esac
    gsettings set org.gnome.nautilus.list-view default-visible-columns "$columns" || true
}

case ${1-} in
    "") ;;
    --uninstall)
        rm -f "$folder/folder_size.py" "$folder"/__pycache__/folder_size.*.pyc "$cache/sizes.json"
        # These stay if anything else is in them.
        rmdir "$folder/__pycache__" "$folder" "$cache" 2>/dev/null || true
        set_column remove
        echo "Removed. To finish, restart Nautilus, which closes its windows: nautilus -q"
        exit ;;
    *) fail "unknown option: $1" ;;
esac

command -v nautilus >/dev/null || fail "Nautilus (GNOME Files) isn't installed"
has_bindings || install_bindings
has_bindings || fail "this needs Nautilus 43 or later"

mkdir -p "$folder"
new=$(mktemp "$folder/.folder_size.XXXXXX")
trap 'rm -f "$new"' EXIT
local=$(dirname "$0")/folder_size.py
# When this is piped into sh, whatever is in the current folder has nothing to do with it.
if [ "$(basename "$0")" = install.sh ] && [ -f "$local" ]; then cp "$local" "$new"
elif command -v curl >/dev/null; then curl -fsSL "$url" -o "$new"
else wget -qO "$new" "$url"
fi
grep -q '^class FolderSizeNautilusExtension' "$new" || fail "the download is damaged"
chmod 644 "$new"
mv "$new" "$folder/folder_size.py"
set_column add

echo "Installed. To finish, restart Nautilus, which closes its windows: nautilus -q"
echo "Then switch to list view to see the Total Size column."
