# ui.py
import math
import os
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext

import numpy as np

import backend

VERSION = "v0.5.1"

BG, PANEL, FIELD, RAISED, HOVER = "#15181E", "#1D2129", "#12151A", "#2C323D", "#3A4250"
TEXT, SOFT, FAINT, EDGE = "#ECEFF4", "#C3CAD6", "#9AA3B2", "#5B6576"
ACCENT, ACCENT_HOVER, GOOD = "#F5892B", "#FFA95C", "#7FD6A0"
LANES = ("#E5484D", "#F2C94C", "#4C8DF6", "#3FB96B")
STRINGS = ("#E5484D", "#F2C94C", "#4C8DF6", "#F08A3C", "#3FB96B", "#A97BE8")

selected_rs_paths = []
left_out_songs = []             # (song, why) for songs never started in this run
browse_display_text = ""


# --- Drawing -----------------------------------------------------------------

def px(n):
    return round(n * ZOOM)


def _rgb(colour):
    return np.array([int(colour[i:i + 2], 16) for i in (1, 3, 5)], float)


def rounded(width, height, radius, fill, behind, border=None):
    """A smooth rounded box as a picture; Tk cannot draw one itself."""
    y, x = np.mgrid[0:height, 0:width] + 0.5
    dx = np.abs(x - width / 2) - width / 2 + radius
    dy = np.abs(y - height / 2) - height / 2 + radius
    edge = np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(
        np.maximum(dx, dy), 0) - radius
    inside = np.clip(0.5 - edge, 0, 1)[..., None]
    pixels = np.broadcast_to(_rgb(fill), (height, width, 3))
    if border:
        core = np.clip(0.5 - edge - max(1, ZOOM), 0, 1)[..., None]
        pixels = pixels * core + _rgb(border) * (1 - core)
    pixels = pixels * inside + _rgb(behind) * (1 - inside)
    return tk.PhotoImage(master=root, format="ppm", data=b"P6 %d %d 255\n" % (width, height)
                         + pixels.round().astype("uint8").tobytes())


def _tick(image, colour):
    """Draw a tick on a tickbox picture."""
    size = image.width()
    points = [(0.24, 0.52), (0.42, 0.70), (0.76, 0.32)]
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        for step in range(size * 2):
            k = step / (size * 2)
            x, y = (ax + (bx - ax) * k) * size, (ay + (by - ay) * k) * size
            w = max(2, round(size * 0.13))
            image.put(colour, to=(round(x - w / 2), round(y - w / 2),
                                  round(x - w / 2) + w, round(y - w / 2) + w))
    return image


class Panel(tk.Frame):
    """A rounded box; put things in ``.inside``."""

    def __init__(self, parent, padx=24, pady=24):
        super().__init__(parent, bg=BG)
        self._back = tk.Label(self, bg=BG, bd=0)
        self._back.place(x=0, y=0, relwidth=1, relheight=1)
        self.inside = tk.Frame(self, bg=PANEL)
        self.inside.pack(fill="both", expand=True, padx=px(padx), pady=px(pady))
        self._size = None
        self.bind("<Configure>", self._draw)

    def _draw(self, event):
        if event.width > 2 and (event.width, event.height) != self._size:
            self._size = event.width, event.height
            self._picture = rounded(event.width, event.height, px(10), PANEL, BG)
            self._back.config(image=self._picture)


class Button(tk.Button):
    def __init__(self, parent, text, command, main=False, height=44, pad=16, size=15):
        behind = parent["bg"]
        font = font_of(size, True)
        width = font.measure(text) + 2 * px(pad)
        fill, over, ink = (ACCENT, ACCENT_HOVER, BG) if main else (RAISED, HOVER, TEXT)
        self._plain = rounded(width, px(height), px(8 if main else 6), fill, behind)
        self._over = rounded(width, px(height), px(8 if main else 6), over, behind)
        super().__init__(parent, text=text, command=command, image=self._plain,
                         compound="center", font=font, fg=ink, activeforeground=ink,
                         bg=behind, activebackground=behind, bd=0, relief="flat",
                         highlightthickness=px(2), highlightbackground=behind,
                         highlightcolor=TEXT, padx=0, pady=0, cursor="hand2",
                         disabledforeground=FAINT)
        self.bind("<Enter>", lambda _e: self.config(image=self._over))
        self.bind("<Leave>", lambda _e: self.config(image=self._plain))
        self.bind("<Return>", lambda _e: self.invoke())


class Link(tk.Button):
    def __init__(self, parent, text, command):
        font = font_of(15, True).copy()
        font.configure(underline=True)
        self._font = font
        super().__init__(parent, text=text, command=command, font=font, fg=ACCENT,
                         activeforeground=ACCENT_HOVER, bg=parent["bg"],
                         activebackground=parent["bg"], bd=0, relief="flat", padx=0,
                         pady=0, cursor="hand2", highlightthickness=px(2),
                         highlightbackground=parent["bg"], highlightcolor=TEXT)
        self.bind("<Return>", lambda _e: self.invoke())


