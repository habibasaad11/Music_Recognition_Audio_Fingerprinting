"""
Mini Shazam - desktop app (same behaviour as the web version)

  py app.py --admin    -> ADMIN mode: add songs (files / folder), saved to songs_db.pkl
  py app.py            -> PRESENTATION mode: database is loaded automatically,
                          no upload buttons are shown. Press Listen and play a song.

Needs: numpy, scipy, matplotlib, soundfile, sounddevice   (tkinter comes with Python)
"""
import os
import sys
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

import shazam_core as core

HERE = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(HERE, "songs_db.pkl")
MIN_VOTES = 5
AUDIO_EXT = (".wav", ".mp3", ".flac", ".ogg")
ADMIN = "--admin" in sys.argv

BG, CARD, PLOT_BG = "#0F1B2D", "#182A44", "#0B1422"
FG, AMBER, MUTE = "#F4F1EA", "#F2A33A", "#9FB0C8"
GREEN, RED, BTN2 = "#4ADE80", "#FF6B6B", "#26405F"


def button(parent, text, cmd, primary=False, size=11):
    return tk.Button(parent, text=text, command=cmd, relief="flat", cursor="hand2",
                     bg=AMBER if primary else BTN2, fg=BG if primary else FG,
                     activebackground=AMBER, activeforeground=BG,
                     font=("Segoe UI", size, "bold"), padx=14, pady=8, bd=0)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Mini Shazam")
        self.configure(bg=BG)
        self.geometry("1180x820")
        self.db = core.SongDB()
        self.busy = False
        self.q = queue.Queue()          # messages from the recording thread
        self.after(100, self._poll)

        # ---------- header ----------
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=36, pady=(20, 0))
        tk.Label(head, text="Mini ", bg=BG, fg=FG, font=("Segoe UI", 30, "bold")).pack(side="left")
        tk.Label(head, text="Shazam", bg=BG, fg=AMBER, font=("Segoe UI", 30, "bold")).pack(side="left")
        tk.Label(self, bg=BG, fg=MUTE, font=("Segoe UI", 11), anchor="w",
                 text="Play a song near the microphone and the app tells you its name "
                      "(audio fingerprinting with the STFT).").pack(fill="x", padx=36)

        # ---------- admin panel (hidden unless --admin) ----------
        if ADMIN:
            adm = tk.Frame(self, bg=CARD)
            adm.pack(fill="x", padx=36, pady=(14, 0))
            tk.Label(adm, text="ADMIN: song database", bg=CARD, fg=AMBER,
                     font=("Segoe UI", 12, "bold")).pack(side="left", padx=14, pady=10)
            button(adm, "Add files", self.add_files).pack(side="left", padx=4, pady=10)
            button(adm, "Add folder", self.add_folder).pack(side="left", padx=4, pady=10)
            button(adm, "Clear", self.clear_db).pack(side="left", padx=4, pady=10)
            self.admin_status = tk.Label(adm, text="", bg=CARD, fg=MUTE, font=("Segoe UI", 10))
            self.admin_status.pack(side="left", padx=14)

        # ---------- listen panel ----------
        panel = tk.Frame(self, bg=CARD)
        panel.pack(fill="both", expand=True, padx=36, pady=14)
        tk.Label(panel, text="Listen", bg=CARD, fg=AMBER,
                 font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=18, pady=(14, 0))
        self.ready = tk.Label(panel, text="", bg=CARD, fg=MUTE, font=("Segoe UI", 11))
        self.ready.pack(anchor="w", padx=18)

        row = tk.Frame(panel, bg=CARD)
        row.pack(anchor="w", padx=18, pady=10)
        self.listen_btn = button(row, "🎤  Listen & identify", self.listen, primary=True, size=15)
        self.listen_btn.pack(side="left")
        tk.Label(row, text="  seconds", bg=CARD, fg=MUTE, font=("Segoe UI", 11)).pack(side="left", padx=(14, 4))
        self.secs = tk.IntVar(value=12)
        tk.Spinbox(row, from_=5, to=20, width=4, textvariable=self.secs, font=("Segoe UI", 12),
                   bg=BG, fg=FG, insertbackground=FG, buttonbackground=BTN2,
                   relief="flat").pack(side="left")
        button(row, "Or identify a file", self.identify_file).pack(side="left", padx=18)

        self.result = tk.Label(panel, text="-", bg=CARD, fg=FG, font=("Segoe UI", 28, "bold"), anchor="w")
        self.result.pack(fill="x", padx=18)
        self.scores_lbl = tk.Label(panel, text="", bg=CARD, fg=MUTE, font=("Consolas", 10), anchor="w")
        self.scores_lbl.pack(fill="x", padx=18)

        self.fig = Figure(figsize=(10, 5.4), dpi=100, facecolor=CARD)
        self.canvas = FigureCanvasTkAgg(self.fig, master=panel)
        self.canvas.get_tk_widget().configure(bg=CARD, highlightthickness=0)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=10, pady=10)

        if os.path.exists(DB_FILE):
            try:
                self.db.load(DB_FILE)
            except Exception as e:
                messagebox.showwarning("Database", f"Could not read {DB_FILE}\n{e}")
        self.refresh()

    # ---------- database ----------
    def refresh(self):
        n = len(self.db.songs)
        if n:
            self.ready.config(text=f"Database ready: {n} songs")
        elif ADMIN:
            self.ready.config(text="Database is empty. Add songs with the ADMIN buttons.")
        else:
            self.ready.config(text="Database is empty. Start the app with start_admin.bat to add songs.")
        if ADMIN:
            self.admin_status.config(text=f"{n} songs in database")

    def _add_paths(self, paths):
        added = 0
        total = sum(1 for p in paths if p.lower().endswith(AUDIO_EXT))
        for p in paths:
            if not p.lower().endswith(AUDIO_EXT):
                continue
            added += 1
            self.admin_status.config(text=f"Fingerprinting {added}/{total}: {os.path.basename(p)}")
            self.update_idletasks()
            try:
                self.db.add_song(os.path.splitext(os.path.basename(p))[0], p)
            except Exception as e:
                messagebox.showwarning("Skipped", f"{os.path.basename(p)}\n{e}")
        self.db.save(DB_FILE)
        self.refresh()
        if not added:
            messagebox.showinfo("Info", "No audio files were added.")

    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="Choose songs (select many with Ctrl)",
            filetypes=[("Audio files", "*.wav *.mp3 *.flac *.ogg")])
        if paths:
            self._add_paths(list(paths))

    def add_folder(self):
        folder = filedialog.askdirectory(title="Folder with songs")
        if folder:
            self._add_paths([os.path.join(folder, f) for f in sorted(os.listdir(folder))])

    def clear_db(self):
        if messagebox.askyesno("Clear", "Delete all songs from the database?"):
            self.db = core.SongDB()
            if os.path.exists(DB_FILE):
                os.remove(DB_FILE)
            self.refresh()

    # ---------- identify ----------
    def listen(self):
        if self.busy:
            return
        if not self.db.songs:
            messagebox.showinfo("Info", "The database is empty.")
            return
        try:
            import sounddevice as sd
        except Exception:
            messagebox.showerror("Missing package", "Run:  py -m pip install sounddevice")
            return
        self.busy = True
        secs = max(5, min(20, int(self.secs.get())))
        self.listen_btn.config(state="disabled")
        self.result.config(text=f"Listening... {secs} s", fg=AMBER)

        def worker():
            try:
                sr = 44100
                rec = sd.rec(int(secs * sr), samplerate=sr, channels=1, dtype="float32")
                for left in range(secs - 1, 0, -1):          # countdown
                    sd.sleep(1000)
                    self.q.put(lambda l=left: self.result.config(text=f"Listening... {l} s"))
                sd.wait()
                self.q.put(lambda: self.result.config(text="Analyzing...", fg=AMBER))
                x = core.prepare(rec[:, 0], sr)
                self.q.put(lambda: self.show_result(x))
            except Exception as e:
                msg = str(e)
                self.q.put(lambda: self.fail(msg))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def fail(self, msg):
        self.busy = False
        self.listen_btn.config(state="normal")
        self.result.config(text="Microphone error", fg=RED)
        messagebox.showerror("Error", msg)

    def identify_file(self):
        if not self.db.songs:
            messagebox.showinfo("Info", "The database is empty.")
            return
        p = filedialog.askopenfilename(title="Choose a clip",
                                       filetypes=[("Audio files", "*.wav *.mp3 *.flac *.ogg")])
        if p:
            self.show_result(core.load_wav(p))

    def _style(self, ax, title):
        ax.set_facecolor(PLOT_BG)
        ax.set_title(title, color=MUTE, fontsize=9, loc="left")
        ax.tick_params(colors=MUTE, labelsize=8)
        for s in ax.spines.values():
            s.set_color(BTN2)

    def show_result(self, x):
        self.busy = False
        self.listen_btn.config(state="normal")
        best, scores, offsets, (f, t, S_db, fi, ti) = self.db.identify(x)

        if best is None or scores[best] < MIN_VOTES:
            self.result.config(text="No match found", fg=RED)
        else:
            self.result.config(text=f"🎵  {best}", fg=GREEN)
        top = sorted(scores, key=scores.get, reverse=True)[:5]
        self.scores_lbl.config(text="   |   ".join(f"{s}: {scores[s]}" for s in top))

        self.fig.clear()
        ax1 = self.fig.add_subplot(2, 2, 1)
        ax1.plot(np.arange(len(x)) / core.TARGET_SR, x, lw=0.5, color="#5BC0EB")
        self._style(ax1, "1) Recorded signal (time domain)")
        ax1.set_xlabel("Time (s)", color=MUTE, fontsize=8)

        ax2 = self.fig.add_subplot(2, 2, 2)
        ax2.pcolormesh(t, f, S_db, shading="auto", cmap="magma")
        self._style(ax2, "2) Spectrogram (STFT)")
        ax2.set_xlabel("Time (s)", color=MUTE, fontsize=8)
        ax2.set_ylabel("Freq (Hz)", color=MUTE, fontsize=8)

        ax3 = self.fig.add_subplot(2, 2, 3)
        ax3.pcolormesh(t, f, S_db, shading="auto", cmap="magma", alpha=0.45)
        ax3.scatter(t[ti], f[fi], s=9, c=GREEN)
        self._style(ax3, "3) Peaks = constellation map")
        ax3.set_xlabel("Time (s)", color=MUTE, fontsize=8)
        ax3.set_ylabel("Freq (Hz)", color=MUTE, fontsize=8)

        ax4 = self.fig.add_subplot(2, 2, 4)
        if best in offsets and offsets[best]:
            d = np.array(list(offsets[best].keys()))
            c = np.array(list(offsets[best].values()))
            colors = [AMBER if v == c.max() else "#5B7FA6" for v in c]
            ax4.bar(d, c, width=2.0, color=colors)
        self._style(ax4, "4) Time-offset votes of the best match")
        ax4.set_xlabel("offset (frames)", color=MUTE, fontsize=8)
        ax4.set_ylabel("votes", color=MUTE, fontsize=8)

        self.fig.tight_layout()
        self.canvas.draw()


if __name__ == "__main__":
    App().mainloop()
