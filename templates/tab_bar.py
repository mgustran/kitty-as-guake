# Custom kitty tab bar for kitty-as-guake.
# Adapted from @cdelledonne's tab_bar.py (MIT):
#   https://github.com/cdelledonne/dotfiles/blob/master/kitty/tab_bar.py
#
# Layout (tab_bar_align left):
#
#   [ tab 1 ][ tab 2 ] │ [ tab 3 ]                     [ branch ][ user ][ host ]
#   '------ tabs, left aligned -----'                 '-- status, right aligned --'
#
# kitty calls draw_tab() once per tab, left to right. When drawing the last tab we also
# draw the status segments on the right side of the bar.

import getpass
import math
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from kittens.ssh.utils import get_connection_data
from kitty.fast_data_types import Color, Screen, get_boss, get_options
from kitty.tab_bar import DrawData, ExtraData, TabBarData, as_rgb, draw_title
from kitty.utils import color_as_int
from kitty.window import Window

# ------------------------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------------------------

SSH_CONFIG_FILE = Path("~/.ssh/config").expanduser()  # used to find the user of an ssh host

PADDED_TABS = False        # add a space at both sides of the tab title
DRAW_SOFT_SEP = True       # draw "│" between two inactive tabs
STATUS_FILLED = True       # draw status segments inside filled shapes
SHOW_STATUS = True         # draw git branch / user / host on the right

MAX_BRANCH_LEN = 21
CACHE_TTL = 2.0            # seconds; avoid spawning git / reading ssh config on every redraw
GIT_TIMEOUT = 0.5          # seconds; never block the tab bar for long

# Symbols (Nerd Font). Written as escapes: private-use glyphs are invisible in most editors
LEFT_SEP = "\ue0b6"    # rounded powerline left
RIGHT_SEP = "\ue0b4"   # rounded powerline right
SOFT_SEP = "\u2502"    # │
PADDING = " "
ELLIPSIS = "\u2026"    # …
BRANCH_ICON = "\U000f062c"
USER_ICON = "\uf007"
HOST_ICON = "\U000f1876"
PAGER_ICON = "\U000f09aa"

# Fixed colors (the rest come from kitty.conf: active_tab_*, inactive_tab_*, tab_bar_background)
SOFT_SEP_COLOR = Color(89, 89, 89)
FILLED_ICON_BG_COLOR = Color(89, 89, 89)
ACCENTED_BG_COLOR = Color(30, 104, 199)
ACCENTED_ICON_BG_COLOR = Color(53, 132, 228)

# Smallest tab that can be drawn: separators + "<icon> <index> <1 char>"
MIN_TAB_LEN = len(LEFT_SEP) + len(RIGHT_SEP) + 2 * len(PADDING) * PADDED_TABS + 5


# ------------------------------------------------------------------------------------
# Colors and segments
# ------------------------------------------------------------------------------------

@dataclass
class Style:
    fg: int
    bg: int
    icon_bg: int


@dataclass
class Palette:
    bar_bg: int        # tab bar background (outside segments)
    soft_sep_fg: int
    normal: Style      # inactive tab
    filled: Style      # active tab / status segment
    accented: Style    # highlighted status segment (ssh, pager)

    @staticmethod
    def from_draw_data(dd: DrawData) -> "Palette":
        def rgb(c: Color) -> int:
            return as_rgb(color_as_int(c))

        bar_bg = rgb(dd.default_bg)
        return Palette(
            bar_bg=bar_bg,
            soft_sep_fg=rgb(SOFT_SEP_COLOR),
            normal=Style(fg=rgb(dd.inactive_fg), bg=bar_bg, icon_bg=bar_bg),
            filled=Style(fg=rgb(dd.active_fg), bg=rgb(dd.active_bg), icon_bg=rgb(FILLED_ICON_BG_COLOR)),
            accented=Style(fg=rgb(dd.active_fg), bg=rgb(ACCENTED_BG_COLOR), icon_bg=rgb(ACCENTED_ICON_BG_COLOR)),
        )


@dataclass
class Segment:
    """A right-side status element: [icon  text]"""
    icon: str
    text: str = ""
    accented: bool = False

    def width(self) -> int:
        w = len(LEFT_SEP) + len(self.icon) + len(RIGHT_SEP)
        if self.text:
            w += len(PADDING) + len(self.text)
            if STATUS_FILLED:
                w += len(PADDING)
        return w


