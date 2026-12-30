#!/bin/bash
# Compares Nautilus extensions that show folder sizes. See README.md. Needs root.
#   bench.sh setup DIR    make the sandbox and the test disks (about 3 minutes)
#   bench.sh run DIR      all measurements, to DIR/results.txt (about 25 minutes for each extension)
#   bench.sh shares DIR   network share checks, to the screen (about 3 minutes)
#   bench.sh changes DIR  whether a size stays right in a real window (100 seconds)
#   bench.sh one DIR PRODUCT ssd|hdd SET KIND SECONDS   a single measurement
#   bench.sh fetch        get the other extensions, next to this repository or in $EXTENSIONS
#   bench.sh check DIR    compare the simulated drive with what it should do
# REPEATS=1 makes "run" shorter. SEED=... gives "setup" other folders,
# SUITE=noble, resolute or stonking another Nautilus: 46, 50 or 51.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/products.sh"
[ "${1:-}" = fetch ] && set -- fetch "$HERE"   # needs no directory
if [ "$(id -u)" != 0 ] || [ $# -lt 2 ]; then
    sed -n '2,11s/^# \?//p' "$0"
    exit 1
fi
command=$1
mkdir -p "$2" || exit
WORK=$(cd "$2" && pwd)
ROOT=$WORK/root
shift 2

setup() {
    set -e
    [ ! -e "$ROOT" ] || { echo "$ROOT exists already"; exit 1; }
    for tool in debootstrap gcc pkg-config fio losetup mkfs.ext4; do
        command -v $tool > /dev/null || { echo "$tool is needed"; exit 1; }
    done
    pkg-config --exists fuse3 || { echo "the headers of libfuse3 are needed"; exit 1; }
    for name in hdd share; do
        # shellcheck disable=SC2046
        gcc -O2 -Wall -o "$WORK/$name" "$HERE/$name.c" $(pkg-config --cflags --libs fuse3) \
            -lm -lpthread
    done
    # Ubuntu 25.04 has Nautilus 48.0. When it moves to old-releases.ubuntu.com, set MIRROR.
    debootstrap --variant=minbase --components=main,universe "${SUITE:-plucky}" "$ROOT" \
        "${MIRROR:-http://archive.ubuntu.com/ubuntu}" > "$WORK/setup.log"
    cp /etc/resolv.conf "$ROOT/etc/"
    cp /etc/apt/apt.conf.d/*proxy* "$ROOT/etc/apt/apt.conf.d/" 2> /dev/null || true
    mount -t proc proc "$ROOT/proc"
    trap 'umount "$ROOT/proc"' EXIT
    DEBIAN_FRONTEND=noninteractive chroot "$ROOT" apt-get install -y --no-install-recommends \
        nautilus python3-nautilus gir1.2-gtk-4.0 gir1.2-adw-1 xvfb xauth dbus dbus-x11 at-spi2-core xdotool imagemagick \
        adwaita-icon-theme gsettings-desktop-schemas dconf-gsettings-backend \
        fonts-dejavu-core libglib2.0-bin samba gvfs-backends gvfs-fuse >> "$WORK/setup.log" 2>&1
    chroot "$ROOT" useradd -m -u 1000 tester 2> /dev/null || true
    mkdir -p "$ROOT/bench" "$ROOT/disk" "$ROOT/live" "$WORK/drive" "$WORK/mnt"

    # Sparse: it takes about 200 MB. Its size matters, as the head has to cross it.
    truncate -s 500G "$WORK/hdd.img"
    mkfs.ext4 -q -E lazy_itable_init=1 -J size=64 "$WORK/hdd.img"
    mount -o loop,noinit_itable "$WORK/hdd.img" "$WORK/mnt"
    python3 "$HERE/make_disk.py" "$WORK/mnt" "$WORK/truth.json" \
        "${SEED:=ad5f4f5e44600304b868615610b9257720160eb3}"
    echo "$SEED" > "$WORK/seed"
    chown -R 1000:1000 "$WORK/mnt"/{home,many,large,files}
    umount "$WORK/mnt"
    cp --sparse=always "$WORK/hdd.img" "$WORK/ssd.img"
    echo "ready"
}

fetch() {
    local name
    for name in $ALL; do
        product "$name"
        if [ -z "$REPO" ] || [ -e "$EXTENSIONS/$name" ]; then continue; fi
        git clone -q "https://github.com/$REPO" "$EXTENSIONS/$name" &&
            git -C "$EXTENSIONS/$name" checkout -q "$COMMIT" && echo "$name $COMMIT"
    done
}

loop() {   # loop FILE: prints the device
    local device
    device=$(losetup -f)
    [ -e "$device" ] || mknod "$device" b 7 "${device#/dev/loop}"
    losetup -r --direct-io=on "$device" "$1" && echo "$device"
}

up() {
    set -e
    mount --bind "$ROOT" "$ROOT"
    trap down EXIT
    mount -t proc proc "$ROOT/proc"
    mount --rbind /dev "$ROOT/dev"
    mount --make-rslave "$ROOT/dev"
    mount -t sysfs sysfs "$ROOT/sys"
    mount -t tmpfs tmpfs "$ROOT/tmp"
    mount -t tmpfs tmpfs "$ROOT/run"
    chmod 1777 "$ROOT/tmp"
    cp "$HERE/session.sh" "$HERE/peak.py" "$ROOT/bench/"

    "$WORK/hdd" "$WORK/hdd.img" "$WORK/drive" & drive=$!
    sleep 0.5
    HDD=$(loop "$WORK/drive/disk")
    SSD=$(loop "$WORK/ssd.img")
    local queue=/sys/block/${HDD#/dev/}/queue
    echo mq-deadline > "$queue/scheduler"
    echo 1 > "$queue/rotational"
    echo 128 > "$queue/read_ahead_kb"
    echo 32 > "$queue/nr_requests"
    echo 0 > "/sys/block/${SSD#/dev/}/queue/rotational"

    for name in $PRODUCTS none; do
        product "$name"
        for home in probe plain; do
            local dir=$ROOT/tmp/home/$name-$home
            mkdir -p "$dir/.local/share/nautilus-python/extensions" "$dir/.config"
            # shellcheck disable=SC2086   # these are several
            [ -z "$FILES" ] || cp -rL $FILES "$dir/.local/share/nautilus-python/extensions/" || exit
            [ -z "$MARKER" ] || touch "$dir/$MARKER"
        done
        cp "$HERE/probe.py" "$ROOT/tmp/home/$name-probe/.local/share/nautilus-python/extensions/"
    done
    chown -R 1000:1000 "$ROOT/tmp/home"
    set +e
}

down() {   # only takes away what up() made. The files stay.
    set +e
    umount "$ROOT/disk" 2> /dev/null
    [ -z "${HDD:-}" ] || losetup -d "$HDD"
    [ -z "${SSD:-}" ] || losetup -d "$SSD"
    [ -z "${drive:-}" ] || { umount "$WORK/drive"; wait "$drive"; }
    for name in tmp run proc sys; do umount "$ROOT/$name"; done
    umount -R "$ROOT/dev"
    umount "$ROOT"
}

number=1000
session() {   # session PRODUCT DISK SET KIND SECONDS FOLDER COUNT
    number=$((number + 1))
    product "$1"
    chroot "$ROOT" setpriv --reuid 1000 --regid 1000 --clear-groups env PRODUCT="$1" \
        COLUMN="$COLUMN" ATTRIBUTE="$ATTRIBUTE" DISK="$2" DEVICE="$(basename "$device")" \
        SET="$3" KIND="$4" SECONDS_="$5" FOLDER="$6" COUNT="$7" NUMBER=$number PROBE_EVERY="${PROBE_EVERY:-}" \
        timeout 110 bash /bench/session.sh 2>&1 | grep "^$1 $2 "
    # One that is stuck doesn't end when asked to, and would disturb all that comes after it.
    pkill -9 -f "^nautilus /tmp/run$number/" && echo "$1 $2 $3 $4 error: Nautilus had to be killed"
    pkill -9 -f "^Xvfb :$number "
    true
}

go() {   # go PRODUCT DISK SET KIND SECONDS
    local folder=/disk/$3 count=2000 next=$((number + 1))
    device=$SSD
    [ "$2" = hdd ] && device=$HDD
    case $3 in home) count=22 ;; large) count=8 ;; files) count=5000 ;; esac
    if [ "$3" = live ]; then
        folder=/live/$next-$RANDOM
        mkdir -p "$ROOT$folder"
        chown 1000:1000 "$ROOT$folder"
    fi
    umount "$ROOT/disk" 2> /dev/null
    mount -o ro,noload,noatime "$device" "$ROOT/disk"
    # Forget everything, then read the programs again: only the folders are cold.
    sync
    echo 3 > /proc/sys/vm/drop_caches
    find "$ROOT"/usr/{lib,bin,share/{glib-2.0,icons/Adwaita,mime,fonts}} "$ROOT/tmp/home" \
        -xdev -type f -print0 | xargs -0 cat > /dev/null 2>&1
    if [ "$4" = busy ]; then
        (for _ in $(seq 300); do [ -s "$ROOT/tmp/run$next/out.opened" ] && break; sleep 0.1; done
         fio --name=x --filename="$device" --readonly --direct=1 --ioengine=psync --runtime=6 \
             --time_based --rw=randread --bs=4k --output-format=terse --terse-version=3 |
             awk -F';' -v p="$1 $2 $3 busy" '{print p " other=" $8}') &
    fi
    if [ "$4" = reopen ]; then
        (for _ in $(seq 900); do [ -e "$ROOT/tmp/run$next/ended" ] && break; sleep 0.1; done
         echo 3 > /proc/sys/vm/drop_caches) &
    fi
    session "$1" "$2" "$3" "$4" "$5" "$folder" "$count"
    [ "$4" = busy ] && wait $!
    if [ "$4" = full ] && [ "$3" != files ] &&
        [ -e "$ROOT/tmp/run$number/out.texts" ]; then
        local truth=$WORK/truth.json how=-sB1
        if [ $MEANS != files ]; then
            truth=$WORK/truth-$MEANS-$3
            [ $MEANS = du ] && how=-sb
            [ -e "$truth" ] || du $how "$ROOT/disk/$3"/* > "$truth"
        fi
        python3 "$HERE/table.py" --sizes "$truth" "$3" "$ROOT/tmp/run$number/out.texts" "$MB" |
            sed "s/^/$1 $2 $3 sizes /"
    fi
}

run() {
    local order products home disk set p
    # shellcheck disable=SC2016
    echo "# $(date -u +%F), Linux $(uname -r), $(nproc) processors," \
        "Nautilus $(chroot "$ROOT" dpkg-query -Wf '${Version}' nautilus), seed $(cat "$WORK/seed")"
    # shellcheck disable=SC2086
    for name in $PRODUCTS; do product "$name"; echo "# $name $(sha256sum < ${FILES%% *} | cut -c1-16)"; done
    # Once unmeasured, so that Python has compiled the extensions.
    for name in $PRODUCTS none; do go "$name" ssd files full 1; go "$name" ssd files cost 1; done > /dev/null
    for repeat in $(seq "${REPEATS:-3}"); do
        order="$PRODUCTS none"
        [ $((repeat % 2)) = 0 ] && order=$(echo "$order" | tr ' ' '\n' | tac | tr '\n' ' ')
        products=${order/none/}
        for disk in ssd hdd; do
            home=6
            [ "$disk" = hdd ] && home=40
            for p in $products; do
                go "$p" $disk home full $home
                go "$p" $disk many full $((home > 12 ? home : 12))
                go "$p" $disk large full 6
            done
        done
        for p in $order; do
            for set in home many large; do go "$p" ssd $set cost 20; done
            go "$p" ssd home memory 20
            go "$p" ssd home busy 9
            go "$p" hdd home busy 9
            go "$p" ssd live live 0
        done
        for set in home many large; do go none ssd $set full 5; done
        for p in $products; do
            go "$p" hdd home leave 0
            go "$p" ssd many hidden 6
            go "$p" ssd home loaded 12
        done
    done
}

shares() {
    device=$SSD
    local mode server p kind folder point count
    for p in $PRODUCTS none; do
        for kind in share dead inside; do
            folder=/live/$kind-$RANDOM point='' count=11
            if [ $kind = inside ]; then
                point=/withshare/share count=2
                mkdir -p "$ROOT$folder/plain" "$ROOT$folder/withshare"
                truncate -s 5000000 "$ROOT$folder/plain/file" "$ROOT$folder/withshare/file"
            fi
            mkdir -p "$ROOT$folder$point"
            ASKED=$WORK/asked HANGFILE=$ROOT/tmp/run$((number + 1))/dead "$WORK/share" "$ROOT$folder$point" \
                -oallow_other,subtype=sshfs,fsname=server:/x,attr_timeout=0,entry_timeout=0
            session "$p" - share $kind 0 "$folder" $count
            umount -l "$ROOT$folder$point"
            sleep 1
            echo "$p - share $kind server_was_asked=$(cat "$WORK/asked" && rm "$WORK/asked")"
        done
    done

    local pub=$ROOT/srv/pub
    mkdir -p "$pub"/{small/in,large,"odd ü name"} "$ROOT"/run/samba "$ROOT"/var/cache/samba
    truncate -s 7000000 "$pub/small/in/f"
    (cd "$pub/large" && seq 700 | xargs truncate -s 1000)
    truncate -s 1234567 "$pub/file.bin" "$pub/odd ü name/x"
    chown -R 1000:1000 "$pub"
    printf '%s\n' '[global]' 'map to guest = Bad User' 'guest account = tester' \
        'interfaces = lo' 'bind interfaces only = yes' 'smb ports = 4450' \
        'disable netbios = yes' 'log file = /tmp/smb.log' \
        '[pub]' 'path = /srv/pub' 'guest ok = yes' > "$ROOT/tmp/smb.conf"
    setsid chroot "$ROOT" /usr/sbin/smbd -F --no-process-group -s /tmp/smb.conf & server=$!
    mode=$(stat -c %a /dev/fuse)
    chmod 666 /dev/fuse
    sleep 1
    for p in $PRODUCTS none; do
        local flag=$ROOT/tmp/run$((number + 1))/dead
        (for _ in $(seq 300); do [ -e "$flag" ] && break; sleep 0.1; done
         kill -STOP -- -$server
         for _ in $(seq 150); do [ -e "$flag" ] || break; sleep 0.1; done
         kill -CONT -- -$server) &
        session "$p" - pub smb 0 smb://localhost:4450/pub 4
        wait $!
    done
    kill -- -$server
    chmod "$mode" /dev/fuse
}

check() {
    for args in "--rw=randread --bs=4k --iodepth=1" "--rw=randread --bs=4k --iodepth=32" \
        "--rw=read --bs=1M --iodepth=1"; do
        # shellcheck disable=SC2086
        fio --name=x --filename="$HDD" --readonly --direct=1 --ioengine=libaio --runtime=8 \
            --time_based $args --output-format=terse --terse-version=3 |
            awk -F';' -v a="$args" '{printf "%s: %d reads/s, %.0f MB/s\n", a, $8, $7 / 1024}'
    done
}

case $command in
setup) setup ;;
fetch) fetch ;;
run) up; run | tee "$WORK/results.txt"; python3 "$HERE/table.py" "$WORK/results.txt" ;;
shares) up; shares ;;
check) up; check ;;
changes) up; go folder-size-nautilus ssd live changes 0 ;;
one) up; go "$1" "$2" "$3" "$4" "$5" ;;
*) sed -n '2,11s/^# \?//p' "$0"; exit 1 ;;
esac
