# ui.py
import math
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import backend

VERSION = "v0.1.22"

selected_rs_paths = []
browse_display_text = ""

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

def update_fretboard(ratio):
    fret_canvas.delete("all")
    for y in [6, 12, 18]:
        fret_canvas.create_line(0, y, 400, y, fill="#333333", width=1)
    for x in range(50, 400, 50):
        fret_canvas.create_line(x, 0, x, 25, fill="#555555", width=2)
    fill_width = int(400 * ratio)
    if fill_width > 0:
        fret_canvas.create_rectangle(0, 0, fill_width, 25, fill="#00ffcc", stipple="gray50", outline="")

def log_message(msg):
    log_box.config(state=tk.NORMAL)
    log_box.insert(tk.END, msg + "\n")
    log_box.see(tk.END)
    log_box.config(state=tk.DISABLED)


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

    if not rs_paths:
        messagebox.showerror("Error", "Please select Rocksmith PSARC file(s) or a library folder.")
        return
    missing = [path for path in rs_paths if not os.path.exists(path)]
    if missing:
        messagebox.showerror("Error", "Rocksmith path not found:\n" + "\n".join(missing))
        return
    if not ch_path or not os.path.isdir(ch_path):
        messagebox.showerror("Error", "Please select a Clone Hero song folder or library folder.")
        return

    if not out_path:
        out_path = os.path.join(os.path.expanduser("~"), "Documents", "SongMerge", "Output")

    try:
        manual_offset_ms = _optional_milliseconds(
            offset_entry, "Manual offset", default=None
        )
        nudge_ms = _optional_milliseconds(nudge_entry, "Fine nudge", default=0.0)
    except ValueError as exc:
        messagebox.showerror("Invalid alignment value", str(exc))
        return

    config = {
        "rs_paths": rs_paths,
        "rs_path": rs_paths[0],
        "ch_path": ch_path,
        "out_path": out_path,
        "four_lane": four_lane_var.get(),
        "stems": stems_var.get(),
        "normalize_audio": normalize_audio_var.get(),
        "include_vocals": include_vocals_var.get(),
        "overwrite": overwrite_var.get(),
        "archive_previous": archive_var.get(),
        "manual_offset_ms": manual_offset_ms,
        "nudge_ms": nudge_ms,
        "batch_mode": batch_mode_var.get() or len(rs_paths) > 1,
        "match_resolver": resolve_match_dialog,
        "drum_conversion_resolver": resolve_drum_conversion_dialog,
    }

    status_label.config(text="Status: Running PSARC2FeedPak...")
    update_fretboard(0.0)

    def progress_callback(ratio, status_text):
        if ratio is not None:
            root.after(0, lambda: update_fretboard(ratio))
        if status_text:
            root.after(0, lambda: status_label.config(text=status_text))

    def log_callback(msg):
        root.after(0, lambda: log_message(msg))

    def on_complete(success, message):
        if success:
            root.after(0, lambda: status_label.config(text="Status: Done! Package compiled successfully."))
            root.after(0, lambda: update_fretboard(1.0))
            root.after(0, lambda: messagebox.showinfo("Success", message))
        else:
            root.after(0, lambda: status_label.config(text="Status: Failed"))
            root.after(0, lambda: update_fretboard(0.0))
            root.after(0, lambda: messagebox.showerror("Error", message))

    merge_button.config(state=tk.DISABLED)

    def finished(success, message):
        def update_ui():
            merge_button.config(state=tk.NORMAL)
            on_complete(success, message)
        root.after(0, update_ui)

    threading.Thread(
        target=backend.run_conversion,
        args=(config, progress_callback, log_callback, finished),
        daemon=True
    ).start()


def resolve_match_dialog(kind, metadata, candidates):
    """Ask the UI thread to resolve an ambiguous metadata match."""
    completed = threading.Event()
    choice = {"path": None}

    def show_dialog():
        dialog = tk.Toplevel(root)
        dialog.title("Choose matching song")
        dialog.transient(root)
        dialog.grab_set()
        artist = metadata.get("artist", "")
        title = metadata.get("title", "")
        tk.Label(dialog, text=f"Choose the {kind} for {artist} — {title}",
                 justify="left", wraplength=560).pack(anchor="w", padx=12, pady=10)
        tk.Label(
            dialog,
            text="Match percentages compare artist/title names only; they do not rate chart timing or audio alignment.",
            justify="left", wraplength=560, fg="#777777",
        ).pack(anchor="w", padx=12, pady=(0, 6))
        listing = tk.Listbox(dialog, width=90, height=min(12, max(4, len(candidates))))
        listing.pack(padx=12, pady=4, fill="both", expand=True)
        for item in candidates:
            label = (f"{item.get('artist', '')} — {item.get('title', '')}  "
                     f"[name match {item.get('score', 0):.0%}]\n{item['path']}")
            listing.insert(tk.END, label)
        if candidates:
            listing.selection_set(0)

        buttons = tk.Frame(dialog)
        buttons.pack(fill="x", padx=12, pady=10)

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

        tk.Button(buttons, text="Use selected", command=accept).pack(side="right", padx=4)
        tk.Button(buttons, text="Skip this song", command=lambda: finish()).pack(side="right", padx=4)
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish())
        dialog.wait_window()

    root.after(0, show_dialog)
    completed.wait()
    return choice["path"]


