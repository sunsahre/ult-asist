"""Authorization decorator/middleware restricting Telegram access to one chat ID."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any, Concatenate, ParamSpec, TypeVar

from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")


def is_authorized_update(update: Update, authorized_chat_id: int) -> bool:
    """Return True iff the incoming Telegram update belongs to authorized_chat_id."""
    if authorized_chat_id == 0:
        return False
    chat = update.effective_chat
    return chat is not None and chat.id == authorized_chat_id


def authorized_only(
    authorized_chat_id: int | Callable[[Any], int],
) -> Callable[
    [Callable[Concatenate[Any, Update, ContextTypes.DEFAULT_TYPE, P], Awaitable[R | None]]],
    Callable[Concatenate[Any, Update, ContextTypes.DEFAULT_TYPE, P], Awaitable[R | None]],
]:
    """Method decorator ensuring ONLY authorized_chat_id can invoke a Telegram handler.

    Works on bound handler methods ``(self, update, context, *args, **kwargs)``.
    Pass either an ``int`` chat ID or a callable ``lambda self: self.authorized_chat_id``.
    Unauthorized updates are silently ignored and logged without leaking sensitive data.
    """

    def decorator(
        func: Callable[Concatenate[Any, Update, ContextTypes.DEFAULT_TYPE, P], Awaitable[R | None]],
    ) -> Callable[Concatenate[Any, Update, ContextTypes.DEFAULT_TYPE, P], Awaitable[R | None]]:
        @wraps(func)
        async def wrapper(
            self: Any,
            update: Update,
            context: ContextTypes.DEFAULT_TYPE,
            *args: P.args,
            **kwargs: P.kwargs,
        ) -> R | None:
            expected_id = (
                authorized_chat_id(self) if callable(authorized_chat_id) else authorized_chat_id
            )
            if not is_authorized_update(update, expected_id):
                chat_id = update.effective_chat.id if update.effective_chat else "unknown"
                user_id = update.effective_user.id if update.effective_user else "unknown"
                logger.warning(
                    "Ignored unauthorized Telegram access (chat_id=%s, user_id=%s).",
                    chat_id,
                    user_id,
                )
                return None
            return await func(self, update, context, *args, **kwargs)

        return wrapper

    return decorator
