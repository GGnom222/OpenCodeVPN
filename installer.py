from __future__ import annotations

import ctypes
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog

APP_NAME = "OpenCode VPN"
EXE_NAME = "OpenCode VPN.exe"
RUNTIME_ARCHIVE_NAME = "OpenCodeVPN-runtime.zip"
ROUTER_DIR_NAME = "OpenCode-Router"
RUNTIME_DIR_NAME = "runtime"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

BG = "#0B1018"
SURFACE = "#121A27"
SURFACE_2 = "#1A2436"
SURFACE_3 = "#223049"
INPUT_BG = "#0E1522"
BORDER = "#22304A"
TEXT = "#E8EEF9"
MUTED = "#8391A8"
ACCENT = "#5B8CFF"
ACCENT_HOVER = "#7AA2FF"
ACCENT_DARK = "#3E6BE0"
ACCENT_SOFT = "#182742"
SUCCESS = "#34D399"
DANGER = "#F87171"
FONT = "Segoe UI"

WINDOW_W, WINDOW_H = 640, 654
BODY_PAD = 28


def base_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def asset_path(name: str) -> Path:
    base = base_dir()
    for candidate in (base / name, base / "assets" / name):
        if candidate.exists():
            return candidate
    return base / name


def default_install_dir() -> Path:
    local_appdata = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return local_appdata / "Programs" / "OpenCodeVPN"


def known_folder(name: str, override_env: str) -> Path:
    override = os.environ.get(override_env)
    if override:
        return Path(override)
    result = subprocess.check_output(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"[Environment]::GetFolderPath('{name}')",
        ],
        text=True,
        creationflags=CREATE_NO_WINDOW,
    ).strip()
    if not result:
        raise RuntimeError(f"Не удалось определить папку {name}")
    return Path(result)


def make_shortcut(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["OCVPN_LNK"] = str(link)
    env["OCVPN_TARGET"] = str(target)
    env["OCVPN_WORKDIR"] = str(target.parent)
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$s = $ws.CreateShortcut($env:OCVPN_LNK); "
        "$s.TargetPath = $env:OCVPN_TARGET; "
        "$s.WorkingDirectory = $env:OCVPN_WORKDIR; "
        "$s.Description = 'OpenCode VPN'; "
        "$s.IconLocation = $env:OCVPN_TARGET + ',0'; "
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        env=env,
        creationflags=CREATE_NO_WINDOW,
    )


def install_runtime(target_dir: Path, report) -> None:
    archive = asset_path(RUNTIME_ARCHIVE_NAME)
    if not archive.is_file():
        raise RuntimeError("В установщике отсутствует архив компонентов")
    final = target_dir / RUNTIME_DIR_NAME
    staging = target_dir / (RUNTIME_DIR_NAME + ".new")
    backup = target_dir / (RUNTIME_DIR_NAME + ".old")
    for path in (staging, backup):
        if path.exists():
            shutil.rmtree(path)
    staging.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            total = sum(max(info.file_size, 1) for info in members) or 1
            done = 0
            next_report = 0
            root = staging.resolve()
            for info in members:
                dest = (staging / info.filename).resolve()
                if dest != root and root not in dest.parents:
                    raise RuntimeError("Некорректный путь в архиве компонентов")
                bundle.extract(info, staging)
                done += max(info.file_size, 1)
                if done >= next_report:
                    report(48 + min(34, int(done * 34 / total)), "Устанавливаю компоненты…")
                    next_report = done + total // 20
        old_data = final / ROUTER_DIR_NAME / "data"
        if old_data.is_dir():
            new_data = staging / ROUTER_DIR_NAME / "data"
            if new_data.exists():
                shutil.rmtree(new_data)
            shutil.copytree(old_data, new_data, ignore=shutil.ignore_patterns("*.log"))
        if final.exists():
            os.replace(final, backup)
        os.replace(staging, final)
    except Exception:
        if not final.exists() and backup.exists():
            try:
                os.replace(backup, final)
            except OSError:
                pass
        shutil.rmtree(staging, ignore_errors=True)
        raise
    shutil.rmtree(backup, ignore_errors=True)


