# EsliBot — Architecture & Extension Guide

EsliBot is a commercial-grade, serverless, modular Windows PC Monitoring & Remote Control desktop application. It is engineered around **decoupled layers** so you can:
1. Control & monitor Windows via **Telegram** (Long Polling — zero VPS/port forwarding) with zero-config **`/pair` onboarding**.
2. Manage status, settings, pairing, and live alerts through a native **PySide6 (Qt) Desktop GUI** that minimizes cleanly to the Windows system tray.
3. Ship as a **one-click Windows Installer** (`EsliBot-Setup.exe` via PyInstaller `--onedir` + Inno Setup 6) storing user data safely in `%APPDATA%\EsliBot`.
4. Add a **Mobile App** channel later and plug in any **AI Provider** (Gemini, OpenAI, Ollama) without rewriting monitors or core actions.

---

## 1. Directory & Module Map

```text
eslibot/
├── main.py                      # Entry point: EsliBotRuntime (asyncio thread + monitors + pairing) & PySide6 GUI (--minimized / --headless)
├── config.json                  # Local dev config (gitignored); installed .exe uses %APPDATA%\EsliBot\config.json
├── config.example.json          # Safe template committed to version control
├── build.bat                    # Commercial PyInstaller --onedir --windowed (+ optional --onefile) + auto Inno Setup runner
├── requirements.txt             # Locked Python dependencies (.venv)
├── pyproject.toml               # Shared ruff & pyright rules
├── GEMINI.md                    # Token-saving agent workflow rules
├── ARCHITECTURE.md              # This file (system design & extension points)
├── PROGRESS.md                  # Handoff summary for continuing from another session/tool
│
├── installer/
│   ├── eslibot.iss              # Inno Setup 6 one-click installer (TR/EN, autostart --minimized, %APPDATA% safe)
│   └── README.md                # Packaging, Inno Setup, and code-signing guide
│
├── gui/
│   ├── theme.py                 # Modern dark slate/indigo QSS theme, BotState pills, in-memory QIcon renderer
│   ├── bridge.py                # RuntimeBridge (thread-safe Qt signals: status_changed, alert_received, paired)
│   ├── ai_tab.py                # 4th tab: Dual-Mode AI Support (Easy Local 9B + Cloud Token + live 9B server controls)
│   ├── main_window.py           # 4-tab Control Center (Dashboard + /pair, Settings + Auto-Start, AI Destek, Live Events)
│   └── app.py                   # QApplication + QSystemTrayIcon lifecycle (minimize-to-tray, double-click restore)
│
├── core/
│   ├── config.py                # AppConfig, %APPDATA%\EsliBot vs dev path resolver, rotating app.log setup
│   ├── state.py                 # BotState enum, RuntimeStatus dataclass, RuntimeControllerProtocol (decouples gui/ from main.py)
│   ├── pairing.py               # Thread-safe 6-digit one-time PairingManager (5 min TTL, constant-time verify)
│   ├── autostart.py             # HKCU Registry Windows Auto-Start (--minimized, zero admin rights)
│   ├── events.py                # AlertEvent, AlertSeverity, thread-safe EventBus (threads -> asyncio + AI hook)
│   ├── security.py              # @authorized_only decorator blocking all unauthorized Telegram updates
│   ├── controller.py            # Shared transport-agnostic AppController (telemetry, screen, power, terminal, pairing, AI)
│   ├── bot_handler.py           # Telegram commands (/pair, /start, /status, /screenshot, /processes, /cmd, /ps, /cd, /lock, /restart, /shutdown, /toggle_watch, /ai)
│   └── tray_icon.py             # Headless fallback pystray tray icon (--headless mode)
│
├── monitors/
│   ├── base.py                  # BaseMonitor ABC + MonitorManager
│   ├── system_monitor.py        # psutil CPU/RAM background loop with per-metric cooldown
│   ├── folder_watcher.py        # watchdog Observer for created/modified files (debounced)
│   └── process_watcher.py       # psutil process start/close watcher with silent startup baseline
│
├── actions/
│   ├── screen.py                # mss + Pillow full-desktop screenshot into in-memory BytesIO
│   ├── recorder.py              # 10s screen recorder (mss + ffmpeg H.264 MP4 with Pillow GIF fallback)
│   ├── power.py                 # ctypes LockWorkStation, shutdown/restart, & 60s PowerConfirmationStore
│   └── terminal.py              # TerminalRunner (CMD/PowerShell, cwd tracking, timeout, destructive-command guard + 2-step confirmation)
│
├── channels/
│   ├── base.py                  # NotificationChannel ABC (start, stop, send_alert, send_photo)
│   ├── telegram_channel.py      # Telegram Long Polling channel with live BotState callbacks & pairing-mode polling
│   └── mobile_channel.py        # Standby skeleton for future Mobile App transport (WebSocket/REST/Push)
│
└── ai/
    ├── base.py                  # AIProvider ABC, AgentResponse, PendingCommandApproval
    ├── local_server.py          # Local 9B llama-server (%USERPROFILE%\Desktop\LOCALAI) health, auto-start & VRAM stop
    ├── skills.py                # Modular SkillRegistry (system_monitor, file_assistant, pc_operator; -c 4096 compact prompts)
    ├── tools.py                 # RestrictedToolExecutor (path sandbox, secret block, app allowlist, risky-cmd approval tokens)
    ├── providers.py             # LocalEasyAIProvider (9B) + CloudTokenAIProvider (Gemini/OpenAI/OpenRouter/Custom) + 4-step agent loop
    └── null_provider.py         # Disabled fallback + create_ai_provider() factory
```

