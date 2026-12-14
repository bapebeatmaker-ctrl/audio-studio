import os
import re
import sys
import time
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    import windnd
except Exception:
    windnd = None

from doc_reader import MAX_CHARS, load_document_text, split_into_chapters
from tts_engine import VOICES, AudioPlayer, synth_to_file, warm_voice_demos

BG_MAIN = "#121318"
BG_PANEL = "#1A1C24"
BG_EDITOR = "#161820"
BG_ITEM = "#222530"
BG_ACCENT = "#3B82F6"
BG_PINK = "#EC4899"
BG_GREEN = "#059669"
BG_RED = "#EF4444"
FG_TEXT = "#F3F4F6"
FG_DIM = "#9CA3AF"

def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

AUTOSAVE_PATH = os.path.join(_app_dir(), "autosave_draft.txt")

class AudioStudioApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("АУДИО СТУДИЯ — Нейросетевая озвучка")
        self.geometry("1180x780")
        self.minsize(960, 640)
        self.configure(bg=BG_MAIN)

        self.selected_voice = tk.StringVar(value="roy")
        self.speed_var = tk.DoubleVar(value=1.0)
        self.fmt_var = tk.StringVar(value="mp3")
        self.chapters = []
        self.stop_event = threading.Event()
        self.is_busy = False
        self.player = AudioPlayer()
        self._debounce_id = None
        self._pending_raw = ""
        self._insert_queue = ""

        self._build_ui()
        self._load_autosave()
        self._bind_shortcuts()
        threading.Thread(target=warm_voice_demos, daemon=True).start()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        root = tk.Frame(self, bg=BG_MAIN)
        root.pack(fill="both", expand=True, padx=14, pady=14)
        root.columnconfigure(0, weight=7)
        root.columnconfigure(1, weight=3, minsize=330)
        root.rowconfigure(0, weight=1)

        left = tk.Frame(root, bg=BG_PANEL, bd=0, highlightthickness=1, highlightbackground="#2A2D3A")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        top_bar = tk.Frame(left, bg=BG_PANEL)
        top_bar.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))

        tk.Button(top_bar, text="📂 ОТКРЫТЬ ФАЙЛ", bg="#262936", fg=FG_TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=10, pady=5, cursor="hand2",
                  command=self._open_file_dialog).pack(side="left", padx=(0, 6))
        tk.Button(top_bar, text="📋 ВСТАВИТЬ", bg="#262936", fg=FG_TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=10, pady=5, cursor="hand2",
                  command=self._paste_text).pack(side="left", padx=(0, 6))
        tk.Button(top_bar, text="🗑 ОЧИСТИТЬ", bg="#262936", fg="#FCA5A5", relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=10, pady=5, cursor="hand2",
                  command=self._clear_text).pack(side="left")

        self.lbl_chars = tk.Label(top_bar, text="0 / 1 000 000", bg=BG_PANEL, fg=FG_DIM, font=("Segoe UI", 9, "bold"))
        self.lbl_chars.pack(side="right")

        ed_wrap = tk.Frame(left, bg=BG_EDITOR)
        ed_wrap.grid(row=1, column=0, sticky="nsew", padx=12, pady=4)
        ed_wrap.rowconfigure(0, weight=1)
        ed_wrap.columnconfigure(0, weight=1)

        self.editor = tk.Text(
            ed_wrap, bg=BG_EDITOR, fg=FG_TEXT, insertbackground="#60A5FA",
            selectbackground="#2563EB", selectforeground="#FFFFFF",
            font=("Segoe UI", 11), wrap="word", undo=True, relief="flat", padx=12, pady=10
        )
        self.editor.grid(row=0, column=0, sticky="nsew")
        sb_ed = tk.Scrollbar(ed_wrap, command=self.editor.yview)
        sb_ed.grid(row=0, column=1, sticky="ns")
        self.editor.configure(yscrollcommand=sb_ed.set)
        self.editor.bind("<<Modified>>", self._on_text_modified)

        if windnd is not None:
            try:
                windnd.hook_dropfiles(self.editor, func=self._on_drop_files)
            except Exception:
                pass
        prog_box = tk.Frame(left, bg="#161822", highlightthickness=1, highlightbackground="#2A2D3A")
        prog_box.grid(row=2, column=0, sticky="ew", padx=12, pady=(6, 6))
        prog_box.columnconfigure(0, weight=1)

        self.lbl_status = tk.Label(prog_box, text="Готово к работе • Перетащите PDF / DOCX / TXT или вставьте текст",
                                   bg="#161822", fg=FG_DIM, font=("Segoe UI", 9), anchor="w")
        self.lbl_status.grid(row=0, column=0, sticky="ew", padx=10, pady=(6, 2))

        self.btn_stop = tk.Button(prog_box, text="⏹ СТОП", bg=BG_RED, fg="#FFFFFF", relief="flat",
                                  font=("Segoe UI", 9, "bold"), padx=12, pady=3, state="disabled",
                                  cursor="hand2", command=self._request_stop)
        self.btn_stop.grid(row=0, column=1, rowspan=2, padx=10, pady=6)

        self.progress = ttk.Progressbar(prog_box, orient="horizontal", mode="determinate", maximum=100)
        self.progress.grid(row=1, column=0, sticky="ew", padx=10, pady=(2, 8))

        bot_left = tk.Frame(left, bg=BG_PANEL)
        bot_left.grid(row=3, column=0, sticky="ew", padx=12, pady=(4, 12))
        bot_left.columnconfigure(1, weight=1)

        tk.Button(bot_left, text="▶ ПРОСЛУШАТЬ ФРАГМЕНТ", bg="#262936", fg=FG_TEXT, relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=14, pady=10, cursor="hand2",
                  command=self._preview_selection).grid(row=0, column=0, padx=(0, 8))

        self.btn_main_save = tk.Button(bot_left, text="⬇ ОЗВУЧИТЬ И СКАЧАТЬ", bg=BG_GREEN, fg="#FFFFFF",
                                       disabledforeground="#D1FAE5", relief="flat",
                                       font=("Segoe UI", 11, "bold"), pady=10,
                                       cursor="hand2", command=self._export_full_audio)
        self.btn_main_save.grid(row=0, column=1, sticky="ew")

        right = tk.Frame(root, bg=BG_PANEL, highlightthickness=1, highlightbackground="#2A2D3A")
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(2, weight=1)
        right.columnconfigure(0, weight=1)

        v_box = tk.Frame(right, bg=BG_PANEL)
        v_box.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        v_box.columnconfigure(1, weight=1)

        self.voice_cards = {}
        for idx, v in enumerate(VOICES):
            btn_col = BG_ACCENT if v["gender"] == "m" else BG_PINK
            row_f = tk.Frame(v_box, bg=BG_ITEM, highlightthickness=1, highlightbackground="#2E3240")
            row_f.grid(row=idx, column=0, columnspan=2, sticky="ew", pady=3)
            row_f.columnconfigure(1, weight=1)

            play_b = tk.Button(row_f, text="▶", bg=btn_col, fg="#FFFFFF", relief="flat",
                               font=("Segoe UI", 10, "bold"), width=3, cursor="hand2",
                               command=lambda vid=v["id"]: self._play_voice_demo(vid))
            play_b.grid(row=0, column=0, padx=6, pady=6)

            lbl = tk.Label(row_f, text=v["name"], bg=BG_ITEM, fg=FG_TEXT,
                           font=("Segoe UI", 11, "bold"), anchor="w", cursor="hand2")
            lbl.grid(row=0, column=1, sticky="ew", padx=8)
            lbl.bind("<Button-1>", lambda e, vid=v["id"]: self._select_voice(vid))
            row_f.bind("<Button-1>", lambda e, vid=v["id"]: self._select_voice(vid))
            self.voice_cards[v["id"]] = (row_f, lbl)

        self._select_voice("roy")

        cfg_box = tk.Frame(right, bg=BG_PANEL)
        cfg_box.grid(row=1, column=0, sticky="ew", padx=12, pady=6)
        tk.Label(cfg_box, text="Темп:", bg=BG_PANEL, fg=FG_DIM, font=("Segoe UI", 9, "bold")).pack(side="left")
        for sp in (0.85, 1.0, 1.15):
            tk.Radiobutton(cfg_box, text=f"{sp}x", variable=self.speed_var, value=sp,
                           bg=BG_PANEL, fg=FG_TEXT, selectcolor="#262936", activebackground=BG_PANEL,
                           font=("Segoe UI", 9, "bold")).pack(side="left", padx=3)

        for fmt in ("mp3", "wav"):
            tk.Radiobutton(cfg_box, text=fmt.upper(), variable=self.fmt_var, value=fmt,
                           bg=BG_PANEL, fg="#60A5FA", selectcolor="#262936", activebackground=BG_PANEL,
                           font=("Segoe UI", 9, "bold")).pack(side="right", padx=3)

        ch_wrap = tk.Frame(right, bg="#14161D", highlightthickness=1, highlightbackground="#2A2D3A")
        ch_wrap.grid(row=2, column=0, sticky="nsew", padx=12, pady=6)
        ch_wrap.rowconfigure(1, weight=1)
        ch_wrap.columnconfigure(0, weight=1)

        tk.Label(ch_wrap, text="ГЛАВЫ КНИГИ (АВТОРАЗБИВКА)", bg="#14161D", fg=FG_DIM,
                 font=("Segoe UI", 8, "bold"), anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(6, 4))

        self.ch_canvas = tk.Canvas(ch_wrap, bg="#14161D", highlightthickness=0)
        self.ch_canvas.grid(row=1, column=0, sticky="nsew")
        sb_ch = tk.Scrollbar(ch_wrap, command=self.ch_canvas.yview)
        sb_ch.grid(row=1, column=1, sticky="ns")
        self.ch_canvas.configure(yscrollcommand=sb_ch.set)

        self.ch_inner = tk.Frame(self.ch_canvas, bg="#14161D")
        self.ch_win = self.ch_canvas.create_window((0, 0), window=self.ch_inner, anchor="nw")
        self.ch_inner.bind("<Configure>", lambda e: self.ch_canvas.configure(scrollregion=self.ch_canvas.bbox("all")))
        self.ch_canvas.bind("<Configure>", lambda e: self.ch_canvas.itemconfigure(self.ch_win, width=e.width))

        self.btn_all_ch = tk.Button(right, text="⬇ СКАЧАТЬ ВСЁ ОТДЕЛЬНО", bg="#2563EB", fg="#FFFFFF",
                                    disabledforeground="#DBEAFE", relief="flat",
                                    font=("Segoe UI", 10, "bold"), pady=10,
                                    cursor="hand2", command=self._export_all_chapters)
        self.btn_all_ch.grid(row=3, column=0, sticky="ew", padx=12, pady=(4, 12))

    def _bind_shortcuts(self):
        def _on_ctrl_key(event):
            if not (event.state & 0x4):
                return None
            kc = getattr(event, "keycode", 0)
            ks = str(getattr(event, "keysym", "")).lower()
            if kc == 65 or ks in ("a", "ф"):
                self.editor.tag_add("sel", "1.0", "end-1c")
                self.editor.mark_set("insert", "end-1c")
                return "break"
            if kc == 67 or ks in ("c", "с"):
                self.editor.event_generate("<<Copy>>")
                return "break"
            if kc == 86 or ks in ("v", "м"):
                self._paste_text()
                return "break"
            if kc == 88 or ks in ("x", "ч"):
                self.editor.event_generate("<<Cut>>")
                return "break"
            if kc == 90 or ks in ("z", "я"):
                try:
                    self.editor.edit_undo()
                except tk.TclError:
                    pass
                return "break"
            if kc == 89 or ks in ("y", "н"):
                try:
                    self.editor.edit_redo()
                except tk.TclError:
                    pass
                return "break"
            if ks == "home":
                self.editor.mark_set("insert", "1.0")
                self.editor.see("1.0")
                return "break"
            if ks == "end":
                self.editor.mark_set("insert", "end-1c")
                self.editor.see("end-1c")
                return "break"
            return None

        self.editor.bind("<KeyPress>", _on_ctrl_key, add="+")
        self.editor.bind("<Shift-Delete>", lambda e: (self.editor.event_generate("<<Cut>>"), "break")[1])
        self.editor.bind("<Control-Insert>", lambda e: (self.editor.event_generate("<<Copy>>"), "break")[1])
        self.editor.bind("<Shift-Insert>", lambda e: (self._paste_text(), "break")[1])

        menu = tk.Menu(self, tearoff=0, bg=BG_ITEM, fg=FG_TEXT)
        menu.add_command(label="Вырезать (Ctrl+X)", command=lambda: self.editor.event_generate("<<Cut>>"))
        menu.add_command(label="Копировать (Ctrl+C)", command=lambda: self.editor.event_generate("<<Copy>>"))
        menu.add_command(label="Вставить (Ctrl+V)", command=self._paste_text)
        menu.add_command(label="Выделить всё (Ctrl+A)", command=lambda: self.editor.tag_add("sel", "1.0", "end-1c"))
        menu.add_separator()
        menu.add_command(label="Отменить (Ctrl+Z)", command=lambda: self.editor.event_generate("<<Undo>>"))
        menu.add_command(label="Повторить (Ctrl+Y)", command=lambda: self.editor.event_generate("<<Redo>>"))
        menu.add_separator()
        menu.add_command(label="В начало строки (Home)", command=lambda: (self.editor.mark_set("insert", "insert linestart"), self.editor.see("insert")))
        menu.add_command(label="В конец строки (End)", command=lambda: (self.editor.mark_set("insert", "insert lineend"), self.editor.see("insert")))
        menu.add_command(label="Удалить всё", command=self._clear_text)
        self.editor.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

    def _select_voice(self, vid: str):
        self.selected_voice.set(vid)
        for k, (frm, lbl) in self.voice_cards.items():
            if k == vid:
                frm.configure(bg="#2C3142", highlightbackground="#60A5FA")
                lbl.configure(bg="#2C3142", fg="#FFFFFF")
            else:
                frm.configure(bg=BG_ITEM, highlightbackground="#2E3240")
                lbl.configure(bg=BG_ITEM, fg=FG_TEXT)

    def _play_voice_demo(self, vid: str):
        self._select_voice(vid)
        self.lbl_status.configure(text=f"Голос {vid.upper()}: воспроизведение приветствия...")
        threading.Thread(
            target=self.player.play_demo_cached,
            args=(vid, self.speed_var.get()),
            daemon=True,
        ).start()

    def _preview_selection(self):
        try:
            txt = self.editor.get("sel.first", "sel.last").strip()
        except tk.TclError:
            txt = self.editor.get("1.0", "1.0 + 350 chars").strip()
        if not txt:
            messagebox.showinfo("АУДИО СТУДИЯ", "Введите или выделите текст для прослушивания.")
            return
        self.lbl_status.configure(text="Готовлю предпрослушку фрагмента...")
        self.progress["value"] = 25

        def _ready():
            self.after(0, lambda: (
                self.progress.configure(value=100),
                self.lbl_status.configure(text="Воспроизводится выбранный фрагмент..."),
            ))

        threading.Thread(
            target=self.player.play_preview,
            args=(txt[:450], self.selected_voice.get(), self.speed_var.get(), _ready),
            daemon=True,
        ).start()

    def _on_text_modified(self, event=None):
        if not self.editor.edit_modified():
            return
        self.editor.edit_modified(False)
        raw = self.editor.get("1.0", "end-1c")
        if len(raw) > MAX_CHARS:
            raw = raw[:MAX_CHARS]
            self.editor.delete("1.0", "end")
            self.editor.insert("1.0", raw)
        self.lbl_chars.configure(text=f"{len(raw):,} / 1 000 000".replace(",", " "))
        self._pending_raw = raw
        if self._debounce_id is not None:
            try: self.after_cancel(self._debounce_id)
            except Exception: pass
        self._debounce_id = self.after(350, self._flush_text)

    def _flush_text(self):
        self._debounce_id = None
        raw = self._pending_raw
        self._rebuild_chapters(raw)
        try:
            with open(AUTOSAVE_PATH, "w", encoding="utf-8") as f:
                f.write(raw)
        except Exception:
            pass

    def _rebuild_chapters(self, raw: str):
        for w in self.ch_inner.winfo_children():
            w.destroy()
        self.chapters = split_into_chapters(raw)
        if not self.chapters:
            tk.Label(self.ch_inner, text="Глав не обнаружено — текст будет озвучен целиком.",
                     bg="#14161D", fg=FG_DIM, font=("Segoe UI", 9), wraplength=260, justify="left").pack(padx=8, pady=10)
            return

        for idx, ch in enumerate(self.chapters):
            row = tk.Frame(self.ch_inner, bg=BG_ITEM)
            row.pack(fill="x", padx=6, pady=2)
            row.columnconfigure(0, weight=1)

            lbl = tk.Label(row, text=f"{idx + 1:02d}. {ch['title']}", bg=BG_ITEM, fg=FG_TEXT,
                           font=("Segoe UI", 9, "bold"), anchor="w", cursor="hand2")
            lbl.grid(row=0, column=0, sticky="ew", padx=8, pady=5)
            lbl.bind("<Button-1>", lambda e, pos=ch["start"]: self._jump_to_pos(pos))

            btn = tk.Button(row, text="⬇", bg="#2D3244", fg="#34D399", relief="flat",
                            font=("Segoe UI", 9, "bold"), width=3, cursor="hand2",
                            command=lambda i=idx: self._export_single_chapter(i))
            btn.grid(row=0, column=1, padx=4, pady=3)

    def _jump_to_pos(self, char_offset: int):
        idx = f"1.0 + {char_offset} chars"
        self.editor.see(idx)
        self.editor.mark_set("insert", idx)
        self.editor.focus_set()

    def _insert_big(self, txt: str):
        self._insert_queue = txt
        self.editor.delete("1.0", "end")
        self._insert_step()

    def _insert_step(self):
        chunk = self._insert_queue[:60000]
        self._insert_queue = self._insert_queue[60000:]
        if chunk:
            self.editor.insert("end", chunk)
        if self._insert_queue:
            self.after(1, self._insert_step)
        else:
            self.editor.mark_set("insert", "1.0")
            self.editor.see("1.0")

    def _open_file_dialog(self):
        path = filedialog.askopenfilename(
            title="Выберите документ",
            filetypes=[("Все документы", "*.*")],
        )
        if path:
            self._load_file(path)

    def _on_drop_files(self, files):
        if files:
            p = files[0].decode("utf-8", errors="ignore") if isinstance(files[0], bytes) else str(files[0])
            self._load_file(p)

    def _load_file(self, path: str):
        self.lbl_status.configure(text=f"Читаю файл: {os.path.basename(path)} …")

        def _work():
            try:
                txt = load_document_text(path)
            except Exception as exc:
                self.after(0, lambda: messagebox.showerror("Ошибка чтения", f"Не удалось открыть файл:\n{exc}"))
                self.after(0, lambda: self.lbl_status.configure(text="Ошибка чтения файла."))
                return
            if not txt.strip():
                self.after(0, lambda: messagebox.showinfo("АУДИО СТУДИЯ", "В файле не найден текст."))
                self.after(0, lambda: self.lbl_status.configure(text="Текст не найден."))
                return
            self.after(0, lambda: (
                self._insert_big(txt),
                self.lbl_status.configure(text=f"Загружен файл: {os.path.basename(path)}"),
            ))

        threading.Thread(target=_work, daemon=True).start()

    def _paste_text(self):
        try:
            clip = self.clipboard_get()
            try:
                self.editor.delete("sel.first", "sel.last")
            except tk.TclError:
                pass
            self.editor.insert("insert", clip)
        except tk.TclError:
            pass

    def _clear_text(self):
        self.editor.delete("1.0", "end")
        self.lbl_status.configure(text="Текст очищен.")

    def _load_autosave(self):
        if os.path.exists(AUTOSAVE_PATH):
            try:
                with open(AUTOSAVE_PATH, "r", encoding="utf-8") as f:
                    saved = f.read()
                if saved.strip():
                    self._insert_big(saved)
            except Exception:
                pass

    def _set_busy(self, busy: bool):
        self.is_busy = busy
        state = "disabled" if busy else "normal"
        self.btn_main_save.configure(state=state)
        self.btn_all_ch.configure(state=state)
        self.btn_stop.configure(state="normal" if busy else "disabled")

    def _request_stop(self):
        self.stop_event.set()
        self.lbl_status.configure(text="Остановка после текущих фрагментов...")

    def _update_prog(self, pct: float, eta: float, label: str):
        def _ui():
            self.progress["value"] = min(100, max(1, pct * 100))
            m, s = divmod(int(eta), 60)
            eta_txt = f"~{m} мин {s} сек" if m > 0 else f"~{s} сек"
            self.lbl_status.configure(text=f"{label} • {int(pct * 100)}% • осталось {eta_txt}")
        self.after(0, _ui)

    def _export_full_audio(self):
        txt = self.editor.get("1.0", "end-1c").strip()
        if not txt:
            messagebox.showinfo("АУДИО СТУДИЯ", "Сначала вставьте текст или загрузите файл.")
            return
        ext = self.fmt_var.get()
        out_path = filedialog.asksaveasfilename(
            title="Сохранить аудиофайл",
            defaultextension=f".{ext}",
            initialfile=f"audio_book.{ext}",
            filetypes=[(ext.upper(), f"*.{ext}")],
        )
        if not out_path:
            return
        self.stop_event.clear()
        self._set_busy(True)
        self.progress["value"] = 2
        self.lbl_status.configure(text="Запуск озвучки • 2% • подключение к синтезатору...")

        def _worker():
            ok = synth_to_file(
                txt, self.selected_voice.get(), self.speed_var.get(), out_path,
                stop_flag=self.stop_event,
                progress_cb=lambda p, eta, step_txt="Озвучка": self._update_prog(p, eta, step_txt),
            )
            if not ok and not self.stop_event.is_set():
                time.sleep(5)
                ok = synth_to_file(
                    txt, self.selected_voice.get(), self.speed_var.get(), out_path,
                    stop_flag=self.stop_event,
                    progress_cb=lambda p, eta, step_txt="Озвучка": self._update_prog(p, eta, "Повтор: " + step_txt),
                )
            def _done():
                self._set_busy(False)
                self.progress["value"] = 100 if ok else 0
                if ok:
                    self.lbl_status.configure(text=f"Готово! Сохранено: {os.path.basename(out_path)}")
                    messagebox.showinfo("Готово", f"Аудиофайл успешно сохранён:\n{out_path}")
                else:
                    self.lbl_status.configure(text="Озвучка остановлена или не удалась.")
            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _export_single_chapter(self, idx: int):
        if self.is_busy or not (0 <= idx < len(self.chapters)):
            return
        ch = self.chapters[idx]
        ext = self.fmt_var.get()
        safe_title = re.sub(r'[/*?:"<>|]', "_", ch["title"])[:40]
        out_path = filedialog.asksaveasfilename(
            title=f"Сохранить главу: {ch['title']}",
            defaultextension=f".{ext}",
            initialfile=f"{idx + 1:02d}_{safe_title}.{ext}",
            filetypes=[(ext.upper(), f"*.{ext}")],
        )
        if not out_path:
            return
        self.stop_event.clear()
        self._set_busy(True)
        self.progress["value"] = 2
        self.lbl_status.configure(text=f"Глава «{ch['title']}» • 2%...")

        def _worker():
            ok = synth_to_file(
                ch["text"], self.selected_voice.get(), self.speed_var.get(), out_path,
                stop_flag=self.stop_event,
                progress_cb=lambda p, eta, step_txt="": self._update_prog(p, eta, f"Глава: {ch['title']}"),
            )
            if not ok and not self.stop_event.is_set():
                time.sleep(5)
                ok = synth_to_file(
                    ch["text"], self.selected_voice.get(), self.speed_var.get(), out_path,
                    stop_flag=self.stop_event,
                    progress_cb=lambda p, eta, step_txt="": self._update_prog(p, eta, f"Повтор главы: {ch['title']}"),
                )
            def _done():
                self._set_busy(False)
                self.progress["value"] = 100 if ok else 0
                if ok:
                    self.lbl_status.configure(text=f"Сохранено: {os.path.basename(out_path)}")
                else:
                    self.lbl_status.configure(text=f"Глава «{ch['title']}» не удалась.")
            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _export_all_chapters(self):
        if not self.chapters:
            self._export_full_audio()
            return
        folder = filedialog.askdirectory(title="Выберите папку для сохранения всех глав")
        if not folder:
            return
        ext = self.fmt_var.get()
        self.stop_event.clear()
        self._set_busy(True)
        self.progress["value"] = 2
        self.lbl_status.configure(text="Запуск пакетной озвучки глав • 2%...")

        def _worker():
            total = len(self.chapters)
            saved_cnt = 0
            skipped = 0
            failed = []
            for idx, ch in enumerate(self.chapters):
                if self.stop_event.is_set():
                    break
                safe_title = re.sub(r'[/*?:"<>|]', "_", ch["title"])[:40]
                out_path = os.path.join(folder, f"{idx + 1:02d}_{safe_title}.{ext}")
                # Докачка: готовый файл не трогаем и не лезем в сеть заново.
                try:
                    if os.path.exists(out_path) and os.path.getsize(out_path) > 1000:
                        saved_cnt += 1
                        skipped += 1
                        self._update_prog((idx + 1) / total, 0, f"Глава {idx + 1}/{total}: уже готова")
                        continue
                except OSError:
                    pass
                ok = synth_to_file(
                    ch["text"], self.selected_voice.get(), self.speed_var.get(), out_path,
                    stop_flag=self.stop_event,
                    progress_cb=lambda p, eta, step_txt="", i=idx, t=ch["title"]: self._update_prog((i + p) / total, eta, f"Глава {i + 1}/{total}: {t}"),
                )
                if not ok and not self.stop_event.is_set():
                    time.sleep(6)
                    ok = synth_to_file(
                        ch["text"], self.selected_voice.get(), self.speed_var.get(), out_path,
                        stop_flag=self.stop_event,
                        progress_cb=lambda p, eta, step_txt="", i=idx, t=ch["title"]: self._update_prog((i + p) / total, eta, f"Повтор {i + 1}/{total}: {t}"),
                    )
                if ok:
                    saved_cnt += 1
                else:
                    failed.append(idx + 1)
            def _done():
                self._set_busy(False)
                self.progress["value"] = 100 if saved_cnt > 0 else 0
                msg = f"Сохранено глав: {saved_cnt} из {total}\nПапка: {folder}"
                if skipped:
                    msg += f"\nУже были готовы (пропущены): {skipped}"
                if failed:
                    msg += "\nНе удались: " + ", ".join(map(str, failed))
                    msg += "\nНажми «СКАЧАТЬ ВСЁ ОТДЕЛЬНО» ещё раз — докачаются только недостающие."
                self.lbl_status.configure(text=f"Готово! Сохранено глав: {saved_cnt} из {total}")
                messagebox.showinfo("Пакетная озвучка", msg)
            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_close(self):
        self.stop_event.set()
        if self._debounce_id is not None:
            try: self.after_cancel(self._debounce_id)
            except Exception: pass
            self._flush_text()
        self.player.stop()
        self.destroy()

if __name__ == "__main__":
    app = AudioStudioApp()
    app.mainloop()
