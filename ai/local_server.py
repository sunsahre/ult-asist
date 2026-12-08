"""Lifecycle manager for the local 9B llama-server.exe OpenAI-compatible runtime."""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

from core.config import AIConfig

logger = logging.getLogger(__name__)

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_SERVER_LOCK = threading.Lock()
_server_process: subprocess.Popen[bytes] | None = None

_SET_VAR_RE = re.compile(r'^\s*set\s+"?([A-Za-z0-9_]+)=([^"\r\n]+)"?\s*$', re.IGNORECASE)


def check_local_health(
    health_url: str = "http://127.0.0.1:1234/health",
    timeout: float = 2.0,
) -> bool:
    """Return True when the local llama-server health endpoint responds 200 OK."""
    try:
        resp = httpx.get(health_url, timeout=timeout)
        return resp.status_code == 200
    except Exception:
        return False


def get_local_model_name(base_url: str, api_key: str = "local-agent") -> str:
    """Query /models on the local server and return the active model basename."""
    url = f"{base_url.rstrip('/')}/models"
    try:
        resp = httpx.get(url, headers={"Authorization": f"Bearer {api_key}"}, timeout=2.0)
        if resp.status_code == 200:
            data = resp.json().get("data")
            if isinstance(data, list) and data and isinstance(data[0], dict):
                model_id = str(data[0].get("id") or "").strip()
                if model_id:
                    return Path(model_id).name
    except Exception:
        pass
    return "local-model"


def _expand_bat_vars(raw_val: str, env_vars: dict[str, str]) -> str:
    """Expand Windows %VAR% references using parsed batch vars and os.environ."""
    home = str(Path.home())

    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        upper = name.upper()
        if upper in env_vars:
            return env_vars[upper]
        return home if upper == "USERPROFILE" else os.environ.get(name, match.group(0))

    return re.sub(r"%([A-Za-z0-9_]+)%", _sub, raw_val.strip().strip('"'))


def _discover_lmstudio_fallbacks() -> tuple[Path | None, Path | None, Path | None]:
    """Locate LM Studio default backend, CUDA vendor, and 9B GGUF model paths."""
    lm_root = Path.home() / ".lmstudio"
    backends_dir = lm_root / "extensions" / "backends"
    models_dir = lm_root / "models"
    backend_dir: Path | None = None
    cuda_vendor: Path | None = None
    model_9b: Path | None = None

    if backends_dir.exists():
        exes = sorted(backends_dir.rglob("llama-server.exe"))
        cuda_exe = next((p for p in exes if "cuda" in str(p).lower()), None)
        chosen = cuda_exe or (exes[0] if exes else None)
        backend_dir = chosen.parent if chosen is not None else None
        vendor_root = backends_dir / "vendor"
        if vendor_root.exists():
            cuda_dll = next(vendor_root.rglob("cudart64_*.dll"), None)
            cuda_vendor = cuda_dll.parent if cuda_dll is not None else None

    if models_dir.exists():
        ggufs = sorted(models_dir.rglob("*.gguf"))
        model_9b = next((p for p in ggufs if "9b" in p.name.lower()), None)
        if model_9b is None and ggufs:
            model_9b = ggufs[0]

    return backend_dir, cuda_vendor, model_9b


def parse_local_launcher_paths(
    project_dir: str,
) -> tuple[Path | None, Path | None, Path | None]:
    """Parse BACKEND_DIR, CUDA_VENDOR, and MODEL_9B from baslat.bat with fallbacks."""
    parsed: dict[str, str] = {}
    bat_path = Path(project_dir) / "baslat.bat"
    if bat_path.exists():
        try:
            for line in bat_path.read_text(encoding="utf-8", errors="replace").splitlines():
                match = _SET_VAR_RE.match(line)
                if match:
                    key = match.group(1).upper()
                    parsed[key] = _expand_bat_vars(match.group(2), parsed)
        except OSError as exc:
            logger.warning("Failed reading %s: %s", bat_path, exc)

    fb_backend, fb_cuda, fb_model = _discover_lmstudio_fallbacks()
    return (
        Path(parsed["BACKEND_DIR"]) if "BACKEND_DIR" in parsed else fb_backend,
        Path(parsed["CUDA_VENDOR"]) if "CUDA_VENDOR" in parsed else fb_cuda,
        Path(parsed["MODEL_9B"]) if "MODEL_9B" in parsed else fb_model,
    )