def perform_install(target_dir: Path, progress=None) -> Path:
    def report(percent: int, text: str) -> None:
        if progress:
            progress(percent, text)

    report(8, "Создаю папку установки…")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / EXE_NAME
    incoming = target.with_name(target.name + ".new")
    incoming.unlink(missing_ok=True)
    try:
        report(18, "Копирую приложение…")
        shutil.copy2(asset_path(EXE_NAME), incoming)
        report(42, "Завершаю копирование…")
        os.replace(incoming, target)
        report(46, "Устанавливаю компоненты…")
        install_runtime(target_dir, report)
        report(86, "Создаю ярлыки…")
        desktop = known_folder("Desktop", "OCVPN_DESKTOP_DIR")
        programs = known_folder("Programs", "OCVPN_PROGRAMS_DIR")
        make_shortcut(desktop / f"{APP_NAME}.lnk", target)
        make_shortcut(programs / f"{APP_NAME}.lnk", target)
    except Exception:
        try:
            incoming.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    report(100, "Готово")
    return target


def rounded_polygon(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs):
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1,
        x2, y1 + r, x2, y1 + r, x2, y2 - r, x2, y2 - r, x2, y2,
        x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2, x1, y2,
        x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=32, **kwargs)


class RoundButton(tk.Canvas):
    def __init__(
        self,
        parent,
        text: str,
        command,
        width: int = 160,
        height: int = 42,
        kind: str = "primary",
        font=(FONT, 10, "bold"),
    ):
        super().__init__(
            parent,
            width=width,
            height=height,
            bg=parent.cget("bg"),
            highlightthickness=0,
            bd=0,
            takefocus=1,
            cursor="hand2",
        )
        self._bw, self._bh = width, height
        self._text = text
        self.command = command
        self.kind = kind
        self._font = font
        self._hover = False
        self._pressed = False
        self._focused = False
        self._enabled = True
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", self._on_key)
        self.bind("<space>", self._on_key)
        self._draw()

    def _palette(self):
        if self.kind == "primary":
            if not self._enabled:
                return "#243453", "#31466C", "#71809A"
            if self._pressed:
                return ACCENT_DARK, ACCENT, "#FFFFFF"
            if self._hover:
                return ACCENT_HOVER, ACCENT_HOVER, "#FFFFFF"
            return ACCENT, ACCENT, "#FFFFFF"
        if not self._enabled:
            return SURFACE, BORDER, "#5C6B82"
        if self._pressed:
            return "#2A3B58", "#3B5480", TEXT
        if self._hover:
            return SURFACE_3, "#31466C", TEXT
        return SURFACE_2, BORDER, TEXT

    def _draw(self):
        self.delete("all")
        fill, outline, fg = self._palette()
        if self._focused and self._enabled:
            rounded_polygon(self, 0, 0, self._bw, self._bh, 12, fill=ACCENT_SOFT, outline="")
        inset = 2 if (self._focused and self._enabled) else 1
        x1, y1, x2, y2 = inset, inset, self._bw - inset, self._bh - inset
        rounded_polygon(self, x1, y1, x2, y2, 10, fill=outline, outline="")
        rounded_polygon(self, x1 + 1, y1 + 1, x2 - 1, y2 - 1, 9, fill=fill, outline="")
        self.create_text(
            self._bw / 2,
            self._bh / 2 - 0.5,
            text=self._text,
            fill=fg,
            font=self._font,
        )

    def set_text(self, text: str) -> None:
        self._text = text
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._pressed = False
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def invoke(self) -> None:
        if self._enabled and self.command:
            self.command()

    def _on_enter(self, _event=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None):
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event=None):
        if self._enabled:
            self._pressed = True
            self.focus_set()
            self._draw()

    def _inside(self) -> bool:
        x, y = self.winfo_pointerxy()
        return 0 <= x - self.winfo_rootx() < self._bw and 0 <= y - self.winfo_rooty() < self._bh

    def _on_release(self, _event=None):
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._enabled and self._inside():
            self.invoke()

    def _on_key(self, _event=None):
        self.invoke()
        return "break"

    def _on_focus_in(self, _event=None):
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None):
        self._focused = False
        self._draw()


class InstallerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.state = "ready"
        self.installed_path: Path | None = None
        self.events: queue.Queue = queue.Queue()
        self._target = 0.0
        self._shown = 0.0
        self._pending = None
        self._finalizing = False
        self._started = 0.0
        self.dest_var = tk.StringVar(value=str(default_install_dir()))
        self.status_var = tk.StringVar(value="Готово к установке")
        self.percent_var = tk.StringVar(value="0%")
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(40, self._poll_events)
        self.root.after(80, self.primary.focus_set)

    # --- ui -----------------------------------------------------------------

    def _build_ui(self) -> None:
        root = self.root
        root.title("Установка OpenCode VPN")
        root.configure(bg=BG)
        root.resizable(False, False)
        try:
            icon = asset_path("app.ico")
            if icon.exists():
                root.iconbitmap(default=str(icon))
        except Exception:
            pass

        banner_canvas = tk.Canvas(root, width=WINDOW_W, height=196, bg=BG, highlightthickness=0, bd=0)
        banner_canvas.pack(side="top", fill="x")
        banner_img = asset_path("banner.png")
        if banner_img.exists():
            self._banner_image = tk.PhotoImage(file=str(banner_img))
            banner_canvas.create_image(0, 0, anchor="nw", image=self._banner_image)

        footer = tk.Frame(root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=BODY_PAD, pady=(8, 22))
        tk.Label(
            footer,
            text="Установка для текущего пользователя",
            bg=BG,
            fg="#65738A",
            font=(FONT, 9),
        ).pack(side="left")
        self.primary = RoundButton(
            footer,
            "Установить",
            self._on_primary,
            width=214,
            height=44,
            kind="primary",
        )
        self.primary.pack(side="right")
        self.secondary = RoundButton(
            footer,
            "Отмена",
            self._on_secondary,
            width=112,
            height=44,
            kind="secondary",
            font=(FONT, 10),
        )
        self.secondary.pack(side="right", padx=(0, 10))

        body = tk.Frame(root, bg=BG, padx=BODY_PAD, pady=0)
        body.pack(side="top", fill="both", expand=True, pady=(22, 0))

        tk.Label(
            body,
            text="Что будет установлено",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9, "bold"),
            anchor="w",
        ).pack(fill="x")
        card = tk.Frame(body, bg=SURFACE, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="x", pady=(8, 0))
        rows = tk.Frame(card, bg=SURFACE)
        rows.pack(fill="x", padx=16, pady=12)
        for text in (
            "Приложение OpenCode VPN 2.2.4",
            "OpenCode Router, Xray и Node.js — в комплекте",
            "Ярлыки на рабочем столе и в меню «Пуск»",
            "Плагин ротации для OpenCode — автоматически при первом запуске",
        ):
            self._feature_row(rows, text)

        tk.Label(
            body,
            text="Папка установки",
            bg=BG,
            fg=MUTED,
            font=(FONT, 9, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(18, 0))
        folder_row = tk.Frame(body, bg=BG)
        folder_row.pack(fill="x", pady=(8, 0))
        folder_row.columnconfigure(0, weight=1)
        self.dest_entry = tk.Entry(
            folder_row,
            textvariable=self.dest_var,
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            font=(FONT, 10),
            bd=0,
        )
        self.dest_entry.grid(row=0, column=0, sticky="ew", ipady=9)
        self.dest_entry.bind("<Return>", lambda _e: self._start_install())
        self.browse_btn = RoundButton(
            folder_row,
            "Обзор…",
            self._choose_folder,
            width=108,
            height=40,
            kind="secondary",
            font=(FONT, 10),
        )
        self.browse_btn.grid(row=0, column=1, padx=(10, 0))

        status_row = tk.Frame(body, bg=BG)
        status_row.pack(fill="x", pady=(22, 7))
        self.status_label = tk.Label(
            status_row,
            textvariable=self.status_var,
            bg=BG,
            fg=MUTED,
            font=(FONT, 10),
            anchor="w",
        )
        self.status_label.pack(side="left", fill="x", expand=True)
        self.percent_label = tk.Label(
            status_row,
            textvariable=self.percent_var,
            bg=BG,
            fg=MUTED,
            font=(FONT, 10, "bold"),
        )
        self.percent_label.pack(side="right")

        self.progress_canvas = tk.Canvas(
            body,
            width=WINDOW_W - BODY_PAD * 2,
            height=8,
            bg=BG,
            highlightthickness=0,
            bd=0,
        )
        self.progress_canvas.pack(fill="x")
        self._draw_progress(0)

    def _feature_row(self, parent, text: str) -> None:
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=4)
        icon = tk.Canvas(row, width=22, height=22, bg=SURFACE, highlightthickness=0, bd=0)
        icon.pack(side="left", padx=(0, 10))
        icon.create_oval(1, 1, 21, 21, fill=ACCENT_SOFT, outline="")
        icon.create_line(
            6,
            11,
            9.5,
            14.5,
            16,
            7,
            fill=ACCENT,
            width=2,
            capstyle=tk.ROUND,
            joinstyle=tk.ROUND,
        )
        tk.Label(
            row,
            text=text,
            bg=SURFACE,
            fg=TEXT,
            font=(FONT, 10),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

    def _draw_progress(self, value: float, color: str = ACCENT) -> None:
        canvas = self.progress_canvas
        canvas.delete("all")
        width = WINDOW_W - BODY_PAD * 2
        height = 8
        rounded_polygon(canvas, 0, 0, width, height, height / 2, fill=SURFACE_2, outline="")
        value = max(0.0, min(100.0, value))
        if value > 0:
            fill_w = max(height, width * value / 100.0)
            rounded_polygon(canvas, 0, 0, min(width, fill_w), height, height / 2, fill=color, outline="")

    # --- actions ------------------------------------------------------------

    def _choose_folder(self) -> None:
        if self.state == "installing":
            return
        current = self.dest_var.get().strip() or str(default_install_dir())
        chosen = filedialog.askdirectory(
            parent=self.root,
            initialdir=current,
            title="Выберите папку установки",
            mustexist=False,
        )
        if chosen:
            self.dest_var.set(str(Path(chosen)))
            self.dest_entry.xview_moveto(1.0)

    def _set_ready_controls(self) -> None:
        self.dest_entry.configure(state="normal")
        self.browse_btn.set_enabled(True)

    def _set_busy_controls(self) -> None:
        self.dest_entry.configure(state="disabled", disabledbackground=INPUT_BG, disabledforeground=MUTED)
        self.browse_btn.set_enabled(False)

    def _start_install(self) -> None:
        if self.state == "installing":
            return
        raw = self.dest_var.get().strip().strip('"')
        if not raw:
            self._show_error("Укажите папку установки")
            return
        target_dir = Path(raw)
        self.state = "installing"
        self.installed_path = None
        self._pending = None
        self._finalizing = False
        self._target = 0.0
        self._shown = 0.0
        self._started = time.monotonic()
        self._set_busy_controls()
        self.primary.set_text("Установка…")
        self.primary.set_enabled(False)
        self.secondary.set_text("Отмена")
        self.secondary.set_enabled(False)
        self.status_label.configure(fg=MUTED)
        self.percent_label.configure(fg=MUTED)
        self.status_var.set("Подготовка к установке…")
        self.percent_var.set("0%")
        self._draw_progress(0)
        threading.Thread(target=self._worker, args=(target_dir,), daemon=True).start()
        self.root.after(25, self._animate_progress)

    def _worker(self, target_dir: Path) -> None:
        try:
            target = perform_install(
                target_dir,
                progress=lambda percent, text: self.events.put(("status", (percent, text))),
            )
            self.events.put(("done", target))
        except PermissionError:
            self.events.put(
                ("error", "Не удалось заменить файл. Закройте OpenCode VPN и повторите установку.")
            )
        except Exception as exc:
            self.events.put(("error", f"Ошибка установки: {exc}"))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    percent, text = value
                    self._target = max(self._target, float(percent))
                    if self.state == "installing":
                        self.status_var.set(text)
                elif kind in ("done", "error"):
                    self._pending = (kind, value)
        except queue.Empty:
            pass
        self.root.after(40, self._poll_events)

    def _animate_progress(self) -> None:
        if self.state != "installing" or self._finalizing:
            return
        if self._pending and self._pending[0] == "error":
            self._finalizing = True
            self._draw_progress(self._shown, DANGER)
            self.root.after(220, self._finish_install)
            return
        delta = self._target - self._shown
        self._shown += delta * 0.16
        if self._target - self._shown < 0.4:
            self._shown = self._target
        self._draw_progress(self._shown)
        self.percent_var.set(f"{int(round(self._shown))}%")
        if self._pending and self._shown >= 99.9:
            self._finalizing = True
            remaining = max(0.0, 0.85 - (time.monotonic() - self._started))
            self.root.after(int(remaining * 1000) + 10, self._finish_install)
            return
        self.root.after(25, self._animate_progress)

    def _finish_install(self) -> None:
        self._finalizing = False
        if not self._pending:
            return
        kind, value = self._pending
        if kind == "done":
            self.state = "done"
            self.installed_path = value
            self._shown = 100.0
            self._draw_progress(100, SUCCESS)
            self.percent_var.set("100%")
            self.percent_label.configure(fg=SUCCESS)
            self.status_var.set("OpenCode VPN успешно установлен")
            self.status_label.configure(fg=SUCCESS)
            self.primary.set_text("Запустить OpenCode VPN")
            self.primary.set_enabled(True)
            self.secondary.set_text("Закрыть")
            self.secondary.set_enabled(True)
        else:
            self._show_error(str(value))

    def _show_error(self, message: str) -> None:
        self.state = "error"
        self._finalizing = False
        self._pending = None
        self.status_var.set(message)
        self.status_label.configure(fg=DANGER)
        self.percent_var.set("")
        self.percent_label.configure(fg=DANGER)
        if self._shown <= 0:
            self._draw_progress(0)
        else:
            self._draw_progress(self._shown, DANGER)
        self._set_ready_controls()
        self.primary.set_text("Повторить")
        self.primary.set_enabled(True)
        self.secondary.set_text("Закрыть")
        self.secondary.set_enabled(True)

    def _on_primary(self) -> None:
        if self.state == "done":
            self._launch()
        else:
            self._start_install()

    def _launch(self) -> None:
        if not self.installed_path or not self.installed_path.exists():
            self._show_error("Установленный файл не найден")
            return
        try:
            subprocess.Popen([str(self.installed_path)], cwd=str(self.installed_path.parent))
        except OSError as exc:
            self.status_var.set(f"Не удалось запустить приложение: {exc}")
            self.status_label.configure(fg=DANGER)
            return
        self.root.destroy()

    def _on_secondary(self) -> None:
        self._on_close()

    def _on_close(self) -> None:
        if self.state == "installing":
            return
        self.root.destroy()


def enable_dark_titlebar(root: tk.Tk) -> None:
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        for attribute in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
        corner = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner)
        )
    except Exception:
        pass


def center_window(root: tk.Tk, width: int, height: int) -> None:
    root.update_idletasks()
    x = (root.winfo_screenwidth() - width) // 2
    y = (root.winfo_screenheight() - height) // 2 - 10
    root.geometry(f"{width}x{height}+{x}+{max(0, y)}")


def silent_install() -> int:
    try:
        perform_install(default_install_dir())
    except Exception:
        return 1
    return 0


def main() -> int:
    if any(arg.lower() in ("/s", "-s", "--silent") for arg in sys.argv[1:]):
        return silent_install()
    root = tk.Tk()
    root.withdraw()
    app = InstallerApp(root)
    center_window(root, WINDOW_W, WINDOW_H)
    enable_dark_titlebar(root)
    root.deiconify()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