def resolve_drum_conversion_dialog(ch_dir, rs_path):
    """Ask before converting a five-lane chart when auto-convert is off."""
    completed = threading.Event()
    choice = {"convert": False}
    song_name = os.path.basename(ch_dir)

    def show_dialog():
        choice["convert"] = messagebox.askyesno(
            "Convert Five-Lane Drums?",
            f"{song_name} uses a five-lane drum chart.\n\n"
            "Convert it to the four-lane Pro Drums layout?\n\n"
            "Choose No to create the Rocksmith package without Clone Hero drums.",
            parent=root,
        )
        completed.set()

    root.after(0, show_dialog)
    completed.wait()
    return choice["convert"]


def browse_rs_files():
    global selected_rs_paths, browse_display_text
    paths = filedialog.askopenfilenames(
        title="Select Rocksmith PSARC file(s)",
        filetypes=[("Rocksmith PSARC", "*.psarc"), ("All files", "*.*")],
    )
    if not paths:
        return
    selected_rs_paths = list(paths)
    if len(paths) == 1:
        browse_display_text = paths[0]
    else:
        browse_display_text = f"{len(paths)} Rocksmith PSARC files selected"
    rs_entry.delete(0, tk.END)
    rs_entry.insert(0, browse_display_text)


def browse_rs_folder():
    global selected_rs_paths, browse_display_text
    path = filedialog.askdirectory(title="Select Rocksmith PSARC/library folder")
    if not path:
        return
    selected_rs_paths = [path]
    browse_display_text = path
    rs_entry.delete(0, tk.END)
    rs_entry.insert(0, path)

def browse_folder_into(entry):
    path = filedialog.askdirectory()
    if path:
        entry.delete(0, tk.END)
        entry.insert(0, path)


root = tk.Tk()
root.title(f"SongMerge {VERSION}")
root.geometry("520x825")
root.resizable(False, False)
root.configure(bg="#121212")

LABEL_FG = "#e0e0e0"
BG_COLOR = "#121212"

tk.Label(root, text="Rocksmith PSARC File(s) or Library Folder:", bg=BG_COLOR, fg=LABEL_FG).pack(anchor="w", padx=20, pady=(10, 0))
rs_entry = tk.Entry(root, width=70, bg="#222222", fg="#ffffff", insertbackground="white")
rs_entry.pack(padx=20)
setup_dropzone(rs_entry)
rs_buttons = tk.Frame(root, bg=BG_COLOR)
rs_buttons.pack(pady=2)
tk.Button(rs_buttons, text="Browse PSARC File(s)", bg="#333333", fg="#ffffff", command=browse_rs_files).pack(side=tk.LEFT, padx=3)
tk.Button(rs_buttons, text="Browse Rocksmith Folder", bg="#333333", fg="#ffffff", command=browse_rs_folder).pack(side=tk.LEFT, padx=3)

tk.Label(root, text="Clone Hero Song Folder or Library Folder:", bg=BG_COLOR, fg=LABEL_FG).pack(anchor="w", padx=20, pady=(5, 0))
ch_entry = tk.Entry(root, width=70, bg="#222222", fg="#ffffff", insertbackground="white")
ch_entry.pack(padx=20)
setup_dropzone(ch_entry)
tk.Button(root, text="Browse Folder", bg="#333333", fg="#ffffff", command=lambda: browse_folder_into(ch_entry)).pack(padx=20, pady=2)

batch_mode_var = tk.BooleanVar(value=False)
batch_mode_chk = tk.Checkbutton(root, text="Process matching songs sequentially", variable=batch_mode_var, bg=BG_COLOR, fg=LABEL_FG, selectcolor="#222222", activebackground=BG_COLOR, activeforeground=LABEL_FG)
batch_mode_chk.pack(anchor="w", padx=20, pady=(6, 0))

tk.Label(root, text="Output Destination Folder:", bg=BG_COLOR, fg=LABEL_FG).pack(anchor="w", padx=20, pady=(5, 0))
out_entry = tk.Entry(root, width=50, bg="#222222", fg="#ffffff", insertbackground="white")
out_entry.pack(padx=20)
out_entry.insert(0, os.path.join(os.path.expanduser("~"), "Documents", "SongMerge", "Output"))
setup_dropzone(out_entry)
tk.Button(root, text="Browse", bg="#333333", fg="#ffffff", command=lambda: browse_folder_into(out_entry)).pack(padx=20, pady=2)