def font_of(size, bold=False):
    key = size, bold
    if key not in _FONTS:
        _FONTS[key] = tkfont.Font(root=root, family="Segoe UI Semibold" if bold else "Segoe UI",
                                  size=-px(size))
    return _FONTS[key]


_FONTS = {}


def words(parent, text="", size=15, bold=False, colour=TEXT, **more):
    return tk.Label(parent, text=text, font=font_of(size, bold), fg=colour,
                    bg=parent["bg"], bd=0, padx=0, pady=0, **more)


class Field(tk.Frame):
    """A text box with room around the text."""

    def __init__(self, parent, text="", width=20, pady=9):
        super().__init__(parent, bg=FIELD, highlightthickness=max(1, px(1)),
                         highlightbackground=EDGE, highlightcolor=EDGE)
        self.entry = tk.Entry(self, font=font_of(15), bg=FIELD, fg=TEXT, width=width,
                              insertbackground=TEXT, bd=0, relief="flat", highlightthickness=0,
                              selectbackground=ACCENT, selectforeground=BG)
        self.entry.pack(fill="x", expand=True, padx=px(10), pady=px(pady))
        self.entry.bind("<FocusIn>", lambda _e: self.config(highlightbackground=ACCENT))
        self.entry.bind("<FocusOut>", lambda _e: self.config(highlightbackground=EDGE))
        self.get, self.insert, self.delete = self.entry.get, self.entry.insert, self.entry.delete
        self.insert(0, text)
        setup_dropzone(self.entry)


def tickbox(parent, text, on):
    variable = tk.BooleanVar(root, value=on)
    tk.Checkbutton(parent, text="  " + text, variable=variable, image=BOX_OFF,
                   selectimage=BOX_ON, indicatoron=False, compound="left", anchor="w",
                   font=font_of(15), fg=TEXT, activeforeground=TEXT, bg=parent["bg"],
                   activebackground=parent["bg"], selectcolor=parent["bg"], bd=0,
                   relief="flat", offrelief="flat", overrelief="flat", padx=0, pady=px(4),
                   highlightthickness=px(1), highlightbackground=parent["bg"],
                   highlightcolor=ACCENT, cursor="hand2").pack(anchor="w", fill="x")
    return variable


def only_one(boxes):
    """Ticking one of these boxes unticks the others; none need be ticked."""
    def ticked(chosen):
        if chosen.get():
            for box in boxes:
                if box is not chosen:
                    box.set(False)
    for box in boxes:
        box.trace_add("write", lambda *_about, chosen=box: ticked(chosen))


def already_made():
    """What to do with a song that is there already, as backend.py calls it."""
    return ("replace" if replace_var.get() else "keep" if keep_both_var.get()
            else "archive" if archive_var.get() else "skip")


def setup_dropzone(entry_widget):
    def on_paste(event):
        try:
            text = root.clipboard_get().strip('"').strip("'")
            entry_widget.delete(0, tk.END)
            entry_widget.insert(0, text)
        except Exception:
            pass
        return "break"
    entry_widget.bind("<Control-v>", on_paste)


def resource(*parts):
    for base in (getattr(sys, "_MEIPASS", None), Path(__file__).resolve().parent):
        if base and Path(base, *parts).exists():
            return str(Path(base, *parts))
    return None


# --- Progress ----------------------------------------------------------------

def _pace_file():
    return Path.home() / "Documents" / "SongMerge" / "song-time.txt"


def read_pace():
    """Seconds one song took on average last time, or None."""
    try:
        pace = float(_pace_file().read_text(encoding="ascii"))
        return pace if 1 < pace < 7200 else None
    except (OSError, ValueError):
        return None


def time_words(seconds):
    if seconds < 50:
        return "Less than a minute left"
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"About {minutes} min left"
    hours, minutes = divmod(minutes, 60)
    return f"About {hours} h {minutes} min left" if minutes else f"About {hours} h left"


class Progress:
    """How far through every song, and how long is left.

    The steps inside one song are few, so the time songs usually take fills in
    between them.
    """

    def __init__(self):
        self.total, self.done, self.part, self.skipped = 0, 0, 0.0, 0
        self.song_start = self.first = None
        self.pace = read_pace()

    def begin(self, number, total):
        now = time.monotonic()
        self.first = self.first or now
        self.total, self.done, self.part, self.song_start = total, number - 1, 0.0, now

    def finished(self, skipped=False):
        self.done += 1
        self.part = 0.0
        if skipped:         # takes no time, so it says nothing about the rest
            self.skipped += 1
        else:
            self.pace = (time.monotonic() - self.first) / (self.done - self.skipped)
        self.song_start = time.monotonic()

    def now(self):
        """(share of the whole job, seconds left or None)"""
        if not self.total:
            return 0.0, None
        if self.done >= self.total:
            return 1.0, 0
        spent = time.monotonic() - self.song_start
        part = self.part
        if self.pace:
            part = max(part, min(0.95, spent / self.pace))
        share = (self.done + part) / self.total
        if not self.pace:
            return share, None
        rest = max(self.pace - spent, self.pace * 0.05)
        return share, rest + self.pace * (self.total - self.done - 1)


