#!/bin/bash
# Runs a command on a cold simulated hard drive, for programs that bench.sh can't run.
# Needs root, and the folders that "bench.sh setup DIR" makes. See README.md.
#   drive.sh DIR COMMAND    COMMAND finds the folders in ./mnt and the device in $disk
if [ "$(id -u)" != 0 ] || [ $# -ne 2 ]; then sed -n '2,4s/^# \?//p' "$0"; exit 1; fi
WORK=$(realpath -e "$1") && cd "$WORK" && mkdir -p drive mnt || exit
"$WORK/hdd" hdd.img drive & drive=$!
sleep 0.5
disk=$(losetup -f)
[ -e "$disk" ] || mknod "$disk" b 7 "${disk#/dev/loop}"
losetup -r --direct-io=on "$disk" drive/disk || exit
trap 'umount mnt; losetup -d "$disk"; umount drive; wait $drive' EXIT
queue=/sys/block/${disk#/dev/}/queue
echo mq-deadline > "$queue/scheduler"
echo 1 > "$queue/rotational"
echo 128 > "$queue/read_ahead_kb"
echo 32 > "$queue/nr_requests"
mount -o ro,noload,noatime "$disk" mnt
sync
echo 3 > /proc/sys/vm/drop_caches
export disk
bash -c "$2"
