#!/bin/sh
""":"
for py in python3 python3.12 python3.15 python3.11 python3.10; do
    if command -v "$py" >/dev/null 2>&1; then
        exec "$py" -c 'import sys; src = open(sys.argv[1], encoding="utf-8").read().split("# --- PYTHON START ---\n", 1)[1]; sys.argv = [sys.argv[1]] + sys.argv[2:]; exec(compile(src, sys.argv[1], "exec"), {"__name__": "__main__", "__file__": sys.argv[1]})' "$0" "$@"
    fi
done
echo "xwinwrap-gui: no Python 3 interpreter found in PATH" >&2
exit 1
"""
# --- PYTHON START ---
import os
import sys
import json
import hashlib
import shutil
import subprocess
import threading
import re
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GdkPixbuf, GLib, Pango

CONFIG_DIR = Path.home() / ".config" / "xwinwrap-gui"
CACHE_DIR = Path.home() / ".cache" / "xwinwrap-gui"
CONFIG_FILE = CONFIG_DIR / "config.json"
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".gif"}
REQUIRED_TOOLS = ["xwinwrap", "mpv", "ffmpeg", "xrandr"]


def missing_tools():
    """Return a list of required executables not found in PATH."""
    return [cmd for cmd in REQUIRED_TOOLS if shutil.which(cmd) is None]


def show_missing_tools_dialog(missing, parent=None):
    """Show a GTK error dialog listing missing external tools."""
    names = ", ".join(missing)
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        flags=0,
        message_type=Gtk.MessageType.ERROR,
        buttons=Gtk.ButtonsType.OK,
        text="Missing required tools",
    )
    dialog.format_secondary_text(
        f"The following commands were not found in PATH: {names}\n\n"
        "Install them via pkg/Ports on FreeBSD or pacman/AUR on Arch Linux."
    )
    dialog.run()
    dialog.destroy()


def get_monitors():
    """Detect connected monitors and their geometries via xrandr."""
    monitors = [{"name": "Full Screen (All)", "geom": None}]
    if shutil.which("xrandr") is None:
        return monitors
    try:
        out = subprocess.check_output(["xrandr", "--query"], text=True)
        # Matches e.g.: DP-1 connected primary 1920x1080+0+0
        pattern = re.compile(r"^(\S+)\s+connected\s+(?:primary\s+)?(\d+x\d+\+\d+\+\d+)", re.M)
        for idx, (name, geom) in enumerate(pattern.findall(out), start=1):
            monitors.append({"name": f"Screen {idx} ({name})", "geom": geom})
    except Exception:
        pass
    return monitors