progress = Progress()
running = False
stop_wanted = threading.Event()


def draw_highway(share):
    highway.delete("all")
    width, height = highway.winfo_width(), highway.winfo_height()
    end = round(width * share)
    gap = px(4)
    lane = (height - px(16) - 3 * gap) / 4
    for number, colour in enumerate(LANES):
        top = px(8) + number * (lane + gap)
        if end > 0:
            highway.create_rectangle(0, round(top), end, round(top + lane), fill=colour, outline="")
    if 0 < share < 1:
        highway.create_rectangle(end, 0, end + px(4), height, fill=TEXT, outline="")


def tick_clock():
    if running:
        share, left = progress.now()
        draw_highway(share)
        time_label.config(text="Working out the time left" if left is None else time_words(left))
        root.after(500, tick_clock)


def log_message(msg):
    log_box.config(state=tk.NORMAL)
    log_box.insert(tk.END, msg + "\n")
    log_box.see(tk.END)
    log_box.config(state=tk.DISABLED)


def add_finished(name, outcome, reason=""):
    """One line in the list of finished songs."""
    colour = {"Done": GOOD, "Not made": LANES[0], "Skipped": FAINT}.get(outcome, ACCENT)
    finished_list.config(state=tk.NORMAL)
    finished_list.tag_configure(colour, foreground=colour)
    finished_list.insert(tk.END, name, "song", "\t" + outcome + "\n", colour)
    if reason:
        finished_list.insert(tk.END, reason.strip().splitlines()[0].rstrip(":") + "\n", "why")
    finished_list.see(tk.END)
    finished_list.config(state=tk.DISABLED)


def list_skipped():
    """The songs that were never started, and why, under the finished ones."""
    if not left_out_songs:
        return
    finished_list.config(state=tk.NORMAL)
    for name, reason in left_out_songs:
        finished_list.insert(tk.END, short(name, 70), "song", "\tSkipped\n", FAINT)
        finished_list.insert(tk.END, reason.strip().splitlines()[0] + "\n", "why")
    finished_list.tag_configure(FAINT, foreground=FAINT)
    finished_list.config(state=tk.DISABLED)


def count_words():
    total, done = progress.total, progress.done
    if not total:
        return ""
    return f"{done} done, {total - done} to go"


def _optional_milliseconds(entry, label, default=None):
    value = entry.get().strip()
    if not value:
        return default
    error = f"{label} must be a number of milliseconds."
    try:
        number = float(value)
    except ValueError as exc:
        raise ValueError(error) from exc
    if not math.isfinite(number):
        raise ValueError(error)
    return number

