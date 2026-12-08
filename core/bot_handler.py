"""Telegram command and inline-keyboard callback handlers for EsliBot."""

from __future__ import annotations

import asyncio
import html
import io
import logging
from collections.abc import Callable, Coroutine
from typing import Any, cast

from telegram import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from actions.terminal import TerminalResult
from core.config import AppConfig
from core.controller import AppController
from core.security import authorized_only

logger = logging.getLogger(__name__)

_TelegramCallback = Callable[[Update, ContextTypes.DEFAULT_TYPE], Coroutine[Any, Any, None]]


def _build_dashboard_keyboard() -> InlineKeyboardMarkup:
    """Construct the main inline control dashboard."""
    rows = [
        [("📊 Status", "cmd:status"), ("📸 Screenshot", "cmd:screenshot")],
        [("🎬 Ekran Kaydı (10sn)", "cmd:record"), ("🤖 AI Destek", "ai:panel")],
        [("⚙️ Processes", "cmd:processes"), ("👁️ Toggle Watch", "cmd:toggle_watch")],
        [("🔒 Lock PC", "cmd:lock"), ("🔄 Restart", "cmd:restart"), ("⏻ Shutdown", "cmd:shutdown")],
    ]
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(label, callback_data=data) for label, data in row] for row in rows]
    )


def _build_ai_panel_keyboard(chat_mode: bool) -> InlineKeyboardMarkup:
    """Construct inline control panel for Dual-Mode AI and Local 9B server."""
    chat_label = "💬 Sohbet: AÇIK" if chat_mode else "💬 Sohbet: KAPALI"
    rows = [
        [("⚡ Easy (Yerel 9B)", "ai:mode:easy"), ("☁️ Cloud (Token)", "ai:mode:cloud")],
        [("⚪ AI Kapat", "ai:mode:off"), (chat_label, "ai:toggle_chat")],
        [("🚀 9B Sunucu Başlat", "ai:local_start"), ("🛑 9B Durdur", "ai:local_stop")],
        [("🧰 Yetenekler (Skills)", "ai:skills")],
    ]
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(label, callback_data=data) for label, data in row] for row in rows]
    )


def _build_power_confirm_keyboard(action: str, token: str) -> InlineKeyboardMarkup:
    """Build two-step confirmation keyboard for restart/shutdown."""
    label = "✅ Confirm Restart" if action == "restart" else "✅ Confirm Shutdown"
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(label, callback_data=f"power_confirm:{action}:{token}"),
                InlineKeyboardButton("❌ Cancel", callback_data="power_cancel"),
            ]
        ]
    )


