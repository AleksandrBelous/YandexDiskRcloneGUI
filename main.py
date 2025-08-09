#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Rclone GUI (Linux-friendly, works on BlackArch/Arch)

Features in this first cut:
- Detect or create rclone remotes.
- Browse remote folders and choose specific subfolders to sync.
- Pick local target folders for each selected remote folder.
- Maintain a list of sync "pairs" (remote->local).
- Preview (dry-run) what will change before applying (per pair or for all).
- Right-click context menu on pairs: Preview, Init (resync), Sync now, Remove.
- Extra rclone options: include/exclude, include-from/exclude-from, bwlimit, transfers/checkers.
- Shows raw rclone output (verbose) so you can audit exactly what will run.

Notes:
- The app shells out to `rclone` via subprocess. Ensure rclone is installed,and
  you have a configured remote (the app can help you create one).
- Parsing rclone output reliably across versions is tricky, so we display the
  raw log from `-vv` for full transparency.
- For large folders, remote browsing uses `rclone lsf` lazily per path.

Planned (can be added next):
- Scheduling via systemd user timers.
- Encrypted remotes (crypt) quick-wizard.
- One-click mount/unmount using rclone mount (separate process).
"""

import os
import queue
import shlex
import subprocess
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk, filedialog, messagebox
from typing import List, Tuple, Optional, Dict, Any
from pathlib import Path
from tkinter import simpledialog

# New modules for persistence and rclone wrappers
import config_manager
import rclone_service

# Единые отступы/размеры UI
UI_PADX = 6
UI_PADY = 3
HELP_PADX = 2

# ---------------------------- I18N ----------------------------
I18N: Dict[str, Dict[str, str]] = {
    "en": {
        "title": "Rclone Yandex Disk – selective bisync GUI",
        "menu_file": "File",
        "menu_tools": "Tools",
        "menu_help": "Help",
        "menu_lang": "Language",
        "file_open_rclone_config": "Open rclone config…",
        "file_detect_rclone_conf": "Detect rclone.conf",
        "file_save_log": "Save log…",
        "file_quit": "Quit",
        "tools_create_remote": "Create remote (wizard)",
        "tools_list_select": "List/Select remotes…",
        "tools_set_default": "Set default remote (app)…",
        "help_quick": "Quick Help",
        "lang_ru": "Русский",
        "lang_en": "English",
        "frame_remote": "Remote browser",
        "frame_pairs": "Build sync pairs (remote ↔ local)",
        "frame_selected": "Selected sync pairs",
        "frame_opts": "Extra rclone options",
        "frame_logs": "Output / Logs (rclone -vv)",
        "label_remote": "Remote:",
        "label_path": "Path:",
        "btn_refresh": "Refresh",
        "btn_list": "List",
        "btn_up": "Up",
        "label_local": "Local target:",
        "btn_choose": "Choose…",
        "btn_create_folder": "Create folder",
        "btn_add_pair": "Add pair from current path",
        "opt_include": "--include:",
        "opt_exclude": "--exclude:",
        "opt_include_from": "--include-from:",
        "opt_exclude_from": "--exclude-from:",
        "opt_bwlimit": "--bwlimit:",
        "opt_transfers": "--transfers:",
        "opt_checkers": "--checkers:",
        "act_preview_all": "Preview ALL (dry-run)",
        "act_init_all": "Init ALL (resync)",
        "act_sync_all": "Sync ALL now",
        "act_stop": "Stop",
        "tip_title": "Hint",
        "tip_remote": "Select an rclone remote. Use Tools → List/Select to pick one. Example: myremote.",
        "tip_path": "Browse inside the remote. Click List to load contents, Up to go one level up. Example: Photos/2024.",
        "tip_local": "Choose a local folder to sync with the selected remote path. Example: ~/YandexDisk/Photos.",
        "tip_choose": "Open a directory picker to choose local target. Example: select ~/YandexDisk.",
        "tip_create_folder": "Create the local target folder if it doesn't exist. Example: make ~/YandexDisk/Docs.",
        "tip_add_pair": "Add a sync pair: current remote path ↔ local folder. Example: myremote:Docs ↔ ~/YandexDisk/Docs.",
        "tip_pairs": "Right-click a pair for actions: Preview (dry-run), Init (--resync), Sync (real), Remove.",
        "tip_include": "Include pattern for rclone filters (e.g., *.jpg or Docs/**).",
        "tip_exclude": "Exclude pattern for rclone filters (e.g., *.tmp or Cache/**).",
        "tip_include_from": "Path to file with include patterns (one per line). Example file: patterns.txt with lines: *.jpg\nDocs/**",
        "tip_exclude_from": "Path to file with exclude patterns (one per line). Example: .rclone-ignore.",
        "tip_bwlimit": "Bandwidth limit (e.g., 10M, 1G).",
        "tip_transfers": "Number of parallel transfers. Example: 4.",
        "tip_checkers": "Number of parallel checkers. Example: 8.",
        "tip_actions": "Preview simulates changes; Init performs first-time --resync; Sync performs real bisync; Stop cancels running process.",
        "tip_refresh": "Reload the list of available remotes from rclone.",
        "tip_list": "List the contents of the current path inside the selected remote.",
        "tip_up": "Go one level up in the current path.",
        "tip_preview": "Run rclone bisync --dry-run to preview planned changes without modifying files.",
        "tip_init": "Initialize a pair using rclone bisync --resync (first-time run to align both sides).",
        "tip_sync": "Run real rclone bisync to synchronize changes both ways.",
        "tip_stop": "Request to stop the currently running rclone process.",
        "quick_help": """Top: choose remote and path (List/Up).\nMiddle: choose Local target, then Add pair.\nPairs: right-click actions.\nOptions: filters and performance.\nFile → Save log. Tools → Create/List remotes.""",
        "btn_select": "Select",
        "tip_select": "Select the highlighted entry: folder or file path will be placed in Path.",
        "ctx_use_folder": "Add folder to path",
        "ctx_include_file": "Add file to path",
        "btn_reset": "Reset",
    },
    "ru": {
        "title": "Rclone Yandex Disk – выборочная двусторонняя синхронизация",
        "menu_file": "Файл",
        "menu_tools": "Инструменты",
        "menu_help": "Справка",
        "menu_lang": "Язык",
        "file_open_rclone_config": "Открыть rclone config…",
        "file_detect_rclone_conf": "Путь к rclone.conf",
        "file_save_log": "Сохранить лог…",
        "file_quit": "Выход",
        "tools_create_remote": "Создать remote (мастер)",
        "tools_list_select": "Список/выбор remote…",
        "tools_set_default": "Сделать remote по умолчанию…",
        "help_quick": "Краткая справка",
        "lang_ru": "Русский",
        "lang_en": "English",
        "frame_remote": "Обозреватель удалённого хранилища",
        "frame_pairs": "Сборка пар синхронизации (удалённый ↔ локальный)",
        "frame_selected": "Выбранные пары",
        "frame_opts": "Дополнительные опции rclone",
        "frame_logs": "Вывод / Логи (rclone -vv)",
        "label_remote": "Удалённый:",
        "label_path": "Путь:",
        "btn_refresh": "Обновить",
        "btn_list": "Показать",
        "btn_up": "Вверх",
        "label_local": "Локальная папка:",
        "btn_choose": "Выбрать…",
        "btn_create_folder": "Создать папку",
        "btn_add_pair": "Добавить пару из текущего пути",
        "opt_include": "--include:",
        "opt_exclude": "--exclude:",
        "opt_include_from": "--include-from:",
        "opt_exclude_from": "--exclude-from:",
        "opt_bwlimit": "--bwlimit:",
        "opt_transfers": "--transfers:",
        "opt_checkers": "--checkers:",
        "act_preview_all": "Предпросмотр (все)",
        "act_init_all": "Инициализация (все)",
        "act_sync_all": "Синхронизировать (все)",
        "act_stop": "Остановить",
        "tip_title": "Подсказка",
        "tip_remote": "Выберите remote rclone. Меню Инструменты → Список/выбор — для смены. Пример: myremote.",
        "tip_path": "Переход по каталогу внутри удалённого. Нажмите Показать для загрузки, Вверх — на уровень выше. Пример: Photos/2024.",
        "tip_local": "Укажите локальную папку для синхронизации с выбранным путём в облаке. Пример: ~/YandexDisk/Photos.",
        "tip_choose": "Открыть диалог выбора локальной папки. Пример: выбрать ~/YandexDisk.",
        "tip_create_folder": "Создать локальную папку, если она отсутствует. Пример: ~/YandexDisk/Docs.",
        "tip_add_pair": "Добавить пару синхронизации: текущий путь в облаке ↔ локальная папка. Пример: myremote:Docs ↔ ~/YandexDisk/Docs.",
        "tip_pairs": "ПКМ по паре: Предпросмотр (dry-run), Инициализация (--resync), Синхронизация (реально), Удалить.",
        "tip_include": "Шаблон включения для фильтров (например, *.jpg или Docs/**).",
        "tip_exclude": "Шаблон исключения для фильтров (например, *.tmp или Cache/**).",
        "tip_include_from": "Путь к файлу с шаблонами включения (по одному в строке). Пример: patterns.txt со строками: *.jpg\nDocs/**",
        "tip_exclude_from": "Путь к файлу с шаблонами исключения (по одному в строке). Пример: .rclone-ignore.",
        "tip_bwlimit": "Ограничение скорости (например, 10M, 1G).",
        "tip_transfers": "Количество параллельных передач. Пример: 4.",
        "tip_checkers": "Количество параллельных проверок. Пример: 8.",
        "tip_actions": "Предпросмотр — симуляция; Инициализация — первичный --resync; Синхронизация — реальный bisync; Остановить — отмена процесса.",
        "tip_refresh": "Обновить список доступных remotes из rclone.",
        "tip_list": "Показать содержимое текущего пути внутри выбранного удалённого.",
        "tip_up": "Подняться на один уровень выше в текущем пути.",
        "tip_preview": "Выполнить rclone bisync --dry-run, чтобы увидеть план изменений без применения.",
        "tip_init": "Инициализировать пару с помощью rclone bisync --resync (первичный запуск для выравнивания).",
        "tip_sync": "Выполнить реальный rclone bisync для двусторонней синхронизации.",
        "tip_stop": "Запросить остановку текущего процесса rclone.",
        "quick_help": """Вверху: выбор удалённого и пути (Показать/Вверх).\nСередина: выберите локальную папку и добавьте пару.\nПары: ПКМ для действий.\nОпции: фильтры и производительность.\nФайл → Сохранить лог. Инструменты → Создать/Список remotes.""",
        "btn_select": "Выбрать",
        "tip_select": "Выбрать выделенный элемент: путь до папки или файла будет подставлен в поле Путь.",
        "ctx_use_folder": "Добавить папку в Путь",
        "ctx_include_file": "Добавить файл в Путь",
        "btn_reset": "Сброс",
    }
}

# ---------------------------- Utilities ----------------------------

RCLONE_BIN = os.environ.get("RCLONE_BIN", "rclone")
DEFAULT_REMOTE_NAME = os.environ.get("RCLONE_REMOTE", "")


def run_cmd(args: List[str], capture: bool = True, cwd: Optional[str] = None, env: Optional[dict] = None) -> Tuple[
    int, str, str]:
    """Run a command and return (code, stdout, stderr)."""
    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE if capture else None,
                                stderr=subprocess.PIPE if capture else None,
                                cwd=cwd, env=env, text=True
                                )
        out, err = proc.communicate()
        return proc.returncode, out or "", err or ""
    except FileNotFoundError:
        return 127, "", f"Command not found: {args[0]}"


def have_rclone() -> bool:
    code, _, _ = run_cmd([RCLONE_BIN, "version"])  # not capturing version text
    return code == 0


def rclone_config_file() -> Optional[str]:
    code, out, _ = run_cmd([RCLONE_BIN, "config", "file"])  # prints path lines
    if code != 0:
        return None
    for line in out.splitlines():
        line = line.strip()
        if line and os.path.exists(line):
            return line
    # rclone prints: "Configuration file is stored at: /path/to/rclone.conf"
    for line in out.splitlines():
        if ":" in line:
            cand = line.split(":", 1)[1].strip()
            if os.path.exists(cand):
                return cand
    return None


# Bridge to rclone_service for listings

def list_remotes() -> List[str]:
    return rclone_service.list_remotes()


def lsf_dirs(remote: str, path: str) -> Tuple[int, List[str], str]:
    code, dirs, err = rclone_service.lsf(remote, path, dirs_only=True)
    return code, dirs, err


def lsf_all(remote: str, path: str) -> Tuple[int, List[str], str]:
    return rclone_service.lsf(remote, path, dirs_only=False)


# Bisync helper

def rclone_bisync(path1: str, path2: str, dry_run: bool = False, resync: bool = False,
                  extra_args: Optional[List[str]] = None,
                  log_queue: Optional[queue.Queue] = None) -> None:
    """Run rclone bisync in background and stream logs to queue if provided."""
    def consumer(line: str) -> None:
        if log_queue is not None:
            log_queue.put(line)
    rclone_service.bisync(path1, path2, dry_run=dry_run, resync=resync, extra_args=extra_args, log_consumer=consumer)


@dataclass
class SyncPair:
    remote: str
    remote_path: str  # e.g. "Photos/2024"
    local_path: str

    def src(self) -> str:
        # For rclone bisync, Path1 can be the remote side
        if self.remote_path:
            return f"{self.remote}:{self.remote_path}"
        return f"{self.remote}:"

    def dst(self) -> str:
        return self.local_path

    def label(self) -> str:
        rp = self.remote_path or "/"
        return f"{self.remote}:{rp}  ↔  {self.local_path}"

    def key(self) -> str:
        return f"{self.remote}|{self.remote_path}|{self.local_path}"


def _spawn_terminal(command: str) -> bool:
    """Try to open a new terminal window to run command; keep it open after exit.
    Returns True if a terminal was started, else False.
    """
    term = os.environ.get("TERMINAL", "")
    candidates = []
    if term:
        candidates.append(term)
    candidates += ["konsole", "gnome-terminal", "xterm"]

    def start(cmd_list):
        try:
            subprocess.Popen(cmd_list)
            return True
        except Exception:
            return False

    # Prefer konsole
    for t in candidates:
        if "konsole" in t:
            return start([t, "--noclose", "-e", "bash", "-lc", command])
    # gnome-terminal
    for t in candidates:
        if "gnome-terminal" in t:
            return start([t, "--", "bash", "-lc", f"{command}; echo; read -n1 -p 'Press any key to close…' _ "])  # noqa: E501
    # xterm
    for t in candidates:
        if "xterm" in t:
            return start([t, "-hold", "-e", "sh", "-lc", command])
    # Fallback: try generic terminal if specified
    if term:
        return start([term, "-e", command])
    return False


# ---------------------------- GUI ----------------------------

def _open_rclone_config():
    # Prefer opening in a terminal with RCLONE_BROWSER=xdg-open
    cmd = "RCLONE_BROWSER=xdg-open rclone config"
    if _spawn_terminal(cmd):
        return
    # Fallbacks as before
    term = os.environ.get("TERMINAL")
    if term:
        try:
            subprocess.Popen([term, "-e", cmd])
            return
        except Exception:
            pass
    try:
        import shutil  # ensure available in this scope
        if shutil.which("xterm"):
            subprocess.Popen(["xterm", "-hold", "-e", "sh", "-lc", cmd])  # type: ignore
            return
    except Exception:
        pass
    messagebox.showinfo("rclone config", "Run `rclone config` in your terminal to configure remotes.")


def _show_config_path():
    path = rclone_config_file()
    if path:
        messagebox.showinfo("rclone.conf", f"Using config:\n{path}")
    else:
        messagebox.showwarning("rclone.conf", "Could not locate rclone.conf")


def _show_quick_help():
    messagebox.showinfo(
        "Quick Help",
        """Краткая справка:
