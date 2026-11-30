# Gamendar

A self-hosted team availability scheduler. Users log in and mark which days they're available for each weekly event. Admins manage users, create events, and configure notifications.

**Stack:** Python/Flask · SQLite · Docker · Single-page HTML frontend

---
## Warning
This is 99% **AI Generated/Vibe Coded**. I made this for use with my friends as a side project. Feel free to use if you would like but just wanted to be clear that AI was used for a majority of this project.
## Features

- **Weekly events** — admins create events with a date range; the newest event is shown front and centre, older ones are collapsible under "Previous events" (view-only)
- **Per-day availability** — each user selects Available / Unavailable / Maybe for each day via a dropdown
- **Optional notes** — users can attach a short note to any day (e.g. "After 8pm only")
- **My Schedule** — anyone can save the time they're regularly busy (work, classes, the gym, sleep) and apply it to a week in one tap; blocks are private, and every day stays editable afterwards
- **Optional times** — users can add a start/end time per day in "My week"; a range that ends before it starts is read as running past midnight (e.g. 9pm–1am)
- **Time overlay** — the "Everyone" view charts everyone's times for a chosen day as blocks and highlights the window that works for all of them
- **Live summary row** — shows how many active users are free each day, updates instantly
- **Roles** — Admin (full access) and User (mark own availability only)
- **JWT authentication** — sessions persist across browser refreshes; tokens are revoked on logout
- **Optional single sign-on** — behind Cloudflare Access, people are signed in with their Cloudflare login (matched by email); password sign-in still works
- **Discord integration** — webhook-based notifications for new events, daily summaries, and all-available alerts
- **Signal integration** — same notifications via signal-cli-rest-api; message templates fully editable from the admin panel
- **OS notifications** — anyone can turn on push notifications for a device from their account panel; they use the same message templates as Signal and work with no Signal set up at all
- **Late-change reports** — once the daily summary has gone out, anyone changing today's answer is reported to Signal with who they are and what they switched to, batched behind a configurable delay (default 5 minutes) so a flurry of edits is one message
- **Security** — bcrypt passwords, rate-limited login (10 attempts / 15 min), input validation, security headers, startup check for default SECRET_KEY
- **Add to home screen** — web app manifest and icons, so phones can install it and open it full screen like an app
- Fully self-hosted, no external services required beyond optional Discord/Signal

---

## Quick Start (any Docker host)

### 1. Clone the repo

```bash
git clone https://github.com/ryancallister/gamendar.git
cd gamendar
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env` and set a strong `SECRET_KEY`:

```bash
# Generate a secure key:
python3 -c "import secrets; print(secrets.token_hex(32))"
```

### 3. Start the app

```bash
docker compose up -d --build
```

The app will be available at **http://localhost:3005** (or whatever `APP_PORT` you set).

### 4. Default admin credentials

```
Username: admin
Password: admin123
```

**Change this immediately** after first login via Admin → Edit user, then deactivate or delete the default admin account.

---

## Unraid Setup

### Option A — Add Container with the template (recommended)

No plugins beyond Community Applications, and nothing to configure to get started.

1. Download [`templates/gamendar.xml`](templates/gamendar.xml)
2. Unraid UI → **Docker** tab → **Add Container** → **Template** → **Import**, and upload the file

   Or drop it straight onto the flash drive, where it appears under *User templates*:

   ```bash
   wget -O /boot/config/plugins/dockerMan/templates-user/my-Gamendar.xml \
     https://raw.githubusercontent.com/ryancallister/Gamendar/main/templates/gamendar.xml
   ```

3. Adjust the port and appdata path if you like, leave **SECRET_KEY blank**, and hit **Apply**

The blank key is deliberate — one is generated on first start and kept in the
appdata folder. Then open the WebUI and sign in with `admin` / `admin123`,
changing that password immediately.

### Option B — Docker Compose

1. Install the **Community Applications** plugin if not already installed
2. Install the **Compose Manager Plus** plugin from Community Applications
3. SSH into your Unraid server:

```bash
cd /mnt/user/appdata
git clone https://github.com/ryancallister/gamendar.git
cd gamendar
cp .env.example .env
nano .env   # APP_PORT, and SECRET_KEY only if you want to set one yourself
```

