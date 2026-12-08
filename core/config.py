"""Configuration management, %APPDATA% / frozen-exe paths, and rotating logging."""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

APP_NAME = "EsliBot"
DEFAULT_CONFIG_NAME = "config.json"
DEFAULT_LOG_NAME = "app.log"


def get_app_dir() -> Path:
    """Return the application executable or project root directory."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """Return the writable user-data directory for config.json and app.log."""
    override = os.environ.get("ESLIBOT_DATA_DIR")
    if override:
        path = Path(override).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    if not getattr(sys, "frozen", False):
        local_dir = get_app_dir()
        if (local_dir / DEFAULT_CONFIG_NAME).exists():
            return local_dir

    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home()
    data_dir = base / APP_NAME
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


@dataclass
class AIConfig:
    """Configuration for Dual-Mode AI Support (Easy Local 9B vs Cloud Token)."""

    enabled: bool = True
    mode: str = "easy"  # "off" | "easy" | "cloud"
    chat_mode: bool = False
    allow_tools: bool = True
    enrich_alerts: bool = False
    allowed_dirs: list[str] = field(default_factory=list)

    # Easy mode (Local 9B llama-server / OpenAI-compatible)
    local_base_url: str = "http://127.0.0.1:1234/v1"
    local_health_url: str = "http://127.0.0.1:1234/health"
    local_api_key: str = "local-agent"
    local_model: str = "local-model"
    local_auto_start: bool = True
    local_project_dir: str = field(
        default_factory=lambda: str(Path.home() / "Desktop" / "LOCALAI")
    )

    # Cloud mode (Token-authenticated APIs: Gemini, OpenAI, OpenRouter, Custom)
    cloud_provider: str = "gemini"
    cloud_base_url: str = ""
    cloud_model: str = "gemini-2.5-flash"
    cloud_api_key: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AIConfig:
        """Load AIConfig cleanly while preserving backward compatibility with v1 keys."""
        enabled = bool(raw.get("enabled", True))
        raw_mode = str(raw.get("mode", "")).strip().lower()
        if raw_mode not in {"off", "easy", "cloud"}:
            legacy_provider = str(raw.get("provider", "null")).strip().lower()
            if not enabled or legacy_provider == "null":
                raw_mode = "off"
            elif legacy_provider in {"local", "easy", "ollama", "llama"}:
                raw_mode = "easy"
            else:
                raw_mode = "cloud"

        cloud_key = str(raw.get("cloud_api_key") or raw.get("api_key") or "").strip()
        cloud_model = str(raw.get("cloud_model") or raw.get("model") or "gemini-2.5-flash").strip()
        return cls(
            enabled=enabled and raw_mode != "off",
            mode=raw_mode,
            chat_mode=bool(raw.get("chat_mode", False)),
            allow_tools=bool(raw.get("allow_tools", True)),
            enrich_alerts=bool(raw.get("enrich_alerts", False)),
            allowed_dirs=[str(p) for p in raw.get("allowed_dirs", [])],
            local_base_url=str(
                raw.get("local_base_url", "http://127.0.0.1:1234/v1")
            ).strip().rstrip("/"),
            local_health_url=str(
                raw.get("local_health_url", "http://127.0.0.1:1234/health")
            ).strip(),
            local_api_key=str(raw.get("local_api_key", "local-agent")).strip(),
            local_model=str(raw.get("local_model", "local-model")).strip(),
            local_auto_start=bool(raw.get("local_auto_start", True)),
            local_project_dir=os.path.expandvars(
                str(raw.get("local_project_dir", str(Path.home() / "Desktop" / "LOCALAI")))
            ).strip(),
            cloud_provider=str(raw.get("cloud_provider", "gemini")).strip().lower(),
            cloud_base_url=str(raw.get("cloud_base_url", "")).strip().rstrip("/"),
            cloud_model=cloud_model,
            cloud_api_key=cloud_key,
        )


@dataclass
class MobileChannelConfig:
    """Configuration stub for future Mobile App transport channel."""

    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 8765
    api_secret: str = ""


@dataclass
class AppConfig:
    """Top-level application configuration stored in config.json."""

    bot_token: str = "YOUR_TELEGRAM_BOT_TOKEN_HERE"
    authorized_chat_id: int = 0
    cpu_threshold: float = 85.0
    ram_threshold: float = 85.0
    watched_folders: list[str] = field(default_factory=list)
    watched_processes: list[str] = field(default_factory=list)
    monitor_interval_seconds: float = 5.0
    alert_cooldown_seconds: float = 300.0
    enable_remote_terminal: bool = True
    terminal_timeout_seconds: int = 30
    log_level: str = "INFO"
    ai: AIConfig = field(default_factory=AIConfig)
    mobile_channel: MobileChannelConfig = field(default_factory=MobileChannelConfig)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        """Build an AppConfig safely from a JSON dictionary with defaults."""
        ai_raw = data.get("ai")
        ai_cfg = AIConfig.from_dict(ai_raw) if isinstance(ai_raw, dict) else AIConfig()
        mob_raw = data.get("mobile_channel")
        mob_cfg = (
            MobileChannelConfig(
                enabled=bool(mob_raw.get("enabled", False)),
                host=str(mob_raw.get("host", "127.0.0.1")),
                port=int(mob_raw.get("port", 8765)),
                api_secret=str(mob_raw.get("api_secret", "")),
            )
            if isinstance(mob_raw, dict)
            else MobileChannelConfig()
        )
        return cls(
            bot_token=str(data.get("bot_token", "YOUR_TELEGRAM_BOT_TOKEN_HERE")).strip(),
            authorized_chat_id=int(data.get("authorized_chat_id", 0)),
            cpu_threshold=float(data.get("cpu_threshold", 85.0)),
            ram_threshold=float(data.get("ram_threshold", 85.0)),
            watched_folders=[str(p) for p in data.get("watched_folders", [])],
            watched_processes=[str(p) for p in data.get("watched_processes", [])],
            monitor_interval_seconds=float(data.get("monitor_interval_seconds", 5.0)),
            alert_cooldown_seconds=float(data.get("alert_cooldown_seconds", 300.0)),
            enable_remote_terminal=bool(data.get("enable_remote_terminal", True)),
            terminal_timeout_seconds=max(5, int(data.get("terminal_timeout_seconds", 30))),
            log_level=str(data.get("log_level", "INFO")).upper(),
            ai=ai_cfg,
            mobile_channel=mob_cfg,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a plain JSON-compatible dictionary."""
        return asdict(self)

    def has_bot_token(self) -> bool:
        """Return True when bot_token is configured (allows pairing before chat ID is set)."""
        return bool(self.bot_token) and self.bot_token != "YOUR_TELEGRAM_BOT_TOKEN_HERE"

    def is_telegram_configured(self) -> bool:
        """Return True when both bot_token and authorized_chat_id are configured."""
        return self.has_bot_token() and self.authorized_chat_id != 0


def get_config_path(config_path: Path | None = None) -> Path:
    """Resolve the active config.json path."""
    return config_path if config_path is not None else get_data_dir() / DEFAULT_CONFIG_NAME


def get_log_path(log_path: Path | None = None) -> Path:
    """Resolve the active app.log path."""
    return log_path if log_path is not None else get_data_dir() / DEFAULT_LOG_NAME


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load config.json, creating a default file if missing."""
    path = get_config_path(config_path)
    if not path.exists():
        cfg = AppConfig()
        save_config(cfg, path)
        return cfg
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Config file must contain a JSON object: {path}")
    return AppConfig.from_dict(raw)


def save_config(config: AppConfig, config_path: Path | None = None) -> Path:
    """Write config.json formatted with UTF-8 encoding."""
    path = get_config_path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(config.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


def setup_logging(log_level: str = "INFO", log_path: Path | None = None) -> logging.Logger:
    """Configure rotating file logging (app.log) and optional stderr handler."""
    path = get_log_path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, log_level.upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        filename=path,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if sys.stderr is not None:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO)
    return logging.getLogger("eslibot")
