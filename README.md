# Potato Firebase Link Monitor

Telegram **userbot + admin bot** that watches your authorized chats, groups, and channels for `firebaseio.com` links, deduplicates them, stores them, and notifies you instantly.

Railway-ready. Inline-button admin panel. Session persistence via `TELETHON_SESSION`.

---

## What it does

1. Logs in with your Telegram **user** account (API ID + Hash + phone + OTP + 2FA).
2. Listens to **all** incoming messages in dialogs you can see.
3. Extracts unique `https://*.firebaseio.com` links.
4. Saves them with source chat, sender, time.
5. Instantly notifies the admin via the control bot.
6. Admin panel (inline buttons only after `/start`):
   - Status
   - Browse / search / open / copy / delete links
   - Export CSV
   - Manual add
   - Login flow if session missing

---

## Quick start (local)

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# edit .env — fill API_ID, API_HASH, BOT_TOKEN, ADMIN_ID
python main.py
```

Open your bot → `/start` → **Login / Session** → phone → OTP → 2FA if needed.

After successful login the bot prints a **session string**. Copy it into `.env` as:

```
TELETHON_SESSION=1BVtsOHwBu...
```

Restart. Monitoring resumes without re-login.

---

## Railway deploy

1. Create a new Railway project → **Empty project** → **GitHub repo** (or CLI upload).
2. Add variables (Railway → Variables):

| Variable | Required | Notes |
|----------|----------|-------|
| `API_ID` | yes | from https://my.telegram.org/apps |
| `API_HASH` | yes | same |
| `BOT_TOKEN` | yes | from @BotFather |
| `ADMIN_ID` | yes | your numeric user id (@userinfobot) |
| `TELETHON_SESSION` | recommended | string from local login |
| `LOG_LEVEL` | no | default `INFO` |

3. Railway detects the `Dockerfile` and builds.
4. No public domain needed — long polling only.
5. Attach a **volume** on `/app/data` if you want the SQLite DB to survive rebuilds (optional; session string is enough for auth).

---

## Generating session offline (recommended)

On any machine with the deps:

```python
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

api_id = 12345678
api_hash = "your_hash"

with TelegramClient(StringSession(), api_id, api_hash) as client:
    print(client.session.save())
```

Paste the printed string into Railway `TELETHON_SESSION`.

---

## Security notes

- Only `ADMIN_ID` can use the bot panel.
- Credentials live in environment variables only.
- SQLite is local under `/app/data` (mount a volume for persistence).
- Never commit `.env` or `*.session` files.
- Session string = full account access. Treat it like a password.

---

## File layout

```
telegram-firebase-monitor/
├── main.py              # entry
├── config.py
├── db.py                # aiosqlite link store
├── user_client.py       # Telethon monitor
├── bot_panel.py         # admin bot (inline UI)
├── requirements.txt
├── Dockerfile
├── .env.example
├── README.md
└── data/                # created at runtime
```

---

## Absolute potato

Built for Sam. Monitor hard, notify fast, zero slash-command noise after start.