def _extract_host_port(base_url: str) -> tuple[str, int]:
    """Extract host and port from local_base_url, defaulting to 127.0.0.1:1234."""
    parsed = urlparse(base_url)
    return parsed.hostname or "127.0.0.1", parsed.port or 1234


def ensure_local_server_running(
    config: AIConfig,
    max_wait_sec: int = 60,
) -> tuple[bool, str]:
    """Ensure local 9B llama-server.exe is healthy, starting it if configured."""
    global _server_process

    if check_local_health(config.local_health_url):
        return True, "Yerel 9B AI sunucusu hazır."
    if not config.local_auto_start:
        return False, "Yerel 9B sunucu çalışmıyor (otomatik başlatma kapalı)."

    with _SERVER_LOCK:
        if check_local_health(config.local_health_url):
            return True, "Yerel 9B AI sunucusu hazır."

        backend_dir, cuda_vendor, model_path = parse_local_launcher_paths(
            config.local_project_dir
        )
        exe_path: Path | None = None
        if backend_dir is not None and (backend_dir / "llama-server.exe").exists():
            exe_path = backend_dir / "llama-server.exe"
        elif which_exe := shutil.which("llama-server.exe"):
            exe_path = Path(which_exe)

        if exe_path is None or not exe_path.exists():
            return False, "llama-server.exe bulunamadı (LOCALAI veya LM Studio kontrol edin)."
        if model_path is None or not model_path.exists():
            return False, "Yerel 9B GGUF model dosyası bulunamadı."

        env = os.environ.copy()
        prefix = [str(p) for p in (backend_dir, cuda_vendor) if p is not None and p.exists()]
        if prefix:
            env["PATH"] = os.pathsep.join(prefix + [env.get("PATH", "")])

        host, port = _extract_host_port(config.local_base_url)
        cmd = [
            str(exe_path), "-m", str(model_path),
            "-ngl", "99", "-c", "4096", "-np", "1", "-t", "6",
            "--no-mmap", "--reasoning", "off", "--no-webui",
            "--flash-attn", "on", "-ctk", "q8_0", "-ctv", "q8_0",
            "--host", host, "--port", str(port),
        ]
        logger.info("Starting local 9B llama-server: %s", model_path.name)
        _server_process = subprocess.Popen(
            cmd,
            env=env,
            cwd=str(exe_path.parent),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        proc = _server_process

    deadline = time.monotonic() + max(5, max_wait_sec)
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False, f"Yerel 9B sunucu beklenmedik şekilde kapandı (kod: {proc.returncode})."
        if check_local_health(config.local_health_url, timeout=1.5):
            return True, "Yerel 9B AI sunucusu başlatıldı ve hazır."
        time.sleep(1.0)

    return False, f"Yerel 9B AI sunucusu {max_wait_sec} sn içinde hazır olmadı."


def stop_local_server() -> tuple[bool, str]:
    """Stop the managed local llama-server.exe process to free GPU VRAM."""
    global _server_process

    with _SERVER_LOCK:
        if _server_process is not None and _server_process.poll() is None:
            _server_process.terminate()
            try:
                _server_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _server_process.kill()
            _server_process = None
            return True, "Yerel 9B AI sunucusu durduruldu ve VRAM boşaltıldı."
        _server_process = None

    result = subprocess.run(
        ["taskkill", "/IM", "llama-server.exe", "/F"],
        capture_output=True,
        text=True,
        creationflags=_CREATE_NO_WINDOW,
    )
    if result.returncode == 0:
        return True, "Yerel 9B AI sunucusu (llama-server.exe) durduruldu."
    return False, "Çalışan yerel 9B AI sunucusu bulunamadı."
