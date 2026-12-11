import json
import os
import socket
import stat
import subprocess
import threading
import time
from typing import Optional, List, Callable, Dict

from helper_config import KgConfig
from helper_file import FileHelper
from helper_hotkeys import GlobalHotKeys
from helper_wmctrl import WmCtrlHelper, Rect

WINDOW_CLASS = "kitty-wrapped.kitty-wrapped"


class KittyManager:

    def __init__(self, kg_config: KgConfig):
        self.proc: Optional[subprocess.Popen] = None
        self.wm_id: Optional[str] = None
        self.hotkeys = GlobalHotKeys()
        self.wmctrl = WmCtrlHelper()
        self.kg_config = kg_config
        self._lock = threading.RLock()
        self._ctl_thread: Optional[threading.Thread] = None
        self._stopping = False

        FileHelper.get_runtime_dir(create=True)
        self._close_orphans()
        self.start_terminal(minimized=True)

    # ---------------- terminal lifecycle ----------------

    def _close_orphans(self) -> None:
        # A previous wrapper may have died leaving its kitty window behind
        for win_id in self.wmctrl.get_window_ids(WINDOW_CLASS):
            print(f"Closing orphan kitty-guake window {win_id}")
            self.wmctrl.close_window(win_id)

    def compute_geometry(self, monitor: Rect) -> Rect:
        x, y, w, h = self.wmctrl.get_usable_area(monitor)
        width = w * self.kg_config.get_int("general", "width_percent", 100, 10, 100) // 100
        height = h * self.kg_config.get_int("general", "height_percent", 40, 10, 100) // 100
        return x + (w - width) // 2, y, width, height

    def start_terminal(self, minimized: bool = False) -> None:
        with self._lock:
            initial_monitor = self.kg_config.get_int("general", "initial_monitor", 0, 0)

            socket_path = FileHelper.get_socket_path()
            FileHelper.remove_stale(socket_path, stat.S_IFSOCK)

            monitor_list = self.wmctrl.get_monitors()
            if initial_monitor >= len(monitor_list):
                initial_monitor = 0

            geometry = self.compute_geometry(monitor_list[initial_monitor]) if monitor_list else None
            print(f"Starting kitty in monitor {initial_monitor} with geometry {geometry}")

            cmd = [
                "kitty",
                "-c", str(self.kg_config.KITTY_GEN_CONF),
                "-o", "allow_remote_control=socket-only",
                "--listen-on", f"unix:{socket_path}",
                "--app-id", "kitty-wrapped",
                "--directory", "~"
            ]

            if minimized:
                cmd.extend(["--start-as", "minimized"])

            self.run_background(cmd, geometry)
            print("Kitty started")

    def run_background(self, argv: List[str], geometry: Optional[Rect]) -> None:
        self.proc = subprocess.Popen(argv)

        timeout = 10  # seconds
        start = time.time()
        self.wm_id = None

        while time.time() - start < timeout:
            self.wm_id = self.wmctrl.get_window_id(WINDOW_CLASS)
            if self.wm_id:
                break
            time.sleep(0.2)

        if not self.wm_id:
            print("Warning: cannot find kitty window within timeout")
            return

        print(f"{time.time() - start:.2f} seconds to detect kitty window")
        self.wmctrl.set_window_initial_config(self.wm_id, geometry)

    def _is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _ensure_window(self) -> bool:
        """Start kitty if needed. Returns True if the window exists and was already running."""
        if not self._is_running():
            self.start_terminal()
            return False
        if not self.wm_id:
            self.wm_id = self.wmctrl.get_window_id(WINDOW_CLASS)
        return bool(self.wm_id)

    def shutdown(self) -> None:
        with self._lock:
            self._stopping = True
            self.hotkeys.stop()
            if self._is_running():
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            for path, kind in ((FileHelper.get_ctl_path(), stat.S_IFIFO),
                               (FileHelper.get_socket_path(), stat.S_IFSOCK)):
                try:
                    FileHelper.remove_stale(path, kind)
                except RuntimeError as e:
                    print(e)

    # ---------------- kitty remote control ----------------

    def _kitty_rc(self, cmd: str, payload: dict) -> None:
        # Direct remote control via socket (no process spawn)
        msg = {"cmd": cmd, "version": [0, 30, 0], "no_response": True, "payload": payload}
        data = b"\x1bP@kitty-cmd" + json.dumps(msg).encode() + b"\x1b\\"
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                s.connect(str(FileHelper.get_socket_path()))
                s.sendall(data)
        except OSError as e:
            print(f"Kitty RC error: {e}")

    # ---------------- actions ----------------

    def _move_to_monitor(self, delta: int) -> None:
        with self._lock:
            if not self._ensure_window():
                return
            monitor_list = self.wmctrl.get_monitors()
            monitor_idx = self.wmctrl.find_window_monitor(self.wm_id, monitor_list)
            if monitor_idx is None:
                return
            target = monitor_idx + delta
            if 0 <= target < len(monitor_list):
                x, y, w, _h = self.compute_geometry(monitor_list[target])
                # keep current height (user may have resized it)
                self.wmctrl.resize_window(self.wm_id, x, y, w, -1)

    def on_activate_move_left(self) -> None:
        self._move_to_monitor(-1)

    def on_activate_move_right(self) -> None:
        self._move_to_monitor(1)

    def show(self) -> None:
        with self._lock:
            if self._ensure_window() or self.wm_id:
                self.wmctrl.maximize_window(self.wm_id)

    def hide(self) -> None:
        with self._lock:
            if self._is_running() and self.wm_id:
                self.wmctrl.minimize_window(self.wm_id)

    def on_activate_visibility_toggle(self) -> None:
        with self._lock:
            if not self._ensure_window():
                if self.wm_id:
                    self.wmctrl.maximize_window(self.wm_id)
                return

            visible = self.wmctrl.get_window_state(self.wm_id)
            if visible and self.wmctrl.is_window_focused(self.wm_id):
                self.wmctrl.minimize_window(self.wm_id)
            else:
                self.wmctrl.maximize_window(self.wm_id)

    # ---------------- control fifo (kgcli / kitty maps) ----------------

    def _start_ctl_fifo(self) -> None:
        ctl = FileHelper.get_ctl_path()
        FileHelper.remove_stale(ctl, stat.S_IFIFO)
        os.mkfifo(ctl, 0o600)

        commands: Dict[str, Callable] = {
            "toggle": self.on_activate_visibility_toggle,
            "show": self.show,
            "hide": self.hide,
            "move-left": self.on_activate_move_left,
            "move-right": self.on_activate_move_right,
        }

        def reader():
            while not self._stopping:
                try:
                    with open(ctl, "r") as f:  # blocks until a writer opens it
                        for line in f:
                            command = line.strip()
                            if command in commands:
                                try:
                                    commands[command]()
                                except Exception as e:
                                    print(f"Error running control command '{command}': {e}")
                            elif command:
                                print(f"Unknown control command: {command}")
                except OSError as e:
                    if not self._stopping:
                        print(f"Control fifo error: {e}")
                    return

        self._ctl_thread = threading.Thread(target=reader, name="ctl-fifo", daemon=True)
        self._ctl_thread.start()

    def run(self) -> None:
        self._start_ctl_fifo()

        # Only the visibility toggle is a global (X11 grabbed) hotkey.
        # Resize / move hotkeys are kitty maps generated in generated.conf (hotkey_automap).
        toggle = self.kg_config.get_hotkey("hotkey_visibility_toggle")
        if toggle:
            self.hotkeys.start({toggle: self.on_activate_visibility_toggle})