def start_conversion():
    visible_rs_path = rs_entry.get().strip().strip('"').strip("'")
    rs_paths = (list(selected_rs_paths)
                if selected_rs_paths and visible_rs_path == browse_display_text
                else [visible_rs_path] if visible_rs_path else [])
    ch_path = ch_entry.get().strip('"').strip("'")
    out_path = out_entry.get().strip('"').strip("'")

    if not rs_paths and not ch_path:
        messagebox.showerror("SongMerge", "Please choose your songs first.")
        return
    missing = [path for path in rs_paths if not os.path.exists(path)]
    if missing:
        messagebox.showerror("SongMerge", "This song or folder was not found:\n" + "\n".join(missing))
        return
    if ch_path and not os.path.exists(ch_path):
        messagebox.showerror("SongMerge", "This Clone Hero, Rock Band or Guitar Hero song or folder "
                             "was not found:\n" + ch_path)
        return
    if os.path.isfile(ch_path):
        ch_path = ch_song(ch_path)
        if not ch_path:
            return

    if not out_path:
        out_path = os.path.join(os.path.expanduser("~"), "Documents", "SongMerge", "Output")

    try:
        manual_offset_ms = _optional_milliseconds(
            offset_entry, "Move drums", default=None
        )
        nudge_ms = _optional_milliseconds(nudge_entry, "Fine nudge", default=0.0)
    except ValueError as exc:
        messagebox.showerror("SongMerge", str(exc))
        return

    alone = [] if ch_path else [backend.needs_other_side(path) for path in rs_paths if os.path.isfile(path)]
    if alone and len(alone) == len(rs_paths) and all(alone):
        messagebox.showerror("SongMerge", alone[0])
        return

    if not (rs_paths and ch_path) and not agree_to_one_side(rs_paths or [ch_path], bool(rs_paths)):
        return

    config = {
        "rs_paths": rs_paths,
        "ch_path": ch_path,
        "out_path": out_path,
        "normalize_audio": normalize_audio_var.get(),
        "include_vocals": include_vocals_var.get(),
        "advanced_hihats": advanced_hihats_var.get(),
        "crash_correction": crash_correction_var.get(),
        "flams": flams_var.get(),
        "already_made": already_made(),
        "manual_offset_ms": manual_offset_ms,
        "nudge_ms": nudge_ms,
        "match_resolver": resolve_match_dialog,
        "song_done": lambda *about: root.after(0, song_finished, *about),
        "left_out": left_out_songs.extend,
        "stop": stop_wanted,
    }

    global progress, running
    progress, running = Progress(), True
    stop_wanted.clear()
    left_out_songs.clear()
    for box in (finished_list, log_box):
        box.config(state=tk.NORMAL)
        box.delete("1.0", tk.END)
        box.config(state=tk.DISABLED)
    song_label.config(text="Finding matching songs", fg=TEXT)
    place_label.config(text="Getting ready")
    time_note.config(text="")
    step_label.config(text="", fg=SOFT)
    count_label.config(text="")
    stop_button.pack_forget()
    back_button.pack_forget()
    show_details(False)
    show(working)
    root.update_idletasks()
    tick_clock()

    def progress_callback(ratio, status_text):
        root.after(0, song_progress, ratio, status_text or "")

    def log_callback(msg):
        root.after(0, log_message, msg)

    def on_complete(success, message):
        root.after(0, all_finished, success, message)

    threading.Thread(
        target=backend.run_conversion,
        args=(config, progress_callback, log_callback, on_complete),
        daemon=True
    ).start()


def song_progress(ratio, text):
    """The backend says "Song 2/5: what it is doing"."""
    found = re.match(r"Song (\d+)/(\d+): (.*)", text, re.S)
    if not found or ratio is None:
        return
    number, total, doing = int(found[1]), int(found[2]), found[3]
    if number != progress.done + 1 or total != progress.total or progress.song_start is None:
        if number > progress.done:
            progress.begin(number, total)
            time_note.config(text=f"for all {total} songs" if total > 1 else "")
            if total > 1 and not stop_wanted.is_set():
                stop_button.pack(side="right")
    progress.part = max(0.0, ratio * total - (number - 1))
    place_label.config(text=f"Song {number} of {total}")
    name, _, rest = doing.partition("\n")
    song_label.config(text=short(name))
    step_label.config(text=rest[:1].upper() + rest[1:])
    count_label.config(text=count_words())


def short(text, room=46):
    return text if len(text) <= room else text[:room - 1].rstrip() + "\u2026"


def song_finished(name, outcome, reason):
    progress.finished(outcome == "Skipped")
    add_finished(short(name, 70), outcome, reason)
    count_label.config(text=count_words())


def all_finished(success, message):
    global running
    running = False
    log_message(message)
    listed = finished_list.get("1.0", tk.END)
    skipped = listed.count("\tSkipped\n")
    made = progress.done - skipped - listed.count("\tNot made\n")
    song_label.config(text=f"{made or 'No'} song{'' if made == 1 else 's'} made")
    draw_highway(min(1.0, progress.done / progress.total) if progress.total else 0.0)
    if success:
        try:
            _pace_file().parent.mkdir(parents=True, exist_ok=True)
            _pace_file().write_text(f"{progress.pace:.1f}", encoding="ascii")
        except (OSError, TypeError):
            pass
    if not progress.total:
        show_details(True)
    stopped = stop_wanted.is_set() and progress.done < progress.total
    place_label.config(text="Stopped" if stopped else "Finished")
    time_label.config(text="")
    time_note.config(text="")
    unmatched = sum("matching" in reason for _name, reason in left_out_songs)
    unusable = len(left_out_songs) - unmatched
    why = [f"{count} {words_for}" for count, words_for in (
        (skipped, "already made"), (unmatched, "with no match"), (unusable, "could not be used")) if count]
    total = skipped + len(left_out_songs)
    step_label.config(text=f"{total} song{'' if total == 1 else 's'} skipped: " + ", ".join(why)
                      + ". Listed below." if why else "", fg=ACCENT if why else SOFT)
    list_skipped()
    stop_button.pack_forget()
    back_button.pack(side="right")
    back_button.focus_set()


def stop_after_song():
    stop_wanted.set()
    stop_button.pack_forget()
    count_label.config(text="Stopping after this song")


