# kitty-as-guake tab bar v2 "green" - designed for tab_bar_edge top.
#
# Tabs hang from the top edge of the window like folder tabs, status lives on the right
# in a tonal ramp (darker -> brighter towards the edge):
#
#   [cat tall] \ 1 zsh / \ 2 nvim *2 / \ 3 htop . /      [folder ~/…/kitty-wrapper][branch main*][clock 14:32]
#
# What a tab bar needs, and where it is here:
#   - where am I         -> active tab is bright and bold, the rest recede
#   - what is each tab   -> index (dim) + title, truncated to fit
#   - what needs me      -> bell icon (amber) / activity dot (green) on background tabs
#   - how is it split    -> pane count on the tab, layout name in the left badge
#   - context            -> cwd, git branch (+ dirty mark), ssh host, clock on the right
#
# Install:  cp templates/tab_bar_green.py ~/.config/kitty/tab_bar.py
# kitty.conf (needed for the look):
#   tab_bar_edge           top
#   tab_bar_style          custom
#   tab_bar_align          left
#   tab_bar_min_tabs       1
#   tab_bar_margin_width   0.0
#   tab_bar_margin_height  0.0 4.0
#   tab_bar_background     #0d1f14
#   tab_bar_margin_color   #0d1f14
#
# Symbols are written as escapes on purpose: Nerd Font private-use glyphs are invisible
# in most editors and get lost easily.

import getpass
import os
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from kitty.fast_data_types import Screen, add_timer, get_boss
from kitty.tab_bar import DrawData, ExtraData, TabBarData, as_rgb

try:
    from kitty.fast_data_types import wcswidth
except ImportError:  # pragma: no cover
    wcswidth = len

# ------------------------------------------------------------------------------------
# Theme
# ------------------------------------------------------------------------------------


def hex_rgb(value: str) -> int:
    return as_rgb(int(value.lstrip("#"), 16))


BAR_BG = hex_rgb("#0d1f14")             # also set as tab_bar_background in kitty.conf

TAB_BG = hex_rgb("#163323")             # background tabs
TAB_FG = hex_rgb("#86a892")
TAB_INDEX_FG = hex_rgb("#55775f")

ACTIVE_BG = hex_rgb("#2f7a4b")          # current tab
ACTIVE_FG = hex_rgb("#effff3")
ACTIVE_INDEX_FG = hex_rgb("#a8e6bb")

ACTIVITY_FG = hex_rgb("#7fd99a")        # output in a background tab
BELL_FG = hex_rgb("#f0c674")            # bell / needs attention, ssh, git dirty

BADGE_BG = hex_rgb("#1e4a30")           # left badge
BADGE_FG = hex_rgb("#a8e6bb")

STATUS_RAMP = [hex_rgb(c) for c in ("#132b1d", "#1a3d29", "#225236", "#2f7a4b")]
STATUS_FG = hex_rgb("#cfe9d6")
STATUS_ICON_FG = hex_rgb("#7fd99a")

# ------------------------------------------------------------------------------------
# Symbols
# ------------------------------------------------------------------------------------

# Hanging tab edges: upper-right / upper-left triangles -> shape wider at the top
EDGE_LEFT = "\ue0be"
EDGE_RIGHT = "\ue0bc"
# Standing edges (badge): lower-right / lower-left triangles -> shape wider at the bottom
STAND_LEFT = "\ue0ba"
STAND_RIGHT = "\ue0b8"
ELLIPSIS = "\u2026"

# CAT_ICON = "\U000f011b"
# CAT_ICON = "\U000f0820" #boltcircle
CAT_ICON = "\uf0e7"     #bolt
FOLDER_ICON = "\uf07b"
BRANCH_ICON = "\U000f062c"
CLOCK_ICON = "\uf017"
HOST_ICON = "\U000f1876"
BELL_ICON = "\uf0f3"
ACTIVITY_MARK = "\u2022"                # •
DIRTY_MARK = "\u25cf"                   # ●
PANES_MARK = "\u229e"                   # ⊞

# ------------------------------------------------------------------------------------
# Behaviour
# ------------------------------------------------------------------------------------

SHOW_BADGE = True
SHOW_CLOCK = True
CLOCK_FORMAT = "%H:%M"
MAX_CWD_LEN = 28
MAX_BRANCH_LEN = 20
CACHE_TTL = 2.0           # seconds between git calls per directory
GIT_TIMEOUT = 0.5


# ------------------------------------------------------------------------------------
# Drawing primitives
# ------------------------------------------------------------------------------------

@dataclass
class Run:
    """A piece of text with its own colors, drawn left to right."""
    text: str
    fg: int
    bg: int
    bold: bool = False


def width(text: str) -> int:
    return wcswidth(text)


def runs_width(runs: List[Run]) -> int:
    return sum(width(r.text) for r in runs)


def draw_runs(screen: Screen, runs: List[Run]) -> None:
    for r in runs:
        screen.cursor.fg = r.fg
        screen.cursor.bg = r.bg
        screen.cursor.bold = r.bold
        screen.draw(r.text)
    screen.cursor.bold = False


