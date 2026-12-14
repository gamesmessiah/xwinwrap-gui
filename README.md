# xwinwrap-gui

A lightweight GTK 3 thumbnail GUI for animated video wallpapers using `xwinwrap` and `mpv`, built for FreeBSD and Arch Linux.

## Dependencies

- `xwinwrap`
- `mpv`
- `ffmpeg`
- `xrandr`
- `gtk3` and Python GObject bindings (`py311-gobject3` / `py312-gobject3` on FreeBSD, `python-gobject` on Arch Linux)

## Build & Install

```sh
git clone [https://github.com/gamesmessiah/xwinwrap-gui.git](https://github.com/gamesmessiah/xwinwrap-gui.git)
cd xwinwrap-gui
make install