def resolve_match_dialog(kind, metadata, candidates):
    """Ask the UI thread to resolve an ambiguous metadata match."""
    completed = threading.Event()
    choice = {"path": None}

    def show_dialog():
        dialog = tk.Toplevel(root, bg=BG)
        dialog.title("Choose the matching song")
        dialog.transient(root)
        words(dialog, f"Which {kind} is this?", 21, True).pack(anchor="w", padx=px(24), pady=(px(20), 0))
        words(dialog, f"{metadata.get('artist', '')} \u2014 {metadata.get('title', '')}", 16,
              colour=SOFT).pack(anchor="w", padx=px(24), pady=(px(4), px(12)))
        listing = tk.Listbox(
            dialog, width=90, height=min(12, max(4, len(candidates))), font=font_of(14),
            bg=FIELD, fg=TEXT, selectbackground=ACCENT, selectforeground=BG, bd=0,
            highlightthickness=1, highlightbackground=EDGE, highlightcolor=ACCENT,
            activestyle="none")
        listing.pack(padx=px(24), fill="both", expand=True)
        for item in candidates:
            listing.insert(tk.END, f"  {item.get('artist', '')} \u2014 {item.get('title', '')}   "
                                   f"({item.get('score', 0):.0%} name match)   {item['path']}")
        if candidates:
            listing.selection_set(0)
        words(dialog, "The percentage is only how close the names are, not how well the timing fits.",
              14, colour=FAINT).pack(anchor="w", padx=px(24), pady=(px(8), 0))
        buttons = tk.Frame(dialog, bg=BG)
        buttons.pack(fill="x", padx=px(24), pady=px(18))

        def finish(selected=None):
            if selected is not None:
                choice["path"] = selected
            dialog.grab_release()
            dialog.destroy()
            completed.set()

        def accept():
            selection = listing.curselection()
            if selection:
                finish(candidates[selection[0]]["path"])

        Button(buttons, "Use this one", accept, main=True).pack(side="right")
        Button(buttons, "Skip this song", finish).pack(side="right", padx=px(10))
        listing.bind("<Double-Button-1>", lambda _e: accept())
        dialog.protocol("WM_DELETE_WINDOW", finish)
        dialog.grab_set()
        listing.focus_set()
        dialog.wait_window()

    root.after(0, show_dialog)
    completed.wait()
    return choice["path"]


def browse_rs_files():
    global selected_rs_paths, browse_display_text
    paths = filedialog.askopenfilenames(
        title="Choose Rocksmith, Guitar Pro, MIDI or sheet music files",
        filetypes=[("Songs", "*.psarc *.gp *.gp3 *.gp4 *.gp5 *.gpx *.mid *.midi *.musicxml *.mxl *.xml "
                             "*.feedpak *.sloppak"),
                   ("Rocksmith", "*.psarc"), ("Guitar Pro", "*.gp *.gp3 *.gp4 *.gp5 *.gpx"),
                   ("MIDI", "*.mid *.midi"), ("Sheet music", "*.musicxml *.mxl *.xml"),
                   ("feedBack songs", "*.feedpak *.sloppak"), ("All files", "*.*")],
    )
    if not paths:
        return
    selected_rs_paths = list(paths)
    if len(paths) == 1:
        browse_display_text = paths[0]
    else:
        browse_display_text = f"{len(paths)} songs chosen"
    rs_entry.delete(0, tk.END)
    rs_entry.insert(0, browse_display_text)


def browse_rs_folder():
    global selected_rs_paths, browse_display_text
    path = filedialog.askdirectory(title="Choose the folder with your Rocksmith, Guitar Pro or MIDI songs")
    if not path:
        return
    selected_rs_paths = [path]
    browse_display_text = path
    rs_entry.delete(0, tk.END)
    rs_entry.insert(0, path)


def ch_song(path):
    """The song a chosen file belongs to; says so if it is not one."""
    song = backend.song_from_file(path)
    if not song:
        messagebox.showerror("SongMerge", "SongMerge cannot use this file:\n" + path + "\n\n"
                             "For Clone Hero, choose the notes.mid or notes.chart file in the song's "
                             "folder. If the song is in a zip file, unzip it first.")
    return song


def browse_ch_song():
    path = filedialog.askopenfilename(
        title="Choose a Clone Hero, Rock Band or Guitar Hero song",
        filetypes=[("All files", "*.*"), ("Clone Hero songs", "notes.mid notes.chart")])
    song = path and ch_song(os.path.normpath(path))
    if song:
        ch_entry.delete(0, tk.END)
        ch_entry.insert(0, song)


