import argparse
import os
import stat
import subprocess
import sys
import time
from typing import List

from helper_file import FileHelper
from helper_wmctrl import WmCtrlHelper

WINDOW_CLASS = "kitty-wrapped.kitty-wrapped"
CTL_COMMANDS = ("toggle", "hide", "move_left", "move_right")


def send_ctl(command: str) -> bool:
    """Write a command to the running wrapper control fifo."""
    ctl = FileHelper.get_ctl_path()
    fd = None
    for _ in range(10):  # the wrapper reopens the fifo after each writer: retry briefly
        try:
            if not stat.S_ISFIFO(os.stat(ctl).st_mode):
                break
            fd = os.open(ctl, os.O_WRONLY | os.O_NONBLOCK)
            break
        except FileNotFoundError:
            break
        except OSError:  # ENXIO: no reader right now
            time.sleep(0.05)
    if fd is None:
        print("Error: kitty-guake wrapper is not running (control fifo not available).")
        return False
    with os.fdopen(fd, "w") as f:
        f.write(command + "\n")
    return True


class MainCli:
    def __init__(self, args: argparse.Namespace, kitten_args: List[str]):
        self.args = args
        self.kitten_args = kitten_args
        self.wmctrl = WmCtrlHelper()

    def run(self) -> int:
        did_something = False
        rc = 0

        if self.args.show:
            did_something = True
            win_id = self.wmctrl.get_window_id(WINDOW_CLASS)
            if win_id:
                self.wmctrl.maximize_window(win_id)
            else:
                print("Warning: Window not found, cannot show.")

        for name in CTL_COMMANDS:
            if getattr(self.args, name):
                did_something = True
                if not send_ctl(name.replace("_", "-")):
                    rc = 1

        if self.kitten_args:
            did_something = True
            full_cmd = ["kitten", "@", "--to", f"unix:{FileHelper.get_socket_path()}"] + self.kitten_args
            try:
                rc = subprocess.run(full_cmd).returncode or rc
            except FileNotFoundError:
                print("Error: 'kitten' command not found.")
                rc = 1

        if not did_something:
            print("No command or action flag provided.")
        return rc


def parse_args(argv: List[str]):
    # Everything after "--" is passed verbatim to 'kitten @'
    kitten_args: List[str] = []
    if "--" in argv:
        idx = argv.index("--")
        argv, kitten_args = argv[:idx], argv[idx + 1:]

    p = argparse.ArgumentParser(
        description="Kitty-as-Guake CLI",
        epilog="Example: kgcli --show -- launch --type=tab --title 'my tab'",
    )
    p.add_argument("--cmd", default="",
                   help="Command to send to kitty (via 'kitten @'), split on whitespace. "
                        "Use '-- <args>' for arguments with quotes/spaces")
    p.add_argument("--show", action="store_true", help="Focus the kitty-guake window")
    p.add_argument("--toggle", action="store_true", help="Show/hide the kitty-guake window")
    p.add_argument("--hide", action="store_true", help="Hide the kitty-guake window")
    p.add_argument("--move-left", action="store_true", help="Move window to the monitor on the left")
    p.add_argument("--move-right", action="store_true", help="Move window to the monitor on the right")
    p.add_argument("--version", action="store_true", help="Show the kitty-guake version")
    args = p.parse_args(argv)

    if args.cmd:
        kitten_args = args.cmd.split() + kitten_args
    return args, kitten_args


def main():
    args, kitten_args = parse_args(sys.argv[1:])

    if args.version:
        print(f"kgcli version (python): {FileHelper.get_version_from_pyproject()}")
        sys.exit(0)

    sys.exit(MainCli(args, kitten_args).run())


if __name__ == "__main__":
    main()