class XwinwrapGUI(Gtk.Window):
    def __init__(self):
        super().__init__(title="Xwinwrap Manager")
        self.set_default_size(920, 600)
        self.set_border_width(6)

        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

        self.config = self.load_config()
        self.monitors = get_monitors()
        self.selected_video = None

        self._build_ui()
        self.scan_directories()

        missing = missing_tools()
        if missing:
            GLib.idle_add(show_missing_tools_dialog, missing, self)

    def load_config(self):
        if CONFIG_FILE.exists():
            try:
                return json.loads(CONFIG_FILE.read_text())
            except Exception:
                pass
        return {
            "directories": [str(Path.home() / "Videos")],
            "active": {},  # screen_key -> {"path": str, "geom": str|None, "mute": bool, "scale": str}
            "mute": True,
            "scale": "Zoomed Fill",
        }

    def save_config(self):
        CONFIG_FILE.write_text(json.dumps(self.config, indent=2))

    def _build_ui(self):
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add(vbox)

        # --- Main Thumbnail Grid (Nitrogen-style IconView) ---
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        vbox.pack_start(scrolled, True, True, 0)

        # Store: [Pixbuf, display_label, full_path]
        self.store = Gtk.ListStore(GdkPixbuf.Pixbuf, str, str)
        self.icon_view = Gtk.IconView.new_with_model(self.store)
        self.icon_view.set_pixbuf_column(0)
        self.icon_view.set_markup_column(1)
        self.icon_view.set_item_width(220)
        self.icon_view.set_column_spacing(18)
        self.icon_view.set_row_spacing(14)
        self.icon_view.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.icon_view.connect("selection-changed", self.on_selection_changed)
        self.icon_view.connect("item-activated", lambda *_: self.apply_wallpaper())
        scrolled.add(self.icon_view)

        # --- Bottom Control Bar (Modeled after Nitrogen's footer) ---
        bottom_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        vbox.pack_start(bottom_bar, False, False, 2)

        # Scale / Fit Dropdown
        self.scale_combo = Gtk.ComboBoxText()
        for mode in ["Zoomed Fill", "Scaled (Fit)", "Stretch"]:
            self.scale_combo.append_text(mode)
        self.scale_combo.set_active(0)
        bottom_bar.pack_start(self.scale_combo, False, False, 0)

        # Screen Selector Dropdown
        self.screen_combo = Gtk.ComboBoxText()
        for mon in self.monitors:
            self.screen_combo.append_text(mon["name"])
        self.screen_combo.set_active(0)
        bottom_bar.pack_start(self.screen_combo, False, False, 0)

        # Mute Toggle
        self.mute_check = Gtk.CheckButton(label="Mute Audio")
        self.mute_check.set_active(self.config.get("mute", True))
        bottom_bar.pack_start(self.mute_check, False, False, 4)

        # Right-side action buttons
        apply_btn = Gtk.Button.new_from_icon_name("gtk-apply", Gtk.IconSize.BUTTON)
        apply_btn.set_label("Apply")
        apply_btn.set_always_show_image(True)
        apply_btn.connect("clicked", lambda *_: self.apply_wallpaper())
        bottom_bar.pack_end(apply_btn, False, False, 0)

        stop_btn = Gtk.Button(label="Stop All")
        stop_btn.connect("clicked", lambda *_: self.stop_all())
        bottom_bar.pack_end(stop_btn, False, False, 0)

        prefs_btn = Gtk.Button.new_from_icon_name("gtk-preferences", Gtk.IconSize.BUTTON)
        prefs_btn.set_label("Preferences")
        prefs_btn.set_always_show_image(True)
        prefs_btn.connect("clicked", self.open_preferences)
        bottom_bar.pack_end(prefs_btn, False, False, 0)

    def scan_directories(self):
        self.store.clear()
        placeholder = Gtk.IconTheme.get_default().load_icon("video-x-generic", 96, 0)

        video_files = []
        for folder in self.config.get("directories", []):
            p = Path(folder).expanduser()
            if p.is_dir():
                for item in sorted(p.rglob("*")):
                    if item.suffix.lower() in VIDEO_EXTS:
                        video_files.append(item)

        active_paths = {v["path"]: k for k, v in self.config.get("active", {}).items()}

        for vid in video_files:
            label = f"<small>{GLib.markup_escape_text(vid.name)}</small>"
            if str(vid) in active_paths:
                label += f"\n<span size='x-small' style='italic' alpha='70%'>Active on {active_paths[str(vid)]}</span>"
            tree_iter = self.store.append([placeholder, label, str(vid)])
            threading.Thread(
                target=self._generate_thumbnail, args=(vid, tree_iter), daemon=True
            ).start()

    def _generate_thumbnail(self, video_path: Path, tree_iter):
        if shutil.which("ffmpeg") is None:
            return

        digest = hashlib.md5(str(video_path).encode()).hexdigest()
        thumb_path = CACHE_DIR / f"{digest}.jpg"

        if not thumb_path.exists():
            cmd = [
                "ffmpeg", "-y", "-ss", "00:00:01",
                "-i", str(video_path),
                "-vframes", "1", "-vf", "scale=200:112:force_original_aspect_ratio=decrease",
                str(thumb_path)
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if thumb_path.exists():
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(thumb_path), 200, 112, True
                )
                GLib.idle_add(self.store.set_value, tree_iter, 0, pixbuf)
            except Exception:
                pass

    def on_selection_changed(self, icon_view):
        selected = icon_view.get_selected_items()
        if selected:
            tree_iter = self.store.get_iter(selected[0])
            self.selected_video = self.store.get_value(tree_iter, 2)
        else:
            self.selected_video = None

    def apply_wallpaper(self):
        if not self.selected_video:
            return

        missing = missing_tools()
        if missing:
            show_missing_tools_dialog(missing, self)
            return

        mon_idx = self.screen_combo.get_active()
        mon = self.monitors[mon_idx]
        scale_mode = self.scale_combo.get_active_text()
        mute = self.mute_check.get_active()

        self.config["mute"] = mute
        self.config["scale"] = scale_mode
        self.config["active"][mon["name"]] = {
            "path": self.selected_video,
            "geom": mon["geom"],
            "mute": mute,
            "scale": scale_mode,
        }
        self.save_config()

        self.launch_xwinwrap()
        self.scan_directories()

    def stop_all(self):
        subprocess.run(["pkill", "-f", "xwinwrap"], stderr=subprocess.DEVNULL)
        self.config["active"] = {}
        self.save_config()
        self.scan_directories()

    def launch_xwinwrap(self):
        missing = missing_tools()
        if missing:
            show_missing_tools_dialog(missing, self)
            return

        subprocess.run(["pkill", "-f", "xwinwrap"], stderr=subprocess.DEVNULL)
        for entry in self.config.get("active", {}).values():
            launch_entry(entry)

    def open_preferences(self, _widget):
        dialog = Gtk.Dialog(
            title="Wallpaper Directories", transient_for=self, flags=0
        )
        dialog.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
        dialog.set_default_size(420, 260)

        box = dialog.get_content_area()
        listbox = Gtk.ListBox()
        box.pack_start(listbox, True, True, 6)

        def refresh_list():
            for row in listbox.get_children():
                listbox.remove(row)
            for d in self.config["directories"]:
                row = Gtk.ListBoxRow()
                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                hbox.pack_start(Gtk.Label(label=d, xalign=0), True, True, 6)
                rm_btn = Gtk.Button(label="Remove")
                rm_btn.connect("clicked", lambda _, path=d: remove_dir(path))
                hbox.pack_end(rm_btn, False, False, 6)
                row.add(hbox)
                listbox.add(row)
            listbox.show_all()

        def remove_dir(path):
            self.config["directories"].remove(path)
            self.save_config()
            refresh_list()
            self.scan_directories()

        def add_dir(_btn):
            chooser = Gtk.FileChooserDialog(
                title="Select Video Directory",
                parent=dialog,
                action=Gtk.FileChooserAction.SELECT_FOLDER,
            )
            chooser.add_buttons(
                Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                Gtk.STOCK_OPEN, Gtk.ResponseType.OK,
            )
            if chooser.run() == Gtk.ResponseType.OK:
                folder = chooser.get_filename()
                if folder not in self.config["directories"]:
                    self.config["directories"].append(folder)
                    self.save_config()
                    refresh_list()
                    self.scan_directories()
            chooser.destroy()

        add_btn = Gtk.Button(label="Add Folder...")
        add_btn.connect("clicked", add_dir)
        box.pack_start(add_btn, False, False, 6)

        refresh_list()
        dialog.show_all()
        dialog.run()
        dialog.destroy()