- Вверху: выбор remote и путь; List — показать содержимое; Up — подняться на уровень выше.
- Средняя секция: Local target — локальная папка синхронизации; Choose… — выбор; Create folder — создать папку.
- Add pair from current path — добавляет пару текущего пути облака ↔ выбранная локальная папка.
- Список пар (ПКМ): Preview (dry-run), Init (resync), Sync, Remove.
- Опции: include/exclude и include-from/exclude-from (файлы шаблонов), bwlimit, transfers, checkers.
- File → Save log… — сохранить лог; Tools → Create remote — открыть мастер и создать remote.
""",
    )


class RcloneGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        # Load settings
        try:
            settings = config_manager.load_settings()
        except Exception:
            settings = {}
        self.lang: str = settings.get("language", "ru") if settings.get("language", "ru") in ("ru", "en") else "ru"

        self.title(self._tr("title"))
        self.geometry("1280x900")
        try:
            style = ttk.Style(self)
            style.configure("TButton", padding=(6, 4))
            style.configure("TLabel", padding=(1, 0))
            style.configure("TLabelframe", padding=(UI_PADX, UI_PADY))
        except Exception:
            pass
        self.minsize(1200, 820)

        if not have_rclone():
            messagebox.showerror("rclone not found", "rclone is not installed or not in PATH.")

        default_remote = settings.get("default_remote", DEFAULT_REMOTE_NAME)

        self.remote_var = tk.StringVar(value=default_remote)
        self.path_var = tk.StringVar(value="")
        self.local_target_var = tk.StringVar(value=os.path.expanduser("~/YandexDisk"))

        self.include_var = tk.StringVar(value="")
        self.exclude_var = tk.StringVar(value="")
        self.include_from_var = tk.StringVar(value="")
        self.exclude_from_var = tk.StringVar(value="")
        self.bwlimit_var = tk.StringVar(value="")
        self.transfers_var = tk.StringVar(value="4")
        self.checkers_var = tk.StringVar(value="8")

        self.pairs: List[SyncPair] = []

        self._build_menu()
        self._build_layout()
        self._refresh_remotes()
        self._first_run_setup()
        self._load_pairs_from_config()

    def _tr(self, key: str) -> str:
        return I18N.get(self.lang, I18N["ru"]).get(key, key)

    def _switch_language(self, lang: str):
        if lang not in ("ru", "en"):
            return
        self.lang = lang
        try:
            s = config_manager.load_settings()
        except Exception:
            s = {}
        s["language"] = lang
        try:
            config_manager.save_settings(s)
        except Exception:
            pass
        self._apply_language()

    def _apply_language(self):
        # Title
        self.title(self._tr("title"))
        # Rebuild menu (simplest)
        # Запоминаем текущую геометрию, чтобы избежать мерцаний/пропажи меню
        try:
            geom = self.geometry()
        except Exception:
            geom = None
        self._build_menu()
        # Frames
        self.top_frame["text"] = self._tr("frame_remote")
        self.mid_frame["text"] = self._tr("frame_pairs")
        self.pairs_frame["text"] = self._tr("frame_selected")
        self.opts_frame["text"] = self._tr("frame_opts")
        self.out_frame["text"] = self._tr("frame_logs")
        # Top area
        self.lbl_remote.config(text=self._tr("label_remote"))
        self.btn_refresh.config(text=self._tr("btn_refresh"))
        self.lbl_path.config(text=self._tr("label_path"))
        self.btn_list.config(text=self._tr("btn_list"))
        self.btn_up.config(text=self._tr("btn_up"))
        # Mid
        self.lbl_local.config(text=self._tr("label_local"))
        self.btn_choose.config(text=self._tr("btn_choose"))
        self.btn_create_folder.config(text=self._tr("btn_create_folder"))
        self.btn_add_pair.config(text=self._tr("btn_add_pair"))
        # Opts
        self.lbl_include.config(text=self._tr("opt_include"))
        self.lbl_exclude.config(text=self._tr("opt_exclude"))
        self.lbl_include_from.config(text=self._tr("opt_include_from"))
        self.lbl_exclude_from.config(text=self._tr("opt_exclude_from"))
        self.lbl_bwlimit.config(text=self._tr("opt_bwlimit"))
        self.lbl_transfers.config(text=self._tr("opt_transfers"))
        self.lbl_checkers.config(text=self._tr("opt_checkers"))
        # Actions
        self.btn_preview_all.config(text=self._tr("act_preview_all"))
        self.btn_init_all.config(text=self._tr("act_init_all"))
        self.btn_sync_all.config(text=self._tr("act_sync_all"))
        self.btn_stop.config(text=self._tr("act_stop"))
        # Ensure redraw
        try:
            self.update_idletasks()
            if geom:
                self.geometry(geom)
        except Exception:
            pass

    # ---- Menu ----
    def _build_menu(self):
        menubar = tk.Menu(self)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label=self._tr("file_open_rclone_config"), command=_open_rclone_config)
        m_file.add_command(label=self._tr("file_detect_rclone_conf"), command=_show_config_path)
        m_file.add_separator()
        m_file.add_command(label=self._tr("file_save_log"), command=self._save_log)
        m_file.add_separator()
        m_file.add_command(label=self._tr("file_quit"), command=self.destroy)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label=self._tr("tools_create_remote"), command=_open_rclone_config)
        m_tools.add_command(label=self._tr("tools_list_select"), command=self._list_remotes_dialog)
        m_tools.add_command(label=self._tr("tools_set_default"), command=self._set_default_remote)

        m_lang = tk.Menu(menubar, tearoff=0)
        m_lang.add_command(label=self._tr("lang_ru"), command=lambda: self._switch_language("ru"))
        m_lang.add_command(label=self._tr("lang_en"), command=lambda: self._switch_language("en"))

        m_help = tk.Menu(menubar, tearoff=0)
        m_help.add_command(label=self._tr("help_quick"), command=_show_quick_help)

        menubar.add_cascade(label=self._tr("menu_file"), menu=m_file)
        menubar.add_cascade(label=self._tr("menu_tools"), menu=m_tools)
        menubar.add_cascade(label=self._tr("menu_lang"), menu=m_lang)
        menubar.add_cascade(label=self._tr("menu_help"), menu=m_help)
        self.config(menu=menubar)
        self.menubar = menubar

    # ---- Layout ----
    def _build_layout(self):
        root = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

        # Top: remote selector and path browser
        self.top_frame = ttk.LabelFrame(root, text=self._tr("frame_remote"))
        self.top_frame.pack(fill=tk.BOTH, expand=False, padx=UI_PADX, pady=UI_PADY)

        self.lbl_remote = ttk.Label(self.top_frame, text=self._tr("label_remote"))
        self.lbl_remote.grid(row=0, column=0, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.remote_combo = ttk.Combobox(self.top_frame, textvariable=self.remote_var, state="readonly")
        self.remote_combo.grid(row=0, column=1, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.btn_refresh = ttk.Button(self.top_frame, text=self._tr("btn_refresh"), command=self._refresh_remotes)
        self.btn_refresh.grid(row=0, column=2, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_refresh")).grid(row=0, column=3, padx=HELP_PADX, pady=UI_PADY)

        self.lbl_path = ttk.Label(self.top_frame, text=self._tr("label_path"))
        self.lbl_path.grid(row=0, column=4, sticky="e", padx=UI_PADX, pady=UI_PADY)
        self.path_entry = ttk.Entry(self.top_frame, textvariable=self.path_var, width=40)
        self.path_entry.grid(row=0, column=5, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.btn_list = ttk.Button(self.top_frame, text=self._tr("btn_list"), command=self._refresh_remote_list)
        self.btn_list.grid(row=0, column=6, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_list")).grid(row=0, column=7, padx=HELP_PADX, pady=UI_PADY)
        self.btn_up = ttk.Button(self.top_frame, text=self._tr("btn_up"), command=self._remote_up)
        self.btn_up.grid(row=0, column=8, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_up")).grid(row=0, column=9, padx=HELP_PADX, pady=UI_PADY)
        # New: Reset button (go root and list)
        self.btn_reset = ttk.Button(self.top_frame, text=self._tr("btn_reset"), command=self._reset_remote_path)
        self.btn_reset.grid(row=0, column=10, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_select")).grid(row=0, column=11, padx=HELP_PADX, pady=UI_PADY)

        self.remote_tree = ttk.Treeview(self.top_frame, columns=("name", "type"), show="headings", height=8)
        self.remote_tree.heading("name", text="Name")
        self.remote_tree.heading("type", text="Type")
        self.remote_tree.grid(row=1, column=0, columnspan=12, sticky="nsew", padx=UI_PADX, pady=UI_PADY)
        self.top_frame.grid_columnconfigure(5, weight=1)
        self.top_frame.grid_rowconfigure(1, weight=1)

        self.remote_tree.bind("<Double-1>", self._remote_tree_open)
        self.remote_tree.bind("<Button-3>", self._remote_tree_context)

        # Middle: pair builder
        self.mid_frame = ttk.LabelFrame(root, text=self._tr("frame_pairs"))
        self.mid_frame.pack(fill=tk.X, expand=False, padx=UI_PADX, pady=UI_PADY)

        self.lbl_local = ttk.Label(self.mid_frame, text=self._tr("label_local"))
        self.lbl_local.grid(row=0, column=0, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.local_entry = ttk.Entry(self.mid_frame, textvariable=self.local_target_var, width=50)
        self.local_entry.grid(row=0, column=1, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.btn_choose = ttk.Button(self.mid_frame, text=self._tr("btn_choose"), command=self._choose_local)
        self.btn_choose.grid(row=0, column=2, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_choose")).grid(row=0, column=3, padx=HELP_PADX, pady=UI_PADY)
        self.btn_create_folder = ttk.Button(self.mid_frame, text=self._tr("btn_create_folder"), command=self._create_local_folder)
        self.btn_create_folder.grid(row=0, column=4, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_create_folder")).grid(row=0, column=5, padx=HELP_PADX, pady=UI_PADY)
        self.btn_add_pair = ttk.Button(self.mid_frame, text=self._tr("btn_add_pair"), command=self._add_pair_from_path)
        self.btn_add_pair.grid(row=0, column=6, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_add_pair")).grid(row=0, column=7, padx=HELP_PADX, pady=UI_PADY)
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_local")).grid(row=0, column=8, padx=HELP_PADX, pady=UI_PADY)

        # Pairs list
        self.pairs_frame = ttk.LabelFrame(root, text=self._tr("frame_selected"))
        self.pairs_frame.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

        self.pairs_list = tk.Listbox(self.pairs_frame, height=8)
        self.pairs_list.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)
        self.pairs_list.bind("<Button-3>", self._pairs_context_menu)
        ttk.Button(self.pairs_frame, text="?", width=2, command=lambda: self._show_tip("tip_pairs")).pack(anchor="ne", padx=UI_PADX)

        # Bottom: options + actions
        self.opts_frame = ttk.LabelFrame(root, text=self._tr("frame_opts"))
        self.opts_frame.pack(fill=tk.X, expand=False, padx=UI_PADX, pady=UI_PADY)

        self.lbl_include = ttk.Label(self.opts_frame, text=self._tr("opt_include"))
        self.lbl_include.grid(row=0, column=0, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.include_var, width=36).grid(row=0, column=1, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_include")).grid(row=0, column=2, padx=HELP_PADX, pady=UI_PADY)

        self.lbl_exclude = ttk.Label(self.opts_frame, text=self._tr("opt_exclude"))
        self.lbl_exclude.grid(row=0, column=3, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.exclude_var, width=36).grid(row=0, column=4, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_exclude")).grid(row=0, column=5, padx=HELP_PADX, pady=UI_PADY)

        self.lbl_include_from = ttk.Label(self.opts_frame, text=self._tr("opt_include_from"))
        self.lbl_include_from.grid(row=1, column=0, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.include_from_var, width=36).grid(row=1, column=1, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_include_from")).grid(row=1, column=2, padx=HELP_PADX, pady=UI_PADY)

        self.lbl_exclude_from = ttk.Label(self.opts_frame, text=self._tr("opt_exclude_from"))
        self.lbl_exclude_from.grid(row=1, column=3, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.exclude_from_var, width=36).grid(row=1, column=4, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_exclude_from")).grid(row=1, column=5, padx=HELP_PADX, pady=UI_PADY)

        self.lbl_bwlimit = ttk.Label(self.opts_frame, text=self._tr("opt_bwlimit"))
        self.lbl_bwlimit.grid(row=2, column=0, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.bwlimit_var, width=20).grid(row=2, column=1, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_bwlimit")).grid(row=2, column=2, padx=HELP_PADX, pady=UI_PADY)

        self.lbl_transfers = ttk.Label(self.opts_frame, text=self._tr("opt_transfers"))
        self.lbl_transfers.grid(row=2, column=3, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.transfers_var, width=8).grid(row=2, column=4, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_transfers")).grid(row=2, column=5, padx=HELP_PADX, pady=UI_PADY)

        self.lbl_checkers = ttk.Label(self.opts_frame, text=self._tr("opt_checkers"))
        self.lbl_checkers.grid(row=2, column=6, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.checkers_var, width=8).grid(row=2, column=7, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_checkers")).grid(row=2, column=8, padx=HELP_PADX, pady=UI_PADY)

        actions = ttk.Frame(root)
        actions.pack(fill=tk.X, padx=UI_PADX, pady=UI_PADY)

        self.btn_preview_all = ttk.Button(actions, text=self._tr("act_preview_all"), command=self._preview_all)
        self.btn_preview_all.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_preview")).pack(side=tk.LEFT, padx=HELP_PADX)
        self.btn_init_all = ttk.Button(actions, text=self._tr("act_init_all"), command=self._init_all)
        self.btn_init_all.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_init")).pack(side=tk.LEFT, padx=HELP_PADX)
        self.btn_sync_all = ttk.Button(actions, text=self._tr("act_sync_all"), command=self._sync_all)
        self.btn_sync_all.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_sync")).pack(side=tk.LEFT, padx=HELP_PADX)
        self.btn_stop = ttk.Button(actions, text=self._tr("act_stop"), command=self._stop_active)
        self.btn_stop.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_stop")).pack(side=tk.LEFT, padx=HELP_PADX)

        # Log/output pane
        self.out_frame = ttk.LabelFrame(root, text=self._tr("frame_logs"))
        self.out_frame.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

        self.output = tk.Text(self.out_frame, height=9)
        self.output.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

    def _show_tip(self, key: str):
        messagebox.showinfo(self._tr("tip_title"), self._tr(key))

    # ---- Remote helpers ----
    def _refresh_remotes(self):
        rems = list_remotes()
        self.remote_combo["values"] = rems
        if rems and self.remote_var.get() not in rems:
            self.remote_var.set(rems[0])

    def _remote_up(self):
        path = self.path_var.get().strip()
        if not path:
            return
        parts = [p for p in path.split("/") if p]
        if parts:
            parts = parts[:-1]
        self.path_var.set("/".join(parts))
        self._refresh_remote_list()

    def _refresh_remote_list(self):
        for row in self.remote_tree.get_children():
            self.remote_tree.delete(row)
        remote = self.remote_var.get().strip()
        path = self.path_var.get().strip()
        code, items, err = lsf_all(remote, path)
        if code != 0:
            messagebox.showinfo(
                "rclone: listing unavailable",
                "Не удалось получить список из облака. Проверьте rclone.conf и наличие remote.\n\n"
                "Откройте Help → Quick Help или Tools → Create remote, либо запустите rclone config.",
            )
            return
        for ent in items:
            name = ent.rstrip("/")
            typ = "dir" if ent.endswith("/") else "file"
            self.remote_tree.insert("", tk.END, values=(name, typ))

    # ---- Helpers for file-targeted bisync ----
    def _split_parent_name(self, rpath: str) -> Tuple[str, str]:
        parts = [p for p in rpath.split('/') if p]
        if not parts:
            return "", ""
        parent = "/".join(parts[:-1])
        name = parts[-1]
        return parent, name

    def _adjust_for_file_if_needed(self, remote: str, rpath: str, extra: List[str]) -> Tuple[str, List[str], bool]:
        # If rpath seems to point to a file, convert to parent dir + include filter
        if not rpath:
            return rpath, extra, False
        parent, name = self._split_parent_name(rpath)
        if not name:
            return rpath, extra, False
        code, items, _ = lsf_all(remote, parent)
        if code != 0:
            return rpath, extra, False
        # items contain entries like 'subdir/' or 'filename'
        if name in [i.rstrip('/') for i in items] and not any(i == name + '/' for i in items):
            # Detected a file
            new_extra = list(extra)
            new_extra += ["--include", name]
            return parent, new_extra, True
        return rpath, extra, False

    def _remote_tree_open(self, event):
        sel = self.remote_tree.selection()
        if not sel:
            return
        name, typ = self.remote_tree.item(sel[0], "values")
        cur = self.path_var.get().strip()
        if typ == "dir":
            newp = f"{cur}/{name}" if cur else name
            self.path_var.set(newp)
            self._refresh_remote_list()
        else:
            # Для файлов: формируем полный путь с именем файла в поле Path
            newp = f"{cur}/{name}" if cur else name
            self.path_var.set(newp)

    def _select_from_tree(self):
        sel = self.remote_tree.selection()
        if not sel:
            messagebox.showinfo(self._tr("tip_title"), self._tr("tip_select"))
            return
        name, typ = self.remote_tree.item(sel[0], "values")
        cur = self.path_var.get().strip()
        if typ == "dir":
            newp = f"{cur}/{name}" if cur else name
            self.path_var.set(newp)
        else:
            # файл: добавить имя файла в Path
            newp = f"{cur}/{name}" if cur else name
            self.path_var.set(newp)

    def _reset_remote_path(self):
        self.path_var.set("")
        self._refresh_remote_list()

    def _remote_tree_context(self, event):
        # Build context menu for the tree
        sel = self.remote_tree.selection()
        if not sel:
            return
        name, typ = self.remote_tree.item(sel[0], "values")
        menu = tk.Menu(self, tearoff=0)
        if typ == "dir":
            menu.add_command(label=self._tr("ctx_use_folder"), command=lambda: self._select_from_tree())
        else:
            menu.add_command(label=self._tr("ctx_include_file"), command=lambda: self._select_from_tree())
        menu.tk_popup(event.x_root, event.y_root)

    # ---- Pair management ----
    def _choose_local(self):
        d = filedialog.askdirectory(initialdir=os.path.expanduser("~"), title="Choose local target folder")
        if d:
            self.local_target_var.set(d)

    def _create_local_folder(self):
        path = self.local_target_var.get().strip()
        if not path:
            messagebox.showwarning("Local folder", "Укажите путь к локальной папке в поле Local target.")
            return
        try:
            os.makedirs(os.path.expanduser(path), exist_ok=True)
            messagebox.showinfo("Local folder", f"Папка создана/существует:\n{os.path.expanduser(path)}")
        except Exception as e:
            messagebox.showerror("Local folder", f"Не удалось создать папку:\n{e}")

    def _add_pair_from_path(self):
        remote = self.remote_var.get().strip()
        rpath = self.path_var.get().strip()
        lpath = self.local_target_var.get().strip()
        if not lpath:
            messagebox.showwarning("Local path required", "Choose a local target folder first.")
            return
        # Ensure folder exists
        if not os.path.exists(os.path.expanduser(lpath)):
            if messagebox.askyesno("Create folder?", f"Папка {lpath} не существует. Создать?"):
                try:
                    os.makedirs(os.path.expanduser(lpath), exist_ok=True)
                except Exception as e:
                    messagebox.showerror("Create folder", f"Не удалось создать папку:\n{e}")
                    return
            else:
                return
        pair = SyncPair(remote=remote, remote_path=rpath, local_path=lpath)
        self.pairs.append(pair)
        self.pairs_list.insert(tk.END, pair.label())
        self._save_pairs_to_config()

    def _pairs_context_menu(self, event):
        idx = self.pairs_list.nearest(event.y)
        if idx < 0 or idx >= len(self.pairs):
            return
        self.pairs_list.selection_clear(0, tk.END)
        self.pairs_list.selection_set(idx)

        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Preview (dry-run)", command=lambda i=idx: self._preview_pair(i))
        menu.add_command(label="Init (resync)", command=lambda i=idx: self._init_pair(i))
        menu.add_command(label="Sync now", command=lambda i=idx: self._sync_pair(i))
        menu.add_separator()
        menu.add_command(label="Create systemd timer…", command=lambda i=idx: self._create_systemd_timer(i))
        menu.add_command(label="Remove systemd timer…", command=lambda i=idx: self._remove_systemd_timer(i))
        menu.add_separator()
        menu.add_command(label="Remove", command=lambda i=idx: self._remove_pair(i))
        menu.tk_popup(event.x_root, event.y_root)

    def _remove_pair(self, idx: int):
        del self.pairs[idx]
        self.pairs_list.delete(idx)
        self._save_pairs_to_config()

    # ---- Options serialization ----
    def _collect_extra_args(self) -> List[str]:
        args: List[str] = []
        inc = self.include_var.get().strip()
        exc = self.exclude_var.get().strip()
        incf = self.include_from_var.get().strip()
        excf = self.exclude_from_var.get().strip()
        bw = self.bwlimit_var.get().strip()
        transfers = self.transfers_var.get().strip()
        checkers = self.checkers_var.get().strip()

        if inc:
            args += ["--include", inc]
        if exc:
            args += ["--exclude", exc]
        if incf:
            args += ["--include-from", incf]
        if excf:
            args += ["--exclude-from", excf]
        if bw:
            args += ["--bwlimit", bw]
        if transfers:
            args += ["--transfers", transfers]
        if checkers:
            args += ["--checkers", checkers]
        return args

    # ---- Preview/Sync actions ----
    def _preview_pair(self, idx: int):
        pair = self.pairs[idx]
        # Check initialization state from config
        inited = False
        try:
            for pd in config_manager.load_pairs():
                if pd.get("remote") == pair.remote and pd.get("remote_path","") == pair.remote_path and pd.get("local_path") == pair.local_path:
                    inited = bool(pd.get("initialized", False))
                    break
        except Exception:
            pass
        if not inited:
            # Offer init-first choices
            if not messagebox.askyesno(
                "Pair not initialized",
                "Эта пара ещё не инициализирована для bisync. Выполнить первичную инициализацию (resync)?\n\nYes — выполнить Init (resync)\nNo — показать сухой прогон Init (резюме)"
            ):
                # Dry-run Init (resync) to show plan
                self._append_output(f"\n=== DRY-RUN INIT (bisync --resync): {pair.label()} ===\n")
                qlog: queue.Queue = queue.Queue()
                extra = self._collect_extra_args()
                # Adjust if path points to a file
                adj_path, adj_extra, _ = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
                def run_with_cb():
                    rclone_service.bisync(f"{pair.remote}:{adj_path}", pair.dst(), dry_run=True, resync=True,
                                           extra_args=adj_extra,
                                           log_consumer=lambda line: qlog.put(line),
                                           completion_callback=lambda rc: (qlog.put("\n[note] Это был сухой прогон инициализации. Для реальной инициализации выберите Init.\n"), qlog.put(None)))
                threading.Thread(target=run_with_cb, daemon=True).start()
                self._drain_log_queue(qlog)
                return
        # Normal preview for initialized
        self._append_output(f"\n=== DRY-RUN (bisync): {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        adj_path, adj_extra, _ = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
        threading.Thread(target=lambda: rclone_service.bisync(f"{pair.remote}:{adj_path}", pair.dst(), dry_run=True, resync=False, extra_args=adj_extra, log_consumer=lambda line: qlog.put(line), completion_callback=lambda rc: (qlog.put(f"\n[exit code {rc}]\n"), qlog.put(None))), daemon=True).start()
        self._drain_log_queue(qlog)

    def _init_pair(self, idx: int):
        if not messagebox.askyesno("Confirm init (resync)", "This will perform bisync --resync to initialize state. Continue?"):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n=== INIT (bisync --resync): {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        adj_path, adj_extra, _ = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
        def on_done(rc: int):
            # Mark as initialized on success (rc==0)
            if rc == 0:
                try:
                    items = config_manager.load_pairs()
                    for it in items:
                        if it.get("remote") == pair.remote and it.get("remote_path","") == pair.remote_path and it.get("local_path") == pair.local_path:
                            it["initialized"] = True
                    config_manager.save_pairs(items)
                except Exception:
                    pass
        def run_with_cb():
            rclone_service.bisync(f"{pair.remote}:{adj_path}", pair.dst(), dry_run=False, resync=True,
                                   extra_args=adj_extra,
                                   log_consumer=lambda line: qlog.put(line),
                                   completion_callback=lambda rc: (qlog.put(f"\n[exit code {rc}]\n"), qlog.put(None), on_done(rc)))
        threading.Thread(target=run_with_cb, daemon=True).start()
        self._drain_log_queue(qlog)

    def _sync_pair(self, idx: int):
        if not messagebox.askyesno("Confirm sync", "This will perform real bisync (may delete or upload files). Continue?"):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n=== SYNC NOW (bisync): {pair.label()} ===\n")
        qlog: queue.Queue = queue.Queue()
        extra = self._collect_extra_args()
        adj_path, adj_extra, is_file = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
        # For file-targeted sync, offer to bypass safety abort with --force
        if is_file:
            if messagebox.askyesno("File sync",
                                   "Вы выбрали синхронизацию одного файла. rclone bisync иногда прерывается по safety abort, когда все файлы в выборке изменены. Запустить с --force?\n\nYes — добавить --force\nNo — без --force"):
                adj_extra = list(adj_extra) + ["--force"]
        threading.Thread(target=lambda: rclone_service.bisync(f"{pair.remote}:{adj_path}", pair.dst(), dry_run=False, resync=False, extra_args=adj_extra, log_consumer=lambda line: qlog.put(line), completion_callback=lambda rc: (qlog.put(f"\n[exit code {rc}]\n"), qlog.put(None))), daemon=True).start()
        self._drain_log_queue(qlog)

    # ---- systemd timer creation ----
    def _create_systemd_timer(self, idx: int):
        pair = self.pairs[idx]
        # Hints and warnings
        messagebox.showinfo(
            "Автосинхронизация (systemd)",
            "Таймер будет периодически запускать rclone bisync.\n\n"
            "Рекомендации по интервалу:\n"
            "- ≥ 1m — безопасно для большинства случаев\n"
            "- 30s — допустимо, но следите за нагрузкой\n"
            "- 5–10s — не рекомендуется: высокая нагрузка и риск пересечений запусков\n",
        )
        # Ask interval
        default_interval = "1m"  # разумный минимум; 5-10s слишком часто для bisync
        interval = simpledialog.askstring(
            title="systemd timer interval",
            prompt="Укажите интервал запуска (например, 30s, 1m, 5m, 15m). По умолчанию 1m:",
            initialvalue=default_interval,
            parent=self,
        )
        if not interval:
            return
        interval = interval.strip()
        # Simple validation
        import re
        if not re.fullmatch(r"\d+[smh]", interval):
            messagebox.showerror("Интервал", "Неверный формат интервала. Используйте N[s|m|h], например: 30s, 1m, 5m, 1h")
            return
        # Warn if too frequent
        if interval.endswith("s"):
            try:
                seconds = int(interval[:-1])
                if seconds < 30:
                    if not messagebox.askyesno(
                        "Частые запуски",
                        "Интервал менее 30s может вызывать высокий расход ресурсов и конфликты. Продолжить?",
                    ):
                        return
            except Exception:
                pass
        # Compose rclone command
        extra = self._collect_extra_args()
        adj_path, adj_extra, is_file = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
        if is_file:
            # Для таймера точечной синхронизации добавляем --force, чтобы обходить safety abort
            adj_extra = list(adj_extra) + ["--force"]
        cmd_parts: List[str] = [RCLONE_BIN, "bisync", f"{pair.remote}:{adj_path}", pair.dst(), "-vv", "--stats-one-line"]
        cmd_parts += adj_extra
        exec_start = " ".join(shlex.quote(x) for x in cmd_parts)

        # Unit names
        unit_key = f"{pair.remote}_{(pair.remote_path or 'root').replace('/', '_')}_{pair.local_path.replace('/', '_')}"
        safe_name = "" + "".join(c if (c.isalnum() or c in ('-', '_')) else '-' for c in unit_key)
        service_name = f"{safe_name}.service"
        timer_name = f"{safe_name}.timer"
        user_dir = Path.home() / ".config/systemd/user"
        try:
            user_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            messagebox.showerror("systemd", f"Не удалось создать каталог systemd user: {e}")
            return
        service_path = user_dir / service_name
        timer_path = user_dir / timer_name

        service_content = f"""[Unit]
 Description=YandexDiskRcloneGUI bisync for {pair.label()}
 After=network-online.target

 [Service]
 Type=oneshot
 ExecStart={exec_start}
 """
        timer_content = f"""[Unit]
 Description=Timer for {service_name}

 [Timer]
 OnBootSec=30s
 OnUnitActiveSec={interval}
 AccuracySec=1s
 Persistent=true

 [Install]
 WantedBy=timers.target
 """
        try:
            service_path.write_text(service_content, encoding="utf-8")
            timer_path.write_text(timer_content, encoding="utf-8")
        except Exception as e:
            messagebox.showerror("systemd", f"Не удалось записать unit-файлы: {e}")
            return

        # Enable timer
        cmds = [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", "--now", timer_name],
        ]
        ok = True
        out_msgs: List[str] = []
        for c in cmds:
            code, out, err = rclone_service.run_cmd(c)  # переиспользуем хелпер
            out_msgs.append(out or err)
            if code != 0:
                ok = False
        if ok:
            note = " (для точечной синхронизации файла добавлен --force)" if is_file else ""
            messagebox.showinfo("systemd", f"Создано и запущено: {timer_name}\nИнтервал: {interval}{note}\nУдалить таймер можно через контекстное меню пары → Remove systemd timer…")
            self._append_output(f"\n[systemd] Created {service_name} and {timer_name} (interval {interval})\n")
        else:
            messagebox.showwarning("systemd", f"Не удалось активировать таймер. Проверьте systemd user session.\n\n{''.join(out_msgs)}")

    def _remove_systemd_timer(self, idx: int):
        pair = self.pairs[idx]
        unit_key = f"{pair.remote}_{(pair.remote_path or 'root').replace('/', '_')}_{pair.local_path.replace('/', '_')}"
        safe_name = "" + "".join(c if (c.isalnum() or c in ('-', '_')) else '-' for c in unit_key)
        service_name = f"{safe_name}.service"
        timer_name = f"{safe_name}.timer"
        user_dir = Path.home() / ".config/systemd/user"
        service_path = user_dir / service_name
        timer_path = user_dir / timer_name
        if not messagebox.askyesno("systemd", f"Отключить и удалить таймер {timer_name}?"):
            return
        # Disable timer
        cmds = [
            ["systemctl", "--user", "disable", "--now", timer_name],
        ]
        out_msgs: List[str] = []
        ok = True
        for c in cmds:
            code, out, err = rclone_service.run_cmd(c)
            out_msgs.append(out or err)
            if code != 0:
                ok = False
        # Remove files
        try:
            if timer_path.exists():
                timer_path.unlink()
            if service_path.exists():
                service_path.unlink()
        except Exception as e:
            messagebox.showwarning("systemd", f"Не удалось удалить файлы юнитов: {e}")
        # Reload
        rclone_service.run_cmd(["systemctl", "--user", "daemon-reload"])
        if ok:
            messagebox.showinfo("systemd", f"Таймер удалён: {timer_name}")
            self._append_output(f"\n[systemd] Removed {service_name} and {timer_name}\n")
        else:
            messagebox.showwarning("systemd", f"Возможно, таймер не был активен.\n\n{''.join(out_msgs)}")

    def _preview_all(self):
        for i in range(len(self.pairs)):
            self._preview_pair(i)

    def _init_all(self):
        for i in range(len(self.pairs)):
            self._init_pair(i)

    def _sync_all(self):
        if not messagebox.askyesno("Confirm ALL sync", "Run real bisync for ALL pairs? This may delete files."):
            return
        for i in range(len(self.pairs)):
            self._sync_pair(i)

    def _stop_active(self):
        rclone_service.terminate_active()
        self._append_output("\n[requested to stop active rclone process]\n")

    # ---- Log handling ----
    def _drain_log_queue(self, q: queue.Queue):
        def poll():
            try:
                while True:
                    item = q.get_nowait()
                    if item is None:
                        return  # finished
                    self._append_output(item)
            except queue.Empty:
                self.after(120, poll)

        self.after(0, poll)

    def _append_output(self, text: str):
        self.output.insert(tk.END, text)
        self.output.see(tk.END)

    def _save_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".log", filetypes=[("Log files", "*.log"), ("All files", "*.*")])
        if not path:
            return
        try:
            content = self.output.get("1.0", tk.END)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            messagebox.showinfo("Saved", f"Log saved to: {path}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save log: {e}")

    # ---- First-run helper ----
    def _first_run_setup(self):
        # rclone config exists?
        cfg = rclone_config_file()
        if not cfg:
            if messagebox.askyesno("rclone.conf not found", "rclone.conf не найден. Открыть мастер `rclone config`?"):
                _open_rclone_config()
            return
        # remotes available?
        rems = list_remotes()
        if not rems:
            if messagebox.askyesno("No remotes", "Не найдено ни одного remote. Открыть мастер `rclone config`?"):
                _open_rclone_config()
            return
        # prefer saved default_remote if valid
        try:
            settings = config_manager.load_settings()
            default_remote = settings.get("default_remote", "")
            if default_remote in rems:
                self.remote_var.set(default_remote)
            elif self.remote_var.get() not in rems:
                self.remote_var.set(rems[0])
        except Exception:
            if self.remote_var.get() not in rems:
                self.remote_var.set(rems[0])
        # bisync available?
        if not rclone_service.supports_bisync():
            messagebox.showwarning(
                "rclone bisync",
                "В вашей версии rclone может отсутствовать команда bisync. Обновите rclone до актуальной версии.",
            )
        # finally list root
        self._refresh_remote_list()

    # ---- Config helpers ----

    def _create_yandex_remote(self):
        # Обобщённый мастер: просто открыть rclone config
        _open_rclone_config()

    def _save_pairs_to_config(self) -> None:
        data: List[Dict[str, Any]] = []
        # Load existing to preserve flags
        try:
            existing = {f"{p.get('remote','')}|{p.get('remote_path','')}|{p.get('local_path','')}": p for p in config_manager.load_pairs()}
        except Exception:
            existing = {}
        for p in self.pairs:
            key = p.key()
            item = existing.get(key, {})
            item.update({
                "remote": p.remote,
                "remote_path": p.remote_path,
                "local_path": p.local_path,
            })
            data.append(item)
        try:
            config_manager.save_pairs(data)
        except Exception:
            pass

    def _load_pairs_from_config(self) -> None:
        try:
            data = config_manager.load_pairs()
        except Exception:
            data = []
        if not data:
            return
        for pd in data:
            try:
                p = SyncPair(remote=str(pd.get("remote", DEFAULT_REMOTE_NAME)),
                             remote_path=str(pd.get("remote_path", "")),
                             local_path=str(pd.get("local_path", os.path.expanduser("~/YandexDisk"))))
                self.pairs.append(p)
                self.pairs_list.insert(tk.END, p.label())
            except Exception:
                continue

    def _list_remotes_dialog(self):
        rems = list_remotes()
        win = tk.Toplevel(self)
        win.title("Remotes")
        win.geometry("360x360")
        frm = ttk.Frame(win)
        frm.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)
        lb = tk.Listbox(frm)
        for r in rems:
            lb.insert(tk.END, r)
        lb.pack(fill=tk.BOTH, expand=True)
        btns = ttk.Frame(frm)
        btns.pack(fill=tk.X, pady=6)
        def use_selected():
            sel = lb.curselection()
            if not sel:
                return
            name = lb.get(sel[0])
            self.remote_var.set(name)
            # persist as default
            try:
                settings = config_manager.load_settings()
                settings["default_remote"] = name
                config_manager.save_settings(settings)
            except Exception:
                pass
            self._refresh_remote_list()
            win.destroy()
        ttk.Button(btns, text="Use selected", command=use_selected).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Refresh", command=lambda: self._refresh_listbox_with_remotes(lb)).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Close", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def _refresh_listbox_with_remotes(self, lb: tk.Listbox):
        lb.delete(0, tk.END)
        for r in list_remotes():
            lb.insert(tk.END, r)

    def _set_default_remote(self):
        # Simple chooser based on current list
        rems = list_remotes()
        if not rems:
            messagebox.showinfo("Remotes", "Нет доступных remotes. Создайте через Tools → Create remote.")
            return
        # Reuse list dialog but choose only
        self._list_remotes_dialog()


if __name__ == "__main__":
    app = RcloneGUI()
    app.mainloop()
