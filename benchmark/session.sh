#!/bin/bash
# One measurement, inside the sandbox, as an ordinary user. bench.sh runs this.
# Prints lines of "product disk set kind name=value...".
# shellcheck disable=SC2153
# From bench.sh: PRODUCT COLUMN ATTRIBUTE DISK DEVICE SET KIND SECONDS_ FOLDER COUNT NUMBER
R=/tmp/run$NUMBER
[ "$ATTRIBUTE" = own-size-column ] && PROBE_EVERY=${PROBE_EVERY:-200}   # looking costs more
export P_EVERY=${PROBE_EVERY:-} P_ATTRIBUTE=$ATTRIBUTE P_F=$FOLDER P_N=$COUNT P_OUT=$R/out
[ "$SET" = live ] && export P_LIVE=$FOLDER/d

if [ -z "$INSIDE" ]; then
    # The probe loads Python by itself, so it is left out where cost is measured.
    case $KIND in full | loaded | busy | live | changes | share | dead | inside | smb) home=probe ;; *) home=plain ;; esac
    export HOME=/tmp/home/$PRODUCT-$home DISPLAY=:$NUMBER XDG_RUNTIME_DIR=$R/runtime \
        XDG_CONFIG_HOME=$R/config XDG_CACHE_HOME=$R/cache LC_ALL=C.UTF-8 \
        GDK_BACKEND=x11 GSK_RENDERER=cairo LIBGL_ALWAYS_SOFTWARE=1 INSIDE=1
    export XDG_DATA_HOME=$HOME/.local/share
    unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY
    mkdir -p "$R"/{config,cache,empty}
    mkdir -m 700 "$XDG_RUNTIME_DIR"
    Xvfb "$DISPLAY" -screen 0 1100x800x24 > /dev/null 2>&1 &
    screen=$!
    sleep 0.7
    dbus-run-session -- bash "$0"
    kill $screen
    exit
fi

say() { echo "$PRODUCT $DISK $SET $KIND $*"; }
now() { python3 -c 'import time; print(time.monotonic())'; }
start() { nautilus "$R/empty" > "$R/log" 2>&1 & pid=$!; sleep 2.5; }
quit() { timeout 5 nautilus -q; wait $pid; }
open_folder() {   # with "--new-window", as Nautilus 51 makes a tab otherwise
    now > "$R/opened"
    mv "$R/opened" "$P_OUT.opened"
    nautilus "$@" "$FOLDER" > /dev/null 2>&1
}
# In hundredths of a second, with the processes it has waited for.
processor() { cut -d')' -f2 /proc/$pid/stat | awk '{print $12+$13+$14+$15}'; }
reads() { awk '{print $1}' "/sys/block/$DEVICE/stat"; }
set_() { gsettings set "org.gnome.nautilus.$1" "$2" "$3"; }
columns="['name','size','$COLUMN']"
[ "$KIND" = hidden ] || [ -z "$COLUMN" ] && columns="['name','size']"
set_ preferences default-folder-viewer list-view
set_ list-view default-zoom-level small
set_ list-view default-visible-columns "$columns"

case $KIND in
full)   # how long sizes take, then again after restarting Nautilus
    start; open_folder; sleep "$SECONDS_"
    say "$(cat "$P_OUT")"
    if [ "$PRODUCT" != none ]; then
        # Sizes are saved 3 s after the first in one extension and 10 s in the other.
        [ "$SECONDS_" -ge 15 ] || sleep $((15 - SECONDS_))
        quit; sleep 1
        export P_OUT=$R/again
        start; open_folder; sleep 5
        KIND=again say "$(cat "$P_OUT")"
    fi ;;
loaded) # the same while other programs keep every processor busy
    start
    for _ in $(seq "$(nproc)"); do python3 -c "while True: pass" & done
    loops=$(jobs -p | grep -vx "$pid")
    sleep 1; open_folder; sleep "$SECONDS_"
    # shellcheck disable=SC2086
    kill $loops
    say "$(cat "$P_OUT")" ;;
cost)
    start; p=$(processor); r=$(reads)
    open_folder; sleep "$SECONDS_"
    say "cpu=$(($(processor) - p)) reads=$(($(reads) - r))" ;;
hidden)
    start; p=$(processor); r=$(reads)
    open_folder; sleep "$SECONDS_"
    say "cpu=$(($(processor) - p)) reads=$(($(reads) - r))" \
        "columns_$(gsettings get org.gnome.nautilus.list-view default-visible-columns | tr -d ' ')" ;;
busy)   # bench.sh reads the disk meanwhile
    start; open_folder; sleep 9
    say "$(cat "$P_OUT")" ;;
leave)  # go to the empty home folder, by its place in the sidebar, after 3 seconds
    start; r=$(reads)
    open_folder; sleep 3; r1=$(reads)
    xdotool mousemove 68 74 click 1
    sleep 1.5; r2=$(reads); sleep 6
    say "before=$((r1 - r)) after=$(($(reads) - r2))"
    import -window root "$R/screen.png" ;;