def _draw(screen: Screen, text: str, fg: int, bg: int) -> None:
    screen.cursor.fg = fg
    screen.cursor.bg = bg
    screen.draw(text)


# ------------------------------------------------------------------------------------
# Tabs
# ------------------------------------------------------------------------------------

def _draw_tab_shape(draw_data: DrawData, screen: Screen, tab: TabBarData, before: int,
                    max_tab_length: int, index: int, pal: Palette, soft_sep: str) -> int:
    """Draw one tab: <LEFT_SEP>[pad]<title>[pad]<RIGHT_SEP>[soft_sep]. Returns its end x."""
    if max_tab_length < MIN_TAB_LEN:
        # Not enough room for a proper tab: make it obvious instead of drawing garbage
        screen.draw(ELLIPSIS.center(max_tab_length))
        return screen.cursor.x

    style = pal.filled if tab.is_active else pal.normal
    pad = PADDING if PADDED_TABS else ""

    _draw(screen, LEFT_SEP, style.bg, pal.bar_bg)
    _draw(screen, pad, style.fg, style.bg)

    # Title (tab_title_template / active_tab_title_template), truncated with an ellipsis
    screen.cursor.fg, screen.cursor.bg = style.fg, style.bg
    draw_title(draw_data, screen, tab, index)
    limit = before + max_tab_length - len(RIGHT_SEP) - len(pad) - len(soft_sep)
    overflow_x = screen.cursor.x
    if overflow_x > limit:
        screen.cursor.x = limit - 1
        screen.draw(ELLIPSIS)

    _draw(screen, pad, style.fg, style.bg)
    _draw(screen, RIGHT_SEP, style.bg, pal.bar_bg)
    end = screen.cursor.x
    _draw(screen, soft_sep, pal.soft_sep_fg, pal.bar_bg)

    # Erase the part of a truncated title that is still drawn after the tab
    after = screen.cursor.x
    if overflow_x > after:
        _draw(screen, " " * (overflow_x - after), pal.normal.fg, pal.bar_bg)
        screen.cursor.x = after
    return end


def _soft_sep_after(tab: TabBarData, extra_data: ExtraData) -> str:
    if not DRAW_SOFT_SEP or not extra_data.next_tab:
        return ""
    both_inactive = not tab.is_active and not extra_data.next_tab.is_active
    return SOFT_SEP if both_inactive else PADDING


# ------------------------------------------------------------------------------------
# Right-side status
# ------------------------------------------------------------------------------------

_cache: Dict[Tuple[str, str], Tuple[float, object]] = {}


def _cached(kind: str, key: str, compute):
    now = time.monotonic()
    hit = _cache.get((kind, key))
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    value = compute()
    _cache[(kind, key)] = (now, value)
    return value


def _ssh_cmdline(window: Window) -> List[str]:
    # child_is_remote: plain "ssh" running in the window (not the ssh kitten)
    if window.child_is_remote:
        procs = sorted(window.child.foreground_processes, key=lambda p: p["pid"])
        for p in procs:
            if p["cmdline"] and p["cmdline"][0] == "ssh":
                return p["cmdline"]
        return []
    return window.ssh_kitten_cmdline() or []


def _ssh_user_for_host(host: str) -> str:
    def lookup() -> str:
        try:
            from paramiko import SSHConfig  # optional dependency
            return SSHConfig.from_path(str(SSH_CONFIG_FILE)).lookup(host).get("user") or ""
        except Exception:
            return ""
    return _cached("ssh-user", host, lookup) or getpass.getuser()


def _user_and_host(window: Window) -> Tuple[str, str, bool]:
    """(user, host, is_ssh). Falls back to the local user/host."""
    local = (getpass.getuser(), socket.gethostname(), False)
    cmdline = _ssh_cmdline(window)
    if not cmdline:
        return local

    # get_connection_data() does not understand "-tt"
    conn = get_connection_data([a for a in cmdline if a != "-tt"])
    if not conn:
        return local[0], local[1], True

    parts = conn.hostname.split("@")
    if len(parts) == 2:
        return parts[0], parts[1], True
    return _ssh_user_for_host(parts[0]), parts[0], True


