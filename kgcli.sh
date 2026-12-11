#!/usr/bin/env bash
# kgcli (bash). Keep flags and paths in sync with main_cli.py / helper_file.py

VERSION="0.2.0"  # keep in sync with pyproject.toml
WINDOW_CLASS="kitty-wrapped.kitty-wrapped"
RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/kitty-guake-$(id -u)}/kitty-guake"
SOCKET="$RUNTIME_DIR/kitty.sock"
CTL="$RUNTIME_DIR/ctl"

usage() {
    cat <<EOF
Usage: kgcli [--show] [--toggle] [--hide] [--move-left] [--move-right]
             [--cmd "<kitten cmd>"] [-- <kitten @ args...>]
Example: kgcli --show -- launch --type=tab --title 'my tab'
EOF
}

get_window_id() {
    # wmctrl -lx columns: WIN_ID DESKTOP WM_CLASS HOST TITLE
    wmctrl -lx | awk -v c="$1" '$3 == c {print $1; exit}'
}

send_ctl() {
    if [[ -p "$CTL" ]] && timeout 1 bash -c 'echo "$1" > "$2"' _ "$1" "$CTL"; then
        return 0
    fi
    echo "Error: kitty-guake wrapper is not running (control fifo not available)."
    return 1
}

SHOW=false
CTL_CMDS=()
KITTEN_ARGS=()

while [[ $# -gt 0 ]]; do
    case "$1" in
        --cmd)
            # split on whitespace, no glob expansion (same as python version)
            set -f
            read -r -a _split <<< "$2"
            set +f
            KITTEN_ARGS+=("${_split[@]}")
            shift 2
            ;;
        --show) SHOW=true; shift ;;
        --toggle) CTL_CMDS+=(toggle); shift ;;
        --hide) CTL_CMDS+=(hide); shift ;;
        --move-left) CTL_CMDS+=(move-left); shift ;;
        --move-right) CTL_CMDS+=(move-right); shift ;;
        --version)
            echo "kgcli version (bash): $VERSION"
            exit 0
            ;;
        -h|--help) usage; exit 0 ;;
        --)
            shift
            KITTEN_ARGS+=("$@")
            break
            ;;
        *)
            echo "Unknown argument: $1"
            usage
            exit 1
            ;;
    esac
done

RC=0

if [[ "$SHOW" == true ]]; then
    WIN_ID=$(get_window_id "$WINDOW_CLASS")
    if [[ -n "$WIN_ID" ]]; then
        xdotool windowactivate --sync "$WIN_ID"
    else
        echo "Warning: Window not found, cannot show."
    fi
fi

for c in "${CTL_CMDS[@]}"; do
    send_ctl "$c" || RC=1
done

if [[ ${#KITTEN_ARGS[@]} -gt 0 ]]; then
    if command -v kitten >/dev/null 2>&1; then
        kitten @ --to "unix:$SOCKET" "${KITTEN_ARGS[@]}" || RC=$?
    else
        echo "Error: 'kitten' command not found."
        RC=1
    fi
elif [[ "$SHOW" == false && ${#CTL_CMDS[@]} -eq 0 ]]; then
    echo "No command or action flag provided."
fi

exit $RC