def launch_entry(entry: dict):
    """Build and spawn the xwinwrap + mpv command for a saved entry."""
    xwin_cmd = ["xwinwrap", "-ov", "-ni", "-nf", "-un", "-s", "-st", "-sp", "-b"]
    if entry.get("geom"):
        xwin_cmd += ["-g", entry["geom"]]
    else:
        xwin_cmd += ["-fs"]

    mpv_cmd = [
        "mpv", "-wid", "WID",
        "--loop=inf",
        "--no-osd-bar",
        "--no-input-default-bindings",
        "--hwdec=auto",
    ]
    if entry.get("mute", True):
        mpv_cmd.append("--mute=yes")

    scale = entry.get("scale", "Zoomed Fill")
    if scale == "Zoomed Fill":
        mpv_cmd.append("--panscan=1.0")
    elif scale == "Stretch":
        mpv_cmd.append("--keepaspect=no")

    mpv_cmd.append(entry["path"])
    full_cmd = xwin_cmd + ["--"] + mpv_cmd
    subprocess.Popen(full_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def restore():
    if not CONFIG_FILE.exists():
        return
    missing = missing_tools()
    if missing:
        print(
            f"xwinwrap-gui: missing required tools in PATH: {', '.join(missing)}",
            file=sys.stderr,
        )
        return
    subprocess.run(["pkill", "-f", "xwinwrap"], stderr=subprocess.DEVNULL)
    cfg = json.loads(CONFIG_FILE.read_text())
    for entry in cfg.get("active", {}).values():
        launch_entry(entry)


if __name__ == "__main__":
    if "--restore" in sys.argv:
        restore()
    else:
        win = XwinwrapGUI()
        win.connect("destroy", Gtk.main_quit)
        win.show_all()
        Gtk.main()
