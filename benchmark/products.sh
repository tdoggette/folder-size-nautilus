# The Nautilus extensions that show folder sizes, as far as we know. To add one, add a case
# here and its name to PRODUCTS. "bench.sh fetch" gets the versions named here: what one gets by
# following the instructions of each project, on 29 December 2026.
# shellcheck shell=bash disable=SC2034

# Those that work in Nautilus 48. nautilus-foldersize jams there. nautilus-extensions-pack needs 49 or
# later, and foldersize one before that. What to use in 50 is in README.md.
PRODUCTS=${PRODUCTS:-"folder-size-nautilus show-folder-size-nautilus foldersize \
nautilus-folder-size nautilus-all-folder-size-calculation"}
ALL="$PRODUCTS nautilus-foldersize nautilus-extensions-pack"
EXTENSIONS=${EXTENSIONS:-$HERE/../..}   # the folder where fetch puts them

# product NAME: sets
#   FILES       what to copy to Nautilus's folder for extensions
#   COLUMN, ATTRIBUTE
#   MARKER      a file in the home folder that keeps it from changing the visible columns itself
#   MEANS       what its sizes are: "files" (their contents), "du" (that and the folders
#               themselves), or "disk" (the space they take)
#   MB          how many bytes it takes "MB" for, when that isn't a million
#   REPO, COMMIT
product() {
    FILES='' COLUMN='' ATTRIBUTE=none MARKER='' MEANS=files MB=1000000 REPO='' COMMIT=''
    local dir=$EXTENSIONS/$1
    case $1 in
    folder-size-nautilus)
        FILES=${FOLDER_SIZE:-$HERE/../folder_size.py}
        COLUMN=FolderSize::total ATTRIBUTE=folder_size_nautilus_total ;;
    show-folder-size-nautilus)
        REPO=doggylover314/show-folder-size-nautilus COMMIT=3296e26   # 1.2.0
        FILES=${SHOW_FOLDER_SIZE:-$dir/show_folder_size.py}
        COLUMN=NautilusPython::total_size ATTRIBUTE=total_size
        MARKER=.config/show-folder-size-nautilus-column-added ;;
    nautilus-foldersize)
        REPO=kodejeet/nautilus-foldersize COMMIT=e957ff5   # after 0.2.1, of 12 December 2026
        FILES=$dir/extensions/foldersize.py MEANS=disk
        COLUMN=NautilusPython::folder_size_column ATTRIBUTE=folder_size ;;
    foldersize)
        REPO=nautilus-extensions/foldersize COMMIT=83345a0   # 0.4.0
        FILES="$dir/foldersize.py $dir/foldersize_shared $dir/locale" MEANS=du
        COLUMN=FolderSize::size ATTRIBUTE=folder_size ;;
    nautilus-folder-size)
        REPO=Castore1977/nautilus-folder-size COMMIT=d35f1e1   # of 17 December 2026
        FILES=$dir/nautilus_folder_size.py MEANS=disk
        COLUMN=FolderSize::size ATTRIBUTE=folder_size ;;
    nautilus-all-folder-size-calculation)
        REPO=ismdevteam/nautilus-all-folder-size-calculation COMMIT=f160b16   # 1.2
        FILES=$dir/nautilus-all-folder-size-calculation.py MB=1048576
        COLUMN=FolderSize::size_column ATTRIBUTE=folder_size ;;
    nautilus-extensions-pack)   # only its extension for folder sizes
        REPO=ihpled/nautilus-extensions-pack COMMIT=b59cf38   # 1.1.0
        FILES=$dir/extensions/nautilus_folder_size.py
        COLUMN=size ATTRIBUTE=own-size-column ;;
    none) ;;   # Nautilus without an extension
    *) echo "unknown product: $1" >&2; exit 1 ;;
    esac
}