def agree_to_one_side(paths, rocksmith):
    """Say what one side alone will give; True to go ahead."""
    one = len(paths) == 1 and (os.path.isfile(paths[0]) or not rocksmith and any(
        os.path.isfile(os.path.join(paths[0], name)) for name in ("notes.mid", "notes.chart")))
    title = "Only one song file is selected" if one else "Songs are only selected on one side"
    told = ("SongMerge will try to make a feedBack song from this file on its own. It will only "
            "have the parts that are in this file." if one else
            "SongMerge will try to make a feedBack song from each one on its own. They will only "
            "have the parts that are in their own files. A big folder can take a long time.")
    answer = []
    dialog = tk.Toplevel(root, bg=BG)
    dialog.withdraw()
    dialog.title("SongMerge")
    dialog.transient(root)
    dialog.resizable(False, False)
    words(dialog, title, 21, True).pack(anchor="w", padx=px(28), pady=(px(24), px(10)))
    words(dialog, told, 16, colour=SOFT, wraplength=px(460), justify="left").pack(anchor="w", padx=px(28))
    buttons = tk.Frame(dialog, bg=BG)
    buttons.pack(fill="x", padx=px(28), pady=px(24))

    def go():
        answer.append(True)
        dialog.destroy()

    yes = Button(buttons, "Make song" if one else "Make songs", go, main=True)
    yes.pack(side="right")
    Button(buttons, "Cancel", dialog.destroy).pack(side="right", padx=px(10))
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    dialog.update_idletasks()
    dialog.geometry(f"+{root.winfo_rootx() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2}"
                    f"+{root.winfo_rooty() + (root.winfo_height() - dialog.winfo_reqheight()) // 3}")
    dialog.deiconify()
    dialog.grab_set()
    yes.focus_set()
    dialog.wait_window()
    return bool(answer)


def browse_folder_into(entry):
    path = filedialog.askdirectory()
    if path:
        entry.delete(0, tk.END)
        entry.insert(0, path)


def show_manual():
    """The user guide, in a window of its own."""
    path = resource("USER_GUIDE.md")
    page = tk.Toplevel(root, bg=BG)
    page.title("SongMerge user manual")
    page.geometry(f"{px(760)}x{px(680)}")
    page.iconphoto(False, *ICONS)
    text = scrolledtext.ScrolledText(page, wrap="word", font=font_of(15), bg=BG, fg=SOFT,
                                     bd=0, padx=px(28), pady=px(20), spacing3=px(6))
    text.pack(fill="both", expand=True)
    for level, size in ((1, 26), (2, 20), (3, 17)):
        text.tag_configure(f"h{level}", font=font_of(size, True), foreground=TEXT, spacing1=px(14))
    text.tag_configure("bold", font=font_of(15, True), foreground=TEXT)
    text.tag_configure("item", lmargin1=px(14), lmargin2=px(30))
    lines = Path(path).read_text(encoding="utf-8").splitlines() if path else ["The manual is missing."]
    for line in lines:
        heading = re.match(r"(#{1,3}) (.*)", line)
        if heading:
            text.insert(tk.END, heading[2] + "\n", f"h{len(heading[1])}")
            continue
        listed = ("item",) if re.match(r"\s*([-*]|\d+\.) ", line) else ()
        line = re.sub(r"^(\s*)[-*] ", "\\1\u2022 ", line)
        line = re.sub(r"\[([^\]]+)\]\((https?[^)]+)\)", r"\1 (\2)", line).replace("`", "")
        for number, piece in enumerate(line.split("**")):
            text.insert(tk.END, piece, listed + (("bold",) if number % 2 else ()))
        text.insert(tk.END, "\n")
    text.config(state=tk.DISABLED)


def show(view):
    for other in (ready, working):
        if other is not view:
            other.pack_forget()
    view.pack(fill="both", expand=True, padx=px(32), pady=(0, px(26)))


def show_details(on):
    (finished_list if on else log_frame).pack_forget()
    (log_frame if on else finished_list).pack(fill="both", expand=True, pady=(px(6), px(6)))
    list_title.config(text="Details" if on else "Finished songs")
    details_link.config(text="Show finished songs" if on else "Show details",
                        command=lambda: show_details(not on))


def toggle_timing():
    if timing_row.winfo_manager():
        timing_row.pack_forget()
    else:
        timing_row.pack(fill="x", padx=px(4), pady=(px(16), 0))


# --- Window ------------------------------------------------------------------

try:                            # sharp text on scaled-up screens
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ShadoWare.SongMerge")
except Exception:
    pass

root = tk.Tk()
root.withdraw()
ZOOM = min(root.winfo_fpixels("1i") / 96, (root.winfo_screenheight() - 90) / 720)
root.title(f"SongMerge {VERSION}")
root.configure(bg=BG)
root.resizable(False, False)
ICONS = [tk.PhotoImage(master=root, file=resource("assets", f"logo-{size}.png"))
         for size in (256, 64, 48, 32, 24, 16)]
root.iconphoto(True, *ICONS)
BOX_OFF = rounded(px(18), px(18), px(4), FIELD, PANEL, border=EDGE)
BOX_ON = _tick(rounded(px(18), px(18), px(4), ACCENT, PANEL), BG)