alignment_frame = tk.Frame(root, bg=BG_COLOR)
alignment_frame.pack(anchor="w", padx=20, pady=(5, 0))
tk.Label(
    alignment_frame,
    text="Manual offset ms (blank = auto; positive = later; used for all batch songs):",
    bg=BG_COLOR, fg=LABEL_FG,
).grid(row=0, column=0, columnspan=2, sticky="w")
offset_entry = tk.Entry(alignment_frame, width=12, bg="#222222", fg="#ffffff", insertbackground="white")
offset_entry.grid(row=1, column=0, sticky="w", padx=(0, 16))
tk.Label(alignment_frame, text="Fine nudge ms (positive = later):", bg=BG_COLOR, fg=LABEL_FG).grid(row=1, column=1, sticky="w")
nudge_entry = tk.Entry(alignment_frame, width=12, bg="#222222", fg="#ffffff", insertbackground="white")
nudge_entry.insert(0, "0")
nudge_entry.grid(row=1, column=2, sticky="w", padx=(6, 0))

four_lane_var = tk.BooleanVar(value=True)
four_lane_chk = tk.Checkbutton(root, text="Convert 5-Lane Drums to 4-Lane", variable=four_lane_var, bg=BG_COLOR, fg=LABEL_FG, selectcolor="#222222", activebackground=BG_COLOR, activeforeground=LABEL_FG)
four_lane_chk.pack(anchor="w", padx=20, pady=(8, 0))

stems_var = tk.BooleanVar(value=True)
stems_chk = tk.Checkbutton(root, text="Extract Audio Stems", variable=stems_var, bg=BG_COLOR, fg=LABEL_FG, selectcolor="#222222", activebackground=BG_COLOR, activeforeground=LABEL_FG)
stems_chk.pack(anchor="w", padx=20, pady=(2, 0))

normalize_audio_var = tk.BooleanVar(value=True)
normalize_audio_chk = tk.Checkbutton(root, text="Normalize Audio Loudness (-16 LUFS, -1 dBTP)", variable=normalize_audio_var, bg=BG_COLOR, fg=LABEL_FG, selectcolor="#222222", activebackground=BG_COLOR, activeforeground=LABEL_FG)
normalize_audio_chk.pack(anchor="w", padx=20, pady=(2, 0))

include_vocals_var = tk.BooleanVar(value=True)
include_vocals_chk = tk.Checkbutton(root, text="Include Vocal Notation When Available", variable=include_vocals_var, bg=BG_COLOR, fg=LABEL_FG, selectcolor="#222222", activebackground=BG_COLOR, activeforeground=LABEL_FG)
include_vocals_chk.pack(anchor="w", padx=20, pady=(2, 0))

overwrite_var = tk.BooleanVar(value=False)
overwrite_chk = tk.Checkbutton(root, text="Overwrite Existing Output Files", variable=overwrite_var, bg=BG_COLOR, fg=LABEL_FG, selectcolor="#222222", activebackground=BG_COLOR, activeforeground=LABEL_FG)
overwrite_chk.pack(anchor="w", padx=20, pady=(2, 0))
archive_var = tk.BooleanVar(value=True)
archive_chk = tk.Checkbutton(root, text="Archive Earlier Output Before Each Run", variable=archive_var, bg=BG_COLOR, fg=LABEL_FG, selectcolor="#222222", activebackground=BG_COLOR, activeforeground=LABEL_FG)
archive_chk.pack(anchor="w", padx=20, pady=(2, 0))

fret_canvas = tk.Canvas(root, width=400, height=25, bg="#1a1a1a", highlightthickness=1, highlightbackground="#444444")
fret_canvas.pack(pady=10)
update_fretboard(0.0)

status_label = tk.Label(root, text="Status: Ready", bg=BG_COLOR, fg="#00ffcc")
status_label.pack()

log_box = scrolledtext.ScrolledText(root, width=50, height=6, bg="#181818", fg="#00ffcc", insertbackground="white", state=tk.DISABLED)
log_box.pack(padx=20, pady=5)

merge_button = tk.Button(root, text="Merge Song(s)", command=start_conversion, bg="#008000", fg="white", font=("Arial", 10, "bold"))
merge_button.pack(pady=5)

footer_frame = tk.Frame(root, bg=BG_COLOR)
footer_frame.pack(pady=(5, 10))

def create_debossed_sparkle(parent):
    c = tk.Canvas(parent, width=14, height=16, bg=BG_COLOR, highlightthickness=0)
    c.create_text(8, 9, text="✨", fill="#050505", font=("Arial", 9))
    c.create_text(7, 7, text="✨", fill="#2a2735", font=("Arial", 9))
    return c

create_debossed_sparkle(footer_frame).pack(side=tk.LEFT, padx=2)
tk.Label(footer_frame, text=f"ShadoWare  •  {VERSION}", bg=BG_COLOR, fg="#777777", font=("Arial", 8)).pack(side=tk.LEFT, padx=5)
create_debossed_sparkle(footer_frame).pack(side=tk.LEFT, padx=2)

root.mainloop()
