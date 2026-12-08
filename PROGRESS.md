# EsliBot — Progress & Session Handoff

Use this file to resume work quickly from another chat, model, or IDE with minimal token usage.
Read `GEMINI.md` and `ARCHITECTURE.md` before making changes.

## Current Status: Phase 3 Complete

### Phase 3 (10s Screen Recording + Dual-Mode AI Support + Skills & Restricted Tools — Completed)
- **10s Screen Recording (`actions/recorder.py`):**
  - `/record [süre]` (default 10s, 3–30s) + Telegram dashboard `🎬 Ekran Kaydı (10sn)` button.
  - Pipes `mss` frames to H.264 MP4 via `ffmpeg` / `imageio-ffmpeg` (automatic Pillow animated GIF fallback if `ffmpeg` is absent).
- **Dual-Mode AI Support (`ai/`):**
  - **⚡ Easy Mode (`LocalEasyAIProvider` + `ai/local_server.py`):** Connects to `%USERPROFILE%\Desktop\LOCALAI` (`Qwen3.5-9B`, `http://127.0.0.1:1234/v1`, `/health`), strips `<think>` tags, keeps prompts compact for `-c 4096`, and can auto-start / stop `llama-server.exe` remotely to save VRAM.
  - **☁️ Cloud Mode (`CloudTokenAIProvider`):** Uses existing `httpx` (zero heavy SDKs) for **Gemini REST**, **OpenAI**, **OpenRouter**, or **Custom** OpenAI-compatible endpoints with user API token.
- **Modular Skills & Sandboxed Tools (`ai/skills.py`, `ai/tools.py`):**
  - 3 built-in skills (`system_monitor`, `file_assistant`, `pc_operator`) and 11 restricted tools (`get_system_status`, `get_top_processes`, `get_monitor_states`, `toggle_monitor`, `list_directory`, `read_text_file`, `create_note_file`, `request_screenshot`, `request_screen_record`, `open_app`, `run_limited_command`).
  - Strict path sandbox (Desktop/Downloads/Documents/watched folders only; blocks `.env`, `config.json`, keys, system dirs), app allowlist, and mandatory 60s Telegram inline approval for any non-read-only shell command.
- **Telegram AI Destek Panel & PySide6 `AI Destek` Tab (`gui/ai_tab.py`):**
  - Switch between `Easy (Yerel 9B)` / `Cloud (Token)` / `Off`, toggle plain-text AI chat mode, inspect skills, and start/stop the local 9B server from both Telegram (`/ai_mode`) and the desktop GUI.
- **Single-File Launchers:** `EsliBot.bat` (instant dev launcher) and `build.bat --onefile` (`dist\EsliBot.exe`, bundling `imageio_ffmpeg`).

### Phase 1 (Completed & Verified)
- Isolated `.venv` (Python `3.14.10`) + token-saving tooling (`ruff`, `pyright`, `.vscode/settings.json`, `.geminiignore`, `GEMINI.md`).
- Modular core (`EventBus`, `@authorized_only`, `AppController`, `TelegramChannel`, `MobileAppChannel` skeleton, `AIProvider` abstraction).
- Background monitors (`SystemMonitor`, `FolderWatcher`, `ProcessWatcher`) and actions (`screen.py`, `power.py`, `tray_icon.py`).

### Phase 2 (Commercial Desktop UX, Pairing, Remote Terminal & Installer — Completed)
- **PySide6 (Qt) Desktop Control Center (`gui/`):**
  - `gui/theme.py`, `gui/bridge.py`, `gui/main_window.py`, `gui/app.py`.
  - Live status pill (`Bot Aktif`, `Eşleştirme Bekliyor`, `Token Girilmedi`, `Hata`, `Durduruldu`), live CPU/RAM/Disk cards, monitor toggles, `/pair` code generator & copy button, full Settings tab (token, thresholds, watched folders/processes, remote terminal toggle, Windows Auto-Start), Live Events tab, and minimize-to-`QSystemTrayIcon`.
- **Zero-Config Pairing & Commercial Data Storage:**
  - `core/pairing.py`: 6-digit one-time pairing codes (5 min TTL); unauthorized `/pair` attempts stay silent.
  - `core/config.py`: `%APPDATA%\EsliBot` for packaged `.exe`, local `config.json` in dev, `ESLIBOT_DATA_DIR` override.
  - `core/autostart.py`: HKCU Registry Windows Auto-Start (`--minimized`, no admin needed).
- **Safe Remote CMD / PowerShell (`/cmd`, `/ps`, `/cd`):**
  - `actions/terminal.py` + wired into `core/controller.py`, `core/bot_handler.py`, and `channels/mobile_channel.py`.
  - Tracks working directory, enforces timeout, hides console windows (`CREATE_NO_WINDOW`), uploads long output (>3500 chars) as `.txt` document, and requires 60s inline confirmation for destructive patterns (`del`, `rm`, `format`, `shutdown`, `reg delete`, `taskkill`, etc.).
- **One-Click Windows Installer:**
  - `build.bat`: commercial `--onedir --windowed` build (excluding unused Qt modules) + automatic Inno Setup 6 trigger (`--onefile` optional).
  - `installer/eslibot.iss` & `installer/README.md`: TR/EN `EsliBot-Setup.exe` script with optional auto-start and `%APPDATA%` preservation.
- **Entry Point (`main.py`):**
  - Implements `RuntimeControllerProtocol` (`core/state.py`), supports `--minimized` and `--headless` CLI flags.

---

## Quick Commands (PowerShell 5.1)

```powershell
# Static verification (run before executing)
.\.venv\Scripts\ruff.exe check . ; .\.venv\Scripts\pyright.exe

# Run Desktop GUI locally
.\.venv\Scripts\python.exe main.py

# Run minimized to tray / headless fallback
.\.venv\Scripts\python.exe main.py --minimized
.\.venv\Scripts\python.exe main.py --headless

# Build commercial dist\EsliBot\EsliBot.exe (+ installer\output\EsliBot-Setup.exe if Inno Setup 6 installed)
.\build.bat
```

---

## Next Steps (When Resuming)

1. **Live Telegram Test (User Action):**
   - Run `.\.venv\Scripts\python.exe main.py` → open **Ayarlar** tab → paste your Telegram Bot Token → click **Kaydet ve Botu Yeniden Başlat**.
   - On **Kontrol Paneli**, click **Eşleştirme Kodu Üret** → copy `/pair XXXXXX` → send it to your bot on Telegram → verify instant authorization & test `/status`, `/screenshot`, `/cmd whoami`, `/ps Get-Date`.
2. **Phase 3 — AI Agent Integration (`ai/`):**
   - Implement `ai/gemini_provider.py` (using `google-genai`) with multimodal screenshot analysis and tool-calling tasks (`/agent ...`) wired into `AppController`.
3. **Phase 4 — Additional Power Features & Commercial Hardening:**
   - Two-way file transfer (`/getfile`, upload-to-PC), clipboard sync (`/clip`), conditional triggers, Windows DPAPI secret encryption, optional license key hook (`core/licensing.py`), auto-update check.
4. **Phase 5 — Mobile App Channel (`channels/mobile_channel.py`):**
   - Attach WebSocket/REST or relay transport + build companion mobile app.