4. In the Unraid UI → **Compose Manager Plus** → point it at `/mnt/user/appdata/gamendar/docker-compose.yml` and start it.

### Option C — Manual Docker run

```bash
mkdir -p /mnt/user/appdata/gamendar/data

docker run -d \
  --name gamendar \
  --restart unless-stopped \
  -e DATABASE_PATH=/data/calendar.db \
  -p 3005:5000 \
  -v /mnt/user/appdata/gamendar/data:/data \
  ghcr.io/ryancallister/gamendar:latest
```

Add `-e SECRET_KEY=...` only if you want to supply the key yourself.

### Unraid tips

| Setting | Recommended value |
|---|---|
| `APP_PORT` | `3005` (or any unused port) |
| Data volume | `/mnt/user/appdata/gamendar/data` |
| Config path | `/mnt/user/appdata/gamendar` |

---

## Updating

```bash
cd /mnt/user/appdata/gamendar
git pull
docker compose up -d --build
```

The SQLite database in `./data/` is preserved across rebuilds.

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | *(auto-generated)* | JWT signing secret. Leave unset and a strong key is generated on first start and stored in the data volume. |
| `SECRET_KEY_FILE` | `<data dir>/secret_key` | Where the generated key is kept. Only needed to move it elsewhere. |
| `APP_PORT` | `3005` | Host port the app listens on |
| `FLASK_DEBUG` | `false` | Enable Flask debug mode (dev only) |
| `DATABASE_PATH` | `/data/calendar.db` | Path to SQLite database inside container |
| `CF_ACCESS_TEAM_DOMAIN` | *(unset)* | Optional. Cloudflare Zero Trust team domain, e.g. `yourteam.cloudflareaccess.com`. Normally set in Admin → Single Sign-On instead; if set here it overrides that. |
| `CF_ACCESS_AUD` | *(unset)* | Optional. The Access application's Application Audience (AUD) tag. Same as above. |

**About `SECRET_KEY`:** it signs login tokens, so changing it logs everyone out.
If you don't set one, the app generates 32 random bytes on first start and writes
them to `secret_key` (mode `0600`) next to the database, which means sessions
survive restarts and no two installs share a key. Set it explicitly only if you
want to manage the secret yourself — for example to share sessions across hosts,
or to keep it in a secrets manager. If a key can't be generated *and stored*, the
app exits with an explanatory error rather than silently using a throwaway key
that would log everyone out on every restart.

---

## Single sign-on with Cloudflare Access (optional)

If Gamendar is published through a Cloudflare Tunnel and protected by a
Cloudflare Access application, people can skip Gamendar's own login.

1. In Cloudflare Zero Trust, create a **Self-hosted** Access application (destination **Public DNS**) for Gamendar's hostname, with an Allow policy for your users.
2. Copy its **Application Audience (AUD) Tag**, and your **team domain** (Zero Trust → Settings).
3. Paste both into **Admin → Single Sign-On** and save. The section then shows whether your own visit was recognised.
   (Alternatively set the `CF_ACCESS_TEAM_DOMAIN` and `CF_ACCESS_AUD` environment variables; they take precedence and lock the admin fields.)
4. Make sure each user's email in **Admin → Edit user** is the email they log in to Cloudflare with.

How it works: Cloudflare adds a signed token (`Cf-Access-Jwt-Assertion`) to every
request it lets through. When the browser has no Gamendar session, it calls
`POST /api/auth/sso`; the server verifies that token's RS256 signature against
`https://<team domain>/cdn-cgi/access/certs`, checks its audience, issuer and expiry,
and issues a normal Gamendar session for the active user with the same email.
The plain `Cf-Access-Authenticated-User-Email` header is never trusted, since
anyone who can reach the container port directly could set it.

- Password sign-in keeps working, e.g. on the LAN address, which bypasses Cloudflare.
- Signing out of an SSO session also signs out of Cloudflare Access (`/cdn-cgi/access/logout`).
- If the Cloudflare session expires while the page is open, the page reloads so Cloudflare can show its login.

---

## My Schedule

