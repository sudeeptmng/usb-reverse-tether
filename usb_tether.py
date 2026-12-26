#!/usr/bin/env python3
"""
USB Reverse Tether — PC to Phone internet over USB (ADB + gnirehtet).
Pure Python standard library (Tkinter). No extra pip packages required.
"""

from __future__ import annotations

import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

APP_TITLE = "USB Reverse Tether"
BASE_DIR = Path(__file__).resolve().parent
ENGINE_DIR = BASE_DIR / "engine"
CONFIG_PATH = BASE_DIR / "config.json"

ADB_EXE = ENGINE_DIR / "adb.exe"
GNIREHTET_EXE = ENGINE_DIR / "gnirehtet.exe"
CUSTOM_APK = ENGINE_DIR / "usb-tether.apk"
GNIREHTET_APK = CUSTOM_APK if CUSTOM_APK.exists() else (ENGINE_DIR / "gnirehtet.apk")
APK_DOWNLOAD_NAME = "USB-Tether.apk" if CUSTOM_APK.exists() else "gnirehtet.apk"

GNIREHTET_PKG = "com.genymobile.gnirehtet"
DEFAULT_PORT = 31416
DEFAULT_DNS = "8.8.8.8,1.1.1.1"
DNS_PRESETS = [
    "8.8.8.8,1.1.1.1",
    "1.1.1.1,1.0.0.1",
    "8.8.8.8,8.8.4.4",
    "9.9.9.9,149.112.112.112",
]

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if os.name == "nt" else 0

# Dark slate color palette
COLORS = {
    "bg": "#0f172a",          # slate-900
    "card": "#1e293b",        # slate-800
    "card_alt": "#162032",
    "border": "#334155",      # slate-700
    "text": "#f1f5f9",        # slate-100
    "muted": "#94a3b8",       # slate-400
    "accent": "#38bdf8",      # sky-400
    "primary": "#0ea5e9",     # sky-500
    "primary_hov": "#0284c7", # sky-600
    "green": "#22c55e",       # green-500
    "green_bg": "#14532d",
    "amber": "#f59e0b",       # amber-500
    "amber_bg": "#451a03",
    "red": "#ef4444",         # red-500
    "red_hov": "#dc2626",
    "red_bg": "#450a0a",
    "gray_bg": "#334155",
    "log_bg": "#090f1d",
}


def load_config() -> dict:
    defaults = {
        "dns": DEFAULT_DNS,
        "port": DEFAULT_PORT,
        "auto_reconnect": True,
        "auto_start": False,
        "route": "0.0.0.0/0",
    }
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
        except Exception:
            pass
    return defaults


def save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


def build_env() -> dict:
    env = os.environ.copy()
    env["ADB"] = str(ADB_EXE)
    env["GNIREHTET_APK"] = str(GNIREHTET_APK)
    return env


def run_cmd(args: list[str], timeout: float = 15.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args,
            env=build_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode, out.strip()
    except subprocess.TimeoutExpired:
        return -1, "Command timed out."
    except Exception as exc:
        return -1, str(exc)


def parse_adb_devices(output: str) -> list[dict]:
    devices = []
    for line in output.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial = parts[0]
        state = parts[1]
        model = ""
        for p in parts[2:]:
            if p.startswith("model:"):
                model = p.split(":", 1)[1].replace("_", " ")
        devices.append({"serial": serial, "state": state, "model": model or serial})
    return devices


def format_duration(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def check_pc_internet() -> bool:
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 53), timeout=2.0):
                return True
        except OSError:
            continue
    return False


class UsbTetherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.configure(bg=COLORS["bg"])
        self.root.geometry("740x700")
        self.root.minsize(640, 620)

        self.cfg = load_config()
        self.ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()

        self.proc: subprocess.Popen | None = None
        self.running = False
        self.connected = False
        self.connected_since: float | None = None
        self.stopping = False
        self.closing = False
        self._tunnel_stop = threading.Event()

        self.current_serial: str | None = None
        self.current_model: str = "—"
        self.current_state: str = "No phone detected"
        self.apk_installed: bool | None = None
        self.pc_online: bool | None = None
        self.device_map: dict[str, str] = {}
        self.active_user: str = "0"

        self.status_key = "idle"
        self.hint_text = tk.StringVar(value="")

        self.dns_var = tk.StringVar(value=str(self.cfg.get("dns", DEFAULT_DNS)))
        self.port_var = tk.StringVar(value=str(self.cfg.get("port", DEFAULT_PORT)))
        self.auto_reconnect_var = tk.BooleanVar(value=bool(self.cfg.get("auto_reconnect", True)))
        self.auto_start_var = tk.BooleanVar(value=bool(self.cfg.get("auto_start", False)))
        self.device_var = tk.StringVar(value="")

        self.phone_label_var = tk.StringVar(value="Scanning USB...")
        self.apk_label_var = tk.StringVar(value="—")
        self.pc_net_var = tk.StringVar(value="Checking...")
        self.timer_var = tk.StringVar(value="00:00:00")
        self.status_var = tk.StringVar(value="DISCONNECTED")

        self._build_styles()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        if not self._check_engine_files():
            return

        self._log("Ready. Connect your phone via USB with USB debugging enabled.")
        self._log(f"Engine folder: {ENGINE_DIR}")

        self.root.after(120, self._drain_queue)
        self.root.after(500, self._tick_timer)
        self.root.after(3000, self._auto_poll_devices)
        self._refresh_all_async(initial=True)

        if self.auto_start_var.get():
            self.root.after(1500, self._auto_start_if_ready)

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "TCombobox",
            fieldbackground=COLORS["card_alt"],
            background=COLORS["card_alt"],
            foreground=COLORS["text"],
            bordercolor=COLORS["border"],
            arrowcolor=COLORS["text"],
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", COLORS["card_alt"])],
            foreground=[("readonly", COLORS["text"])],
        )

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=COLORS["bg"], padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        # Header
        header = tk.Frame(outer, bg=COLORS["bg"])
        header.pack(fill="x", pady=(0, 12))

        title_col = tk.Frame(header, bg=COLORS["bg"])
        title_col.pack(side="left", fill="x", expand=True)

        tk.Label(
            title_col,
            text="USB Reverse Tether",
            font=("Segoe UI Semibold", 17),
            bg=COLORS["bg"],
            fg=COLORS["text"],
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text="Share PC internet to your phone over USB (all apps, no root)",
            font=("Segoe UI", 9),
            bg=COLORS["bg"],
            fg=COLORS["muted"],
        ).pack(anchor="w", pady=(1, 0))

        self.status_badge = tk.Label(
            header,
            textvariable=self.status_var,
            font=("Segoe UI Semibold", 9),
            bg=COLORS["gray_bg"],
            fg=COLORS["text"],
            padx=12,
            pady=5,
        )
        self.status_badge.pack(side="right", anchor="center")

        # Device & Status Card
        info_card = tk.Frame(
            outer,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        info_card.pack(fill="x", pady=(0, 10))
        info_card.columnconfigure(1, weight=1)
        info_card.columnconfigure(3, weight=1)

        def add_kv(row: int, col: int, label: str, var: tk.StringVar, fg: str = COLORS["text"]) -> tk.Label:
            tk.Label(
                info_card,
                text=label,
                font=("Segoe UI", 8),
                bg=COLORS["card"],
                fg=COLORS["muted"],
            ).grid(row=row * 2, column=col, sticky="w", padx=(0 if col == 0 else 16, 8))
            val = tk.Label(
                info_card,
                textvariable=var,
                font=("Segoe UI Semibold", 10),
                bg=COLORS["card"],
                fg=fg,
            )
            val.grid(row=row * 2 + 1, column=col, sticky="w", padx=(0 if col == 0 else 16, 8), pady=(0, 6 if row == 0 else 0))
            return val

        self.phone_val = add_kv(0, 0, "PHONE (USB)", self.phone_label_var)
        self.pc_net_val = add_kv(0, 2, "PC INTERNET", self.pc_net_var)
        self.apk_val = add_kv(1, 0, "PHONE VPN APP", self.apk_label_var)
        self.timer_val = add_kv(1, 2, "SESSION TIME", self.timer_var, fg=COLORS["accent"])

        # Hint banner (hidden when empty)
        self.hint_frame = tk.Frame(
            outer,
            bg=COLORS["amber_bg"],
            highlightbackground=COLORS["amber"],
            highlightthickness=1,
            padx=12,
            pady=8,
        )
        self.hint_label = tk.Label(
            self.hint_frame,
            textvariable=self.hint_text,
            font=("Segoe UI", 9),
            bg=COLORS["amber_bg"],
            fg="#fde68a",
            justify="left",
            wraplength=600,
        )
        self.hint_label.pack(anchor="w")

        # Main Controls Card
        ctrl_card = tk.Frame(
            outer,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        ctrl_card.pack(fill="x", pady=(0, 10))

        self.primary_btn = tk.Button(
            ctrl_card,
            text="Start Sharing Internet",
            font=("Segoe UI Semibold", 11),
            bg=COLORS["primary"],
            fg="white",
            activebackground=COLORS["primary_hov"],
            activeforeground="white",
            relief="flat",
            bd=0,
            cursor="hand2",
            pady=10,
            command=self._toggle_tether,
        )
        self.primary_btn.pack(fill="x", pady=(0, 10))

        sec_row = tk.Frame(ctrl_card, bg=COLORS["card"])
        sec_row.pack(fill="x")

        btn_specs = [
            ("Refresh", self._refresh_all_async),
            ("Install Phone App", self._install_apk_async),
            ("Push APK to Downloads", self._push_apk_async),
            ("Test Phone Internet", self._test_phone_internet_async),
        ]
        for idx, (text, cmd) in enumerate(btn_specs):
            b = tk.Button(
                sec_row,
                text=text,
                font=("Segoe UI", 8),
                bg=COLORS["card_alt"],
                fg=COLORS["text"],
                activebackground=COLORS["border"],
                activeforeground="white",
                relief="flat",
                highlightbackground=COLORS["border"],
                highlightthickness=1,
                cursor="hand2",
                padx=8,
                pady=6,
                command=cmd,
            )
            b.pack(side="left", fill="x", expand=True, padx=(0 if idx == 0 else 6, 0))

        # Settings Row
        opts_card = tk.Frame(
            outer,
            bg=COLORS["card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        opts_card.pack(fill="x", pady=(0, 10))

        row1 = tk.Frame(opts_card, bg=COLORS["card"])
        row1.pack(fill="x", pady=(0, 6))

        tk.Label(row1, text="DNS:", font=("Segoe UI", 9), bg=COLORS["card"], fg=COLORS["muted"]).pack(side="left")
        self.dns_combo = ttk.Combobox(row1, textvariable=self.dns_var, values=DNS_PRESETS, width=20)
        self.dns_combo.pack(side="left", padx=(6, 16))
        self.dns_combo.bind("<<ComboboxSelected>>", lambda _e: self._persist_cfg())
        self.dns_combo.bind("<FocusOut>", lambda _e: self._persist_cfg())

        tk.Label(row1, text="Port:", font=("Segoe UI", 9), bg=COLORS["card"], fg=COLORS["muted"]).pack(side="left")
        self.port_entry = tk.Entry(
            row1,
            textvariable=self.port_var,
            width=7,
            bg=COLORS["card_alt"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief="flat",
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            font=("Consolas", 9),
        )
        self.port_entry.pack(side="left", padx=(6, 16), ipady=2)
        self.port_entry.bind("<FocusOut>", lambda _e: self._persist_cfg())

        self.device_combo = ttk.Combobox(row1, textvariable=self.device_var, state="readonly", width=22)
        self.device_combo.pack(side="right")
        self.device_combo.bind("<<ComboboxSelected>>", self._on_device_selected)
        tk.Label(row1, text="Device:", font=("Segoe UI", 9), bg=COLORS["card"], fg=COLORS["muted"]).pack(side="right", padx=(0, 6))

        row2 = tk.Frame(opts_card, bg=COLORS["card"])
        row2.pack(fill="x")

        tk.Checkbutton(
            row2,
            text="Auto-reconnect if USB unplugs / replugs (autorun)",
            variable=self.auto_reconnect_var,
            command=self._persist_cfg,
            bg=COLORS["card"],
            fg=COLORS["text"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["card_alt"],
            font=("Segoe UI", 9),
        ).pack(side="left")

        tk.Checkbutton(
            row2,
            text="Start sharing on launch",
            variable=self.auto_start_var,
            command=self._persist_cfg,
            bg=COLORS["card"],
            fg=COLORS["text"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["card_alt"],
            font=("Segoe UI", 9),
        ).pack(side="right")

        # Log section
        log_header = tk.Frame(outer, bg=COLORS["bg"])
        log_header.pack(fill="x", pady=(0, 4))
        tk.Label(log_header, text="ACTIVITY LOG", font=("Segoe UI Semibold", 8), bg=COLORS["bg"], fg=COLORS["muted"]).pack(side="left")
        tk.Button(
            log_header,
            text="Open Engine Folder",
            font=("Segoe UI", 8),
            bg=COLORS["bg"],
            fg=COLORS["accent"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            cursor="hand2",
            command=self._open_engine_folder,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            log_header,
            text="Copy Log",
            font=("Segoe UI", 8),
            bg=COLORS["bg"],
            fg=COLORS["accent"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            cursor="hand2",
            command=self._copy_log,
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            log_header,
            text="Clear",
            font=("Segoe UI", 8),
            bg=COLORS["bg"],
            fg=COLORS["muted"],
            activebackground=COLORS["card"],
            activeforeground=COLORS["text"],
            relief="flat",
            bd=0,
            cursor="hand2",
            command=self._clear_log,
        ).pack(side="right")

        log_frame = tk.Frame(
            outer,
            bg=COLORS["log_bg"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        log_frame.pack(fill="both", expand=True)

        self.log_text = tk.Text(
            log_frame,
            wrap="word",
            height=10,
            bg=COLORS["log_bg"],
            fg="#cbd5e1",
            insertbackground=COLORS["text"],
            font=("Consolas", 8),
            relief="flat",
            bd=6,
            state="disabled",
        )
        scroll = tk.Scrollbar(log_frame, command=self.log_text.yview, bg=COLORS["card"])
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

        self.log_text.tag_configure("err", foreground="#fca5a5")
        self.log_text.tag_configure("ok", foreground="#86efac")
        self.log_text.tag_configure("warn", foreground="#fde68a")
        self.log_text.tag_configure("info", foreground="#cbd5e1")

    def _check_engine_files(self) -> bool:
        missing = [str(p.name) for p in (ADB_EXE, GNIREHTET_EXE, GNIREHTET_APK) if not p.exists()]
        if missing:
            self._set_status("error", "MISSING FILES")
            self._set_hint(f"Missing files in engine\\ folder: {', '.join(missing)}")
            self._log(f"ERROR: Missing engine files: {', '.join(missing)}", "err")
            self.primary_btn.configure(state="disabled")
            return False
        return True

    def _set_status(self, key: str, label: str) -> None:
        self.status_key = key
        self.status_var.set(label)
        palette = {
            "idle": (COLORS["gray_bg"], COLORS["text"]),
            "connecting": (COLORS["amber_bg"], "#fcd34d"),
            "connected": (COLORS["green_bg"], "#86efac"),
            "error": (COLORS["red_bg"], "#fca5a5"),
        }
        bg, fg = palette.get(key, (COLORS["gray_bg"], COLORS["text"]))
        self.status_badge.configure(bg=bg, fg=fg)

    def _set_hint(self, text: str) -> None:
        if text:
            self.hint_text.set(text)
            if not self.hint_frame.winfo_ismapped():
                self.hint_frame.pack(fill="x", pady=(0, 10), before=self.primary_btn.master)
        else:
            self.hint_text.set("")
            if self.hint_frame.winfo_ismapped():
                self.hint_frame.pack_forget()

    def _log(self, msg: str, tag: str = "info") -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line, tag)
        # Keep log bounded
        if int(self.log_text.index("end-1c").split(".")[0]) > 1500:
            self.log_text.delete("1.0", "200.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _emit(self, kind: str, payload: object = None) -> None:
        self.ui_queue.put((kind, payload))

    def _drain_queue(self) -> None:
        if self.closing:
            return
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "log":
                    msg, tag = payload  # type: ignore[misc]
                    self._log(msg, tag)
                elif kind == "status":
                    key, label = payload  # type: ignore[misc]
                    self._set_status(key, label)
                elif kind == "hint":
                    self._set_hint(str(payload))
                elif kind == "refresh_done":
                    self._apply_refresh_result(payload)  # type: ignore[arg-type]
                elif kind == "proc_ended":
                    self._on_proc_ended(int(payload or 0))
                elif kind == "client_connected":
                    self.connected = True
                    if self.connected_since is None:
                        self.connected_since = time.time()
                    self._set_status("connected", "CONNECTED")
                    self._set_hint("")
                elif kind == "client_disconnected":
                    self.connected = False
                    self.connected_since = None
                    if self.running and not self.stopping:
                        self._set_status("connecting", "WAITING FOR PHONE")
                elif kind == "apk_status":
                    self._set_apk_label(payload)  # type: ignore[arg-type]
        except queue.Empty:
            pass
        self.root.after(120, self._drain_queue)

    def _tick_timer(self) -> None:
        if self.closing:
            return
        if self.connected and self.connected_since is not None:
            self.timer_var.set(format_duration(time.time() - self.connected_since))
        elif not self.running:
            self.timer_var.set("00:00:00")
        self.root.after(500, self._tick_timer)

    def _auto_poll_devices(self) -> None:
        if self.closing:
            return
        if not getattr(self, "_refresh_in_flight", False):
            self._refresh_all_async(initial=False)
        self.root.after(3000, self._auto_poll_devices)

    def _persist_cfg(self) -> None:
        port_raw = self.port_var.get().strip()
        try:
            port_val = int(port_raw)
            if not (1024 <= port_val <= 65535):
                raise ValueError
        except ValueError:
            port_val = DEFAULT_PORT
            self.port_var.set(str(port_val))
        dns_val = self.dns_var.get().strip() or DEFAULT_DNS
        self.cfg["dns"] = dns_val
        self.cfg["port"] = port_val
        self.cfg["auto_reconnect"] = bool(self.auto_reconnect_var.get())
        self.cfg["auto_start"] = bool(self.auto_start_var.get())
        save_config(self.cfg)

    def _on_device_selected(self, _event: object = None) -> None:
        label = self.device_var.get()
        if label in self.device_map:
            self.current_serial = self.device_map[label]
            self._refresh_all_async()

    def _set_apk_label(self, installed: bool | None) -> None:
        self.apk_installed = installed
        if installed is True:
            self.apk_label_var.set("Installed")
            self.apk_val.configure(fg=COLORS["green"])
        elif installed is False:
            self.apk_label_var.set("Not installed")
            self.apk_val.configure(fg=COLORS["amber"])
        else:
            self.apk_label_var.set("—")
            self.apk_val.configure(fg=COLORS["text"])

    def _refresh_all_async(self, initial: bool = False) -> None:
        if getattr(self, "_refresh_in_flight", False):
            return
        self._refresh_in_flight = True

        def worker() -> None:
            try:
                pc_ok = check_pc_internet()
                rc, out = run_cmd([str(ADB_EXE), "devices", "-l"], timeout=10)
                devices = parse_adb_devices(out) if rc == 0 else []
                active_devs = [d for d in devices if d["state"] == "device"]
                selected = None
                if self.current_serial and any(d["serial"] == self.current_serial for d in active_devs):
                    selected = next(d for d in active_devs if d["serial"] == self.current_serial)
                elif active_devs:
                    selected = active_devs[0]

                apk_ok = None
                user_id = "0"
                if selected:
                    rc_u, out_u = run_cmd([str(ADB_EXE), "-s", selected["serial"], "shell", "am", "get-current-user"], timeout=8)
                    if rc_u == 0 and out_u.strip().isdigit():
                        user_id = out_u.strip()
                    rc_p, out_p = run_cmd(
                        [str(ADB_EXE), "-s", selected["serial"], "shell", "pm", "list", "packages", "--user", user_id, GNIREHTET_PKG],
                        timeout=8,
                    )
                    if rc_p == 0:
                        apk_ok = f"package:{GNIREHTET_PKG}" in out_p
                self._emit("refresh_done", {
                    "pc_ok": pc_ok,
                    "devices": devices,
                    "selected": selected,
                    "apk_ok": apk_ok,
                    "user_id": user_id,
                    "initial": initial,
                })
            finally:
                self._refresh_in_flight = False

        threading.Thread(target=worker, daemon=True).start()

    def _apply_refresh_result(self, data: dict) -> None:
        pc_ok = data["pc_ok"]
        self.pc_online = pc_ok
        if pc_ok:
            self.pc_net_var.set("Online")
            self.pc_net_val.configure(fg=COLORS["green"])
        else:
            self.pc_net_var.set("No connection")
            self.pc_net_val.configure(fg=COLORS["red"])

        devices = data["devices"]
        selected = data["selected"]
        self.active_user = data["user_id"]

        combo_values = []
        self.device_map.clear()
        for d in devices:
            lbl = f"{d['model']} ({d['serial']})"
            if d["state"] != "device":
                lbl += f" [{d['state']}]"
            combo_values.append(lbl)
            self.device_map[lbl] = d["serial"]
        self.device_combo.configure(values=combo_values)

        if selected:
            self.current_serial = selected["serial"]
            self.current_model = selected["model"]
            chosen_lbl = f"{selected['model']} ({selected['serial']})"
            self.device_var.set(chosen_lbl)
            user_suffix = f" (User {self.active_user})" if self.active_user != "0" else ""
            self.phone_label_var.set(f"{selected['model']}{user_suffix}")
            self.phone_val.configure(fg=COLORS["green"])
            self._set_apk_label(data["apk_ok"])
            if data["apk_ok"] is False and not self.running and self.status_key != "error":
                self._set_hint(
                    f"Phone app is not installed yet. Click 'Push APK to Downloads', then on your phone open "
                    f"File Manager → Download → tap '{APK_DOWNLOAD_NAME}' → Install."
                )
            elif not self.running and not pc_ok and self.status_key != "error":
                self._set_hint("Your PC does not appear to have internet access right now.")
            elif not self.running and self.status_key != "error":
                self._set_hint("")
        else:
            self.current_serial = None
            unauth = [d for d in devices if d["state"] == "unauthorized"]
            if unauth:
                self.phone_label_var.set("Unauthorized — check phone")
                self.phone_val.configure(fg=COLORS["amber"])
                self._set_hint("Unlock your phone and tap 'Allow' on the USB debugging popup.")
            else:
                self.phone_label_var.set("No phone connected")
                self.phone_val.configure(fg=COLORS["red"])
                if not self.running:
                    self._set_hint("Connect your phone via USB cable and make sure USB debugging is ON.")
            self.device_var.set("")
            self._set_apk_label(None)

        if data.get("initial") and selected:
            self._log(f"Detected phone: {selected['model']} ({selected['serial']}), active user={self.active_user}, APK installed={data['apk_ok']}", "ok")

    def _auto_start_if_ready(self) -> None:
        if not self.running and self.current_serial and self.apk_installed:
            self._start_tether()

    def _toggle_tether(self) -> None:
        if self.running:
            self._stop_tether()
        else:
            self._start_tether()

    def _start_tether(self) -> None:
        if self.running:
            return
        self._persist_cfg()
        dns = self.cfg["dns"]
        port = str(self.cfg["port"])
        autorun = bool(self.cfg["auto_reconnect"])

        if not self.current_serial and not autorun:
            self._log("No authorized phone connected.", "warn")
            self._refresh_all_async()
            return

        # Run relay directly + adb reverse + launch phone UI (works on MIUI without WRITE_SECURE_SETTINGS!)
        cmd = [str(GNIREHTET_EXE), "relay", "-p", port]

        self.stopping = False
        self.running = True
        self.connected = False
        self.connected_since = None
        self._tunnel_stop.clear()
        self.primary_btn.configure(text="Stop Sharing", bg=COLORS["red"], activebackground=COLORS["red_hov"])
        self._set_status("connecting", "STARTING RELAY...")
        self._set_hint(
            "Open the 'USB Tether' app on your phone and tap 'CONNECT USB INTERNET' "
            "(tap OK on the VPN popup the first time)."
        )
        self._log(f"Starting relay on port {port} (DNS: {dns})...")

        try:
            self.proc = subprocess.Popen(
                cmd,
                env=build_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            )
        except Exception as exc:
            self.running = False
            self._set_status("error", "FAILED")
            self.primary_btn.configure(text="Start Sharing Internet", bg=COLORS["primary"], activebackground=COLORS["primary_hov"])
            self._log(f"Failed to launch gnirehtet: {exc}", "err")
            return

        self.dns_combo.configure(state="disabled")
        self.port_entry.configure(state="disabled")
        threading.Thread(target=self._read_proc_output, args=(self.proc,), daemon=True).start()
        threading.Thread(
            target=self._tunnel_watcher,
            args=(port, dns, autorun, self.current_serial),
            daemon=True,
        ).start()

    def _tunnel_watcher(self, port: str, dns: str, auto_reconnect: bool, initial_serial: str | None) -> None:
        launched_for: str | None = None
        reverse_ok_for: str | None = None
        while not self._tunnel_stop.is_set() and self.running:
            serial = self.current_serial or initial_serial
            if serial:
                rc, out = run_cmd([str(ADB_EXE), "-s", serial, "reverse", "--list"], timeout=6)
                has_rev = rc == 0 and f"localabstract:gnirehtet tcp:{port}" in out
                if rc != 0:
                    reverse_ok_for = None
                elif not has_rev:
                    run_cmd([str(ADB_EXE), "-s", serial, "reverse", "--remove", f"tcp:{port}"], timeout=5)
                    rc_r, out_r = run_cmd(
                        [str(ADB_EXE), "-s", serial, "reverse", "localabstract:gnirehtet", f"tcp:{port}"],
                        timeout=8,
                    )
                    if rc_r == 0:
                        reverse_ok_for = serial
                        self._emit("log", (f"USB tunnel ready (localabstract:gnirehtet -> tcp:{port}).", "ok"))
                    else:
                        self._emit("log", (f"adb reverse failed: {out_r}", "warn"))
                else:
                    reverse_ok_for = serial

                if reverse_ok_for == serial and launched_for != serial:
                    launched_for = serial
                    dns_arg = dns.replace(" ", "")
                    rc_l, out_l = run_cmd(
                        [
                            str(ADB_EXE), "-s", serial, "shell",
                            "am", "start", "-n", f"{GNIREHTET_PKG}/.LauncherActivity",
                            "--esa", "dnsServers", dns_arg,
                        ],
                        timeout=8,
                    )
                    if rc_l == 0 and "Exception" not in out_l and "Error" not in out_l:
                        self._emit("log", ("Opened 'USB Tether' app on your phone. Tap 'CONNECT USB INTERNET'.", "ok"))
                    else:
                        self._emit("log", ("Open the 'USB Tether' app on your phone and tap 'CONNECT USB INTERNET'.", "warn"))
            if not auto_reconnect and reverse_ok_for is not None:
                return
            self._tunnel_stop.wait(3.0)

    def _read_proc_output(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.strip()
            if not line:
                continue
            low = line.lower()
            tag = "info"
            if "error" in low or "failed" in low or "install_failed" in low:
                tag = "err"
            elif "warn" in low or "disconnected" in low:
                tag = "warn"
            elif "connected" in low or "started" in low or "relay server" in low:
                tag = "ok"

            self._emit("log", (line, tag))

            if "client #" in low and "connected" in low and "disconnected" not in low:
                self._emit("apk_status", True)
                self._emit("client_connected", None)
            elif "client #" in low and "disconnected" in low:
                self._emit("client_disconnected", None)
            elif "install_failed_user_restricted" in low:
                self._emit(
                    "hint",
                    "MIUI blocked USB install (INSTALL_FAILED_USER_RESTRICTED). On your POCO: "
                    "Settings → Additional settings → Developer options → enable 'Install via USB', "
                    "OR click 'Push APK to Downloads' and install gnirehtet.apk manually from File Manager."
                )
            elif "write_secure_settings" in low or "returned with value 255" in low:
                self._emit("status", ("error", "MIUI BLOCKED START"))
                self._emit(
                    "hint",
                    "MIUI blocked starting the phone VPN app from PC (WRITE_SECURE_SETTINGS).\n"
                    "On your POCO: Settings → Additional settings → Developer options → turn ON "
                    "'USB debugging (Security settings)', then Stop and Start Sharing again."
                )
            elif "address already in use" in low or "os error 10048" in low:
                self._emit("hint", "That relay port is already in use. Close any other gnirehtet window or change the Port number.")
            elif "starting client" in low:
                self._emit("status", ("connecting", "STARTING CLIENT..."))
            elif "installing gnirehtet" in low:
                self._emit("status", ("connecting", "INSTALLING APP..."))
            elif "relay server started" in low and not self.connected:
                self._emit("status", ("connecting", "WAITING FOR PHONE"))
            elif "connection request" in low:
                self._emit("hint", "Tap OK on the VPN connection prompt on your phone screen.")

        code = proc.wait()
        self._emit("proc_ended", code)

    def _on_proc_ended(self, code: int) -> None:
        self.proc = None
        was_stopping = self.stopping
        self.running = False
        self.connected = False
        self.connected_since = None
        self.stopping = False

        self.primary_btn.configure(text="Start Sharing Internet", bg=COLORS["primary"], activebackground=COLORS["primary_hov"])
        self.dns_combo.configure(state="normal")
        self.port_entry.configure(state="normal")

        if was_stopping:
            self._set_status("idle", "DISCONNECTED")
            self._log("Stopped sharing internet.")
        elif code != 0:
            self._set_status("error", f"EXITED ({code})")
            self._log(f"Relay exited with code {code}.", "err")
        else:
            self._set_status("idle", "DISCONNECTED")
            self._log("Relay stopped.")

    def _stop_tether(self, blocking: bool = False) -> None:
        if not self.running and self.proc is None:
            return
        self.stopping = True
        self._tunnel_stop.set()
        self._set_status("connecting", "STOPPING...")
        proc = self.proc
        serial = self.current_serial
        port = str(self.cfg.get("port", DEFAULT_PORT))

        def cleanup() -> None:
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            if serial:
                run_cmd([str(ADB_EXE), "-s", serial, "reverse", "--remove", "localabstract:gnirehtet"], timeout=5)
                run_cmd([str(ADB_EXE), "-s", serial, "reverse", "--remove", f"tcp:{port}"], timeout=5)

        if blocking:
            cleanup()
        else:
            threading.Thread(target=cleanup, daemon=True).start()

    def _install_apk_async(self) -> None:
        if not self.current_serial:
            self._log("Connect your phone first before installing the app.", "warn")
            self._refresh_all_async()
            return
        serial = self.current_serial
        self._log(f"Installing gnirehtet.apk on {serial}...")

        def worker() -> None:
            rc, out = run_cmd([str(ADB_EXE), "-s", serial, "install", "-r", str(GNIREHTET_APK)], timeout=30)
            if rc == 0 and "Success" in out:
                self._emit("log", ("gnirehtet.apk installed successfully! Click 'Start Sharing Internet'.", "ok"))
                self._emit("apk_status", True)
                self._emit("hint", "")
            elif "INSTALL_FAILED_USER_RESTRICTED" in out:
                self._emit("log", (out, "err"))
                self._emit(
                    "hint",
                    "MIUI blocked USB install (INSTALL_FAILED_USER_RESTRICTED). Either:\n"
                    "1) On your phone: Developer options → enable 'Install via USB', then retry, OR\n"
                    "2) Click 'Push APK to Downloads', open File Manager → Download → tap gnirehtet.apk to install it."
                )
            else:
                self._emit("log", (f"Install failed: {out}", "err"))

        threading.Thread(target=worker, daemon=True).start()

    def _push_apk_async(self) -> None:
        if not self.current_serial:
            self._log("Connect your phone first before pushing the APK.", "warn")
            self._refresh_all_async()
            return
        serial = self.current_serial
        self._log(f"Copying gnirehtet.apk to phone's Download folder...")

        def worker() -> None:
            dest = f"/sdcard/Download/{APK_DOWNLOAD_NAME}"
            rc, out = run_cmd([str(ADB_EXE), "-s", serial, "push", str(GNIREHTET_APK), dest], timeout=20)
            if rc == 0:
                run_cmd(
                    [
                        str(ADB_EXE), "-s", serial, "shell",
                        f"touch {dest} && "
                        "am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE "
                        f"-d file:///storage/emulated/0/Download/{APK_DOWNLOAD_NAME}",
                    ],
                    timeout=10,
                )
                self._emit("log", (f"Copied to {dest}. Open File Manager → Download on your phone and tap it to install.", "ok"))
                self._emit(
                    "hint",
                    f"APK copied to your phone's Download folder! Open File Manager → Download → tap '{APK_DOWNLOAD_NAME}' → Install. "
                    "Once installed, click Refresh and then 'Start Sharing Internet'."
                )
            else:
                self._emit("log", (f"Push failed: {out}", "err"))

        threading.Thread(target=worker, daemon=True).start()

    def _test_phone_internet_async(self) -> None:
        if not self.current_serial:
            self._log("No phone connected.", "warn")
            return
        serial = self.current_serial
        self._log("Testing TCP/HTTPS connectivity from phone (note: ICMP ping is not relayed by gnirehtet)...")

        def worker() -> None:
            # Test DNS/TCP to 1.1.1.1:53 and HTTPS 1.1.1.1:443 / google.com:443 via shell tools
            script = (
                "if command -v curl >/dev/null 2>&1; then "
                "curl -Is --max-time 6 https://www.google.com | head -n 1; "
                "elif command -v nc >/dev/null 2>&1; then "
                "nc -zw 4 1.1.1.1 53 && echo TCP_DNS_OK || echo TCP_DNS_FAIL; "
                "else "
                "toybox nc -zw 4 1.1.1.1 53 && echo TCP_DNS_OK || echo TCP_DNS_FAIL; "
                "fi; "
                "echo ---; "
                "dumpsys connectivity | grep -m 3 -E 'NetworkAgentInfo.*VPN|InterfaceName: tun'"
            )
            rc, out = run_cmd([str(ADB_EXE), "-s", serial, "shell", script], timeout=12)
            lines = [l.strip() for l in out.splitlines() if l.strip()]
            first = lines[0] if lines else ""
            if "HTTP/" in first or "TCP_DNS_OK" in out:
                self._emit("log", (f"Phone internet test PASSED: {first}", "ok"))
            else:
                self._emit("log", (f"Phone internet test FAILED (rc={rc}): {out or 'no response'}", "err"))
            for l in lines[1:]:
                if l != "---":
                    self._emit("log", (f"  {l}", "info"))

        threading.Thread(target=worker, daemon=True).start()

    def _copy_log(self) -> None:
        content = self.log_text.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self._log("Copied log to clipboard.", "ok")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _open_engine_folder(self) -> None:
        try:
            if os.name == "nt":
                os.startfile(str(ENGINE_DIR))
        except Exception as exc:
            self._log(f"Could not open folder: {exc}", "err")

    def _on_close(self) -> None:
        if self.running:
            self._stop_tether(blocking=True)
        self.closing = True
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    UsbTetherApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