header = tk.Frame(root, bg=BG)
header.pack(fill="x", padx=px(32), pady=(px(20), px(18)))
logo_size = min((38, 48, 57, 76, 95), key=lambda size: abs(size - px(40)))
LOGO = tk.PhotoImage(master=root, file=resource("assets", f"logo-{logo_size}.png"))
tk.Label(header, image=LOGO, bg=BG, bd=0).pack(side="left", padx=(0, px(12)))
words(header, "SongMerge", 28, True).pack(side="left")
Link(header, "User manual", show_manual).pack(side="right")
words(header, f"ShadoWare  {VERSION}", colour=FAINT).pack(side="right", padx=px(18))

# Ready: choose songs and options.
ready = tk.Frame(root, bg=BG)
sources = tk.Frame(ready, bg=BG)
sources.pack(fill="x")
sources.columnconfigure((0, 2), weight=1, uniform="source")
rs_panel, ch_panel = Panel(sources), Panel(sources)
rs_panel.grid(row=0, column=0, sticky="nsew")
ch_panel.grid(row=0, column=2, sticky="nsew")
plus = tk.Canvas(sources, width=px(44), height=px(44), bg=BG, highlightthickness=0)
plus.create_line(px(22), px(11), px(22), px(33), fill=ACCENT, width=px(5), capstyle="round")
plus.create_line(px(11), px(22), px(33), px(22), fill=ACCENT, width=px(5), capstyle="round")
plus.grid(row=0, column=1)


def source(panel, title, buttons):
    art = tk.Canvas(panel.inside, width=px(120), height=px(40), bg=PANEL, highlightthickness=0)
    art.pack(anchor="w")
    words(panel.inside, title, 21, True).pack(anchor="w", pady=(px(10), px(10)))
    entry = Field(panel.inside)
    entry.pack(fill="x")
    row = tk.Frame(panel.inside, bg=PANEL)
    row.pack(anchor="w", pady=(px(12), 0))
    for text, command in buttons:
        Button(row, text, command).pack(side="left", padx=(0, px(8)))
    return art, entry


strings, rs_entry = source(rs_panel, "Rocksmith, Guitar Pro or MIDI",
                           [("Choose songs", lambda: browse_rs_files()),
                            ("Choose folder", lambda: browse_rs_folder())])
for number, colour in enumerate(STRINGS):
    strings.create_line(px(2), px(5 + 6 * number), px(118), px(5 + 6 * number), fill=colour, width=px(3))
notes, ch_entry = source(ch_panel, "Clone Hero, Rock Band or Guitar Hero",
                         [("Choose song", lambda: browse_ch_song()),
                          ("Choose folder", lambda: browse_folder_into(ch_entry))])
for number, colour in enumerate(LANES):
    left, top = px(30 * number), px(4 if number % 2 == 0 else 18)
    notes.create_rectangle(left, top, left + px(24), top + px(12), fill=colour, outline="")
notes.create_rectangle(0, px(34), px(114), px(39), fill="#F08A3C", outline="")

out_panel = Panel(ready, pady=14)
out_panel.pack(fill="x", pady=(px(20), px(20)))
words(out_panel.inside, "Save finished songs to", bold=True).pack(side="left")
Button(out_panel.inside, "Change", lambda: browse_folder_into(out_entry)).pack(side="right")
out_entry = Field(out_panel.inside, os.path.join(os.path.expanduser("~"), "Documents", "SongMerge", "Output"))
out_entry.pack(side="left", fill="x", expand=True, padx=px(14))

options = tk.Frame(ready, bg=BG)
options.pack(fill="x")
options.columnconfigure((0, 1, 2), weight=1, uniform="option")
option_panels = [Panel(options, padx=20, pady=14) for _ in range(3)]
for number, panel in enumerate(option_panels):
    panel.grid(row=0, column=number, sticky="nsew", padx=((0, px(10)), px(5), (px(10), 0))[number])
song_column, file_column, drum_column = (panel.inside for panel in option_panels)
words(song_column, "Songs", 16, True).pack(anchor="w", pady=(0, px(4)))
normalize_audio_var = tickbox(song_column, "Loudness normalisation", True)
include_vocals_var = tickbox(song_column, "Vocal sheet music", True)
words(file_column, "Duplicate songs", 16, True).pack(anchor="w", pady=(0, px(4)))
replace_var = tickbox(file_column, "Replace duplicates", False)
keep_both_var = tickbox(file_column, "Keep both versions", False)
archive_var = tickbox(file_column, "Archive duplicates", False)
only_one((replace_var, keep_both_var, archive_var))
# Extras from the animated drummer, still being tried out.
drum_title = tk.Frame(drum_column, bg=PANEL)
drum_title.pack(anchor="w", pady=(0, px(4)))
words(drum_title, "Pro Drums", 16, True).pack(side="left")
beta_size = font_of(12, True).measure("BETA") + px(16), px(20)
BETA = rounded(*beta_size, px(4), ACCENT, PANEL)
tk.Label(drum_title, text="BETA", image=BETA, compound="center", font=font_of(12, True),
         fg=BG, bg=PANEL, bd=0).pack(side="left", padx=px(8))
