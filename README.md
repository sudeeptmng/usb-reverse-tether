# USB Reverse Tether

Shares your Windows PC's internet connection to your Android phone over USB (all apps, TCP + UDP + DNS, no root, **no MIUI `USB debugging (Security settings)` toggle needed**).

Built with a self-contained Python desktop controller + custom **USB Tether** Android launcher APK wrapping the official **Genymobile gnirehtet v2.5.1** (Rust win64) relay engine (SHA-256 verified against the official release).

## Quick Setup

**Requirements:** Windows PC with [Python](https://www.python.org/downloads/) installed, an Android phone (Android 5.0+), and a USB cable.

1. Download this repo (**Code → Download ZIP** and extract, or clone it):
   ```bash
   git clone https://github.com/sudeeptmng/usb-reverse-tether.git
   ```
2. Double-click **`Launch USB Tether.bat`** *(no `pip install` needed)*.
3. Plug in your Android phone with **USB debugging** turned on.
4. Click **Install Phone App** *(if your phone blocks it, click **Push APK to Downloads**, then install `USB-Tether.apk` from **File Manager → Download**)*.
5. Click **Start Sharing Internet**, then tap **CONNECT USB INTERNET** on your phone *(and tap **OK** on the one-time VPN popup)*.

## Files

- `Launch USB Tether.bat` — Double-click to open the desktop app (no console window).
- `Quick CLI Start.bat` — Optional terminal-only launcher (`localabstract:gnirehtet` -> `tcp:31416`).
- `usb_tether.py` — Desktop controller UI (pure Python stdlib + Tkinter).
- `engine/` — Self-contained `adb.exe`, required ADB DLLs, `gnirehtet.exe`, `usb-tether.apk`, and original `gnirehtet.apk` backup.
- `config.json` — Saved settings (auto-created on change).

## First-Time Phone Setup

1. Connect your phone via USB with **USB debugging** enabled.
2. In the PC app, click **Install phone apk**. If that doesn't work **Push APK to Downloads**, then on your phone open **File Manager → Download → `USB-Tether.apk` → Install**.
3. Click **Start Sharing Internet** on your PC.
4. The **USB Tether** app opens on your phone — tap **CONNECT USB INTERNET**.
5. First time only, tap **OK** on the **Connection request** (local VPN) popup.

> Note: This is a **local** VPN loopback over your USB cable — no traffic goes to any external VPN server.

## Every Time After

1. Plug in your phone via USB (keep **USB debugging** on).
2. Open **`Launch USB Tether.bat`** and click **Start Sharing Internet**.
3. Tap **CONNECT USB INTERNET** on your phone.

## Notes

- **All apps work** (browsers, YouTube, Discord, Play Store, TCP & UDP apps).
- **ICMP `ping` won't respond** inside gnirehtet because it relays TCP/UDP only — use the **Test Phone Internet** button or open any webpage to verify.
- **Unplugging/replugging USB:** Leave **Auto-reconnect** checked and the reverse tunnel restores automatically.
- **Clean shutdown:** Click **Stop Sharing** (or close the window) on PC, and tap **DISCONNECT** (or **Stop USB Tether** in your phone's notification) when done.
- **Windows Firewall:** If Windows asks to allow `gnirehtet.exe`, allow it so it can access your PC's internet.
