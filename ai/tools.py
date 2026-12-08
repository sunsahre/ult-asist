"""Sandboxed Restricted PC Tools executed on behalf of AI agents."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from actions.terminal import is_dangerous_command
from core.config import AppConfig

_APP_ALLOWLIST: dict[str, str] = {
    "notepad": "notepad.exe", "calc": "calc.exe", "mspaint": "mspaint.exe",
    "explorer": "explorer.exe", "chrome": "chrome", "msedge": "msedge",
    "code": "code", "spotify": "spotify",
}
_SAFE_CMD_PREFIXES: tuple[str, ...] = (
    "whoami", "hostname", "ipconfig", "ver", "date /t", "time /t", "dir",
    "tasklist", "systeminfo", "get-date", "get-childitem", "get-process", "get-service",
)
_PS_PREFIXES = ("get-date", "get-childitem", "get-process", "get-service")
_CHAIN_TOKENS: tuple[str, ...] = ("&&", "||", ";", "|", ">", "<", "`", "$(")
_SENSITIVE_NAMES: frozenset[str] = frozenset({"config.json", ".env", "id_rsa"})
_SENSITIVE_SUFFIXES: frozenset[str] = frozenset({".key", ".pem", ".pfx"})
_NOTE_SUFFIXES: frozenset[str] = frozenset({".txt", ".md"})
_MAX_READ_CHARS = 4000
_MAX_NOTE_CHARS = 8000


class RestrictedToolExecutor:
    """Executes allowlisted, path-sandboxed PC actions for Easy/Cloud AI agents."""

    def __init__(
        self, controller: Any, config: AppConfig, allowed_tools: set[str] | None = None
    ) -> None:
        self._controller = controller
        self._config = config
        self._allowed_tools = allowed_tools
        self._shortcuts: dict[str, Path] = {
            "desktop": Path.home() / "Desktop",
            "downloads": Path.home() / "Downloads",
            "documents": Path.home() / "Documents",
        }
        self._allowed_roots = self._build_allowed_roots()

    def _build_allowed_roots(self) -> list[Path]:
        raw_roots = [
            *self._shortcuts.values(),
            *(Path(p).expanduser() for p in self._config.watched_folders if p.strip()),
            *(Path(p).expanduser() for p in self._config.ai.allowed_dirs if p.strip()),
        ]
        roots: list[Path] = []
        for root in raw_roots:
            try:
                resolved = root.resolve()
            except OSError:
                continue
            if resolved not in roots:
                roots.append(resolved)
        return roots

    def _resolve_safe_path(self, raw_path: str) -> Path | None:
        """Resolve a user/AI path only if inside allowed roots and non-sensitive."""
        cleaned = raw_path.strip().strip('"').strip("'")
        if not cleaned:
            return None

        lowered = cleaned.lower()
        candidate: Path | None = self._shortcuts.get(lowered)
        if candidate is None:
            for key, base in self._shortcuts.items():
                if lowered.startswith((f"{key}/", f"{key}\\")):
                    rel = cleaned[len(key) + 1 :].lstrip("/\\")
                    candidate = base / rel if rel else base
                    break
        if candidate is None:
            candidate = Path(cleaned).expanduser()

        try:
            resolved = candidate.resolve()
        except OSError:
            return None

        name_lower = resolved.name.lower()
        if (
            name_lower in _SENSITIVE_NAMES
            or name_lower.startswith(".env.")
            or resolved.suffix.lower() in _SENSITIVE_SUFFIXES
        ):
            return None

        if any(resolved == r or resolved.is_relative_to(r) for r in self._allowed_roots):
            return resolved
        return None

    async def execute(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a tool call to the corresponding sandboxed handler."""
        if self._allowed_tools is not None and tool_name not in self._allowed_tools:
            return {"ok": False, "error": f"İzin verilmeyen araç: {tool_name}"}
        try:
            return await self._dispatch(tool_name, args)
        except Exception as exc:
            return {"ok": False, "error": f"Araç hatası ({tool_name}): {exc}"}

    async def _dispatch(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "get_system_status":
            status = await asyncio.to_thread(self._controller.get_system_status)
            return {"ok": True, "status": status}
        if tool_name == "get_top_processes":
            limit = max(1, min(25, int(args.get("limit", 10))))
            procs = await asyncio.to_thread(self._controller.get_top_processes, limit)
            return {"ok": True, "processes": procs}
        if tool_name == "get_monitor_states":
            status = await asyncio.to_thread(self._controller.get_system_status)
            return {"ok": True, "monitors": status.get("monitors", {})}
        if tool_name == "toggle_monitor":
            target = str(args.get("target", "all")).strip() or "all"
            states = await asyncio.to_thread(self._controller.toggle_watch, target)
            return {"ok": True, "monitors": states}
        if tool_name == "list_directory":
            raw_path = str(args.get("path", "desktop")).strip() or "desktop"
            return await asyncio.to_thread(self._list_directory, raw_path)
        if tool_name == "read_text_file":
            return await asyncio.to_thread(self._read_text_file, str(args.get("path", "")).strip())
        if tool_name == "create_note_file":
            p = str(args.get("path", "")).strip()
            return await asyncio.to_thread(self._create_note_file, p, str(args.get("content", "")))
        if tool_name == "request_screenshot":
            msg = "Ekran görüntüsü kuyruğa alındı."
            return {"ok": True, "media_action": "screenshot", "message": msg}
        if tool_name == "request_screen_record":
            dur = max(3, min(30, int(args.get("duration_seconds", 10))))
            return {"ok": True, "media_action": f"record:{dur}", "message": f"{dur} sn kayıt."}
        if tool_name == "open_app":
            app = str(args.get("app") or args.get("name") or "").strip().lower()
            return await asyncio.to_thread(self._open_app, app)
        if tool_name == "run_limited_command":
            return await self._run_limited_command(
                str(args.get("command", "")).strip(),
                str(args.get("shell", "")).strip().lower(),
            )
        return {"ok": False, "error": f"Bilinmeyen araç: {tool_name}"}

    def _list_directory(self, raw_path: str) -> dict[str, Any]:
        resolved = self._resolve_safe_path(raw_path)
        if resolved is None:
            return {"ok": False, "error": "Erişim reddedildi: izin verilen klasörler dışında."}
        if not resolved.exists() or not resolved.is_dir():
            return {"ok": False, "error": f"Klasör bulunamadı: {resolved}"}

        items: list[dict[str, Any]] = []
        for entry in sorted(resolved.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if len(items) >= 80:
                break
            if self._resolve_safe_path(str(entry)) is None:
                continue
            size = 0 if entry.is_dir() else entry.stat().st_size
            items.append({"name": entry.name, "is_dir": entry.is_dir(), "size": size})
        return {"ok": True, "path": str(resolved), "entries": items}

    def _read_text_file(self, raw_path: str) -> dict[str, Any]:
        resolved = self._resolve_safe_path(raw_path)
        if resolved is None:
            return {"ok": False, "error": "Erişim reddedildi veya hassas dosya."}
        if not resolved.exists() or not resolved.is_file():
            return {"ok": False, "error": f"Dosya bulunamadı: {resolved}"}
        text = resolved.read_text(encoding="utf-8", errors="replace")
        trunc = len(text) > _MAX_READ_CHARS
        data = {"path": str(resolved), "content": text[:_MAX_READ_CHARS], "truncated": trunc}
        return {"ok": True, **data}

    def _create_note_file(self, raw_path: str, content: str) -> dict[str, Any]:
        resolved = self._resolve_safe_path(raw_path)
        if resolved is None:
            return {"ok": False, "error": "Erişim reddedildi: izinli klasörlere yazılabilir."}
        if resolved.suffix.lower() not in _NOTE_SUFFIXES:
            return {"ok": False, "error": "Yalnızca .txt veya .md uzantılı not oluşturulabilir."}
        if len(content) > _MAX_NOTE_CHARS:
            return {"ok": False, "error": f"Not en fazla {_MAX_NOTE_CHARS} karakter olabilir."}
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")
        return {"ok": True, "path": str(resolved), "bytes": len(content.encode("utf-8"))}

    def _open_app(self, app_name: str) -> dict[str, Any]:
        target = _APP_ALLOWLIST.get(app_name)
        if target is None:
            allowed = ", ".join(sorted(_APP_ALLOWLIST))
            return {"ok": False, "error": f"Uygulama izin listesinde değil. İzinliler: {allowed}"}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if shutil.which(target) is not None:
            subprocess.Popen([target], creationflags=flags)
            return {"ok": True, "app": app_name, "target": target}
        startfile = getattr(os, "startfile", None)
        if startfile is not None:
            startfile(target)
            return {"ok": True, "app": app_name, "target": target}
        return {"ok": False, "error": f"Uygulama başlatılamadı: {target}"}

    async def _run_limited_command(self, command: str, shell: str) -> dict[str, Any]:
        if not command:
            return {"ok": False, "error": "Boş komut çalıştırılamaz."}
        if not self._controller.is_terminal_enabled():
            return {"ok": False, "error": "Uzak terminal ayarlardan devre dışı bırakılmış."}

        lowered = command.lower()
        default_sh = "ps" if lowered.startswith(_PS_PREFIXES) else "cmd"
        chosen_shell = shell if shell in {"cmd", "ps"} else default_sh
        has_chaining = any(tok in command for tok in _CHAIN_TOKENS)
        is_read_only = any(
            lowered == p or lowered.startswith(f"{p} ") for p in _SAFE_CMD_PREFIXES
        )
        if has_chaining or not is_read_only or is_dangerous_command(command):
            token = self._controller.request_command_confirmation(chosen_shell, command)
            msg = "Bu komut kullanıcı onayı gerektiriyor; Telegram'da onay butonu gönderildi."
            return {
                "ok": False,
                "requires_approval": True,
                "pending_approval": {"token": token, "shell": chosen_shell, "command": command},
                "message": msg,
            }

        res = await asyncio.to_thread(self._controller.run_terminal_command, command, chosen_shell)
        out = res.output[:_MAX_READ_CHARS]
        return {"ok": res.ok, "shell": res.shell, "returncode": res.returncode, "output": out}