close | hide)  # close the window, or hide the column, while its folders are being measured
    if [ "$SET" = live ]; then   # one that something keeps writing to, once it was measured
        mkdir -p "$FOLDER/d/deep"
        while true; do echo a >> "$FOLDER/d/deep/f"; sleep 0.1; done &
        writer=$!
    fi
    helpers() { pgrep -c -P "$pid" -f "import folder_size"; }
    start
    open_folder; sleep 1; [ "$SET" = live ] && sleep 5
    if [ "$KIND" = close ]; then
        window=$(xdotool search --onlyvisible --name "^$(basename "$FOLDER")\$" | tail -1)
        xdotool windowfocus --sync "$window" key ctrl+w
    else
        set_ list-view default-visible-columns "['name','size']"
    fi
    r=$(reads) running=0
    sleep 2.2; r1=$(reads)   # it may take 2 s to notice
    for _ in $(seq 100); do [ "$(helpers)" = 0 ] || running=$((running + 1)); sleep 0.2; done
    say "first=$((r1 - r)) after=$(($(reads) - r1)) looks_with_helper=$running/100" \
        "windows=$(xdotool search --onlyvisible --class nautilus | wc -l)"
    [ -z "${writer:-}" ] || kill "$writer" ;;
reopen) # close the last window, wait for Nautilus to end, and open the folder again
    nautilus "$FOLDER" > "$R/log" 2>&1 & pid=$!
    sleep 20
    window=$(xdotool search --onlyvisible --class nautilus | tail -1)
    xdotool windowfocus --sync "$window" key ctrl+w
    a=$(now); wait $pid; b=$(now)
    touch "$R/ended"; sleep 2   # bench.sh empties the disk cache
    r=$(reads); nautilus "$FOLDER" >> "$R/log" 2>&1 & pid=$!
    sleep 15
    say "ended_after=$(awk -v a="$a" -v b="$b" 'BEGIN {printf "%.0f", b - a}') again=$(($(reads) - r))" ;;
memory)
    start; open_folder
    say "peak=$(python3 /bench/peak.py $pid "$SECONDS_")" ;;
live)
    deep=$FOLDER/d/1/2/3/4/5/6/7/8/9/10/11
    mkdir -p "$deep"
    for k in $(seq 60); do mkdir -p "$FOLDER/d/x$k/y"; echo a > "$FOLDER/d/x$k/y/f"; done
    start; open_folder; sleep 6
    if [ "$PRODUCT" != none ]; then
        for where in shallow deep shallow deep; do
            directory=$FOLDER/d
            [ $where = deep ] && directory=$deep
            a=$(now)
            truncate -s "${a%.*}000" "$directory/new$RANDOM"
            sleep 4
            say "$where delay=$(awk -v a="$a" '$1 > a {printf "%.2f", $1 - a; found = 1; exit}
                END {if (!found) print "never"}' "$P_OUT.live")"
        done
    fi
    p=$(processor)
    for k in $(seq 200); do echo "$k" >> "$FOLDER/d/x1/y/f"; sleep 0.1; done
    say "busycpu=$(($(processor) - p))" ;;