---

## 2. Runtime Architecture & Threading Model

```text
[Main Thread (Qt Event Loop)]
  ├── MainWindow (PySide6 — Dashboard, Settings, Live Events, /pair code generator)
  ├── QSystemTrayIcon (Minimize to tray on close, double-click restore, Restart, Exit)
  └── RuntimeBridge (Qt Signals safely receiving updates from background threads)

[Monitor Threads (Daemon)]
  ├── SystemMonitor (psutil loop)     ──┐
  ├── FolderWatcher (watchdog thread) ──┼──> EventBus.publish_threadsafe(AlertEvent)
  └── ProcessWatcher (psutil loop)    ──┘            │
                                                     ▼ (asyncio.run_coroutine_threadsafe)
[Asyncio Thread (EsliBotAsyncLoop)]
  ├── EventBus.publish(event)
  │     ├── Optional: AIProvider.analyze_event(event)  <── attaches event.ai_note
  │     └── Fan-out: TelegramChannel, MobileAppChannel, GUI Live Events listener
  │
  └── Remote Commands (Telegram Long Polling / future Mobile API)
        ├── /pair <code>  -> PairingManager (only accepted when active code exists; silent drop otherwise)
        └── @authorized_only -> AppController (offloads blocking calls via asyncio.to_thread)
              ├── actions/screen.py   (mss + Pillow BytesIO)
              ├── actions/terminal.py (CMD/PS + cwd + timeout + 2-step dangerous-cmd confirmation)
              ├── actions/power.py    (ctypes lock + 2-step token-confirmed restart/shutdown)
              ├── monitors/base.py    (MonitorManager.toggle_watch)
              └── ai/base.py          (AIProvider.ask with live system telemetry)
```

---

## 3. Data Paths & Commercial Packaging

- **Packaged (`.exe`):** User settings and logs automatically live in `%APPDATA%\EsliBot\config.json` and `%APPDATA%\EsliBot\app.log` (no Administrator rights required, preserved across installer upgrades).
- **Development mode:** If `config.json` exists in the repo root, EsliBot uses it; set `ESLIBOT_DATA_DIR` to override in tests.
- **One-click installer:** Run `.\build.bat` to generate `dist\EsliBot\EsliBot.exe` (`--onedir --windowed`) and (when Inno Setup 6 is installed) `installer\output\EsliBot-Setup.exe`.

---

## 4. Extension Points (AI, Mobile App, Monitors)

- **AI Provider (Phase 3):** Subclass `AIProvider` in `ai/<provider>_provider.py`, register in `ai/null_provider.py:create_ai_provider()`, and enable `ai` in `config.json`. Both `/ai` queries and automatic alert triage activate automatically.
- **Mobile App Channel (Phase 4):** Implement WebSocket/REST or relay transport inside `channels/mobile_channel.py` delegating commands to `MobileAppChannel.handle_remote_command()` and streaming events from `send_alert()`.
- **New Monitor:** Subclass `BaseMonitor` (`monitors/base.py`), emit `AlertEvent` via `event_bus.publish_threadsafe()`, and register in `EsliBotRuntime._build_components()` in `main.py`.
