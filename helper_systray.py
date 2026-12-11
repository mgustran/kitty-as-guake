import os
import signal
from typing import TYPE_CHECKING, Optional

import gi

from helper_file import FileHelper

gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib, GdkPixbuf

if TYPE_CHECKING:
    from helper_kitty import KittyManager


class KittySystray:
    def __init__(self, manager: "KittyManager"):
        self.manager = manager
        self.icon: Optional[Gtk.StatusIcon] = None
        self._loop: Optional[GLib.MainLoop] = None

    def quit(self) -> bool:
        print("Quitting application...")
        self.manager.shutdown()
        if self._loop:
            self._loop.quit()
        return GLib.SOURCE_REMOVE

    def run_systray_loop(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.quit)
        GLib.idle_add(self.create_systray)
        self._loop = GLib.MainLoop()
        self._loop.run()

    def create_systray(self) -> bool:
        GLib.set_prgname(f"com.mgustran.kitty.{os.getpid()}")
        GLib.set_application_name('Kitty Manager')

        self.icon = Gtk.StatusIcon()
        icon_path = str(FileHelper.get_resource_path("images_gui/kitty.png"))

        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file(icon_path)
            self.icon.set_from_pixbuf(pixbuf)
        except Exception as e:
            print(f"Error loading icon {icon_path}: {e}")
            self.icon.set_from_icon_name("utilities-terminal")

        self.icon.set_tooltip_text("Kitty Manager")
        self.icon.connect("popup-menu", self.on_right_click)
        self.icon.connect("activate", self.on_left_click)
        self.icon.set_visible(True)
        return GLib.SOURCE_REMOVE

    def on_left_click(self, icon: Gtk.StatusIcon) -> None:
        self.manager.on_activate_visibility_toggle()

    def on_right_click(self, icon: Gtk.StatusIcon, button: int, activate_time: int) -> None:
        menu = Gtk.Menu()

        item_open = Gtk.MenuItem(label="Open/Focus Kitty")
        item_open.connect("activate", lambda _w: self.manager.show())
        menu.append(item_open)

        menu.append(Gtk.SeparatorMenuItem())

        item_quit = Gtk.MenuItem(label="Quit")
        item_quit.connect("activate", lambda _w: self.quit())
        menu.append(item_quit)

        menu.show_all()
        menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, button, activate_time)
