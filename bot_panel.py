"""
bot_panel.py — Admin-only Telegram bot control panel (inline buttons)
"""
from __future__ import annotations

import csv
import io
import logging
from typing import TYPE_CHECKING

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

if TYPE_CHECKING:
    from db import LinkStore
    from user_client import UserMonitor

logger = logging.getLogger("bot_panel")


def _admin_only(func):
    async def wrapper(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not user or user.id != self.admin_id:
            if update.callback_query:
                await update.callback_query.answer("Unauthorized", show_alert=True)
            elif update.message:
                await update.message.reply_text("Unauthorized.")
            return
        return await func(self, update, context)
    return wrapper


class AdminPanel:
    def __init__(
        self,
        bot_token: str,
        admin_id: int,
        store: "LinkStore",
        monitor: "UserMonitor",
    ):
        self.bot_token = bot_token
        self.admin_id = admin_id
        self.store = store
        self.monitor = monitor
        self.app: Application | None = None
        self._login_awaiting: str | None = None  # phone | code | 2fa

    def build(self) -> Application:
        self.app = (
            Application.builder()
            .token(self.bot_token)
            .concurrent_updates(True)
            .build()
        )
        self.app.add_handler(CommandHandler("start", self.cmd_start))
        self.app.add_handler(CallbackQueryHandler(self.on_callback))
        self.app.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text)
        )
        return self.app

    # ---------- Keyboards ----------

    def main_kb(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("📡 Status", callback_data="status"),
                    InlineKeyboardButton("🔗 Links", callback_data="links:0"),
                ],
                [
                    InlineKeyboardButton("🔍 Search", callback_data="search"),
                    InlineKeyboardButton("📤 Export CSV", callback_data="export"),
                ],
                [
                    InlineKeyboardButton("🔐 Login / Session", callback_data="login_menu"),
                    InlineKeyboardButton("➕ Add link", callback_data="add_link"),
                ],
                [InlineKeyboardButton("🗑 Purge all", callback_data="purge_confirm")],
            ]
        )

    def links_kb(self, page: int, total: int, page_size: int = 8) -> InlineKeyboardMarkup:
        rows = []
        max_page = max(0, (total - 1) // page_size)
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"links:{page-1}"))
        nav.append(InlineKeyboardButton(f"{page+1}/{max_page+1}", callback_data="noop"))
        if page < max_page:
            nav.append(InlineKeyboardButton("Next ▶", callback_data=f"links:{page+1}"))
        if nav:
            rows.append(nav)
        rows.append([InlineKeyboardButton("🏠 Home", callback_data="home")])
        return InlineKeyboardMarkup(rows)

    def link_detail_kb(self, link_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("📋 Copy URL", callback_data=f"copy:{link_id}"),
                    InlineKeyboardButton("✅ Mark seen", callback_data=f"status:{link_id}:seen"),
                ],
                [
                    InlineKeyboardButton("🗑 Delete", callback_data=f"del:{link_id}"),
                    InlineKeyboardButton("◀ Back", callback_data="links:0"),
                ],
            ]
        )

    # ---------- Handlers ----------

    @_admin_only
    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(
            "🥔 *Potato Firebase Monitor*\n\n"
            "Admin panel ready. Monitoring starts only after user session is authorized.\n"
            "Use the buttons below — no slash commands needed after this.",
            parse_mode="Markdown",
            reply_markup=self.main_kb(),
        )

    @_admin_only
    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        data = q.data or ""

        if data == "noop":
            return
        if data == "home":
            await q.edit_message_text(
                "🏠 Admin home", reply_markup=self.main_kb()
            )
            return
        if data == "status":
            await self._show_status(q)
            return
        if data.startswith("links:"):
            page = int(data.split(":")[1])
            await self._show_links(q, page)
            return
        if data.startswith("view:"):
            link_id = int(data.split(":")[1])
            await self._show_link(q, link_id)
            return
        if data.startswith("copy:"):
            link_id = int(data.split(":")[1])
            row = await self.store.get(link_id)
            if row:
                await q.message.reply_text(f"`{row['url']}`", parse_mode="Markdown")
            return
        if data.startswith("del:"):
            link_id = int(data.split(":")[1])
            ok = await self.store.delete(link_id)
            await q.edit_message_text(
                "Deleted." if ok else "Not found.",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("◀ Links", callback_data="links:0")]]
                ),
            )
            return
        if data.startswith("status:"):
            _, lid, st = data.split(":")
            await self.store.set_status(int(lid), st)
            await q.answer(f"Marked {st}")
            await self._show_link(q, int(lid))
            return
        if data == "export":
            await self._export(q)
            return
        if data == "search":
            self._login_awaiting = None
            context.user_data["await"] = "search"
            await q.edit_message_text(
                "Send a search term (url / chat / sender):",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Cancel", callback_data="home")]]
                ),
            )
            return
        if data == "add_link":
            context.user_data["await"] = "add_link"
            await q.edit_message_text(
                "Paste a firebaseio.com URL to add manually:",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Cancel", callback_data="home")]]
                ),
            )
            return
        if data == "login_menu":
            await self._login_menu(q)
            return
        if data == "login_start":
            context.user_data["await"] = "phone"
            await q.edit_message_text(
                "Send your phone number in international format (e.g. +9198xxxxxxx):",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Cancel", callback_data="home")]]
                ),
            )
            return
        if data == "purge_confirm":
            await q.edit_message_text(
                "⚠ Delete ALL stored links?",
                reply_markup=InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton("Yes, purge", callback_data="purge_yes"),
                            InlineKeyboardButton("No", callback_data="home"),
                        ]
                    ]
                ),
            )
            return
        if data == "purge_yes":
            rows = await self.store.export_all()
            ids = [r["id"] for r in rows]
            n = await self.store.bulk_delete(ids)
            await q.edit_message_text(
                f"Purged {n} links.",
                reply_markup=self.main_kb(),
            )
            return

    @_admin_only
    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        text = (update.message.text or "").strip()
        awaiting = context.user_data.get("await")

        if awaiting == "phone":
            context.user_data["await"] = None
            msg = await self.monitor.begin_login(text)
            if "OTP sent" in msg:
                context.user_data["await"] = "code"
            await update.message.reply_text(msg, reply_markup=self.main_kb())
            return

        if awaiting == "code":
            msg = await self.monitor.submit_code(text)
            if "2FA" in msg:
                context.user_data["await"] = "2fa"
            else:
                context.user_data["await"] = None
            await update.message.reply_text(msg, parse_mode="Markdown", reply_markup=self.main_kb())
            return

        if awaiting == "2fa":
            context.user_data["await"] = None
            msg = await self.monitor.submit_2fa(text)
            await update.message.reply_text(msg, parse_mode="Markdown", reply_markup=self.main_kb())
            return

        if awaiting == "search":
            context.user_data["await"] = None
            rows = await self.store.list_links(limit=20, search=text)
            if not rows:
                await update.message.reply_text("No matches.", reply_markup=self.main_kb())
                return
            lines = [f"🔍 Results for `{text}`:\n"]
            for r in rows:
                lines.append(f"• `{r['url']}`\n  _{r.get('source_chat') or '—'} · {r['detected_at'][:19]}_\n")
            await update.message.reply_text(
                "\n".join(lines)[:4000],
                parse_mode="Markdown",
                reply_markup=self.main_kb(),
            )
            return

        if awaiting == "add_link":
            context.user_data["await"] = None
            if "firebaseio.com" not in text.lower():
                await update.message.reply_text("Not a firebaseio.com link.", reply_markup=self.main_kb())
                return
            row = await self.store.add_link(text, source_chat="manual", sender="admin")
            if row:
                await update.message.reply_text(f"Added:\n`{row['url']}`", parse_mode="Markdown", reply_markup=self.main_kb())
            else:
                await update.message.reply_text("Duplicate — already stored.", reply_markup=self.main_kb())
            return

        # default: show menu
        await update.message.reply_text("Use the panel:", reply_markup=self.main_kb())

    # ---------- Views ----------

    async def _show_status(self, q):
        total = await self.store.count()
        authorized = bool(self.monitor.client and self.monitor._running)
        text = (
            f"📡 *Status*\n\n"
            f"User session: {'✅ authorized & monitoring' if authorized else '❌ not logged in'}\n"
            f"Links stored: *{total}*\n"
            f"Admin ID: `{self.admin_id}`"
        )
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=self.main_kb())

    async def _show_links(self, q, page: int, page_size: int = 8):
        total = await self.store.count()
        rows = await self.store.list_links(limit=page_size, offset=page * page_size)
        if not rows:
            await q.edit_message_text("No links yet.", reply_markup=self.main_kb())
            return
        lines = [f"🔗 *Links* ({total} total)\n"]
        buttons = []
        for r in rows:
            short = r["url"][:48] + ("…" if len(r["url"]) > 48 else "")
            lines.append(
                f"`#{r['id']}` {short}\n"
                f"  _{r.get('source_chat') or '—'} · {r['detected_at'][:16]}_\n"
            )
            buttons.append(
                [InlineKeyboardButton(f"#{r['id']} open", callback_data=f"view:{r['id']}")]
            )
        kb = InlineKeyboardMarkup(
            buttons + self.links_kb(page, total, page_size).inline_keyboard
        )
        await q.edit_message_text("\n".join(lines)[:4000], parse_mode="Markdown", reply_markup=kb)

    async def _show_link(self, q, link_id: int):
        r = await self.store.get(link_id)
        if not r:
            await q.edit_message_text("Not found.", reply_markup=self.main_kb())
            return
        text = (
            f"🔗 *Link #{r['id']}*\n\n"
            f"`{r['url']}`\n\n"
            f"Chat: `{r.get('source_chat') or '—'}` (`{r.get('source_chat_id')}`)\n"
            f"Sender: `{r.get('sender') or '—'}` (`{r.get('sender_id')}`)\n"
            f"Msg ID: `{r.get('message_id')}`\n"
            f"Detected: `{r['detected_at']}`\n"
            f"Status: `{r['status']}`"
        )
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=self.link_detail_kb(link_id))

    async def _export(self, q):
        rows = await self.store.export_all()
        if not rows:
            await q.answer("Nothing to export", show_alert=True)
            return
        buf = io.StringIO()
        w = csv.DictWriter(
            buf,
            fieldnames=[
                "id", "url", "source_chat", "source_chat_id",
                "sender", "sender_id", "message_id", "detected_at", "status",
            ],
        )
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in w.fieldnames})
        buf.seek(0)
        await q.message.reply_document(
            document=InputFile(io.BytesIO(buf.getvalue().encode()), filename="firebase_links.csv"),
            caption=f"Export · {len(rows)} links",
        )
        await q.answer("CSV sent")

    async def _login_menu(self, q):
        authorized = bool(self.monitor.client and self.monitor._running)
        text = (
            "🔐 *Session*\n\n"
            + ("Currently authorized and monitoring." if authorized else "Not logged in.")
            + "\n\nLogin flow uses your API ID/Hash from env. Phone → OTP → 2FA if needed."
        )
        kb = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("Start login", callback_data="login_start")],
                [InlineKeyboardButton("🏠 Home", callback_data="home")],
            ]
        )
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=kb)

    # ---------- Notify admin of new link ----------

    async def notify_new_link(self, row: dict) -> None:
        if not self.app:
            return
        text = (
            f"🚨 *New Firebase link*\n\n"
            f"`{row['url']}`\n\n"
            f"Chat: `{row.get('source_chat') or '—'}`\n"
            f"Sender: `{row.get('sender') or '—'}`\n"
            f"Time: `{row['detected_at']}`"
        )
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("Open", callback_data=f"view:{row['id']}"),
                    InlineKeyboardButton("Copy", callback_data=f"copy:{row['id']}"),
                ]
            ]
        )
        try:
            await self.app.bot.send_message(
                self.admin_id, text, parse_mode="Markdown", reply_markup=kb
            )
        except Exception:
            logger.exception("failed to notify admin")
