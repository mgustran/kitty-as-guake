import re
import subprocess
from typing import List, Tuple, Optional

Rect = Tuple[int, int, int, int]  # (x, y, width, height)


def run_command(argv: List[str]) -> str:
    try:
        res = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout
    except subprocess.CalledProcessError as e:
        print(f"Error running command {' '.join(argv)}: {e}")
        return ""
    except FileNotFoundError:
        print(f"Command not found: {argv[0]}")
        return ""


class WmCtrlHelper:

    def get_window_ids(self, class_name: str) -> List[str]:
        # wmctrl -lx columns: 0:WIN_ID 1:DESKTOP 2:WM_CLASS 3:HOST 4..:TITLE
        res = run_command(["wmctrl", "-lx"])
        ids = []
        for line in res.splitlines():
            parts = line.split(None, 3)
            if len(parts) >= 3 and parts[2] == class_name:
                ids.append(parts[0])
        return ids

    def get_window_id(self, class_name: str) -> Optional[str]:
        ids = self.get_window_ids(class_name)
        return ids[0] if ids else None

    def set_window_initial_config(self, win_id: str, geometry: Optional[Rect] = None) -> None:
        run_command(["wmctrl", "-ir", win_id, "-b", "add,skip_taskbar,skip_pager"])
        run_command(["wmctrl", "-ir", win_id, "-b", "add,above,sticky"])

        if geometry:
            self.resize_window(win_id, *geometry)

    def close_window(self, win_id: str) -> None:
        run_command(["wmctrl", "-ic", win_id])

    def minimize_window(self, win_id: str) -> None:
        run_command(["xdotool", "windowminimize", win_id])

    def maximize_window(self, win_id: str) -> None:
        run_command(["xdotool", "windowactivate", "--sync", win_id])

    def resize_window(self, win_id: str, x: int, y: int, width: int, height: int) -> None:
        # -e <G>,<X>,<Y>,<W>,<H>  (-1 keeps current value)
        gravity = 0
        run_command(["wmctrl", "-ir", win_id, "-e", f"{gravity},{x},{y},{width},{height}"])

    def get_window_state(self, win_id: str) -> Optional[bool]:
        res = run_command(["xprop", "-id", win_id, "_NET_WM_STATE"])
        if not res or "not found" in res.lower():
            return None
        return '_NET_WM_STATE_HIDDEN' not in res

    def _normalize_id(self, win_id: str) -> int:
        try:
            return int(win_id, 16)
        except ValueError:
            return 0

    def is_window_focused(self, win_id: str) -> bool:
        res = run_command(["xprop", "-root", "_NET_ACTIVE_WINDOW"])
        match = re.search(r'0x[0-9a-fA-F]+', res)
        if not match:
            return False
        return self._normalize_id(win_id) == self._normalize_id(match.group(0))

    def get_window_geometry(self, win_id: str) -> Optional[Tuple[str, int, int, int, int]]:
        res = run_command(["wmctrl", "-lG"])
        target_id_norm = self._normalize_id(win_id)

        for line in res.splitlines():
            parts = line.split()
            if len(parts) < 6:
                continue
            curr_id = parts[0]
            if self._normalize_id(curr_id) == target_id_norm:
                # 0:WIN_ID 1:DESKTOP 2:X 3:Y 4:W 5:H
                return (curr_id, int(parts[2]), int(parts[3]), int(parts[4]), int(parts[5]))
        return None

    def get_monitors(self) -> List[Rect]:
        # Return monitor list with geometry: [(x, y, width, height), ...] sorted left-to-right
        out = run_command(["xrandr"])
        monitors = []
        for line in out.splitlines():
            if " connected" in line and "+" in line:
                match = re.search(r"(\d+)x(\d+)\+(\d+)\+(\d+)", line)
                if match:
                    w, h, x, y = map(int, match.groups())
                    monitors.append((x, y, w, h))
        monitors.sort(key=lambda m: (m[0], m[1]))
        return monitors

    def get_workarea(self) -> Optional[Rect]:
        # _NET_WORKAREA(CARDINAL) = x, y, w, h, x, y, w, h, ... (one rect per desktop)
        res = run_command(["xprop", "-root", "_NET_WORKAREA"])
        nums = [int(n) for n in re.findall(r"\d+", res.split("=", 1)[-1])] if "=" in res else []
        if len(nums) < 4:
            return None
        return nums[0], nums[1], nums[2], nums[3]

    def get_usable_area(self, monitor: Rect) -> Rect:
        """Monitor rect intersected with the WM workarea (excludes panels)."""
        wa = self.get_workarea()
        if not wa:
            return monitor
        mx, my, mw, mh = monitor
        wx, wy, ww, wh = wa
        x0, y0 = max(mx, wx), max(my, wy)
        x1, y1 = min(mx + mw, wx + ww), min(my + mh, wy + wh)
        if x1 <= x0 or y1 <= y0:
            return monitor
        return x0, y0, x1 - x0, y1 - y0

    def find_window_monitor(self, win_id: str, monitors: List[Rect]) -> Optional[int]:
        geom = self.get_window_geometry(win_id)
        if not geom:
            return None

        _, wx, wy, ww, wh = geom
        center_x = wx + ww // 2
        center_y = wy + wh // 2

        for i, (mx, my, mw, mh) in enumerate(monitors):
            if mx <= center_x < mx + mw and my <= center_y < my + mh:
                return i
        return None