Most people are busy at the same times every week, so **My Schedule** holds
those once instead of re-entering them for every event. Add a block — a label,
the days it applies to, and a time range — then open any event and press
**Apply my schedule** next to *Copy last week* and *All free*.

An end time before the start means the block runs past midnight, so a
`21:00–07:00` bedtime blocks the end of one day and the start of the next.

Applying works out what each day has left once the blocks are removed and fills
that in as your availability. Where a day has more than one free stretch it
offers the **latest** one, because a schedule is really a list of commitments
and what people mean is "I'm free once they're done" — picking the longest gap
would answer "00:00–07:00" for a weeknight whose small hours aren't explicitly
blocked. A day with nothing blocked is marked available with no times; a day
blocked end to end is marked unavailable.

Your blocked-out time also shows on the **Times** chart in the Everyone view,
hatched and labelled behind your availability bar, so you can see the gap your
free window sits in. Only your own blocks are drawn — nobody else's row shows
theirs.

That chart runs **06:00 to midnight**. Midnight to 6am is dead time for
arranging an evening, and letting a 1am finish stretch the scale squeezes the
hours anyone actually cares about, so it is cut. Anything outside is clipped to
the edge while its label keeps the real time, e.g. a block ending at 1am still
reads `8p–1a`.

It's a starting point rather than a lock: every day is still editable by hand
afterwards, and notes you've written are left alone.

Blocks are **private**. Labels are only ever returned to the person who wrote
them, and the group only sees the availability they produce.

## Notifications on your phone or desktop

Click your name in the top right → **Notify me on this device**. Allow the
browser prompt and that's it. The same messages that go to Signal arrive as OS
notifications, using the same editable templates, so a group only writes its
wording once.

Nothing needs configuring server-side: a signing key is generated on first use
and kept next to the database as `vapid_key.pem`.

**Opting in is per device, not per account.** A push subscription belongs to
one browser, so turn it on wherever you want to be told — phone and desktop are
separate switches. Installing Gamendar to your home screen first gives the best
results, especially on iOS, which only delivers push to an installed app.

**It needs an https address.** Browsers only allow push on a secure origin
(`localhost` excepted), so on a plain LAN address like `http://192.168.1.x:3005`
the toggle explains that instead of appearing. Put Gamendar behind a reverse
proxy or Cloudflare Tunnel and it works.

What arrives:

| | When |
|---|---|
| 📅 New event | an admin creates a weekly event |
| 📋 Daily summary | at the configured Signal summary time |
| 🎉 Everyone available | once all active users mark a day available |
| 🔄 Late changes | if late-change reports are on |

The Signal-only nudge DM is not sent as a push — it targets people by phone
number. To stop notifications, turn the switch off on that device, or revoke
the permission in your browser; an expired subscription is dropped
automatically the first time a send to it fails.

## Discord Integration

Set up in **Admin → Discord Integration**:

1. Create a webhook in your Discord channel: Channel Settings → Integrations → Webhooks → New Webhook → Copy URL
2. Paste the webhook URL, set a daily summary time, enable, save, and click **Send test**

**Automatic messages:**
- 📅 **New event** — posted when an admin creates an event
- 📋 **Daily summary** — posted at the configured time for any event active that day
- 🎉 **Everyone available** — posted once when all active users mark a day as available

**Manual re-sends** available from the event detail page (admin only) via the 🔔 Notify menu.

---

## Signal Integration