def truncate(text: str, max_width: int) -> str:
    if width(text) <= max_width:
        return text
    if max_width <= 0:
        return ""
    out = ""
    for ch in text:
        if width(out + ch) > max_width - 1:
            break
        out += ch
    return out + ELLIPSIS


def shorten_middle(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    head = (max_len - 1) // 2
    return text[:head] + ELLIPSIS + text[-(max_len - head - 1):]


def block(content: List[Run], bg: int, standing: bool = False) -> List[Run]:
    """Wrap content in a shape: hanging (wide at the top) or standing (wide at the bottom)."""
    left, right = (STAND_LEFT, STAND_RIGHT) if standing else (EDGE_LEFT, EDGE_RIGHT)
    return [Run(left, bg, BAR_BG)] + content + [Run(right, bg, BAR_BG)]


# ------------------------------------------------------------------------------------
# Context: active window, cwd, git, ssh (cached, never blocking for long)
# ------------------------------------------------------------------------------------

_cache: Dict[Tuple[str, str], Tuple[float, object]] = {}


def cached(kind: str, key: str, compute: Callable[[], object]) -> object:
    now = time.monotonic()
    hit = _cache.get((kind, key))
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    value = compute()
    _cache[(kind, key)] = (now, value)
    return value


def active_window():
    boss = get_boss()
    return getattr(boss, "active_window", None) if boss else None


def pretty_cwd(cwd: str) -> str:
    home = os.path.expanduser("~")
    if cwd == home or cwd.startswith(home + os.sep):
        cwd = "~" + cwd[len(home):]
    # keep the deepest folders, they are the meaningful part: ~/…/project/src
    parts = cwd.split(os.sep)
    for keep in (2, 1):
        if len(cwd) <= MAX_CWD_LEN or len(parts) <= keep + 1:
            break
        cwd = os.sep.join([ELLIPSIS] + parts[-keep:])
    return shorten_middle(cwd, MAX_CWD_LEN)


def git_state(cwd: str) -> Optional[Tuple[str, bool]]:
    """(branch, dirty) or None when cwd is not inside a git repo."""
    def compute():
        try:
            proc = subprocess.run(
                ["git", "status", "--porcelain=v1", "--branch", "--untracked-files=no"],
                cwd=cwd, capture_output=True, timeout=GIT_TIMEOUT,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0:
            return None
        lines = proc.stdout.decode("utf-8", "replace").splitlines()
        if not lines or not lines[0].startswith("## "):
            return None
        head = lines[0][3:]
        if head.startswith("HEAD (no branch)"):
            branch = "DETACHED"
        else:
            # "## main...origin/main [ahead 1]" / "## No commits yet on main"
            branch = head.split("...")[0].split(" ")[-1]
        return shorten_middle(branch, MAX_BRANCH_LEN), len(lines) > 1
    return cached("git", cwd, compute)


def ssh_host(window) -> Optional[str]:
    """Remote host when the window runs ssh (plain or kitten), else None."""
    try:
        cmdline: List[str] = []
        if window.child_is_remote:
            for p in sorted(window.child.foreground_processes, key=lambda p: p["pid"]):
                if p["cmdline"] and os.path.basename(p["cmdline"][0]) == "ssh":
                    cmdline = p["cmdline"]
        else:
            cmdline = window.ssh_kitten_cmdline() or []
        if not cmdline:
            return None
        from kittens.ssh.utils import get_connection_data
        conn = get_connection_data([a for a in cmdline if a != "-tt"])
        return conn.hostname if conn else "ssh"
    except Exception:
        return None


# ------------------------------------------------------------------------------------
# Elements
# ------------------------------------------------------------------------------------

def badge_runs(tab: TabBarData) -> List[Run]:
    layout = getattr(tab, "layout_name", "") or ""
    # text = f" {CAT_ICON} {layout} " if layout else f" {CAT_ICON} "
    # text = f" {CAT_ICON} EUSTAQUIO {CAT_ICON} " if layout else f" {CAT_ICON} "
    text = f" {CAT_ICON} EUSTAQUIO {CAT_ICON} "
    return block([Run(text, BADGE_FG, BADGE_BG, bold=True)], BADGE_BG, standing=True) + [Run(" ", BAR_BG, BAR_BG)]


def tab_runs(tab: TabBarData, index: int, max_width: int) -> List[Run]:
    active = tab.is_active
    bg = ACTIVE_BG if active else TAB_BG
    fg = ACTIVE_FG if active else TAB_FG
    index_fg = ACTIVE_INDEX_FG if active else TAB_INDEX_FG

    # Markers after the title: panes count, then what needs attention
    marks: List[Run] = []
    panes = getattr(tab, "num_windows", 1) or 1
    if panes > 1:
        marks.append(Run(f" {PANES_MARK}{panes}", index_fg, bg))
    if getattr(tab, "needs_attention", False):
        marks.append(Run(f" {BELL_ICON}", BELL_FG, bg, bold=True))
    elif not active and getattr(tab, "has_activity_since_last_focus", False):
        marks.append(Run(f" {ACTIVITY_MARK}", ACTIVITY_FG, bg, bold=True))

    prefix = Run(f" {index} ", index_fg, bg)
    fixed = width(EDGE_LEFT) + width(prefix.text) + runs_width(marks) + 1 + width(EDGE_RIGHT)
    title = truncate(tab.title or "", max_width - fixed)
    if not title:  # not even one char: drop the decorations, keep the index
        return [Run(f"{index}"[:max(max_width, 0)], fg, bg, bold=active)]

    content = [prefix, Run(title, fg, bg, bold=active)] + marks + [Run(" ", fg, bg)]
    return block(content, bg)


@dataclass
class Status:
    icon: str
    text: str
    priority: int                   # lower is dropped first when space is short
    icon_fg: int = STATUS_ICON_FG
    text_fg: int = STATUS_FG
    extra: str = ""                 # e.g. dirty mark, drawn in amber


def status_items() -> List[Status]:
    window = active_window()
    items: List[Status] = []
    if window is not None:
        host = ssh_host(window)
        if host:
            items.append(Status(HOST_ICON, host, priority=4, icon_fg=BELL_FG))
        else:
            cwd = getattr(window, "cwd_of_child", None) or ""
            if cwd:
                items.append(Status(FOLDER_ICON, pretty_cwd(cwd), priority=1))
                git = git_state(cwd)
                if git:
                    branch, dirty = git
                    items.append(Status(BRANCH_ICON, branch, priority=3,
                                        extra=DIRTY_MARK if dirty else ""))
            items.append(Status(HOST_ICON, f"{getpass.getuser()}@{socket.gethostname()}", priority=0))
    if SHOW_CLOCK:
        items.append(Status(CLOCK_ICON, time.strftime(CLOCK_FORMAT), priority=2))
    return items


def status_runs(items: List[Status]) -> List[Run]:
    runs: List[Run] = []
    ramp = STATUS_RAMP[-len(items):] if len(items) <= len(STATUS_RAMP) else STATUS_RAMP
    for i, item in enumerate(items):
        bg = ramp[min(i, len(ramp) - 1)] if ramp else STATUS_RAMP[-1]
        content = [Run(f" {item.icon} ", item.icon_fg, bg), Run(item.text, item.text_fg, bg)]
        if item.extra:
            content.append(Run(f" {item.extra}", BELL_FG, bg))
        content.append(Run(" ", item.text_fg, bg))
        runs += block(content, bg)
    return runs


def fit_status(available: int) -> List[Run]:
    """Status runs that fit in `available` cells, dropping low priority items first."""
    items = status_items()
    while items:
        runs = status_runs(items)
        if runs_width(runs) <= available:
            return runs
        items.remove(min(items, key=lambda s: s.priority))
    return []


# ------------------------------------------------------------------------------------
# Clock: kitty only redraws the bar on events, so refresh it once in a while
# ------------------------------------------------------------------------------------

_timer_started = False


def _redraw(_timer_id=None) -> None:
    boss = get_boss()
    for tm in getattr(boss, "all_tab_managers", []):
        tm.mark_tab_bar_dirty()


def _ensure_clock_timer() -> None:
    global _timer_started
    if SHOW_CLOCK and not _timer_started:
        _timer_started = True
        try:
            add_timer(_redraw, 15.0, True)
        except Exception as e:
            print(f"tab_bar: clock timer disabled: {e}")


# ------------------------------------------------------------------------------------
# kitty entry point
# ------------------------------------------------------------------------------------

def draw_tab(draw_data: DrawData, screen: Screen, tab: TabBarData, before: int,
             max_tab_length: int, index: int, is_last: bool, extra_data: ExtraData) -> int:
    """Called by kitty for each tab, left to right. Returns cursor x after the tab."""
    _ensure_clock_timer()

    if index == 1 and SHOW_BADGE:
        try:
            badge = badge_runs(tab)
            if runs_width(badge) <= screen.columns // 2:
                draw_runs(screen, badge)
            else:
                print(f"tab_bar: badge skipped, {runs_width(badge)} cells do not fit in {screen.columns}")
        except Exception as e:  # a bad icon must not break the tabs
            print(f"tab_bar badge error: {e!r}")
            screen.cursor.x = before

    # kitty's budget does not know about the badge: never draw past the right edge
    budget = min(max_tab_length, screen.columns - screen.cursor.x)
    draw_runs(screen, tab_runs(tab, index, budget))
    end = screen.cursor.x

    # kitty draws the bar twice: a layout pass (for_layout=True) that measures each tab
    # by the cursor position, then the real one. The status is only drawn in the real pass.
    if is_last and not getattr(extra_data, "for_layout", False):
        try:
            # keep 1 free cell at the right edge: after the last tab kitty erases from the
            # cursor to the end of the line, so the cursor must stay after the status
            runs = fit_status(screen.columns - end - 2)
            if runs:
                screen.cursor.x = screen.columns - 1 - runs_width(runs)
                draw_runs(screen, runs)
        except Exception as e:  # never break the tab bar because of the status
            print(f"tab_bar status error: {e}")
            screen.cursor.x = end
    # return the tab end: kitty uses it for mouse clicks on the tab
    return end