advanced_hihats_var = tickbox(drum_column, "Open hi-hat detection", False)
crash_correction_var = tickbox(drum_column, "Crash correction", False)
flams_var = tickbox(drum_column, "Flams", False)

timing_row = tk.Frame(ready, bg=BG)
words(timing_row, "Move drums (ms)", colour=SOFT).pack(side="left")
offset_entry = Field(timing_row, width=7, pady=5)
offset_entry.pack(side="left", padx=px(8))
words(timing_row, "empty = automatic", 14, colour=FAINT).pack(side="left", padx=(0, px(28)))
words(timing_row, "Fine nudge (ms)", colour=SOFT).pack(side="left")
nudge_entry = Field(timing_row, "0", width=7, pady=5)
nudge_entry.pack(side="left", padx=px(8))
words(timing_row, "higher = later", 14, colour=FAINT).pack(side="left")

ready_foot = tk.Frame(ready, bg=BG)
ready_foot.pack(side="bottom", fill="x")
Link(ready_foot, "Adjust timing by hand", toggle_timing).pack(side="left")
merge_button = Button(ready_foot, "Merge songs", start_conversion, main=True, height=54, pad=44, size=18)
merge_button.pack(side="right")

# Working: how far, how long, what is finished.
working = tk.Frame(root, bg=BG)
now_panel = Panel(working, padx=28, pady=24)
now_panel.pack(fill="x")
top_line = tk.Frame(now_panel.inside, bg=PANEL)
top_line.pack(fill="x")
right_side = tk.Frame(top_line, bg=PANEL)
right_side.pack(side="right", anchor="s")
time_label = words(right_side, "", 24, True)
time_label.pack(anchor="e")
time_note = words(right_side, "", colour=SOFT)
time_note.pack(anchor="e")
left_side = tk.Frame(top_line, bg=PANEL)
left_side.pack(side="left", anchor="s")
place_label = words(left_side, "", 16, colour=SOFT)
place_label.pack(anchor="w")
song_label = words(left_side, "", 24, True)
song_label.pack(anchor="w")
highway = tk.Canvas(now_panel.inside, height=px(84), width=10, bg=FIELD, highlightthickness=0)
highway.pack(fill="x", pady=px(16))
step_label = words(now_panel.inside, "", colour=SOFT)
step_label.pack(anchor="w")

work_foot = tk.Frame(working, bg=BG)
work_foot.pack(side="bottom", fill="x")
work_foot.configure(height=px(58))
work_foot.pack_propagate(False)
count_label = words(work_foot, "", colour=SOFT)
count_label.pack(side="left")
stop_button = Button(work_foot, "Stop after this song", stop_after_song, height=54, pad=28, size=17)
back_button = Button(work_foot, "Merge more songs", lambda: show(ready), main=True, height=54, pad=28, size=17)

list_panel = Panel(working, padx=28, pady=18)
list_panel.pack(fill="both", expand=True, pady=px(18))
list_title = words(list_panel.inside, "Finished songs", 17, True)
list_title.pack(anchor="w")
details_link = Link(list_panel.inside, "Show details", lambda: show_details(True))
details_link.pack(side="bottom", anchor="w")
finished_list = tk.Text(list_panel.inside, height=4, width=10, font=font_of(15), bg=PANEL, fg=TEXT, bd=0,
                        highlightthickness=0, wrap="word", state=tk.DISABLED, cursor="arrow",
                        tabs=(px(855), "right"), spacing1=px(7), spacing3=px(3))
finished_list.tag_configure("song", font=font_of(15, True))
finished_list.tag_configure("why", foreground=FAINT, font=font_of(14), spacing1=0)
log_frame = tk.Frame(list_panel.inside, bg=PANEL)
log_box = scrolledtext.ScrolledText(log_frame, height=4, width=10, font=font_of(13), bg=FIELD,
                                    fg=SOFT, bd=0, padx=px(10), pady=px(8), state=tk.DISABLED)
log_box.pack(fill="both", expand=True)

show_details(False)
show(ready)
width, height = px(980), px(720)
root.geometry(f"{width}x{height}+{max(0, (root.winfo_screenwidth() - width) // 2)}"
              f"+{max(0, (root.winfo_screenheight() - height) // 2 - px(20))}")
if __name__ == "__main__":
    root.deiconify()
    root.mainloop()
