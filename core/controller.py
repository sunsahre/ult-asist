"""Transport-agnostic application controller shared by Telegram and future channels."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import psutil

from actions.power import (
    PowerConfirmationStore,
    cancel_scheduled_power,
    lock_workstation,
    restart_pc,
    shutdown_pc,
)
from actions.recorder import RecordingResult, record_screen
from actions.screen import capture_screenshot
from actions.terminal import (
    CommandConfirmationStore,
    TerminalResult,
    TerminalRunner,
    is_dangerous_command,
)
from ai.base import AgentResponse, AIProvider
from ai.local_server import (
    check_local_health,
    ensure_local_server_running,
    get_local_model_name,
    stop_local_server,
)
from ai.null_provider import create_ai_provider
from ai.skills import SkillRegistry
from ai.tools import RestrictedToolExecutor
from core.config import AppConfig, save_config
from core.pairing import PairingManager
from monitors.base import MonitorManager

logger = logging.getLogger(__name__)

_POWER_ACTIONS = frozenset({"restart", "shutdown"})
_BYTES_PER_GB = 1024**3
_BYTES_PER_MB = 1024**2


def _format_uptime(seconds: float) -> str:
    """Format elapsed seconds into a compact human-readable duration."""
    total_seconds = max(0, int(seconds))
    delta = timedelta(seconds=total_seconds)
    days = delta.days
    hours, rem = divmod(delta.seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours:02d}h {minutes:02d}m"
    if hours > 0:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    return f"{minutes}m {secs:02d}s"


def _get_primary_drive() -> str:
    """Return C:\\ on Windows if available, otherwise the filesystem anchor."""
    if Path("C:\\").exists():
        return "C:\\"
    return Path.cwd().anchor or "/"


class AppController:
    """Facade exposing system telemetry, actions, monitors, and AI to any UI/channel."""

    def __init__(
        self,
        config: AppConfig,
        monitor_manager: MonitorManager,
        ai_provider: AIProvider,
        pairing_manager: PairingManager | None = None,
        config_path: Path | None = None,
        on_paired: Callable[[int], None] | None = None,
    ) -> None:
        self._config = config
        self._monitor_manager = monitor_manager
        self._ai_provider = ai_provider
        self._power_store = PowerConfirmationStore()
        self._terminal = TerminalRunner()
        self._cmd_confirm = CommandConfirmationStore()
        self._pairing = pairing_manager or PairingManager()
        self._config_path = config_path
        self._on_paired = on_paired
        self._skills = SkillRegistry()

    def attempt_pairing(self, code: str, chat_id: int) -> bool:
        """Verify a one-time pairing code and persist the newly authorized chat_id."""
        if not self._pairing.verify_and_consume(code):
            return False
        self._config.authorized_chat_id = chat_id
        save_config(self._config, self._config_path)
        logger.info("Authorized Telegram chat paired (chat_id=%s).", chat_id)
        if self._on_paired is not None:
            self._on_paired(chat_id)
        return True

    def is_terminal_enabled(self) -> bool:
        """Return True when remote CMD/PowerShell execution is enabled in config."""
        return self._config.enable_remote_terminal

    def get_terminal_cwd(self) -> str:
        """Return the current tracked working directory for remote shell commands."""
        return self._terminal.get_cwd()

    def change_terminal_dir(self, path_str: str) -> tuple[bool, str]:
        """Change the remote terminal working directory."""
        return self._terminal.change_dir(path_str)

    def is_dangerous_terminal_command(self, command: str) -> bool:
        """Return True when a shell command matches destructive-command patterns."""
        return is_dangerous_command(command)

    def request_command_confirmation(self, shell: str, command: str) -> str:
        """Issue a short-lived confirmation token for a dangerous shell command."""
        return self._cmd_confirm.create_token(shell, command)

    def confirm_terminal_command(self, token: str) -> TerminalResult | None:
        """Consume a confirmation token and execute the pending command if valid."""
        consumed = self._cmd_confirm.consume_token(token)
        if consumed is None:
            return None
        shell, command = consumed
        return self.run_terminal_command(command, shell)

    def run_terminal_command(self, command: str, shell: str = "cmd") -> TerminalResult:
        """Run a CMD or PowerShell command if remote terminal is enabled."""
        if not self._config.enable_remote_terminal:
            return TerminalResult(
                ok=False,
                shell=shell,
                command=command.strip(),
                cwd=self._terminal.get_cwd(),
                returncode=-1,
                output="Remote terminal is disabled in settings.",
            )
        return self._terminal.run(
            command,
            shell=shell,
            timeout=self._config.terminal_timeout_seconds,
        )

    @property
    def config(self) -> AppConfig:
        """Return active application configuration."""
        return self._config

    def get_system_status(self) -> dict[str, Any]:
        """Collect current CPU, RAM, primary disk, uptime, monitor, and AI states."""
        cpu_percent = round(float(psutil.cpu_percent(interval=0.2)), 1)
        mem = psutil.virtual_memory()
        drive = _get_primary_drive()
        disk = psutil.disk_usage(drive)
        uptime_seconds = max(0.0, time.time() - psutil.boot_time())

        return {
            "cpu_percent": cpu_percent,
            "ram_percent": round(float(mem.percent), 1),
            "ram_used_gb": round(mem.used / _BYTES_PER_GB, 2),
            "ram_total_gb": round(mem.total / _BYTES_PER_GB, 2),
            "disk_drive": drive,
            "disk_percent": round(float(disk.percent), 1),
            "disk_used_gb": round(disk.used / _BYTES_PER_GB, 1),
            "disk_total_gb": round(disk.total / _BYTES_PER_GB, 1),
            "uptime": _format_uptime(uptime_seconds),
            "monitors": self._monitor_manager.get_states(),
            "ai_enabled": self._ai_provider.is_enabled,
        }

    def format_status_report(self) -> str:
        """Render a clean Markdown summary of live system health and monitors."""
        status = self.get_system_status()
        monitors: dict[str, bool] = status["monitors"]
        if monitors:
            mon_lines = [
                f"  • `{name}`: {'🟢 Active' if active else '⏸️ Paused'}"
                for name, active in sorted(monitors.items())
            ]
            monitor_block = "\n".join(mon_lines)
        else:
            monitor_block = "  • _No monitors registered_"

        ai_label = "🟢 Enabled" if status["ai_enabled"] else "⚪ Disabled"
        return "\n".join(
            [
                "📊 *EsliBot System Status*",
                f"• *CPU:* `{status['cpu_percent']}%`",
                (
                    f"• *RAM:* `{status['ram_percent']}%` "
                    f"(`{status['ram_used_gb']} / {status['ram_total_gb']} GB`)"
                ),
                (
                    f"• *Disk ({status['disk_drive']}):* `{status['disk_percent']}%` "
                    f"(`{status['disk_used_gb']} / {status['disk_total_gb']} GB`)"
                ),
                f"• *Uptime:* `{status['uptime']}`",
                f"• *AI Provider:* {ai_label}",
                "*Monitors:*",
                monitor_block,
            ]
        )

    def get_top_processes(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return top running processes sorted descending by resident memory (MB)."""
        safe_limit = max(1, limit)
        entries: list[dict[str, Any]] = []
        for proc in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
            try:
                info = proc.info
                mem_info = info.get("memory_info")
                if mem_info is None:
                    continue
                rss_bytes = int(getattr(mem_info, "rss", 0))
                entries.append(
                    {
                        "pid": int(info.get("pid") or 0),
                        "name": str(info.get("name") or "unknown"),
                        "ram_mb": round(rss_bytes / _BYTES_PER_MB, 1),
                        "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        entries.sort(key=lambda item: float(item["ram_mb"]), reverse=True)
        return entries[:safe_limit]

    def format_processes_report(self, limit: int = 10) -> str:
        """Render a clean Markdown report of the highest-memory processes."""
        procs = self.get_top_processes(limit=limit)
        if not procs:
            return "⚙️ *Top Processes*\n_No accessible process metrics found._"
        lines = [f"⚙️ *Top {len(procs)} Processes (by RAM)*"]
        for idx, proc in enumerate(procs, start=1):
            safe_name = str(proc["name"]).replace("`", "'")
            lines.append(
                f"{idx}. `{safe_name}` (PID `{proc['pid']}`) — "
                f"`{proc['ram_mb']} MB` | CPU `{proc['cpu_percent']}%`"
            )
        return "\n".join(lines)

    def capture_screenshot_bytes(self) -> bytes:
        """Capture the primary desktop screen and return raw PNG bytes."""
        buffer = capture_screenshot()
        return buffer.getvalue()

    def record_screen_video(self, duration_seconds: int = 10) -> RecordingResult:
        """Record the desktop screen and return an MP4/GIF RecordingResult."""
        return record_screen(duration_seconds=duration_seconds)

    def toggle_watch(self, target: str = "all") -> dict[str, bool]:
        """Toggle one monitor or all monitors and return updated states."""
        return self._monitor_manager.toggle_watch(target)

    def lock_pc(self) -> tuple[bool, str]:
        """Lock the active Windows workstation session."""
        return lock_workstation()

    def request_power_confirmation(self, action: str) -> str:
        """Issue a short-lived one-time confirmation token for restart/shutdown."""
        normalized = action.strip().lower()
        if normalized not in _POWER_ACTIONS:
            raise ValueError(f"Unsupported power action: {action!r}")
        return self._power_store.create_token(normalized)

    def confirm_power_action(self, action: str, token: str) -> tuple[bool, str]:
        """Validate a one-time token and execute restart or shutdown if valid."""
        normalized = action.strip().lower()
        if normalized not in _POWER_ACTIONS:
            return False, f"Unsupported power action: {action}"
        if not self._power_store.consume_token(normalized, token):
            logger.warning("Rejected invalid/expired power token for action=%s", normalized)
            return False, "Confirmation expired or invalid."
        if normalized == "restart":
            return restart_pc()
        return shutdown_pc()

    def cancel_power_action(self) -> tuple[bool, str]:
        """Abort any pending Windows shutdown/restart timer."""
        return cancel_scheduled_power()

    def set_ai_mode(self, mode: str) -> tuple[bool, str]:
        """Switch Dual-Mode AI between easy (Local 9B), cloud (Token), or off."""
        normalized = mode.strip().lower()
        if normalized not in {"easy", "cloud", "off"}:
            return False, f"Geçersiz AI modu: `{mode}` (easy / cloud / off)."
        self._config.ai.mode = normalized
        self._config.ai.enabled = normalized != "off"
        self._ai_provider = create_ai_provider(self._config.ai)
        save_config(self._config, self._config_path)
        labels = {
            "easy": "⚡ Easy (Yerel 9B)",
            "cloud": "☁️ Cloud (Token)",
            "off": "⚪ Kapalı",
        }
        detail = f"AI modu güncellendi: {labels[normalized]}"
        if normalized == "cloud" and not self._ai_provider.is_enabled:
            detail += " (⚠️ `cloud_api_key` ayarlanmamış.)"
        return True, detail

    def toggle_ai_chat_mode(self) -> bool:
        """Toggle natural-language AI chat mode and persist config."""
        self._config.ai.chat_mode = not self._config.ai.chat_mode
        save_config(self._config, self._config_path)
        return self._config.ai.chat_mode

    def is_ai_chat_mode(self) -> bool:
        """Return True when plain-text messages should be routed to the AI agent."""
        ai_cfg = self._config.ai
        return ai_cfg.chat_mode and ai_cfg.enabled and ai_cfg.mode != "off"

    def get_ai_status_summary(self) -> str:
        """Render a concise Turkish Markdown summary of Dual-Mode AI and 9B health."""
        ai_cfg = self._config.ai
        mode_labels = {
            "easy": "⚡ Easy (Yerel 9B)",
            "cloud": "☁️ Cloud (Token)",
            "off": "⚪ Kapalı",
        }
        mode_label = mode_labels.get(ai_cfg.mode, ai_cfg.mode)
        local_ok = check_local_health(ai_cfg.local_health_url)
        local_model = (
            get_local_model_name(ai_cfg.local_base_url, ai_cfg.local_api_key)
            if local_ok
            else None
        )
        active_model = local_model or self._ai_provider.model_label
        local_label = "🟢 Çevrimiçi" if local_ok else "🔴 Kapalı"
        chat_label = "🟢 Açık" if self.is_ai_chat_mode() else "⚪ Kapalı"
        tools_label = "🟢 Açık" if ai_cfg.allow_tools else "⚪ Kapalı"

        return "\n".join(
            [
                "🤖 *EsliBot AI Destek Paneli*",
                f"• *Aktif Mod:* {mode_label}",
                f"• *Model:* `{active_model}`",
                f"• *Yerel 9B Sunucu:* {local_label}",
                f"• *Doğal Sohbet Modu:* {chat_label}",
                f"• *PC Araç İzinleri:* {tools_label}",
            ]
        )

    def get_ai_skills_summary(self) -> str:
        """Return the formatted list of registered AI skills and sandboxed tools."""
        return self._skills.format_skills_report()

    def start_local_ai_server(self) -> tuple[bool, str]:
        """Ensure the local 9B llama-server is running."""
        return ensure_local_server_running(self._config.ai)

    def stop_local_ai_server(self) -> tuple[bool, str]:
        """Stop the managed local 9B server if started by EsliBot."""
        return stop_local_server()

    async def run_ai_agent(self, prompt: str) -> AgentResponse:
        """Execute a prompt through the active AI provider with optional sandboxed tools."""
        if not self._ai_provider.is_enabled:
            return AgentResponse(
                text=(
                    "⚪ AI şu an devre dışı veya API anahtarı eksik.\n"
                    "Etkinleştirmek için `/ai_mode easy` (Yerel 9B) veya "
                    "`/ai_mode cloud` (Token) kullanın."
                ),
                mode=self._config.ai.mode,
                model=self._ai_provider.model_label,
            )
        system_prompt = self._skills.build_system_prompt(
            allow_tools=self._config.ai.allow_tools
        )
        executor = (
            RestrictedToolExecutor(
                self,
                self._config,
                allowed_tools=self._skills.allowed_tool_names(),
            )
            if self._config.ai.allow_tools
            else None
        )
        return await self._ai_provider.run_agent(
            prompt,
            system_prompt=system_prompt,
            tool_executor=executor.execute if executor is not None else None,
            max_steps=4,
        )

    async def ask_ai(self, prompt: str) -> str:
        """Ask the configured AI provider with live system telemetry context."""
        context = await asyncio.to_thread(self.get_system_status)
        return await self._ai_provider.ask(prompt, context=context)
