# kitty-as-guake
### (Kitty "Guake-style" drop-down terminal)


[![kitty-wrapper](https://i.postimg.cc/CKY0XGxh/kitty-guake-v1.gif)](https://res.cloudinary.com/custom-cv/video/upload/v1771525214/kitty-wrapper-1_urfhhk.mp4)

<details>
  <summary>Click to expand video</summary>

  https://github.com/user-attachments/assets/489f856e-e43c-4c65-bb0e-3e22a9e85441
</details>

A small wrapper around **[Kitty terminal](https://sw.kovidgoyal.net/kitty/)** for **Linux** to make it behave like a **Guake / drop-down terminal**:


- Launches a Kitty window with a stable `app-id` so it can be found reliably.
- Toggle **focus/show/hide** via a **global hotkey**.
- **Move between multiple monitors** and **resize** the window with hotkeys.
- Includes a **GTK3 systray icon** with a simple menu (open / quit).
- Many of the features available on guake can be configured through native kitty config. 

> Warn: This is a very basic and **very** early-stage project, made specifically to work in xfce/x11 and at the moment only will be tested on Debian13+xfce4.
> Can contain bugs and security issues.
---

### Requirements

- **Linux distro using x11 graphical environment**
- These tools **must be available** in your PATH and are usually available on most distros:
  - `kitty wmctrl xdotool xprop xrandr`
  - on debian-based distros: `sudo apt install kitty wmctrl xdotool xprop xrandr`

### Setup
- Get binaries
  - Option 1: Download prebuilt binaries from the releases page.
  - Option 2: Build it yourself
- (optional, but recommended): Set binaries inside a PATH folder
- Note: kgcli.sh (bash script) can be renamed to kgcli and added to PATH instead of the binary version

### Build
- Clone the repo
- (optional but recommended) Create a python3 virtualenv and activate it
- Install build dependencies (Debian 13): `sudo apt install libgirepository-2.0-dev libcairo2-dev pkg-config python3-dev`
- Run `pip install -r requirements.txt`
- Run `bash compile_wrapper.sh` to build the main binary
- Run `bash compile_cli.sh` to build the cli binary
- The binaries will be in the `dist` folder

### Usage
#### Kitty Wrapper
- Run by the first time and this will generate two config files in `~/.config/kitty-guake`
  - `./kitty-guake`
  - You can now modify `~/.config/kitty-guake/kitty-guake.conf` to set your hotkeys
  - If you need, you can change the default kitty config file in `~/.config/kitty-guake/kitty.conf`
  - **DONT** modify the `generated.conf` file, as will be overrided on every start
- Options in `kitty-guake.conf`:
  - `[general]` `initial_monitor`, `height_percent` (default 40), `width_percent` (default 100). The size is relative to the usable area of the monitor (XFCE panels excluded).
  - `[hotkeys]` `hotkey_visibility_toggle` is the only global hotkey (grabbed at X11 level). Resize / move hotkeys are generated as kitty maps (`hotkey_automap = true`), so they only act while kitty-guake is focused and other apps still receive those keys.
  - If the toggle hotkey is already used by another app, bind `kgcli --toggle` in *xfce4-keyboard-settings* instead.
- The window is shown on every workspace (sticky) and hidden from taskbar / pager.
- Runtime files (kitty socket and control fifo) live in `$XDG_RUNTIME_DIR/kitty-guake/`.

> Upgrading from 0.1.x: remove the line `listen_on unix:/tmp/mykitty` from your `~/.config/kitty-guake/kitty.conf`, and add `height_percent` / `width_percent` to `kitty-guake.conf` if you want them (defaults are used otherwise).
> The tab bar script is only copied when missing: to get the new one (left aligned tabs), delete `~/.config/kitty/tab_bar.py` and set `tab_bar_align left` in `~/.config/kitty-guake/kitty.conf`.

#### Remote control
- kgcli comes in two "flavours": **pyinstaller binary** and **bash script**: `./kgcli` or `./kgcli.sh` 
> At the moment the bash version is faster and probably will be the default from now on. 
- Run `kgcli` to control the kitty-guake wrapper remotely. (this is useful to integrate wrapper into the system)
  - example: `./kgcli --show --cmd "launch --type=tab ~"` will open a new tab in ~ inside the running kitty instance
  - `--show` will show the window if minimized 
  - `--toggle`, `--hide`, `--move-left`, `--move-right` act on the running wrapper
  - `--cmd <command>` will run the command on the kitty instance (split on spaces, no quoting)
  - `-- <args...>` passes the arguments verbatim, use it when they contain quotes or spaces: `./kgcli --show -- launch --type=tab --title "my tab"`
  - **NOTE**: the command is a kitten command, not bash or anything else. Kitten reference: https://sw.kovidgoyal.net/kitty/remote-control/#remote-control-via-a-socket

#### Tab bar themes
- `templates/tab_bar.py` (default): rounded tabs at the bottom, status on the right.
- `templates/tab_bar_green.py`: dark green, made for `tab_bar_edge top`. Tabs hang from the top edge, a badge shows the layout, tabs show pane count / bell / activity, and the right side shows cwd, git branch (dirty mark), ssh host and a clock.
  - Install: `cp templates/tab_bar_green.py ~/.config/kitty/tab_bar.py` and apply the kitty.conf lines listed at the top of the file.

### Why?
- I am a guake long-time user and wanted to migrate to kitty without losing the features that I like in guake
- Wanted to have an uncomplicated to configure but fancy terminal across all my computers
- The main and real reason for all of this is that I wanted to see the album covers from [spotify-player](https://github.com/aome510/spotify-player) and guake does not support that

### Third-party code / Attributions

- `templates/tab_bar.py` — adapted from [@cdelledonne's tab_bar.py](https://github.com/cdelledonne/dotfiles/blob/master/kitty/tab_bar.py)

### License
This project is licensed under the **MIT License**. See the [LICENSE](./LICENSE) file for details.

<details>
  <summary>Click to expand video</summary>

  https://github.com/user-attachments/assets/489f856e-e43c-4c65-bb0e-3e22a9e85441
</details>