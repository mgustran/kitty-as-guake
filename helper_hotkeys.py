import select
import threading
from typing import Callable, Dict, Optional, Tuple

from Xlib import X, XK, display as xdisplay
from Xlib.error import CatchError

# Hotkey = (modifier mask, keysym)
Hotkey = Tuple[int, int]

_MODIFIERS = {
    "ctrl": X.ControlMask, "ctrl_l": X.ControlMask, "ctrl_r": X.ControlMask, "control": X.ControlMask,
    "shift": X.ShiftMask, "shift_l": X.ShiftMask, "shift_r": X.ShiftMask,
    "alt": X.Mod1Mask, "alt_l": X.Mod1Mask, "alt_r": X.Mod1Mask,
    "cmd": X.Mod4Mask, "super": X.Mod4Mask, "win": X.Mod4Mask,
}

# Key names accepted in config (pynput style, kept for backwards compatibility) -> X keysym names
_KEY_ALIASES = {
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape",
    "space": "space", "tab": "Tab", "backspace": "BackSpace", "delete": "Delete",
    "insert": "Insert", "home": "Home", "end": "End",
    "page_up": "Prior", "page_down": "Next", "print_screen": "Print", "menu": "Menu",
}

# Ignore CapsLock / NumLock when matching
_IGNORED_MODS = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)


def parse_hotkey(hotkey: str) -> Hotkey:
    """'<ctrl>+<shift>+<up>' / 'ctrl+ñ' / '<f12>' -> (mods, keysym)."""
    mods, keysym = 0, None
    for part in hotkey.lower().replace("<", "").replace(">", "").replace("\"", "").split("+"):
        part = part.strip()
        if not part:
            continue
        if part in _MODIFIERS:
            mods |= _MODIFIERS[part]
            continue
        if keysym is not None:
            raise ValueError(f"More than one non-modifier key in '{hotkey}'")
        if len(part) == 1:
            c = ord(part)
            keysym = c if c < 0x100 else 0x01000000 | c  # ñ -> 0xf1
        else:
            name = _KEY_ALIASES.get(part, part.upper() if part[0] == "f" and part[1:].isdigit() else part)
            keysym = XK.string_to_keysym(name)
            if not keysym:
                raise ValueError(f"Invalid hotkey part: {part}")
    if keysym is None:
        raise ValueError(f"No key in '{hotkey}'")
    return mods, keysym


class GlobalHotKeys:
    """Global hotkeys using XGrabKey only (no global keyboard listener).
    Grabbed combos are swallowed: they never reach the focused app."""

    def __init__(self):
        self._hotkeys: Dict[Hotkey, Callable] = {}
        self._by_keycode: Dict[Tuple[int, int], Callable] = {}
        self._last_release: Dict[int, int] = {}
        self._disp: Optional[xdisplay.Display] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self, keys: Dict[str, Callable]) -> None:
        self.stop()
        self._hotkeys.clear()
        for hotkey, callback in keys.items():
            try:
                self._hotkeys[parse_hotkey(hotkey)] = callback
            except ValueError as e:
                print(f"Skipping invalid hotkey '{hotkey}': {e}")
        if not self._hotkeys:
            return

        try:
            self._disp = xdisplay.Display()
        except Exception as e:
            print(f"Global hotkeys disabled (cannot open X display): {e}")
            return

        self._grab()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="x-hotkeys", daemon=True)
        self._thread.start()
        print(f"Listening for global hotkeys: {list(keys.keys())}")

    def _grab(self) -> None:
        root = self._disp.screen().root
        root.ungrab_key(X.AnyKey, X.AnyModifier)
        self._by_keycode.clear()
        ec = CatchError()
        for (mods, keysym), callback in self._hotkeys.items():
            kc = self._disp.keysym_to_keycode(keysym)
            if not kc:
                print(f"No keycode for keysym {keysym:#x} in current keyboard layout")
                continue
            self._by_keycode[(kc, mods)] = callback
            for extra in _IGNORED_MODS:
                root.grab_key(kc, mods | extra, True, X.GrabModeAsync, X.GrabModeAsync, onerror=ec)
        self._disp.sync()
        if ec.get_error():
            print(f"Some hotkeys are already grabbed by another app: {ec.get_error()}. "
                  f"Use 'kgcli --toggle' from xfce4-keyboard-settings instead.")

    def _loop(self) -> None:
        disp = self._disp
        try:
            while not self._stop.is_set():
                if not disp.pending_events():
                    select.select([disp], [], [], 0.2)
                    continue
                self._handle(disp.next_event())
        except Exception as e:
            if not self._stop.is_set():
                print(f"Hotkey loop stopped: {e}")

    def _handle(self, ev) -> None:
        if ev.type == X.MappingNotify:
            # Keyboard layout changed: keycodes may differ now
            self._disp.refresh_keyboard_mapping(ev)
            if ev.request == X.MappingKeyboard:
                self._grab()
        elif ev.type == X.KeyRelease:
            self._last_release[ev.detail] = ev.time
        elif ev.type == X.KeyPress:
            # X autorepeat sends Release+Press pairs with the same timestamp: one shot per real press
            if self._last_release.get(ev.detail) == ev.time:
                return
            mods = ev.state & (X.ControlMask | X.ShiftMask | X.Mod1Mask | X.Mod4Mask)
            callback = self._by_keycode.get((ev.detail, mods))
            if callback:
                threading.Thread(target=self._safe_call, args=(callback,), daemon=True).start()

    @staticmethod
    def _safe_call(callback: Callable) -> None:
        try:
            callback()
        except Exception as e:
            print(f"Error in hotkey callback: {e}")

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1)
        self._thread = None
        if self._disp:
            try:
                self._disp.screen().root.ungrab_key(X.AnyKey, X.AnyModifier)
                self._disp.close()
            except Exception:
                pass
            self._disp = None
