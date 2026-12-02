"""
user_client.py — Telethon userbot that watches chats for firebaseio.com links
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Callable, Awaitable, Any

from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.errors import (
    SessionPasswordNeededError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    FloodWaitError,
)

from config import Settings, SESSION_FILE

logger = logging.getLogger("user_client")

# Matches https://xxx.firebaseio.com and variants (with path, query, etc.)
FIREBASE_RE = re.compile(
    r"https?://[a-zA-Z0-9][a-zA-Z0-9\-]*\.firebaseio\.com(?:/[^\s]*)?",
    re.IGNORECASE,
)


class UserMonitor:
    def __init__(
        self,
        settings: Settings,
        on_new_link: Callable[[dict], Awaitable[Any]],
    ):
        self.settings = settings
        self.on_new_link = on_new_link
        self.client: TelegramClient | None = None
        self._running = False
        self._login_state: dict[str, Any] = {}

    def _build_client(self, session: str | StringSession | None = None) -> TelegramClient:
        if session is None:
            if self.settings.telethon_session:
                session = StringSession(self.settings.telethon_session)
            else:
                session = str(SESSION_FILE)
        return TelegramClient(
            session,
            self.settings.api_id,
            self.settings.api_hash,
            device_model="PotatoFirebaseMonitor",
            system_version="Railway",
            app_version="2.0",
        )

    async def start_with_existing_session(self) -> bool:
        """Try start with env string session or file session. Returns True if authorized."""
        self.client = self._build_client()
        await self.client.connect()
        if await self.client.is_user_authorized():
            me = await self.client.get_me()
            logger.info("Authorized as %s (id=%s)", me.username or me.first_name, me.id)
            self._register_handlers()
            self._running = True
            return True
        await self.client.disconnect()
        self.client = None
        return False

    # ---------- Interactive login helpers (called from bot panel) ----------

    async def begin_login(self, phone: str) -> str:
        """Send code. Returns status message."""
        phone = phone.strip()
        if not phone.startswith("+"):
            phone = "+" + phone
        self.client = self._build_client(StringSession())
        await self.client.connect()
        try:
            result = await self.client.send_code_request(phone)
            self._login_state = {
                "phone": phone,
                "phone_code_hash": result.phone_code_hash,
                "stage": "code",
            }
            return "OTP sent. Reply with the code you received."
        except PhoneNumberInvalidError:
            await self.client.disconnect()
            self.client = None
            return "Invalid phone number."
        except FloodWaitError as e:
            await self.client.disconnect()
            self.client = None
            return f"Flood wait: try again in {e.seconds}s."
        except Exception as e:
            await self.client.disconnect()
            self.client = None
            logger.exception("send_code failed")
            return f"Error: {e}"

    async def submit_code(self, code: str) -> str:
        if not self.client or self._login_state.get("stage") != "code":
            return "No active login. Start over with phone."
        code = code.strip().replace(" ", "")
        try:
            await self.client.sign_in(
                self._login_state["phone"],
                code,
                phone_code_hash=self._login_state["phone_code_hash"],
            )
        except SessionPasswordNeededError:
            self._login_state["stage"] = "2fa"
            return "2FA password required. Send your cloud password."
        except PhoneCodeInvalidError:
            return "Invalid OTP. Try again."
        except Exception as e:
            logger.exception("sign_in code failed")
            return f"Error: {e}"

        return await self._finalize_login()

    async def submit_2fa(self, password: str) -> str:
        if not self.client or self._login_state.get("stage") != "2fa":
            return "No active 2FA stage. Start over."
        try:
            await self.client.sign_in(password=password.strip())
        except Exception as e:
            logger.exception("2FA failed")
            return f"2FA failed: {e}"
        return await self._finalize_login()

    async def _finalize_login(self) -> str:
        me = await self.client.get_me()
        # Export string session so it survives Railway restarts
        string = self.client.session.save()
        logger.info("Login OK as %s — session string generated", me.id)
        self._login_state = {"stage": "done", "session_string": string}
        self._register_handlers()
        self._running = True
        return (
            f"✅ Logged in as {me.first_name} (@{me.username or '—'}) id={me.id}\n\n"
            f"Save this session string as TELETHON_SESSION env var for persistence:\n\n"
            f"`{string}`\n\n"
            "Monitoring is now active."
        )

    def get_session_string(self) -> str | None:
        return self._login_state.get("session_string")

    # ---------- Handlers ----------

    def _register_handlers(self) -> None:
        assert self.client is not None

        @self.client.on(events.NewMessage(incoming=True))
        async def on_message(event: events.NewMessage.Event):
            if not self._running:
                return
            try:
                text = event.message.message or ""
                if not text:
                    return
                matches = FIREBASE_RE.findall(text)
                if not matches:
                    return

                chat = await event.get_chat()
                sender = await event.get_sender()
                chat_title = getattr(chat, "title", None) or getattr(chat, "username", None) or str(event.chat_id)
                sender_name = None
                if sender:
                    sender_name = getattr(sender, "username", None) or getattr(sender, "first_name", None) or str(event.sender_id)

                for url in matches:
                    # normalize trailing punctuation often stuck to links
                    url = url.rstrip(".,);]>\"'")
                    payload = {
                        "url": url,
                        "source_chat": chat_title,
                        "source_chat_id": event.chat_id,
                        "sender": sender_name,
                        "sender_id": event.sender_id,
                        "message_id": event.message.id,
                    }
                    await self.on_new_link(payload)
            except Exception:
                logger.exception("handler error on message")

        logger.info("Message handlers registered — watching all dialogs")

    async def run_until_disconnected(self) -> None:
        if not self.client:
            raise RuntimeError("Client not started")
        logger.info("User client running")
        await self.client.run_until_disconnected()

    async def disconnect(self) -> None:
        self._running = False
        if self.client:
            await self.client.disconnect()
            self.client = None