def _git_branch(cwd: str) -> Optional[str]:
    """Current branch (shortened), "DETACHED", or None if not a git repo."""
    def compute() -> Optional[str]:
        try:
            proc = subprocess.run(["git", "branch", "--show-current"], cwd=cwd,
                                  capture_output=True, timeout=GIT_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0 or proc.stderr:
            return None
        branch = proc.stdout.decode("utf-8", "replace").strip() or "DETACHED"
        if len(branch) > MAX_BRANCH_LEN:
            head = (MAX_BRANCH_LEN - 1) // 2
            tail = MAX_BRANCH_LEN - head - 1
            branch = branch[:head] + ELLIPSIS + branch[-tail:]
        return branch
    return _cached("git", cwd, compute)


def _is_running_pager(window: Window) -> bool:
    try:
        return Path(window.child.argv[0]).name == "nvim-pager.py"
    except Exception:
        return False


def _status_segments(window: Window) -> List[Segment]:
    user, host, is_ssh = _user_and_host(window)
    segments = []
    if _is_running_pager(window):
        segments.append(Segment(PAGER_ICON, accented=True))
    if not is_ssh:  # git info only works for local windows
        branch = _git_branch(window.cwd_of_child or "")
        if branch:
            segments.append(Segment(BRANCH_ICON, branch))
    segments.append(Segment(USER_ICON, user, accented=is_ssh))
    segments.append(Segment(HOST_ICON, host, accented=is_ssh))
    return segments


def _draw_segment(screen: Screen, seg: Segment, pal: Palette) -> None:
    style = pal.accented if seg.accented else (pal.filled if STATUS_FILLED else pal.normal)
    icon_bg = style.icon_bg if STATUS_FILLED or seg.accented else style.bg

    _draw(screen, LEFT_SEP, icon_bg, pal.bar_bg)
    _draw(screen, seg.icon + (PADDING if seg.text else ""), style.fg, icon_bg)
    if seg.text:
        if STATUS_FILLED:
            _draw(screen, PADDING, style.fg, style.bg)
        _draw(screen, seg.text, style.fg, style.bg)
    # without text the shape closes with the icon color
    _draw(screen, RIGHT_SEP, style.bg if seg.text else icon_bg, pal.bar_bg)


def _status_start_x(screen: Screen, tabs_end: int, width: int) -> int:
    if get_options().tab_bar_align == "center":
        # kitty shifts the whole bar to center it after drawing, compensate for that
        return math.ceil(screen.columns / 2 + tabs_end / 2) - width
    return screen.columns - width


def _draw_status(screen: Screen, tabs_end: int, pal: Palette) -> None:
    window = get_boss().active_window
    if not isinstance(window, Window):
        return

    segments = _status_segments(window)

    def total_width(segs: List[Segment]) -> int:
        return sum(s.width() for s in segs) + len(PADDING) * (len(segs) - 1)

    # Drop leftmost segments until the status fits without overlapping the tabs
    while segments and _status_start_x(screen, tabs_end, total_width(segments)) <= tabs_end:
        segments.pop(0)
    if not segments:
        return

    screen.cursor.x = _status_start_x(screen, tabs_end, total_width(segments))
    for i, seg in enumerate(segments):
        if i:
            _draw(screen, PADDING, pal.normal.fg, pal.bar_bg)
        _draw_segment(screen, seg, pal)


# ------------------------------------------------------------------------------------
# kitty entry point
# ------------------------------------------------------------------------------------

def draw_tab(draw_data: DrawData, screen: Screen, tab: TabBarData, before: int,
             max_tab_length: int, index: int, is_last: bool, extra_data: ExtraData) -> int:
    """Called by kitty for every tab. Returns the cursor x after the tab."""
    pal = Palette.from_draw_data(draw_data)
    end = _draw_tab_shape(draw_data, screen, tab, before, max_tab_length, index, pal,
                          _soft_sep_after(tab, extra_data))

    if is_last and SHOW_STATUS:
        try:
            _draw_status(screen, end, pal)
        except Exception as e:  # never break the tab bar because of the status
            print(f"tab_bar status error: {e}")
    return end