Requires a running [signal-cli-rest-api](https://github.com/bbernhard/signal-cli-rest-api) container (default port `8739`).

Set up in **Admin → Signal Integration**:

| Field | Value |
|---|---|
| Signal API URL | `http://YOUR-UNRAID-IP:8739` |
| Sender number | Phone number registered with signal-cli (e.g. `+12345678900`) |
| Recipient | Group ID from `GET /v1/groups/+12345678900`, starts with `group.` |

Signal adds two message types Discord doesn't have: the **nudge** (a DM to each
person who hasn't finished their week) and **late changes**.

### The times picture

When at least one person has given a time for the day, the daily summary
carries a picture of that day's **Times** chart — the same bars, overlap and
note as the panel in the app. With no times given it's words only. It's on by
default; turn it off with *Attach a picture of the day's Times chart* in
**Admin → Signal Integration**.

- It shows availability only. Each person's blocked-out time (Work, Bedtime…)
  stays private, so the bars the app draws on your own row are left out.
- It's drawn on the server with Pillow and the app's own fonts (bundled in
  `backend/assets/fonts`, SIL Open Font License), so there is nothing extra to
  install alongside the container.
- If signal-cli refuses the picture, the summary is resent without it and the
  log says why; a summary is never lost to its attachment.

Late changes answer the problem of a summary going stale: the group is told at
09:00 that four people are free tonight, someone drops out at 10:30, and nobody
finds out until they log in. With *Report late changes* enabled, that edit is
reported — who changed, from what to what, and the recomputed tally.

- It only fires for a day whose summary has already been sent, so editing next
  Friday is silent until Friday's summary goes out.
- Edits are batched behind *Wait before reporting* (default 5 minutes), measured
  from the first edit in the batch, so continuous edits can't hold it back.
- Someone who flips and flips back inside that window produces no message —
  only net changes are reported.

Same three automatic message types as Discord. Message templates are fully editable from the admin panel — each template supports placeholders (e.g. `{title}`, `{available_names}`, `{summary_date}`) and includes a live preview with sample data. Templates can be reset to defaults at any time.

---

## Icons

The interface uses no emoji. Every icon is an outline SVG drawn on one 24x24
grid with round caps, defined once in the `ICONS` table in
`frontend/index.html` and rendered in `currentColor` so it always matches the
text beside it. Static markup asks for one with `data-icon="name"`; anything
built in JavaScript calls `icon(name)`.

Animation is only ever used to mark something that just happened: the tick
draws itself on when you answer a day, the other two choices pop, a button
shows a spinning icon while its request is in flight, and the bell rings after
a test notification. All of it is dropped under
`prefers-reduced-motion: reduce`.

One exception, for a platform reason: a `<select>`'s `<option>` elements can
only hold text, so the availability dropdown in the Everyone grid keeps plain
`✓ ~ ✗ —` glyphs. The read-only pills next to it are icons.

Message templates for Signal, Discord and push still contain emoji. Those are
message content rather than interface styling, they are editable from the
admin panel, and an emoji reads well in a chat app.

## Project Structure

```
gamendar/
├── backend/
│   ├── routes/
│   │   ├── auth.py           # Login, logout, /me, change-password
│   │   ├── events.py         # CRUD for weekly events
│   │   ├── availability.py   # Per-day availability set/get
│   │   ├── admin.py          # User management
│   │   ├── discord.py        # Discord webhook settings & triggers
│   │   ├── signal.py         # Signal settings, templates & triggers
│   │   └── recurring.py      # Auto-created weekly events
│   ├── app.py                # Flask entry point, blueprints, security headers
│   ├── auth_utils.py         # JWT decorators, token blocklist, client IP
│   ├── access_sso.py         # Optional Cloudflare Access single sign-on
│   ├── database.py           # SQLite schema & init
│   ├── discord_service.py    # Discord message builders & send logic
│   ├── signal_service.py     # Signal message builders, templates & send logic
│   ├── times_image.py        # Draws the Times chart PNG for the Signal summary
│   ├── assets/fonts/         # DM Sans + DM Mono for that picture (OFL)
│   ├── scheduler_utils.py    # Shared "is it due yet / has it run today" helpers
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── index.html            # The single-page frontend — the only copy
│   ├── manifest.webmanifest  # Home screen / install metadata
│   └── *.png                 # App icons (generated from templates/icon.png)
├── data/                     # SQLite DB — gitignored, created at runtime
├── .github/workflows/
│   └── docker-build.yml      # Builds & pushes single image to ghcr.io on push to main
├── templates/
│   ├── gamendar.xml          # Unraid "Add Container" template
│   └── icon.png
├── .dockerignore
├── .env.example
├── docker-compose.yml
└── README.md
```

The Docker build context is the **repository root** (not `backend/`), because the
image assembles `backend/` plus `frontend/` into `/app`, where Flask
serves the page from `/app/static/index.html`. Running `backend/app.py` straight
from a checkout works too — it falls back to serving `frontend/index.html`
directly, so there is only ever one copy of the UI to edit.

---

## API Reference

All endpoints are under `/api/`. Protected routes require `Authorization: Bearer <token>`.

### Auth

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/auth/login` | — | Login, returns JWT token |
| `POST` | `/api/auth/sso` | Cloudflare Access | Exchange a verified Cloudflare Access login for a JWT token (when SSO is set up) |
| `POST` | `/api/auth/logout` | User | Revokes current token |
| `GET` | `/api/auth/me` | User | Current user info |
| `POST` | `/api/auth/change-password` | User | Change own password |

### Events

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/events/` | User | List all events (newest first) |
| `POST` | `/api/events/` | Admin | Create event |
| `GET` | `/api/events/:id` | User | Event detail + all availability |
| `PUT` | `/api/events/:id` | Admin | Update event |
| `DELETE` | `/api/events/:id` | Admin | Delete event |

### Availability

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/availability/event/:id/set` | User | Set status, note and optional time for one day |
| `POST` | `/api/availability/event/:id/bulk` | User | Set status for multiple days |
| `GET` | `/api/availability/event/:id` | User | Get all availability for event |
| `GET` | `/api/availability/my` | User | Current user's availability across all events |

`set` and `bulk` take optional `start_time` / `end_time` as `"HH:MM"`. Send both or
neither; send empty strings to clear. Every save overwrites `note`, `start_time` and
`end_time`, so clients must resend the values they want to keep.

### My Schedule

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/schedule/` | User | Your blocked-out time |
| `POST` | `/api/schedule/` | User | Add a block |
| `PUT` | `/api/schedule/:id` | User | Edit one of yours |
| `DELETE` | `/api/schedule/:id` | User | Remove one of yours |
| `GET` | `/api/schedule/preview/:event_id` | User | What applying would set, without setting it |
| `POST` | `/api/schedule/apply/:event_id` | User | Fill a week in from your schedule |

### Admin

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/admin/users` | Admin | List all users |
| `POST` | `/api/admin/users` | Admin | Create user |
| `PUT` | `/api/admin/users/:id` | Admin | Update email / role / status / password |
| `DELETE` | `/api/admin/users/:id` | Admin | Delete user |
| `GET` | `/api/admin/sso` | Admin | Single sign-on settings and whether this request was recognised |
| `POST` | `/api/admin/sso` | Admin | Save the Cloudflare Access team domain and AUD tag (both blank = off) |

### Discord

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/discord/settings` | Admin | Get Discord settings |
| `POST` | `/api/discord/settings` | Admin | Save Discord settings |
| `POST` | `/api/discord/test` | Admin | Send test message |
| `POST` | `/api/discord/send/announcement/:id` | Admin | Re-send event announcement |
| `POST` | `/api/discord/send/summary/:id` | Admin | Send today's summary |
| `GET` | `/api/discord/log` | Admin | Last 50 sent messages |

### Signal

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/signal/settings` | Admin | Get Signal settings |
| `POST` | `/api/signal/settings` | Admin | Save Signal settings |
| `POST` | `/api/signal/test` | Admin | Send test message |
| `GET` | `/api/signal/templates` | Admin | Get all message templates |
| `POST` | `/api/signal/templates` | Admin | Save one or more templates |
| `POST` | `/api/signal/templates/:key/reset` | Admin | Reset template to default |
| `POST` | `/api/signal/templates/preview` | Admin | Preview a template with sample data |
| `POST` | `/api/signal/send/announcement/:id` | Admin | Re-send event announcement |
| `POST` | `/api/signal/send/summary/:id` | Admin | Send today's summary |
| `GET` | `/api/signal/log` | Admin | Last 50 sent messages |

---

## GitHub Actions (CI/CD)

Pushing to `main` automatically builds and pushes a single Docker image to GitHub Container Registry. Images are tagged `latest` and by commit SHA.

To use the pre-built image instead of building locally, update `docker-compose.yml`:

```yaml
services:
  gamendar:
    image: ghcr.io/ryancallister/gamendar:latest
```

---

## License

MIT