changes) # whether the size of one folder stays right. Only for this extension
    d=$FOLDER/d
    expect() {   # expect SIZE WHAT
        if [ "$1" = sort ]; then
            sort_ok=$(python3 -c '
import re, sys
low = high = None
for line in open(sys.argv[1], encoding="utf-8"):
    text = line.rstrip("\n").split(" ", 1)[1]
    if re.fullmatch(r"[\u2061-\u2064]+9\.0\s*kB", text): low = text
    elif re.fullmatch(r"[\u2061-\u2064]+1\.0\s*MB", text): high = text
print("yes" if low and high and low.encode() < high.encode() else f"{low!r} vs {high!r}")
' "$P_OUT.live")
            if [ "$sort_ok" = yes ]; then say "ok: $2"; else say "WRONG: $2: $sort_ok"; fi
            return
        fi
        last=$(tail -1 "$P_OUT.live")
        shown=$(printf '%s\n' "$last" | grep -aEo '[0-9.]+( |[^ -~])*[kK]i?B$' | grep -o '^[0-9.]*')
        if [ "$shown" = "$1" ] && ! printf '%s\n' "$last" | grep -aq '≥'; then say "ok: $2"; else say "WRONG: $2: $last, not $1 kB"; fi
    }
    mkdir -p "$d/deep" "$FOLDER/beside"
    truncate -s 1000 "$d/a"
    start; open_folder --new-window; sleep 5; expect 1.0 "a new folder"
    rm -r "$d"; mkdir "$d"; truncate -s 3000 "$d/a"
    sleep 4; expect 3.0 "deleted and made again"
    truncate -s 5000 "$d/a"; sleep 4; expect 5.0 "changed after that"
    mkdir -p "$FOLDER/new/deep"; truncate -s 7000 "$FOLDER/new/a"
    mv "$d" "$FOLDER/old"; mv "$FOLDER/new" "$d"
    sleep 4; expect 7.0 "replaced by another"
    truncate -s 9000 "$d/a"; sleep 4; expect 9.0 "changed after that"
    nautilus --new-window "$d/deep" > /dev/null 2>&1; sleep 3
    truncate -s 11000 "$d/deep/b"; sleep 5; expect 20.0 "changed while a second window is inside"
    # The view that was chosen last, in any window, is the default for all of them.
    window() { xdotool search --onlyvisible --name "^$1\$" | tail -1; }
    list=$(window "$(basename "$FOLDER")") inside=$(window deep) first=$(window empty)
    nautilus --new-window "$FOLDER/beside" > /dev/null 2>&1; sleep 3
    other=$(window beside)
    view() {   # view WINDOW list|grid
        local key=ctrl+1
        [ "$2" = grid ] && key=ctrl+2
        [ -n "$1" ] || say "WRONG: a window is missing"
        xdotool windowfocus --sync "$1" key $key; sleep 1
        [ "$(gsettings get org.gnome.nautilus.preferences default-folder-viewer)" = \
            "$([ "$2" = grid ] && echo "'icon-view'" || echo "'list-view'")" ] ||
            say "WRONG: couldn't switch to $2 view"
    }
    view "$other" grid
    truncate -s 2000 "$d/a"; sleep 4; expect 13.0 "changed while another window is in grid view"
    for w in "$inside" "$first" "$list"; do view "$w" grid; done
    truncate -s 4000 "$d/a"; sleep 4; expect 13.0 "not measured when no window has a list"
    view "$list" list; sleep 4; expect 15.0 "back in list view"
    truncate -s 6000 "$d/a"; sleep 4; expect 17.0 "changed after that"
    view "$list" grid; truncate -s 8000 "$d/a"; sleep 1
    view "$other" list; view "$list" list; sleep 4; expect 19.0 "two grids became lists in turn"
    truncate -s 1000 "$FOLDER/.ext"; ln "$FOLDER/.ext" "$d/linked"; sleep 4; expect 20.0 "hard link added"
    truncate -s 3000 "$FOLDER/.ext"; sleep 4
    xdotool windowraise "$list" windowfocus --sync "$list" key ctrl+a
    sleep 0.5
    xdotool windowfocus --sync "$list" mousemove --window "$list" 400 350 click 1
    sleep 4; expect 22.0 "click refreshed a hard-linked folder"
    gio set -t stringv "$FOLDER" metadata::nautilus-list-view-visible-columns name size
    sleep 2; truncate -s 10000 "$d/a"; sleep 4; expect 22.0 "per-folder hidden column is not measured"
    gio set -t unset "$FOLDER" metadata::nautilus-list-view-visible-columns
    sleep 2; xdotool windowfocus --sync "$list" key ctrl+r; sleep 4; expect 24.0 "per-folder column restored"
    truncate -s 1000000 "$d/big"; sleep 4; expect sort "sorts 9 kB before 1 MB" ;;
share)  # a network share that answers
    start; open_folder; sleep 5; say "$(cat "$P_OUT")" ;;
dead)   # one that stops answering, while folders in it are clicked
    start; open_folder; sleep 4
    touch "$R/dead"; sleep 1
    for y in 180 210 240; do xdotool mousemove 500 $y click 1; sleep 1; done
    sleep 3; say "$(cat "$P_OUT")"
    mv "$R/dead" "$R/alive" ;;
inside) # one mounted in a local folder. It must be left out or counted, as documented
    start; open_folder; sleep 5; say "$(tr -d ' ' < "$P_OUT.texts")" ;;
smb)    # a real server, opened as smb://. bench.sh freezes it while $R/dead exists
    /usr/libexec/gvfsd > /dev/null 2>&1 &
    sleep 0.5; mkdir -p "$XDG_RUNTIME_DIR/gvfs"
    pgrep -u "$(id -u)" gvfsd-fuse > /dev/null ||
        /usr/libexec/gvfsd-fuse "$XDG_RUNTIME_DIR/gvfs" -f > /dev/null 2>&1 &
    sleep 1; timeout 10 gio mount -a "$FOLDER" > /dev/null 2>&1
    P_F=$(find "$XDG_RUNTIME_DIR/gvfs" -mindepth 1 -maxdepth 1 | head -1)
    export P_F
    start; open_folder; sleep 6
    touch "$R/dead"; sleep 1
    for y in 120 150 180; do xdotool mousemove 500 $y click 1; sleep 1; done
    sleep 2; say "$(cat "$P_OUT")"
    mv "$R/dead" "$R/alive"; sleep 2 ;;
esac
timeout 5 nautilus -q
grep -a -A6 "Traceback" "$R/log" | sed "s/^/$PRODUCT $DISK $SET $KIND error: /"
exit 0