def _build_cmd_confirm_keyboard(token: str) -> InlineKeyboardMarkup:
    """Build two-step confirmation keyboard for dangerous shell commands."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Komutu Çalıştır", callback_data=f"cmd_confirm:{token}"),
                InlineKeyboardButton("❌ İptal", callback_data="cmd_cancel"),
            ]
        ]
    )


def _extract_command_text(msg: Message, args: list[str] | None) -> str:
    """Extract raw command text after `/cmd` or `/ps`, preserving internal whitespace."""
    if msg.text:
        parts = msg.text.split(maxsplit=1)
        if len(parts) > 1 and parts[1].strip():
            return parts[1].strip()
    return " ".join(args).strip() if args else ""


async def _send_markdown(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    """Send Markdown text and fall back to plain text if Telegram rejects formatting."""
    try:
        await message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=reply_markup)
    except TelegramError:
        await message.reply_text(text, reply_markup=reply_markup)


async def _edit_markdown(
    query: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    """Edit callback message with Markdown, falling back to plain text on error."""
    try:
        await query.edit_message_text(
            text, parse_mode=ParseMode.MARKDOWN, reply_markup=reply_markup
        )
    except TelegramError:
        await query.edit_message_text(text, reply_markup=reply_markup)


def _format_watch_states(states: dict[str, bool]) -> str:
    """Format monitor states after a toggle operation."""
    if not states:
        return "👁️ No monitors are currently registered."
    lines = ["👁️ *Monitor Watch States*"]
    lines.extend(
        f"• `{name}`: {'🟢 Active' if enabled else '⏸️ Paused'}"
        for name, enabled in sorted(states.items())
    )
    return "\n".join(lines)


class BotHandler:
    """Maps authorized Telegram commands and callbacks onto AppController."""

    def __init__(self, config: AppConfig, controller: AppController) -> None:
        self._config = config
        self._controller = controller

    @property
    def authorized_chat_id(self) -> int:
        """Chat ID permitted to invoke any bot command or callback."""
        return self._config.authorized_chat_id

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Send welcome message and interactive dashboard keyboard."""
        del context
        if (msg := update.effective_message) is None:
            return
        text = (
            "🤖 *EsliBot Control Center*\n"
            "Select an action below or use `/status`, `/screenshot`, `/record`, `/processes`, "
            "`/toggle_watch`, `/lock`, `/restart`, `/shutdown`, `/ai <görev>`, `/ai_mode`."
        )
        await _send_markdown(msg, text, reply_markup=_build_dashboard_keyboard())

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Reply with live CPU, RAM, disk, uptime, and monitor telemetry."""
        del context
        if (msg := update.effective_message) is not None:
            await self._dispatch_action("status", msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_screenshot(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Capture and send a PNG screenshot of the desktop."""
        del context
        if (msg := update.effective_message) is not None:
            await self._dispatch_action("screenshot", msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_record(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Capture and send a 3..30s screen recording (default 10s)."""
        if (msg := update.effective_message) is None:
            return
        dur = 10
        if context.args:
            try:
                dur = max(3, min(30, int(context.args[0])))
            except ValueError:
                await msg.reply_text("Kullanım: /record [3-30 saniye]")
                return
        await self._send_screen_recording(msg, dur)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_processes(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Reply with the top memory-consuming processes."""
        del context
        if (msg := update.effective_message) is not None:
            await self._dispatch_action("processes", msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_lock(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Lock the Windows workstation."""
        del context
        if (msg := update.effective_message) is not None:
            await self._dispatch_action("lock", msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_restart(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Prompt two-step confirmation before restarting the PC."""
        del context
        if (msg := update.effective_message) is not None:
            await self._dispatch_action("restart", msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_shutdown(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Prompt two-step confirmation before shutting down the PC."""
        del context
        if (msg := update.effective_message) is not None:
            await self._dispatch_action("shutdown", msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_toggle_watch(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        """Toggle all monitors or a specific monitor name passed as argument."""
        if (msg := update.effective_message) is not None:
            target = context.args[0] if context.args else "all"
            await self._dispatch_action("toggle_watch", msg, target=target)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_ai(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Run an AI agent prompt with live PC telemetry and sandboxed tools."""
        if (msg := update.effective_message) is None:
            return
        prompt = _extract_command_text(msg, context.args)
        if not prompt:
            await msg.reply_text("Kullanım: /ai <görev veya soru>")
            return
        await self._run_ai_prompt(prompt, msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_ai_mode(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Switch Dual-Mode AI (easy/cloud/off) or open the AI Control Panel."""
        if (msg := update.effective_message) is None:
            return
        prefix = ""
        if context.args:
            mode = context.args[0].strip().lower()
            ok, detail = await asyncio.to_thread(self._controller.set_ai_mode, mode)
            if not ok:
                await _send_markdown(msg, f"❌ {detail}")
                return
            prefix = f"✅ {detail}\n\n"
        summary = await asyncio.to_thread(self._controller.get_ai_status_summary)
        kb = _build_ai_panel_keyboard(self._controller.config.ai.chat_mode)
        await _send_markdown(msg, f"{prefix}{summary}", reply_markup=kb)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Forward plain-text messages to the AI agent only when Chat Mode is active."""
        del context
        if (msg := update.effective_message) is None or not msg.text:
            return
        if not self._controller.is_ai_chat_mode():
            return
        prompt = msg.text.strip()
        if prompt:
            await self._run_ai_prompt(prompt, msg)

    async def handle_pair(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Authorize a Telegram chat using a one-time 6-digit pairing code."""
        code = context.args[0].strip() if context.args else ""
        chat = update.effective_chat
        if not code or chat is None or not self._controller.attempt_pairing(code, chat.id):
            chat_id = chat.id if chat else None
            logger.warning("Rejected invalid/expired /pair attempt (chat_id=%s).", chat_id)
            return
        if (msg := update.effective_message) is not None:
            await msg.reply_text(
                "✅ Eşleştirme başarılı! Bu Telegram hesabı artık yetkili.",
                reply_markup=_build_dashboard_keyboard(),
            )

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Execute a remote Windows CMD command."""
        if (msg := update.effective_message) is not None:
            await self._handle_shell_command("cmd", _extract_command_text(msg, context.args), msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_ps(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Execute a remote Windows PowerShell command."""
        if (msg := update.effective_message) is not None:
            await self._handle_shell_command("ps", _extract_command_text(msg, context.args), msg)

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_cd(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show or change the tracked remote terminal working directory."""
        if (msg := update.effective_message) is None:
            return
        path = _extract_command_text(msg, context.args)
        if not path:
            cwd = await asyncio.to_thread(self._controller.get_terminal_cwd)
            await msg.reply_text(f"📂 Mevcut dizin:\n{cwd}")
            return
        ok, detail = await asyncio.to_thread(self._controller.change_terminal_dir, path)
        await msg.reply_text(f"{'📂' if ok else '❌'} {detail}")

    @authorized_only(lambda self: self.authorized_chat_id)
    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Route inline dashboard buttons and two-step confirmations."""
        del context
        query = update.callback_query
        if query is None:
            return
        await query.answer()
        data = query.data or ""
        msg = query.message if isinstance(query.message, Message) else None

        if data.startswith("cmd:") and msg is not None:
            await self._dispatch_action(data.removeprefix("cmd:"), msg)
        elif data.startswith("ai:") and msg is not None:
            await self._handle_ai_callback(data, query, msg)
        elif data == "power_cancel":
            await query.edit_message_text("❌ Power action cancelled.")
        elif data.startswith("power_confirm:"):
            parts = data.split(":", 2)
            if len(parts) != 3:
                await query.edit_message_text("❌ Invalid confirmation payload.")
                return
            _, action, token = parts
            ok, detail = await asyncio.to_thread(
                self._controller.confirm_power_action, action, token
            )
            await query.edit_message_text(f"{'✅' if ok else '❌'} {detail}")
        elif data == "cmd_cancel":
            await query.edit_message_text("❌ Komut iptal edildi.")
        elif data.startswith("cmd_confirm:"):
            token = data.removeprefix("cmd_confirm:")
            if not token:
                await query.edit_message_text("❌ Geçersiz onay kodu.")
                return
            await query.edit_message_text("⏳ Çalıştırılıyor...")
            result = await asyncio.to_thread(self._controller.confirm_terminal_command, token)
            if result is None:
                await query.edit_message_text("❌ Onay süresi dolmuş veya geçersiz.")
            elif msg is not None:
                await self._send_terminal_result(msg, result)
            else:
                icon = "✅" if result.ok else "❌"
                await query.edit_message_text(f"{icon} Exit {result.returncode}")

    def register(self, application: Application[Any, Any, Any, Any, Any, Any]) -> None:
        """Attach all command handlers and the callback query handler."""
        commands = [
            ("pair", self.handle_pair),
            ("start", self.handle_start),
            ("status", self.handle_status),
            ("screenshot", self.handle_screenshot),
            ("record", self.handle_record),
            ("processes", self.handle_processes),
            ("lock", self.handle_lock),
            ("restart", self.handle_restart),
            ("shutdown", self.handle_shutdown),
            ("toggle_watch", self.handle_toggle_watch),
            ("ai", self.handle_ai),
            ("ai_mode", self.handle_ai_mode),
            ("cmd", self.handle_cmd),
            ("ps", self.handle_ps),
            ("cd", self.handle_cd),
        ]
        for name, cb in commands:
            application.add_handler(CommandHandler(name, cast(_TelegramCallback, cb)))
        application.add_handler(
            CallbackQueryHandler(cast(_TelegramCallback, self.handle_callback))
        )
        application.add_handler(
            MessageHandler(
                filters.TEXT & ~filters.COMMAND,
                cast(_TelegramCallback, self.handle_text),
            )
        )

    async def _handle_shell_command(self, shell: str, command: str, msg: Message) -> None:
        """Validate, optionally confirm, and execute a remote CMD/PowerShell command."""
        if not self._controller.is_terminal_enabled():
            await msg.reply_text("⛔ Uzak terminal ayarlardan devre dışı bırakılmış.")
            return
        if not command:
            cwd = await asyncio.to_thread(self._controller.get_terminal_cwd)
            await msg.reply_text(f"Kullanım: /{shell} <komut>\n📂 Dizin: {cwd}")
            return
        if self._controller.is_dangerous_terminal_command(command):
            token = self._controller.request_command_confirmation(shell, command)
            await msg.reply_text(
                f"⚠️ Tehlikeli {shell.upper()} komutu onayı:\n{command}",
                reply_markup=_build_cmd_confirm_keyboard(token),
            )
            return
        result = await asyncio.to_thread(self._controller.run_terminal_command, command, shell)
        await self._send_terminal_result(msg, result)

    async def _send_terminal_result(self, msg: Message, result: TerminalResult) -> None:
        """Send command output inline or as a UTF-8 text file if it exceeds 3500 chars."""
        icon = "✅" if result.ok else "❌"
        header = f"{icon} {result.shell.upper()} (exit {result.returncode})\n📂 {result.cwd}"
        if len(result.output) > 3500:
            doc = io.BytesIO(result.output.encode("utf-8"))
            await msg.reply_document(
                document=doc,
                filename=f"{result.shell}_output.txt",
                caption=header[:1024],
            )
            return

        escaped_header = html.escape(header)
        escaped_output = html.escape(result.output)
        html_text = f"{escaped_header}\n<pre>{escaped_output}</pre>"
        if len(html_text) <= 4096:
            try:
                await msg.reply_text(html_text, parse_mode=ParseMode.HTML)
                return
            except TelegramError:
                pass
        plain = f"{header}\n\n{result.output}"
        if len(plain) > 4096:
            plain = plain[:4093] + "..."
        await msg.reply_text(plain)

    async def _dispatch_action(self, action: str, msg: Message, target: str = "all") -> None:
        """Execute a shared command or dashboard action via AppController."""
        if action == "status":
            report = await asyncio.to_thread(self._controller.format_status_report)
            await _send_markdown(msg, report)
        elif action == "screenshot":
            await self._send_screenshot_to_message(msg)
        elif action == "record":
            await self._send_screen_recording(msg, 10)
        elif action == "processes":
            report = await asyncio.to_thread(self._controller.format_processes_report)
            await _send_markdown(msg, report)
        elif action == "toggle_watch":
            states = await asyncio.to_thread(self._controller.toggle_watch, target)
            await _send_markdown(msg, _format_watch_states(states))
        elif action == "lock":
            ok, detail = await asyncio.to_thread(self._controller.lock_pc)
            await msg.reply_text(f"{'🔒' if ok else '❌'} {detail}")
        elif action in {"restart", "shutdown"}:
            token = self._controller.request_power_confirmation(action)
            await _send_markdown(
                msg,
                f"⚠️ *Confirm PC {action}?*\nThis token expires in 60 seconds.",
                reply_markup=_build_power_confirm_keyboard(action, token),
            )

    async def _send_screenshot_to_message(self, msg: Message) -> None:
        """Capture desktop screenshot off the event loop and upload as photo."""
        try:
            image_bytes = await asyncio.to_thread(self._controller.capture_screenshot_bytes)
            await msg.reply_photo(photo=io.BytesIO(image_bytes), caption="📸 Current screen")
        except Exception as exc:
            logger.exception("Screenshot capture/send failed.")
            await msg.reply_text(f"❌ Failed to capture screenshot: {exc}")

    async def _send_screen_recording(self, msg: Message, duration_seconds: int = 10) -> None:
        """Record the desktop screen off the event loop and upload as MP4 or GIF."""
        dur = max(3, min(30, duration_seconds))
        await msg.reply_text(f"🎬 {dur} sn ekran kaydı alınıyor...")
        try:
            rec = await asyncio.to_thread(self._controller.record_screen_video, dur)
            caption = (
                f"🎬 {rec.duration_seconds:.1f} sn ekran kaydı "
                f"({rec.width}x{rec.height}, {rec.fps} FPS)"
            )
            stream = io.BytesIO(rec.data)
            if rec.mime_type == "image/gif":
                await msg.reply_animation(animation=stream, filename=rec.filename, caption=caption)
            else:
                await msg.reply_video(video=stream, filename=rec.filename, caption=caption)
        except Exception as exc:
            logger.exception("Screen recording capture/send failed.")
            await msg.reply_text(f"❌ Ekran kaydı alınamadı: {exc}")

    async def _run_ai_prompt(self, prompt: str, msg: Message) -> None:
        """Execute an AI agent turn and deliver text, media actions, and approvals."""
        response = await self._controller.run_ai_agent(prompt)
        tools_note = (
            f"\n\n🧰 _Kullanılan araçlar:_ `{', '.join(response.tools_used)}`"
            if response.tools_used
            else ""
        )
        header = f"🤖 *{response.mode.upper()}* (`{response.model}`)"
        body = f"{header}\n{response.text}{tools_note}"
        if len(body) > 4000:
            body = body[:3997] + "..."
        await _send_markdown(msg, body)

        for action in response.media_actions:
            if action == "screenshot":
                await self._send_screenshot_to_message(msg)
            elif action.startswith("record:"):
                raw_dur = action.split(":", 1)[1]
                try:
                    dur = int(raw_dur)
                except ValueError:
                    dur = 10
                await self._send_screen_recording(msg, dur)

        for approval in response.pending_approvals:
            await msg.reply_text(
                f"⚠️ AI tarafından istenen {approval.shell.upper()} komutu onayı:\n"
                f"{approval.command}",
                reply_markup=_build_cmd_confirm_keyboard(approval.token),
            )

    async def _handle_ai_callback(
        self,
        data: str,
        query: CallbackQuery,
        msg: Message,
    ) -> None:
        """Handle inline AI panel actions (mode switch, chat toggle, 9B server, skills)."""
        if data == "ai:panel":
            summary = await asyncio.to_thread(self._controller.get_ai_status_summary)
            kb = _build_ai_panel_keyboard(self._controller.config.ai.chat_mode)
            await _send_markdown(msg, summary, reply_markup=kb)
            return

        if data == "ai:skills":
            report = await asyncio.to_thread(self._controller.get_ai_skills_summary)
            await _send_markdown(msg, report)
            return

        prefix = ""
        if data.startswith("ai:mode:"):
            mode = data.removeprefix("ai:mode:")
            ok, detail = await asyncio.to_thread(self._controller.set_ai_mode, mode)
            prefix = f"{'✅' if ok else '❌'} {detail}\n\n"
        elif data == "ai:toggle_chat":
            new_state = await asyncio.to_thread(self._controller.toggle_ai_chat_mode)
            label = "AÇIK" if new_state else "KAPALI"
            prefix = f"💬 Doğal sohbet modu: *{label}*\n\n"
        elif data == "ai:local_start":
            await query.edit_message_text("⏳ Yerel 9B sunucusu başlatılıyor...")
            ok, detail = await asyncio.to_thread(self._controller.start_local_ai_server)
            prefix = f"{'🚀' if ok else '❌'} {detail}\n\n"
        elif data == "ai:local_stop":
            ok, detail = await asyncio.to_thread(self._controller.stop_local_ai_server)
            prefix = f"{'🛑' if ok else '❌'} {detail}\n\n"

        summary = await asyncio.to_thread(self._controller.get_ai_status_summary)
        kb = _build_ai_panel_keyboard(self._controller.config.ai.chat_mode)
        await _edit_markdown(query, f"{prefix}{summary}", reply_markup=kb)
