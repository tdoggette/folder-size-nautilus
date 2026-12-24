# What is compared. To add one, add a case here and its name to PRODUCTS.
# shellcheck shell=sh disable=SC2034

PRODUCTS="folder-size-nautilus show-folder-size-nautilus"

# product NAME: sets FILE (the extension), COLUMN, ATTRIBUTE and MARKER (a file in the
# home folder that keeps it from changing the visible columns itself)
product() {
    FILE='' COLUMN='' ATTRIBUTE=none MARKER=''
    case $1 in
    folder-size-nautilus)
        FILE=${FOLDER_SIZE:-$HERE/../folder_size.py}
        COLUMN=FolderSize::total ATTRIBUTE=folder_size_nautilus_total ;;
    show-folder-size-nautilus)
        FILE=${SHOW_FOLDER_SIZE:-$HERE/../../show-folder-size-nautilus/show_folder_size.py}
        COLUMN=NautilusPython::total_size ATTRIBUTE=total_size
        MARKER=.config/show-folder-size-nautilus-column-added ;;
    none) ;;   # Nautilus without an extension
    *) echo "unknown product: $1" >&2; exit 1 ;;
    esac
}
