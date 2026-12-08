"""Compact modular SkillRegistry for EsliBot's 9B-friendly agent loop."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class SkillDefinition:
    """Describes a logical capability bundle and its allowed tool names."""

    id: str
    name: str
    description: str
    tools: tuple[str, ...]
    guidance: str
    enabled: bool = True


class SkillRegistry:
    """Registry holding EsliBot AI skills and building compact 9B system prompts."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._skills: dict[str, SkillDefinition] = {}
        if register_defaults:
            self._register_default_skills()

    def _register_default_skills(self) -> None:
        """Register the 3 core EsliBot operator skills."""
        self.register(
            SkillDefinition(
                id="system_monitor",
                name="Sistem ve Süreç İzleme",
                description="Sistem kaynakları ve süreç analizi",
                tools=(
                    "get_system_status",
                    "get_top_processes",
                    "get_monitor_states",
                    "toggle_monitor",
                ),
                guidance=(
                    "CPU/RAM/disk için get_system_status(), süreçler için "
                    "get_top_processes(limit=8), izleyici durumu için "
                    "get_monitor_states() veya toggle_monitor(monitor, enabled) kullan."
                ),
            )
        )
        self.register(
            SkillDefinition(
                id="file_assistant",
                name="İzinli Dosya Asistanı",
                description=(
                    "Sadece izinli kullanıcı klasörlerinde dosya listeleme, "
                    "kısa metin okuma ve not oluşturma"
                ),
                tools=("list_directory", "read_text_file", "create_note_file"),
                guidance=(
                    "list_directory(path), read_text_file(path), "
                    "create_note_file(path, content) sadece izinli klasörlerde çalışır."
                ),
            )
        )
        self.register(
            SkillDefinition(
                id="pc_operator",
                name="PC Operatörü ve Medya",
                description=(
                    "Ekran görüntüsü/10 sn video kaydı, güvenli uygulama açma "
                    "ve sınırlı komut çalıştırma"
                ),
                tools=(
                    "request_screenshot",
                    "request_screen_record",
                    "open_app",
                    "run_limited_command",
                ),
                guidance=(
                    "Ekran için request_screenshot(), 10 sn kayıt için "
                    "request_screen_record(duration_seconds=10), uygulama için "
                    "open_app(name), terminal için run_limited_command(command, shell)."
                ),
            )
        )

    def register(self, skill: SkillDefinition) -> None:
        """Register or replace a skill definition by id."""
        self._skills[skill.id] = skill

    def list_skills(self) -> list[SkillDefinition]:
        """Return all registered skills in insertion order."""
        return list(self._skills.values())

    def allowed_tool_names(self) -> set[str]:
        """Return tool names exposed by currently enabled skills."""
        allowed: set[str] = set()
        for skill in self._skills.values():
            if skill.enabled:
                allowed.update(skill.tools)
        return allowed

    def format_skills_report(self) -> str:
        """Return a concise Markdown report of skills and their tools."""
        lines = ["🧩 *EsliBot AI Yetenekleri (Skills)*"]
        for skill in self._skills.values():
            badge = "✅" if skill.enabled else "⏸️"
            tools_txt = ", ".join(f"`{t}`" for t in skill.tools)
            lines.append(
                f"{badge} *{skill.name}* (`{skill.id}`)\n"
                f"  {skill.description}\n"
                f"  Araçlar: {tools_txt}"
            )
        return "\n".join(lines)

    def build_system_prompt(self, allow_tools: bool) -> str:
        """Build a compact (~350-500 tokens) Turkish system prompt for 9B -c 4096."""
        if not allow_tools:
            return (
                "Sen EsliBot, Windows PC yönetim asistanısın. "
                "Araç çalıştırma kapalı; doğrudan kısa ve net Türkçe yanıt ver. "
                "JSON aracı çağırma."
            )

        skill_lines = [
            f"- {s.id} ({', '.join(s.tools)}): {s.guidance}"
            for s in self._skills.values()
            if s.enabled
        ]
        skills_block = "\n".join(skill_lines)
        return (
            "Sen EsliBot, Windows PC asistanısın. Kısa ve net Türkçe yanıt ver.\n"
            "Etkileşim kuralları:\n"
            '1) Araç çağırmak için SADECE tek satır JSON döndür: '
            '{"tool": "<ad>", "args": {...}}\n'
            "2) JSON dışına açıklama ekleme. Yeterli bilgi topladığında "
            "JSON kullanmadan Türkçe özetle.\n"
            "3) Uydurma veri üretme; bilmiyorsan araç çağır.\n"
            "Yetenekler:\n"
            f"{skills_block}"
        )
