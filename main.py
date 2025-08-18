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

# Константы по умолчанию
DEFAULT_REMOTE_NAME = "yandex"

# ---------------------------- I18N ----------------------------
I18N: Dict[str, Dict[str, str]] = {
        "en": {
                "title"                   : "Rclone Yandex Disk – selective bisync GUI",
                "menu_file"               : "File",
                "menu_tools"              : "Tools",
                "menu_help"               : "Help",
                "menu_lang"               : "Language",
                "file_open_rclone_config" : "Open rclone config…",
                "file_detect_rclone_conf" : "Detect rclone.conf",
                "file_save_log"           : "Save log…",
                "file_quit"               : "Quit",
                "tools_create_remote"     : "Create remote (wizard)",
                "tools_list_select"       : "List/Select remotes…",
                "tools_set_default"       : "Set default remote (app)…",
                "tools_cleanup_duplicates": "Clean up duplicates",
                "help_quick"              : "Quick Help",
                "lang_ru"                 : "Русский",
                "lang_en"                 : "English",
                "frame_remote"            : "Remote browser",
                "frame_pairs"             : "Build sync pairs (remote ↔ local)",
                "frame_selected"          : "Selected sync pairs",
                "frame_opts"              : "Extra rclone options",
                "frame_logs"              : "Output / Logs (rclone -vv)",
                "label_remote"            : "Remote:",
                "label_path"              : "Path:",
                "btn_refresh"             : "Refresh",
                "btn_list"                : "List",
                "btn_up"                  : "Up",
                "label_local"             : "Local target:",
                "btn_choose"              : "Choose…",
                "btn_create_folder"       : "Create folder",
                "btn_add_pair"            : "Add pair from current path",
                "opt_include"             : "--include:",
                "opt_exclude"             : "--exclude:",
                "opt_include_from"        : "--include-from:",
                "opt_exclude_from"        : "--exclude-from:",
                "opt_bwlimit"             : "--bwlimit:",
                "opt_transfers"           : "--transfers:",
                "opt_checkers"            : "--checkers:",
                "opt_force"               : "--force",
                "act_preview_all"         : "Preview ALL (dry-run)",
                "act_init_all"            : "Init ALL (resync)",
                "act_sync_all"            : "Sync ALL now",
                "act_stop"                : "Stop",
                "tip_title"               : "Hint",
                "tip_remote"              : "Select an rclone remote. Use Tools → List/Select to pick one. Example: myremote.",
                "tip_path"                : "Browse inside the remote. Click List to load contents, Up to go one level up. Example: Photos/2024.",
                "tip_local"               : "Choose a local folder to sync with the selected remote path. Example: ~/YandexDisk/Photos.",
                "tip_choose"              : "Open a directory picker to choose local target. Example: select ~/YandexDisk.",
                "tip_create_folder"       : "Create the local target folder if it doesn't exist. Example: make ~/YandexDisk/Docs.",
                "tip_add_pair"            : "Add a sync pair: current remote path ↔ local folder. Example: myremote:Docs ↔ ~/YandexDisk/Docs.",
                "tip_pairs"               : "Right-click a pair for actions: Preview (dry-run), Init (--resync), Sync (real), Remove.",
                "tip_include"             : "Include pattern for rclone filters (e.g., *.jpg or Docs/**).",
                "tip_exclude"             : "Exclude pattern for rclone filters (e.g., *.tmp or Cache/**).",
                "tip_include_from"        : "Path to file with include patterns (one per line). Example file: patterns.txt with lines: *.jpg\nDocs/**",
                "tip_exclude_from"        : "Path to file with exclude patterns (one per line). Example: .rclone-ignore.",
                "tip_bwlimit"             : "Bandwidth limit (e.g., 10M, 1G).",
                "tip_transfers"           : "Number of parallel transfers. Example: 4.",
                "tip_checkers"            : "Number of checkers (parallel hash calculations)",
                "tip_force"               : "Force synchronization even if it would destroy data. Use with caution!",
                "tip_progress"            : "Show detailed progress with transfer speeds and ETA",
                "tip_actions"             : "Preview simulates changes; Init performs first-time --resync; Sync performs real bisync; Stop cancels running process.",
                "tip_refresh"             : "Reload the list of available remotes from rclone.",
                "tip_list"                : "List the contents of the current path inside the selected remote.",
                "tip_up"                  : "Go one level up in the current path.",
                "tip_preview"             : "Run rclone bisync --dry-run to preview planned changes without modifying files.",
                "tip_init"                : "Initialize a pair using rclone bisync --resync (first-time run to align both sides).",
                "tip_sync"                : "Run real rclone bisync to synchronize changes both ways.",
                "tip_stop"                : "Request to stop the currently running rclone process.",
                "quick_help"              : """Top: choose remote and path (List/Up).\nMiddle: choose Local target, then Add pair.\nPairs: right-click actions.\nOptions: filters and performance.\nFile → Save log. Tools → Create/List remotes.""",
                "btn_select"              : "Select",
                "tip_select"              : "Select the highlighted entry: folder or file path will be placed in Path.",
                "ctx_use_folder"          : "Add folder to path",
                "ctx_include_file"        : "Add file to path",
                "ctx_add_folder"          : "Add folder to path",
                "ctx_add_file"            : "Add file to path",
                "ctx_use_folder"          : "Add folder to path",
                "ctx_include_file"        : "Add file to path",
                "btn_reset"               : "Reset",
                "frame_progress"          : "Progress",
                "status_idle"             : "Idle",
                "status_running"          : "Running",
                "status_stopping"         : "Stopping",
                "opt_progress"            : "Progress mode",
                "col_remote"              : "Remote",
                "col_remote_path"         : "Remote Path",
                "col_local_path"          : "Local Path",
                "col_status"              : "Status",
                "status_not_started"      : "Not started",
                "status_preview"          : "Preview",
                "status_init"             : "Init",
                "status_first_sync"       : "First Sync",
                "ctx_preview"             : "Preview (dry-run)",
                "ctx_init"                : "Init (resync)",
                "ctx_sync"                : "Sync now",
                "ctx_create_timer"        : "Create systemd timer…",
                "ctx_remove_timer"        : "Remove systemd timer…",
                "ctx_remove"              : "Remove",
                },
        "ru": {
                "title"                   : "Rclone Yandex Disk – выборочная двусторонняя синхронизация",
                "menu_file"               : "Файл",
                "menu_tools"              : "Инструменты",
                "menu_help"               : "Справка",
                "menu_lang"               : "Язык",
                "file_open_rclone_config" : "Открыть rclone config…",
                "file_detect_rclone_conf" : "Путь к rclone.conf",
                "file_save_log"           : "Сохранить лог…",
                "file_quit"               : "Выход",
                "tools_create_remote"     : "Создать remote (мастер)",
                "tools_list_select"       : "Список/выбор remote…",
                "tools_set_default"       : "Сделать remote по умолчанию…",
                "tools_cleanup_duplicates": "Очистить дубликаты",
                "help_quick"              : "Краткая справка",
                "lang_ru"                 : "Русский",
                "lang_en"                 : "English",
                "frame_remote"            : "Обозреватель удалённого хранилища",
                "frame_pairs"             : "Сборка пар синхронизации (удалённый ↔ локальный)",
                "frame_selected"          : "Выбранные пары",
                "frame_opts"              : "Дополнительные опции rclone",
                "frame_logs"              : "Вывод / Логи (rclone -vv)",
                "label_remote"            : "Удалённый:",
                "label_path"              : "Путь:",
                "btn_refresh"             : "Обновить",
                "btn_list"                : "Показать",
                "btn_up"                  : "Вверх",
                "label_local"             : "Локальная папка:",
                "btn_choose"              : "Выбрать…",
                "btn_create_folder"       : "Создать папку",
                "btn_add_pair"            : "Добавить пару из текущего пути",
                "opt_include"             : "--include:",
                "opt_exclude"             : "--exclude:",
                "opt_include_from"        : "--include-from:",
                "opt_exclude_from"        : "--exclude-from:",
                "opt_bwlimit"             : "--bwlimit:",
                "opt_transfers"           : "--transfers:",
                "opt_checkers"            : "--checkers:",
                "opt_force"               : "--force",
                "act_preview_all"         : "Предпросмотр (все)",
                "act_init_all"            : "Инициализация (все)",
                "act_sync_all"            : "Синхронизировать (все)",
                "act_stop"                : "Остановить",
                "tip_title"               : "Подсказка",
                "tip_remote"              : "Выберите remote rclone. Меню Инструменты → Список/выбор — для смены. Пример: myremote.",
                "tip_path"                : "Переход по каталогу внутри удалённого. Нажмите Показать для загрузки, Вверх — на уровень выше. Пример: Photos/2024.",
                "tip_local"               : "Укажите локальную папку для синхронизации с выбранным путём в облаке. Пример: ~/YandexDisk/Photos.",
                "tip_choose"              : "Открыть диалог выбора локальной папки. Пример: выбрать ~/YandexDisk.",
                "tip_create_folder"       : "Создать локальную папку, если она отсутствует. Пример: ~/YandexDisk/Docs.",
                "tip_add_pair"            : "Добавить пару синхронизации: текущий путь в облаке ↔ локальная папка. Пример: myremote:Docs ↔ ~/YandexDisk/Docs.",
                "tip_pairs"               : "ПКМ по паре: Предпросмотр (dry-run), Инициализация (--resync), Синхронизация (реально), Удалить.",
                "tip_include"             : "Шаблон включения для фильтров (например, *.jpg или Docs/**).",
                "tip_exclude"             : "Шаблон исключения для фильтров (например, *.tmp или Cache/**).",
                "tip_include_from"        : "Путь к файлу с шаблонами включения (по одному в строке). Пример: patterns.txt со строками: *.jpg\nDocs/**",
                "tip_exclude_from"        : "Путь к файлу с шаблонами исключения (по одному в строке). Пример: .rclone-ignore.",
                "tip_bwlimit"             : "Ограничение скорости (например, 10M, 1G).",
                "tip_transfers"           : "Количество параллельных передач. Пример: 4.",
                "tip_checkers"            : "Количество параллельных проверок. Пример: 8.",
                "tip_force"               : "Принудительная синхронизация даже если это может уничтожить данные. Используйте с осторожностью!",
                "tip_progress"            : "Показывать подробный прогресс с скоростями передачи и ETA",
                "tip_actions"             : "Предпросмотр — симуляция; Инициализация — первичный --resync; Синхронизация — реальный bisync; Остановить — отмена процесса.",
                "tip_refresh"             : "Обновить список доступных remotes из rclone.",
                "tip_list"                : "Показать содержимое текущего пути в удалённом хранилище.",
                "tip_up"                  : "Подняться на один уровень выше в структуре каталогов.",
                "tip_preview"             : "Показать что изменится без внесения изменений (dry-run).",
                "tip_init"                : "Выполнить начальную синхронизацию (--resync).",
                "tip_sync"                : "Выполнить двустороннюю синхронизацию.",
                "tip_stop"                : "Остановить выполняющиеся операции.",
                "quick_help"              : """Вверху: выбор удалённого и пути (Показать/Вверх).\nСередина: выберите локальную папку и добавьте пару.\nПары: ПКМ для действий.\nОпции: фильтры и производительность.\nФайл → Сохранить лог. Инструменты → Создать/Список remotes.""",
                "btn_select"              : "Выбрать",
                "tip_select"              : "Выбрать выделенный элемент: путь до папки или файла будет подставлен в поле Путь.",
                "ctx_use_folder"          : "Добавить папку в Путь",
                "ctx_include_file"        : "Добавить файл в Путь",
                "ctx_add_folder"          : "Добавить папку в Путь",
                "ctx_add_file"            : "Добавить файл в Путь",
                "btn_reset"               : "Сброс",
                "frame_progress"          : "Прогресс",
                "status_idle"             : "Ожидание",
                "status_running"          : "Выполнение",
                "status_stopping"         : "Остановка",
                "opt_progress"            : "Режим прогресса",
                "col_remote"              : "Удалённый",
                "col_remote_path"         : "Удалённый путь",
                "col_local_path"          : "Локальный путь",
                "col_status"              : "Статус",
                "status_not_started"      : "Не начато",
                "status_preview"          : "Предпросмотр",
                "status_init"             : "Инициализация",
                "status_first_sync"       : "Первая синхронизация",
                "ctx_preview"             : "Предпросмотр (dry-run)",
                "ctx_init"                : "Инициализация (resync)",
                "ctx_sync"                : "Синхронизировать сейчас",
                "ctx_create_timer"        : "Создать systemd таймер…",
                "ctx_remove_timer"        : "Удалить systemd таймер…",
                "ctx_remove"              : "Удалить",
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
                  log_queue: Optional[queue.Queue] = None
                  ) -> None:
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
    preview_completed: bool = False  # Был ли выполнен безопасный предпросмотр
    init_completed: bool = False  # Была ли выполнена начальная синхронизация
    first_sync_completed: bool = False  # Была ли выполнена первая бисинхронизация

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

    def status_summary(self) -> str:
        """Возвращает краткий статус операций для отображения в таблице"""
        status_parts = []
        if self.preview_completed:
            status_parts.append("✓ Preview")
        if self.init_completed:
            status_parts.append("✓ Init")
        if self.first_sync_completed:
            status_parts.append("✓ First Sync")
        return ", ".join(status_parts) if status_parts else "Not started"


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
            return start([t, "--", "bash", "-lc", f"{command}; echo; read -n1 -p 'Press any key to close…' _ "]
                         )  # noqa: E501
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
            settings = { }
        self.lang: str = settings.get("language", "ru") if settings.get("language", "ru") in ("ru", "en") else "ru"

        self.title(self._tr("title"))
        # Используем базовую геометрию для инициализации, затем заменим на динамическую
        self.geometry("1400x900")  # Базовый размер для инициализации
        try:
            style = ttk.Style(self)
            style.configure("TButton", padding=(6, 4))
            style.configure("TLabel", padding=(1, 0))
            style.configure("TLabelframe", padding=(UI_PADX, UI_PADY))
        except Exception:
            pass
        # Минимальный размер будет обновлён после расчёта оптимальной ширины
        self.minsize(1200, 820)  # Базовый минимальный размер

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
        self.force_var = tk.BooleanVar(value=False)

        self.pairs: List[SyncPair] = []
        self._active_pair: Optional[int] = None  # Track currently active operation

        self._build_menu()
        self._build_layout()
        self._apply_language()

        # Initialize status to idle (after UI is built)
        self._update_status("idle")

        # Load saved pairs (after UI is built)
        self._load_pairs_from_config()

        # First-run setup (after UI is built)
        self._first_run_setup()

        # Центрируем окно на экране после построения UI
        # Используем событие Map для корректного центрирования
        self.bind("<Map>", lambda e: self.center_window())

        # Дополнительная проверка через небольшую задержку
        self.after(100, self.center_window)

    def center_window(self):
        """Центрирует окно на экране"""
        self.update_idletasks()

        # Получаем размеры окна (используем заданную геометрию если окно ещё не отрисовано)
        try:
            width = self.winfo_width()
            height = self.winfo_height()
            if width <= 1 or height <= 1:  # Окно ещё не отрисовано
                # Пытаемся вычислить оптимальную ширину, если UI уже построен
                if hasattr(self, '_calculate_optimal_window_width'):
                    try:
                        width = self._calculate_optimal_window_width()
                    except:
                        width = 1400  # Fallback к базовому размеру
                else:
                    width = 1400  # Базовый размер
                height = 900
        except:
            width, height = 1400, 900

        # Вычисляем позицию для центрирования
        x = (self.winfo_screenwidth() // 2) - (width // 2)
        y = (self.winfo_screenheight() // 2) - (height // 2)

        # Устанавливаем позицию окна
        self.geometry(f"{width}x{height}+{x}+{y}")

        # Обновляем минимальный размер окна на основе оптимальной ширины
        if hasattr(self, '_calculate_optimal_window_width'):
            try:
                optimal_width = self._calculate_optimal_window_width()
                self.minsize(optimal_width, 820)
            except:
                pass

    def _tr(self, key: str) -> str:
        return I18N.get(self.lang, I18N["ru"]).get(key, key)

    def _switch_language(self, lang: str):
        if lang not in ("ru", "en"):
            return
        self.lang = lang
        try:
            s = config_manager.load_settings()
        except Exception:
            s = { }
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
        self.progress_frame["text"] = self._tr("frame_progress")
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
        # Progress
        self.status_label.config(text=self._tr("status_idle"))
        self.progress_bar.start(10)
        self.active_ops_label.config(text="")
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
        m_tools.add_separator()
        m_tools.add_command(label=self._tr("tools_cleanup_duplicates"), command=self._cleanup_config_duplicates)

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
        # Create main scrollable container
        self.main_canvas = tk.Canvas(self)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.main_canvas.yview)
        self.scrollable_frame = ttk.Frame(self.main_canvas)

        self.scrollable_frame.bind(
                "<Configure>",
                lambda e: self.main_canvas.configure(scrollregion=self.main_canvas.bbox("all"))
                )

        self.main_canvas.create_window((0, 0), window=self.scrollable_frame, anchor="nw")
        self.main_canvas.configure(yscrollcommand=self.scrollbar.set)

        # Pack scrollbar and canvas
        # Note: Canvas must be packed first, then scrollbar to avoid black space between them
        self.main_canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        # Bind mouse wheel scrolling
        self.main_canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.main_canvas.bind("<Button-4>", self._on_mousewheel)
        self.main_canvas.bind("<Button-5>", self._on_mousewheel)

        # Bind window resize event (only for main window)
        self.bind("<Configure>", self._on_window_resize)

        root = ttk.Frame(self.scrollable_frame)
        root.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

        # Top: remote selector and path browser
        self.top_frame = ttk.LabelFrame(root, text=self._tr("frame_remote"))
        self.top_frame.pack(fill=tk.BOTH, expand=False, padx=UI_PADX, pady=UI_PADY)

        # Настраиваем grid для лучшего масштабирования
        self.top_frame.grid_columnconfigure(5, weight=1)  # Path entry column
        self.top_frame.grid_columnconfigure(11, weight=1)  # Reset button column
        self.top_frame.grid_rowconfigure(1, weight=1)  # Tree row

        self.lbl_remote = ttk.Label(self.top_frame, text=self._tr("label_remote"))
        self.lbl_remote.grid(row=0, column=0, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.remote_combo = ttk.Combobox(self.top_frame, textvariable=self.remote_var, state="readonly")
        self.remote_combo.grid(row=0, column=1, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.btn_refresh = ttk.Button(self.top_frame, text=self._tr("btn_refresh"), command=self._refresh_remotes)
        self.btn_refresh.grid(row=0, column=2, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_refresh")).grid(row=0,
                                                                                                          column=3,
                                                                                                          padx=HELP_PADX,
                                                                                                          pady=UI_PADY
                                                                                                          )

        self.lbl_path = ttk.Label(self.top_frame, text=self._tr("label_path"))
        self.lbl_path.grid(row=0, column=4, sticky="e", padx=UI_PADX, pady=UI_PADY)
        self.path_entry = ttk.Entry(self.top_frame, textvariable=self.path_var, width=50
                                    )  # Увеличиваем ширину с 40 до 50
        self.path_entry.grid(row=0, column=5, sticky="ew", padx=UI_PADX, pady=UI_PADY)
        self.btn_list = ttk.Button(self.top_frame, text=self._tr("btn_list"), command=self._refresh_remote_list)
        self.btn_list.grid(row=0, column=6, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_list")).grid(row=0, column=7,
                                                                                                       padx=HELP_PADX,
                                                                                                       pady=UI_PADY
                                                                                                       )
        self.btn_up = ttk.Button(self.top_frame, text=self._tr("btn_up"), command=self._remote_up)
        self.btn_up.grid(row=0, column=8, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_up")).grid(row=0, column=9,
                                                                                                     padx=HELP_PADX,
                                                                                                     pady=UI_PADY
                                                                                                     )
        # New: Reset button (go root and list)
        self.btn_reset = ttk.Button(self.top_frame, text=self._tr("btn_reset"), command=self._reset_remote_path)
        self.btn_reset.grid(row=0, column=10, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.top_frame, text="?", width=2, command=lambda: self._show_tip("tip_select")).grid(row=0,
                                                                                                         column=11,
                                                                                                         padx=HELP_PADX,
                                                                                                         pady=UI_PADY
                                                                                                         )

        self.remote_tree = ttk.Treeview(self.top_frame, columns=("name", "type"), show="headings", height=8)
        self.remote_tree.heading("name", text="Name")
        self.remote_tree.heading("type", text="Type")
        self.remote_tree.grid(row=1, column=0, columnspan=12, sticky="nsew", padx=UI_PADX, pady=UI_PADY)

        # Настраиваем колонки remote_tree для лучшего масштабирования
        self.remote_tree.column("name", width=400, minwidth=300)
        self.remote_tree.column("type", width=100, minwidth=80)

        self.remote_tree.bind("<Double-1>", self._remote_tree_open)
        self.remote_tree.bind("<Button-3>", self._remote_tree_context)

        # Middle: pair builder
        self.mid_frame = ttk.LabelFrame(root, text=self._tr("frame_pairs"))
        self.mid_frame.pack(fill=tk.X, expand=False, padx=UI_PADX, pady=UI_PADY)

        # Настраиваем grid для лучшего масштабирования
        self.mid_frame.grid_columnconfigure(1, weight=1)  # Local entry column

        self.lbl_local = ttk.Label(self.mid_frame, text=self._tr("label_local"))
        self.lbl_local.grid(row=0, column=0, sticky="w", padx=UI_PADX, pady=UI_PADY)
        self.local_entry = ttk.Entry(self.mid_frame, textvariable=self.local_target_var, width=60
                                     )  # Увеличиваем ширину с 50 до 60
        self.local_entry.grid(row=0, column=1, sticky="ew", padx=UI_PADX, pady=UI_PADY)
        self.btn_choose = ttk.Button(self.mid_frame, text=self._tr("btn_choose"), command=self._choose_local)
        self.btn_choose.grid(row=0, column=2, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_choose")).grid(row=0,
                                                                                                         column=3,
                                                                                                         padx=HELP_PADX,
                                                                                                         pady=UI_PADY
                                                                                                         )
        self.btn_create_folder = ttk.Button(self.mid_frame, text=self._tr("btn_create_folder"),
                                            command=self._create_local_folder
                                            )
        self.btn_create_folder.grid(row=0, column=4, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_create_folder")).grid(row=0,
                                                                                                                column=5,
                                                                                                                padx=HELP_PADX,
                                                                                                                pady=UI_PADY
                                                                                                                )
        self.btn_add_pair = ttk.Button(self.mid_frame, text=self._tr("btn_add_pair"), command=self._add_pair_from_path)
        self.btn_add_pair.grid(row=0, column=6, padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_add_pair")).grid(row=0,
                                                                                                           column=7,
                                                                                                           padx=HELP_PADX,
                                                                                                           pady=UI_PADY
                                                                                                           )
        ttk.Button(self.mid_frame, text="?", width=2, command=lambda: self._show_tip("tip_local")).grid(row=0, column=8,
                                                                                                        padx=HELP_PADX,
                                                                                                        pady=UI_PADY
                                                                                                        )

        # Pairs list
        self.pairs_frame = ttk.LabelFrame(root, text=self._tr("frame_selected"))
        self.pairs_frame.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

        # Заменяем Listbox на Treeview для отображения статуса
        self.pairs_tree = ttk.Treeview(self.pairs_frame, columns=("remote", "path", "local", "status"), show="headings",
                                       height=8
                                       )
        self.pairs_tree.heading("remote", text=self._tr("col_remote"))
        self.pairs_tree.heading("path", text=self._tr("col_remote_path"))
        self.pairs_tree.heading("local", text=self._tr("col_local_path"))
        self.pairs_tree.heading("status", text=self._tr("col_status"))

        # Настраиваем ширину колонок с правильным масштабированием
        self.pairs_tree.column("remote", width=120, minwidth=100)
        self.pairs_tree.column("path", width=250, minwidth=200)
        self.pairs_tree.column("local", width=400, minwidth=300)
        self.pairs_tree.column("status", width=180, minwidth=150)

        # Включаем автоматическое масштабирование колонок
        self.pairs_frame.grid_columnconfigure(0, weight=1)
        self.pairs_frame.grid_rowconfigure(0, weight=1)

        self.pairs_tree.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)
        self.pairs_tree.bind("<Button-3>", self._pairs_context_menu)
        ttk.Button(self.pairs_frame, text="?", width=2, command=lambda: self._show_tip("tip_pairs")).pack(anchor="ne",
                                                                                                          padx=UI_PADX
                                                                                                          )

        # Bottom: options + actions
        self.opts_frame = ttk.LabelFrame(root, text=self._tr("frame_opts"))
        self.opts_frame.pack(fill=tk.X, expand=False, padx=UI_PADX, pady=UI_PADY)

        # Настраиваем grid для лучшего масштабирования
        self.opts_frame.grid_columnconfigure(1, weight=1)  # Include entry column
        self.opts_frame.grid_columnconfigure(4, weight=1)  # Exclude entry column
        self.opts_frame.grid_columnconfigure(7, weight=1)  # Include-from entry column
        self.opts_frame.grid_columnconfigure(10, weight=1)  # Exclude-from entry column

        self.lbl_include = ttk.Label(self.opts_frame, text=self._tr("opt_include"))
        self.lbl_include.grid(row=0, column=0, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.include_var, width=40).grid(row=0, column=1, sticky="ew",
                                                                                 padx=UI_PADX, pady=UI_PADY
                                                                                 )  # Увеличиваем ширину с 36 до 40
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_include")).grid(row=0,
                                                                                                           column=2,
                                                                                                           padx=HELP_PADX,
                                                                                                           pady=UI_PADY
                                                                                                           )

        self.lbl_exclude = ttk.Label(self.opts_frame, text=self._tr("opt_exclude"))
        self.lbl_exclude.grid(row=0, column=3, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.exclude_var, width=40).grid(row=0, column=4, sticky="ew",
                                                                                 padx=UI_PADX, pady=UI_PADY
                                                                                 )  # Увеличиваем ширину с 36 до 40
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_exclude")).grid(row=0,
                                                                                                           column=5,
                                                                                                           padx=HELP_PADX,
                                                                                                           pady=UI_PADY
                                                                                                           )

        self.lbl_include_from = ttk.Label(self.opts_frame, text=self._tr("opt_include_from"))
        self.lbl_include_from.grid(row=1, column=0, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.include_from_var, width=40).grid(row=1, column=1, sticky="ew",
                                                                                      padx=UI_PADX, pady=UI_PADY
                                                                                      )  # Увеличиваем ширину с 36 до 40
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_include_from")).grid(row=1,
                                                                                                                column=2,
                                                                                                                padx=HELP_PADX,
                                                                                                                pady=UI_PADY
                                                                                                                )

        self.lbl_exclude_from = ttk.Label(self.opts_frame, text=self._tr("opt_exclude_from"))
        self.lbl_exclude_from.grid(row=1, column=3, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.exclude_from_var, width=40).grid(row=1, column=4, sticky="ew",
                                                                                      padx=UI_PADX, pady=UI_PADY
                                                                                      )  # Увеличиваем ширину с 36 до 40
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_exclude_from")).grid(row=1,
                                                                                                                column=5,
                                                                                                                padx=HELP_PADX,
                                                                                                                pady=UI_PADY
                                                                                                                )

        self.lbl_bwlimit = ttk.Label(self.opts_frame, text=self._tr("opt_bwlimit"))
        self.lbl_bwlimit.grid(row=2, column=0, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.bwlimit_var, width=25).grid(row=2, column=1, sticky="w",
                                                                                 padx=UI_PADX, pady=UI_PADY
                                                                                 )  # Увеличиваем ширину с 20 до 25
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_bwlimit")).grid(row=2,
                                                                                                           column=2,
                                                                                                           padx=HELP_PADX,
                                                                                                           pady=UI_PADY
                                                                                                           )

        self.lbl_transfers = ttk.Label(self.opts_frame, text=self._tr("opt_transfers"))
        self.lbl_transfers.grid(row=2, column=3, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.transfers_var, width=10).grid(row=2, column=4, sticky="w",
                                                                                   padx=UI_PADX, pady=UI_PADY
                                                                                   )  # Увеличиваем ширину с 8 до 10
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_transfers")).grid(row=2,
                                                                                                             column=5,
                                                                                                             padx=HELP_PADX,
                                                                                                             pady=UI_PADY
                                                                                                             )

        self.lbl_checkers = ttk.Label(self.opts_frame, text=self._tr("opt_checkers"))
        self.lbl_checkers.grid(row=2, column=6, sticky="e", padx=UI_PADX, pady=UI_PADY)
        ttk.Entry(self.opts_frame, textvariable=self.checkers_var, width=10).grid(row=2, column=7, sticky="w",
                                                                                  padx=UI_PADX, pady=UI_PADY
                                                                                  )  # Увеличиваем ширину с 8 до 10

        # Progress mode option
        self.progress_var = tk.BooleanVar(value=False)
        self.chk_progress = ttk.Checkbutton(self.opts_frame, text=self._tr("opt_progress"), variable=self.progress_var)
        self.chk_progress.grid(row=3, column=0, columnspan=2, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_progress")).grid(row=3,
                                                                                                            column=2,
                                                                                                            padx=HELP_PADX,
                                                                                                            pady=UI_PADY
                                                                                                            )

        # Force option
        self.chk_force = ttk.Checkbutton(self.opts_frame, text=self._tr("opt_force"), variable=self.force_var)
        self.chk_force.grid(row=3, column=3, columnspan=2, sticky="w", padx=UI_PADX, pady=UI_PADY)
        ttk.Button(self.opts_frame, text="?", width=2, command=lambda: self._show_tip("tip_force")).grid(row=3,
                                                                                                         column=5,
                                                                                                         padx=HELP_PADX,
                                                                                                         pady=UI_PADY
                                                                                                         )

        actions = ttk.Frame(root)
        actions.pack(fill=tk.X, padx=UI_PADX, pady=UI_PADY)

        self.btn_preview_all = ttk.Button(actions, text=self._tr("act_preview_all"), command=self._preview_all)
        self.btn_preview_all.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_preview")).pack(side=tk.LEFT,
                                                                                                   padx=HELP_PADX
                                                                                                   )
        self.btn_init_all = ttk.Button(actions, text=self._tr("act_init_all"), command=self._init_all)
        self.btn_init_all.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_init")).pack(side=tk.LEFT,
                                                                                                padx=HELP_PADX
                                                                                                )
        self.btn_sync_all = ttk.Button(actions, text=self._tr("act_sync_all"), command=self._sync_all)
        self.btn_sync_all.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_sync")).pack(side=tk.LEFT,
                                                                                                padx=HELP_PADX
                                                                                                )
        self.btn_stop = ttk.Button(actions, text=self._tr("act_stop"), command=self._stop_active)
        self.btn_stop.pack(side=tk.LEFT, padx=UI_PADX)
        ttk.Button(actions, text="?", width=2, command=lambda: self._show_tip("tip_stop")).pack(side=tk.LEFT,
                                                                                                padx=HELP_PADX
                                                                                                )

        # Progress and status frame
        self.progress_frame = ttk.LabelFrame(root, text=self._tr("frame_progress"))
        self.progress_frame.pack(fill=tk.X, expand=False, padx=UI_PADX, pady=UI_PADX)

        # Status label
        self.status_label = ttk.Label(self.progress_frame, text=self._tr("status_idle"))
        self.status_label.pack(side=tk.LEFT, padx=UI_PADX, pady=UI_PADX)

        # Progress bar
        self.progress_bar = ttk.Progressbar(self.progress_frame, mode='determinate', value=0)
        self.progress_bar.pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=UI_PADX, pady=UI_PADX)

        # Active operations list
        self.active_ops_label = ttk.Label(self.progress_frame, text="")
        self.active_ops_label.pack(side=tk.LEFT, padx=UI_PADX, pady=UI_PADX)

        # Log/output pane
        self.out_frame = ttk.LabelFrame(root, text=self._tr("frame_logs"))
        self.out_frame.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

        self.output = tk.Text(self.out_frame, height=9)
        self.output.pack(fill=tk.BOTH, expand=True, padx=UI_PADX, pady=UI_PADY)

        # Планируем обновление размера окна после завершения построения layout'а
        self._update_window_size_after_layout()

    def _on_mousewheel(self, event):
        """Handle mouse wheel scrolling for the main canvas"""
        if event.num == 4:  # Linux scroll up
            self.main_canvas.yview_scroll(-1, "units")
        elif event.num == 5:  # Linux scroll down
            self.main_canvas.yview_scroll(1, "units")
        else:  # Windows/Mac scroll
            self.main_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_window_resize(self, event):
        """Handle window resize events for better UI scaling"""
        # Обновляем размеры колонок в Treeview при изменении размера окна
        if hasattr(self, 'pairs_tree'):
            # Получаем текущую ширину окна
            window_width = self.winfo_width()

            # Вычисляем пропорциональные размеры колонок
            total_width = window_width - 100  # Учитываем отступы и скроллбар

            # Распределяем ширину пропорционально
            remote_width = int(total_width * 0.15)  # 15% для remote
            path_width = int(total_width * 0.25)  # 25% для path
            local_width = int(total_width * 0.45)  # 45% для local
            status_width = int(total_width * 0.15)  # 15% для status

            # Устанавливаем минимальные размеры
            remote_width = max(remote_width, 100)
            path_width = max(path_width, 200)
            local_width = max(local_width, 300)
            status_width = max(status_width, 150)

            # Обновляем размеры колонок
            self.pairs_tree.column("remote", width=remote_width)
            self.pairs_tree.column("path", width=path_width)
            self.pairs_tree.column("local", width=local_width)
            self.pairs_tree.column("status", width=status_width)

        if hasattr(self, 'remote_tree'):
            # Обновляем размеры колонок в remote_tree
            window_width = self.winfo_width()
            total_width = window_width - 100

            name_width = int(total_width * 0.8)  # 80% для name
            type_width = int(total_width * 0.2)  # 20% для type

            name_width = max(name_width, 300)
            type_width = max(type_width, 80)

            self.remote_tree.column("name", width=name_width)
            self.remote_tree.column("type", width=type_width)

        # Дополнительно: проверяем, не нужно ли пересчитать оптимальную ширину окна
        # Это может понадобиться при значительных изменениях размера
        if hasattr(self, '_calculate_optimal_window_width'):
            current_width = self.winfo_width()
            optimal_width = self._calculate_optimal_window_width()

            # Если текущая ширина значительно отличается от оптимальной, предлагаем обновить
            if abs(current_width - optimal_width) > 100:  # Разница больше 100px
                print(f"Рекомендуется обновить размер окна: текущий {current_width}, оптимальный {optimal_width}")

    def _measure_ui_elements(self):
        """Измеряет реальные размеры всех UI элементов для расчёта оптимальной ширины окна"""
        measurements = { }

        try:
            # Дожидаемся полной отрисовки UI
            self.update_idletasks()

            # 1. Измеряем размеры основных секций
            if hasattr(self, 'top_frame'):
                measurements['top_frame'] = {
                        'width' : self.top_frame.winfo_reqwidth(),
                        'height': self.top_frame.winfo_reqheight()
                        }

            if hasattr(self, 'mid_frame'):
                measurements['mid_frame'] = {
                        'width' : self.mid_frame.winfo_reqwidth(),
                        'height': self.mid_frame.winfo_reqheight()
                        }

            if hasattr(self, 'pairs_frame'):
                measurements['pairs_frame'] = {
                        'width' : self.pairs_frame.winfo_reqwidth(),
                        'height': self.pairs_frame.winfo_reqheight()
                        }

            if hasattr(self, 'opts_frame'):
                measurements['opts_frame'] = {
                        'width' : self.opts_frame.winfo_reqwidth(),
                        'height': self.opts_frame.winfo_reqheight()
                        }

            if hasattr(self, 'actions'):
                measurements['actions'] = {
                        'width' : self.actions.winfo_reqwidth(),
                        'height': self.actions.winfo_reqheight()
                        }

            if hasattr(self, 'progress_frame'):
                measurements['progress_frame'] = {
                        'width' : self.progress_frame.winfo_reqwidth(),
                        'height': self.progress_frame.winfo_reqheight()
                        }

            if hasattr(self, 'out_frame'):
                measurements['out_frame'] = {
                        'width' : self.out_frame.winfo_reqwidth(),
                        'height': self.out_frame.winfo_reqheight()
                        }

            # 2. Измеряем размеры Treeview колонок
            if hasattr(self, 'remote_tree'):
                remote_tree_width = 0
                for col in ("name", "type"):
                    col_width = self.remote_tree.column(col, "width")
                    remote_tree_width += col_width
                measurements['remote_tree'] = {
                        'total_width': remote_tree_width,
                        'columns'    : {
                                'name': self.remote_tree.column("name", "width"),
                                'type': self.remote_tree.column("type", "width")
                                }
                        }

            if hasattr(self, 'pairs_tree'):
                pairs_tree_width = 0
                for col in ("remote", "path", "local", "status"):
                    col_width = self.pairs_tree.column(col, "width")
                    pairs_tree_width += col_width
                measurements['pairs_tree'] = {
                        'total_width': pairs_tree_width,
                        'columns'    : {
                                'remote': self.pairs_tree.column("remote", "width"),
                                'path'  : self.pairs_tree.column("path", "width"),
                                'local' : self.pairs_tree.column("local", "width"),
                                'status': self.pairs_tree.column("status", "width")
                                }
                        }

            # 3. Измеряем размеры Entry полей
            if hasattr(self, 'path_entry'):
                measurements['path_entry'] = {
                        'width' : self.path_entry.winfo_reqwidth(),
                        'height': self.path_entry.winfo_reqheight()
                        }

            if hasattr(self, 'local_entry'):
                measurements['local_entry'] = {
                        'width' : self.local_entry.winfo_reqwidth(),
                        'height': self.local_entry.winfo_reqheight()
                        }

            # 4. Измеряем размеры кнопок (примерные)
            button_widths = []
            button_widgets = []

            # Безопасно добавляем существующие кнопки
            if hasattr(self, 'btn_refresh'):
                button_widgets.append(self.btn_refresh)
            if hasattr(self, 'btn_list'):
                button_widgets.append(self.btn_list)
            if hasattr(self, 'btn_up'):
                button_widgets.append(self.btn_up)
            if hasattr(self, 'btn_reset'):
                button_widgets.append(self.btn_reset)
            if hasattr(self, 'btn_choose'):
                button_widgets.append(self.btn_choose)
            if hasattr(self, 'btn_create_folder'):
                button_widgets.append(self.btn_create_folder)
            if hasattr(self, 'btn_add_pair'):
                button_widgets.append(self.btn_add_pair)

            # Измеряем размеры существующих кнопок
            for widget in button_widgets:
                try:
                    if hasattr(widget, 'winfo_reqwidth'):
                        button_widths.append(widget.winfo_reqwidth())
                except:
                    pass

            if button_widths:
                measurements['buttons'] = {
                        'avg_width'  : sum(button_widths) / len(button_widths),
                        'total_count': len(button_widths)
                        }

        except Exception as e:
            print(f"Ошибка при измерении UI элементов: {e}")
            # Возвращаем базовые размеры в случае ошибки
            measurements = self._get_fallback_measurements()

        return measurements

    def _get_fallback_measurements(self):
        """Возвращает базовые размеры UI элементов в случае ошибки измерения"""
        return {
                'top_frame'     : { 'width': 1350, 'height': 200 },
                'mid_frame'     : { 'width': 1350, 'height': 100 },
                'pairs_frame'   : { 'width': 1350, 'height': 300 },
                'opts_frame'    : { 'width': 1350, 'height': 150 },
                'actions'       : { 'width': 1350, 'height': 50 },
                'progress_frame': { 'width': 1350, 'height': 50 },
                'out_frame'     : { 'width': 1350, 'height': 200 },
                'remote_tree'   : {
                        'total_width': 500,
                        'columns'    : { 'name': 400, 'type': 100 }
                        },
                'pairs_tree'    : {
                        'total_width': 950,
                        'columns'    : { 'remote': 120, 'path': 250, 'local': 400, 'status': 180 }
                        },
                'path_entry'    : { 'width': 400, 'height': 25 },
                'local_entry'   : { 'width': 600, 'height': 25 },
                'buttons'       : { 'avg_width': 100, 'total_count': 7 }
                }

    def _calculate_optimal_window_width(self):
        """Вычисляет оптимальную ширину окна на основе реальных размеров UI элементов"""
        try:
            # 1. Базовые отступы окна
            base_padding = 20  # Отступы от краёв экрана

            # 2. Получаем измерения UI элементов
            measurements = self._measure_ui_elements()

            # 3. Вычисляем максимальную ширину контента
            content_widths = []

            # Добавляем ширину основных секций
            for frame_name in ['top_frame', 'mid_frame', 'pairs_frame', 'opts_frame', 'actions', 'progress_frame',
                               'out_frame']:
                if frame_name in measurements:
                    content_widths.append(measurements[frame_name]['width'])

            # Добавляем ширину Treeview (если больше секций)
            if 'remote_tree' in measurements:
                content_widths.append(measurements['remote_tree']['total_width'])

            if 'pairs_tree' in measurements:
                content_widths.append(measurements['pairs_tree']['total_width'])

            # 4. Учитываем отступы между элементами
            ui_padding = UI_PADX * 2  # Отступы слева и справа для каждой секции

            # 5. Вертикальный скроллбар
            scrollbar_width = 20  # Стандартная ширина скроллбара

            # 6. Вычисление максимальной ширины контента
            if content_widths:
                max_content_width = max(content_widths)
            else:
                max_content_width = 1200  # Базовое значение

            # 7. Итоговая ширина с запасом
            optimal_width = max_content_width + scrollbar_width + base_padding + ui_padding

            # 8. Ограничения
            min_width = 1200  # Минимальная ширина
            max_width = 1920  # Максимальная ширина (Full HD)

            final_width = max(min_width, min(optimal_width, max_width))

            print(f"Расчёт оптимальной ширины окна:")
            print(f"  Максимальная ширина контента: {max_content_width}")
            print(f"  Отступы: {base_padding + ui_padding}")
            print(f"  Скроллбар: {scrollbar_width}")
            print(f"  Итоговая ширина: {final_width}")

            return final_width

        except Exception as e:
            print(f"Ошибка при расчёте оптимальной ширины: {e}")
            return 1400  # Возвращаем текущее значение в случае ошибки

    def _apply_dynamic_geometry(self):
        """Применяет динамически рассчитанную геометрию окна"""
        try:
            # Вычисляем оптимальную ширину
            optimal_width = self._calculate_optimal_window_width()
            current_height = self.winfo_height()

            # Применяем новую геометрию
            new_geometry = f"{optimal_width}x{current_height}"
            self.geometry(new_geometry)

            print(f"Применена динамическая геометрия: {new_geometry}")

            # Центрируем окно после изменения размера
            self.after(100, self.center_window)

        except Exception as e:
            print(f"Ошибка при применении динамической геометрии: {e}")

    def _update_window_size_after_layout(self):
        """Обновляет размер окна после завершения построения layout'а"""
        try:
            # Даём время на полную отрисовку UI
            self.after(200, self._apply_dynamic_geometry)
        except Exception as e:
            print(f"Ошибка при планировании обновления размера окна: {e}")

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

        # Проверяем уникальность пары
        new_pair = SyncPair(remote=remote, remote_path=rpath, local_path=lpath)
        if any(p.key() == new_pair.key() for p in self.pairs):
            messagebox.showwarning("Duplicate pair", f"Pair {new_pair.label()} already exists.")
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

        # Добавляем пару и обновляем интерфейс
        self.pairs.append(new_pair)
        self._update_pairs_display()

        # Сохраняем конфигурацию с автоматической дедупликацией
        self._save_pairs_to_config()

        # Логируем успешное добавление
        self._append_output(f"[info] Added sync pair: {new_pair.label()}\n")

    def _update_pairs_display(self):
        """Обновляет отображение пар в Treeview с улучшенным статусом"""
        # Очищаем существующие записи
        for item in self.pairs_tree.get_children():
            self.pairs_tree.delete(item)

        # Добавляем пары с детальным статусом
        for i, pair in enumerate(self.pairs):
            remote_path = pair.remote_path or "/"
            status = self._get_pair_status_display(pair)
            self.pairs_tree.insert("", "end", iid=str(i), values=(
                    pair.remote,
                    remote_path,
                    pair.local_path,
                    status
                    )
                                   )

    def _get_pair_status_display(self, pair: SyncPair) -> str:
        """Возвращает локализованный статус пары для отображения"""
        status_parts = []
        if pair.preview_completed:
            status_parts.append(f"✓ {self._tr('status_preview')}")
        if pair.init_completed:
            status_parts.append(f"✓ {self._tr('status_init')}")
        if pair.first_sync_completed:
            status_parts.append(f"✓ {self._tr('status_first_sync')}")

        return ", ".join(status_parts) if status_parts else self._tr("status_not_started")

    def _pairs_context_menu(self, event):
        # Получаем выбранный элемент
        selection = self.pairs_tree.selection()
        if not selection:
            return

        # Получаем индекс выбранной пары
        idx = int(selection[0])
        if idx < 0 or idx >= len(self.pairs):
            return

        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label=self._tr("ctx_preview"), command=lambda i=idx: self._preview_pair(i))
        menu.add_command(label=self._tr("ctx_init"), command=lambda i=idx: self._init_pair(i))
        menu.add_command(label=self._tr("ctx_sync"), command=lambda i=idx: self._sync_pair(i))
        menu.add_separator()
        menu.add_command(label=self._tr("ctx_create_timer"), command=lambda i=idx: self._create_systemd_timer(i))
        menu.add_command(label=self._tr("ctx_remove_timer"), command=lambda i=idx: self._remove_systemd_timer(i))
        menu.add_separator()
        menu.add_command(label=self._tr("ctx_remove"), command=lambda i=idx: self._remove_pair(i))
        menu.tk_popup(event.x_root, event.y_root)

    def _remove_pair(self, idx: int):
        if idx < 0 or idx >= len(self.pairs):
            return

        # Получаем информацию об удаляемой паре для логирования
        removed_pair = self.pairs[idx]

        # Удаляем пару
        del self.pairs[idx]

        # Обновляем интерфейс
        self._update_pairs_display()

        # Сохраняем конфигурацию
        self._save_pairs_to_config()

        # Логируем удаление
        self._append_output(f"[info] Removed sync pair: {removed_pair.label()}\n")

    # ---- Options serialization ----
    def _collect_extra_args(self) -> List[str]:
        extra = []
        if self.include_var.get().strip():
            extra.append("--include")
            extra.append(self.include_var.get().strip())
        if self.exclude_var.get().strip():
            extra.append("--exclude")
            extra.append(self.exclude_var.get().strip())
        if self.include_from_var.get().strip():
            extra.append("--include-from")
            extra.append(self.include_from_var.get().strip())
        if self.exclude_from_var.get().strip():
            extra.append("--exclude-from")
            extra.append(self.exclude_from_var.get().strip())
        if self.bwlimit_var.get().strip():
            extra.append("--bwlimit")
            extra.append(self.bwlimit_var.get().strip())
        if self.transfers_var.get().strip():
            extra.append("--transfers")
            extra.append(self.transfers_var.get().strip())
        if self.checkers_var.get().strip():
            extra.append("--checkers")
            extra.append(self.checkers_var.get().strip())
        if self.progress_var.get():
            extra.append("--progress")
        if self.force_var.get():
            extra.append("--force")
        return extra

    # ---- Preview/Sync actions ----
    def _preview_pair(self, idx: int):
        if idx < 0 or idx >= len(self.pairs):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n[preview] {pair.label()}\n")

        extra = self._collect_extra_args()
        self._active_pair = idx
        self._update_status("running", [pair.label()])

        # Adjust paths for files if needed (rclone bisync requires directories)
        adjusted_src, adjusted_extra, is_file = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
        if is_file:
            self._append_output(f"[preview] Detected file path, using parent directory with --include filter\n")

        def on_done(rc: int):
            self._active_pair = None
            self._update_status("idle")
            if rc == 0:
                self._append_output(f"[preview] {pair.label()} - completed successfully\n")
                # Устанавливаем флаг завершения preview
                pair.preview_completed = True
                self._update_pairs_display()
                self._save_pairs_to_config()
            else:
                self._append_output(f"[preview] {pair.label()} - failed (exit code {rc})\n")

        def run_with_cb():
            # Use adjusted source path and extra arguments
            src_path = f"{pair.remote}:{adjusted_src}" if adjusted_src else f"{pair.remote}:"
            rclone_service.bisync(
                    src_path, pair.dst(),
                    dry_run=True,
                    extra_args=adjusted_extra,
                    log_consumer=lambda x: self._append_output(x) if x is not None else None,
                    completion_callback=on_done
                    )

        threading.Thread(target=run_with_cb, daemon=True).start()

    def _init_pair(self, idx: int):
        if idx < 0 or idx >= len(self.pairs):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n[init] {pair.label()}\n")

        extra = self._collect_extra_args()
        self._active_pair = idx
        self._update_status("running", [pair.label()])

        # Adjust paths for files if needed (rclone bisync requires directories)
        adjusted_src, adjusted_extra, is_file = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
        if is_file:
            self._append_output(f"[init] Detected file path, using parent directory with --include filter\n")

        def on_done(rc: int):
            self._active_pair = None
            self._update_status("idle")
            if rc == 0:
                self._append_output(f"[init] {pair.label()} - completed successfully\n")
                # Устанавливаем флаг завершения init
                pair.init_completed = True
                self._update_pairs_display()
                self._save_pairs_to_config()
            else:
                self._append_output(f"[init] {pair.label()} - failed (exit code {rc})\n")

        def run_with_cb():
            # Use adjusted source path and extra arguments
            src_path = f"{pair.remote}:{adjusted_src}" if adjusted_src else f"{pair.remote}:"
            rclone_service.bisync(
                    src_path, pair.dst(),
                    resync=True,
                    extra_args=adjusted_extra,
                    log_consumer=lambda x: self._append_output(x) if x is not None else None,
                    completion_callback=on_done
                    )

        threading.Thread(target=run_with_cb, daemon=True).start()

    def _sync_pair(self, idx: int):
        if idx < 0 or idx >= len(self.pairs):
            return
        pair = self.pairs[idx]
        self._append_output(f"\n[sync] {pair.label()}\n")

        extra = self._collect_extra_args()
        self._active_pair = idx
        self._update_status("running", [pair.label()])

        # Adjust paths for files if needed (rclone bisync requires directories)
        adjusted_src, adjusted_extra, is_file = self._adjust_for_file_if_needed(pair.remote, pair.remote_path, extra)
        if is_file:
            self._append_output(f"[sync] Detected file path, using parent directory with --include filter\n")

        def on_done(rc: int):
            self._active_pair = None
            self._update_status("idle")
            if rc == 0:
                self._append_output(f"[sync] {pair.label()} - completed successfully\n")
                # Устанавливаем флаг завершения первой синхронизации
                pair.first_sync_completed = True
                self._update_pairs_display()
                self._save_pairs_to_config()
            else:
                self._append_output(f"[sync] {pair.label()} - failed (exit code {rc})\n")

        def run_with_cb():
            # Use adjusted source path and extra arguments
            src_path = f"{pair.remote}:{adjusted_src}" if adjusted_src else f"{pair.remote}:"
            rclone_service.bisync(
                    src_path, pair.dst(),
                    extra_args=adjusted_extra,
                    log_consumer=lambda x: self._append_output(x) if x is not None else None,
                    completion_callback=on_done
                    )

        threading.Thread(target=run_with_cb, daemon=True).start()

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
            messagebox.showerror("Интервал",
                                 "Неверный формат интервала. Используйте N[s|m|h], например: 30s, 1m, 5m, 1h"
                                 )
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
        cmd_parts: List[str] = [RCLONE_BIN, "bisync", f"{pair.remote}:{adj_path}", pair.dst(), "-vv",
                                "--stats-one-line"]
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
            messagebox.showinfo("systemd",
                                f"Создано и запущено: {timer_name}\nИнтервал: {interval}{note}\nУдалить таймер можно через контекстное меню пары → Remove systemd timer…"
                                )
            self._append_output(f"\n[systemd] Created {service_name} and {timer_name} (interval {interval})\n")
        else:
            messagebox.showwarning("systemd",
                                   f"Не удалось активировать таймер. Проверьте systemd user session.\n\n{''.join(out_msgs)}"
                                   )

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
        if not self.pairs:
            return
        self._append_output(f"\n[preview] All pairs ({len(self.pairs)})\n")
        self._update_status("running", [f"{len(self.pairs)} pairs"])
        for i in range(len(self.pairs)):
            self._preview_pair(i)

    def _init_all(self):
        if not self.pairs:
            return
        self._append_output(f"\n[init] All pairs ({len(self.pairs)})\n")
        self._update_status("running", [f"{len(self.pairs)} pairs"])
        for i in range(len(self.pairs)):
            self._init_pair(i)

    def _sync_all(self):
        if not self.pairs:
            return
        self._append_output(f"\n[sync] All pairs ({len(self.pairs)})\n")
        self._update_status("running", [f"{len(self.pairs)} pairs"])
        for i in range(len(self.pairs)):
            self._sync_pair(i)

    def _stop_active(self):
        rclone_service.terminate_active()
        self._append_output("\n[requested to stop active rclone process]\n")
        self._update_status("idle")

    def _update_status(self, status: str, active_ops: List[str] = None):
        """Update status and progress display"""
        if status == "idle":
            self.status_label.config(text=self._tr("status_idle"))
            self.progress_bar.stop()
            self.progress_bar.configure(mode='determinate', value=0)
            self.active_ops_label.config(text="")
        elif status == "running":
            self.status_label.config(text=self._tr("status_running"))
            self.progress_bar.configure(mode='indeterminate')
            self.progress_bar.start(10)
            if active_ops:
                ops_text = ", ".join(active_ops[:3])  # Show first 3 operations
                if len(active_ops) > 3:
                    ops_text += f" (+{len(active_ops) - 3} more)"
                self.active_ops_label.config(text=ops_text)
        elif status == "stopping":
            self.status_label.config(text=self._tr("status_stopping"))
            self.progress_bar.stop()
            self.progress_bar.configure(mode='determinate', value=0)
            self.active_ops_label.config(text="")

        # Update scroll region to ensure all content is accessible
        self.main_canvas.update_idletasks()
        self.main_canvas.configure(scrollregion=self.main_canvas.bbox("all"))

    def _get_active_operations(self) -> List[str]:
        """Get list of currently active operations"""
        active_ops = []
        for i, pair in enumerate(self.pairs):
            # Check if this pair is currently being processed
            # This is a simple implementation - in a real app you'd track process IDs
            if hasattr(self, '_active_pair') and self._active_pair == i:
                active_ops.append(pair.label())
        return active_ops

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
        if hasattr(self, 'output') and self.output:
            self.output.insert(tk.END, text)
            self.output.see(tk.END)

            # Update scroll region when new content is added
            self.main_canvas.update_idletasks()
            self.main_canvas.configure(scrollregion=self.main_canvas.bbox("all"))

    def _save_log(self):
        path = filedialog.asksaveasfilename(defaultextension=".log",
                                            filetypes=[("Log files", "*.log"), ("All files", "*.*")]
                                            )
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
        self._refresh_remotes()
        self._refresh_remote_list()

    # ---- Config helpers ----

    def _create_yandex_remote(self):
        # Обобщённый мастер: просто открыть rclone config
        _open_rclone_config()

    def _deduplicate_pairs(self, pairs: List[SyncPair]) -> List[SyncPair]:
        """Удаляет дубликаты пар, сохраняя порядок и последние статусы"""
        seen_keys = set()
        unique_pairs = []

        # Проходим по парам в обратном порядке, чтобы сохранить последние статусы
        for pair in reversed(pairs):
            key = pair.key()
            if key not in seen_keys:
                seen_keys.add(key)
                unique_pairs.insert(0, pair)  # Вставляем в начало для сохранения порядка

        return unique_pairs

    def _pair_to_dict(self, pair: SyncPair) -> Dict[str, Any]:
        """Преобразует SyncPair в словарь для сохранения"""
        return {
                "remote"              : pair.remote,
                "remote_path"         : pair.remote_path,
                "local_path"          : pair.local_path,
                "preview_completed"   : pair.preview_completed,
                "init_completed"      : pair.init_completed,
                "first_sync_completed": pair.first_sync_completed
                }

    def _save_pairs_to_config(self) -> None:
        """Сохраняет пары в конфигурацию с дедупликацией"""
        try:
            # Дедупликация перед сохранением
            unique_pairs = self._deduplicate_pairs(self.pairs)

            # Преобразование в словари
            data = [self._pair_to_dict(p) for p in unique_pairs]

            # Сохранение через config_manager
            config_manager.save_pairs(data)

            # Логирование операции
            if len(unique_pairs) != len(self.pairs):
                removed_count = len(self.pairs) - len(unique_pairs)
                self._append_output(f"[info] Removed {removed_count} duplicate pairs before saving\n")

        except Exception as e:
            self._append_output(f"[error] Failed to save config: {e}\n")

    def _load_pairs_from_config(self) -> None:
        """Загружает пары из конфигурации с улучшенной обработкой дубликатов"""
        try:
            data = config_manager.load_pairs()
        except Exception as e:
            self._append_output(f"[error] Failed to load config: {e}\n")
            data = []

        if not data:
            return

        # Очищаем существующие пары
        self.pairs.clear()

        # Загружаем пары, пропуская дубликаты
        seen_keys = set()
        loaded_count = 0
        duplicate_count = 0

        for pd in data:
            try:
                # Создаем ключ для проверки уникальности
                key = f"{pd.get('remote', '')}|{pd.get('remote_path', '')}|{pd.get('local_path', '')}"

                # Пропускаем дубликаты
                if key in seen_keys:
                    duplicate_count += 1
                    continue
                seen_keys.add(key)

                # Создаем объект SyncPair с загруженными статусами
                p = SyncPair(
                        remote=str(pd.get("remote", DEFAULT_REMOTE_NAME)),
                        remote_path=str(pd.get("remote_path", "")),
                        local_path=str(pd.get("local_path", os.path.expanduser("~/YandexDisk"))),
                        preview_completed=bool(pd.get("preview_completed", False)),
                        init_completed=bool(pd.get("init_completed", False)),
                        first_sync_completed=bool(pd.get("first_sync_completed", False))
                        )
                self.pairs.append(p)
                loaded_count += 1

            except Exception as e:
                self._append_output(f"[error] Failed to load pair: {e}\n")
                continue

        # Логируем результаты загрузки
        if duplicate_count > 0:
            self._append_output(f"[info] Loaded {loaded_count} pairs, skipped {duplicate_count} duplicates\n")
        else:
            self._append_output(f"[info] Loaded {loaded_count} pairs from configuration\n")

        # Обновляем отображение
        self._update_pairs_display()

        # Если были дубликаты, сохраняем очищенную конфигурацию
        if duplicate_count > 0:
            self._append_output(f"[info] Cleaning up configuration file...\n")
            self._save_pairs_to_config()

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
        ttk.Button(btns, text="Refresh", command=lambda: self._refresh_listbox_with_remotes(lb)).pack(side=tk.LEFT,
                                                                                                      padx=4
                                                                                                      )
        ttk.Button(btns, text="Close", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def _refresh_listbox_with_remotes(self, lb: tk.Listbox):
        lb.delete(0, tk.END)
        for r in list_remotes():
            lb.insert(tk.END, r)

    def _cleanup_config_duplicates(self):
        """Принудительно очищает дубликаты в конфигурации"""
        try:
            # Загружаем текущую конфигурацию
            data = config_manager.load_pairs()
            if not data:
                self._append_output("[info] No configuration data to clean up\n")
                return

            # Подсчитываем дубликаты
            seen_keys = set()
            unique_data = []
            duplicate_count = 0

            for pd in data:
                key = f"{pd.get('remote', '')}|{pd.get('remote_path', '')}|{pd.get('local_path', '')}"
                if key in seen_keys:
                    duplicate_count += 1
                    continue
                seen_keys.add(key)
                unique_data.append(pd)

            if duplicate_count > 0:
                # Сохраняем очищенную конфигурацию
                config_manager.save_pairs(unique_data)
                self._append_output(f"[info] Cleaned up {duplicate_count} duplicate pairs from configuration\n")

                # Перезагружаем пары в интерфейсе
                self._load_pairs_from_config()
            else:
                self._append_output("[info] No duplicates found in configuration\n")

        except Exception as e:
            self._append_output(f"[error] Failed to cleanup configuration: {e}\n")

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
