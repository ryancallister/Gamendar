import base64
import urllib.request
import urllib.error
import json
from datetime import datetime


def get_setting(db, key, default=None):
    row = db.execute('SELECT value FROM settings WHERE key = ?', (key,)).fetchone()
    return row['value'] if row else default


def log_signal(db, message_type, success, event_id=None, date_str=None, error=None):
    db.execute(
        'INSERT INTO signal_log (event_id, message_type, date, success, error) VALUES (?, ?, ?, ?, ?)',
        (event_id, message_type, date_str, 1 if success else 0, error)
    )
    db.commit()


def send_signal_message(api_url, sender, recipient, message, attachments=None):
    """POST to signal-cli-rest-api /v2/send. Returns (success, error_msg).

    attachments: optional [(filename, mime_type, bytes)], sent as the API's
    `base64_attachments` data URIs, which carry the filename through.
    """
    url = f'{api_url.rstrip("/")}/v2/send'
    payload = {
        'message': message,
        'number': sender,
        'recipients': [recipient]
    }
    if attachments:
        payload['base64_attachments'] = [
            f'data:{mime};filename={name};base64,{base64.b64encode(data).decode("ascii")}'
            for name, mime, data in attachments
        ]
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            'Content-Type': 'application/json',
            'User-Agent': 'Gamendar/1.0'
        },
        method='POST'
    )
    try:
        # An image takes longer to upload and for signal-cli to hand on
        with urllib.request.urlopen(req, timeout=30 if attachments else 10) as resp:
            return True, None
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', errors='replace')
        return False, f'HTTP {e.code}: {body[:200]}'
    except Exception as e:
        return False, str(e)


def signal_configured(db):
    api_url = get_setting(db, 'signal_api_url')
    sender = get_setting(db, 'signal_sender')
    recipient = get_setting(db, 'signal_recipient')
    enabled = get_setting(db, 'signal_enabled', 'false')
    return bool(api_url and sender and recipient and enabled == 'true')


# ── Default templates (used if no custom template is set) ────────
DEFAULT_TEMPLATE_EVENT_CREATED = (
    "📅 New event: {title}\n"
    "Week: {week_start} – {week_end}\n"
    "{description}"
    "Log in to Gamendar and mark your availability."
)

DEFAULT_TEMPLATE_DAILY_SUMMARY = (
    "📋 Daily summary — {summary_date}\n"
    "{title} · {available_count}/{total_count} available\n"
    "\n"
    "✅ Available ({available_count}): {available_names}\n"
    "❌ Unavailable ({unavailable_count}): {unavailable_names}\n"
    "🤔 Maybe ({maybe_count}): {maybe_names}\n"
    "{no_response_line}"
)

DEFAULT_TEMPLATE_ALL_AVAILABLE = (
    "🎉 Everyone is available on {summary_date}!\n"
    "{title} · All {total_count} members are free.\n"
    "Who: {available_names}"
)

DEFAULT_TEMPLATE_CHANGES = (
    "🔄 Plans changed — {summary_date}\n"
    "{title} · now {available_count}/{total_count} available\n"
    "\n"
    "{changes}"
)

DEFAULT_TEMPLATE_NUDGE = (
    "👋 Hey {username}!\n"
    "You haven't filled out your availability for {title} ({week_start} – {week_end}) yet.\n"
    "Hop into Gamendar and mark your days when you get a chance."
)

TEMPLATE_DEFAULTS = {
    'signal_template_event_created': DEFAULT_TEMPLATE_EVENT_CREATED,
    'signal_template_daily_summary': DEFAULT_TEMPLATE_DAILY_SUMMARY,
    'signal_template_all_available': DEFAULT_TEMPLATE_ALL_AVAILABLE,
    'signal_template_nudge':         DEFAULT_TEMPLATE_NUDGE,
    'signal_template_changes':       DEFAULT_TEMPLATE_CHANGES,
}

TEMPLATE_PLACEHOLDERS = {
    'signal_template_event_created': ['title', 'description', 'week_start', 'week_end'],
    'signal_template_daily_summary': ['title', 'summary_date', 'available_count', 'unavailable_count',
                                       'maybe_count', 'no_response_count', 'total_count',
                                       'available_names', 'unavailable_names', 'maybe_names',
                                       'no_response_names', 'no_response_line'],
    'signal_template_all_available': ['title', 'summary_date', 'total_count', 'available_names'],
    'signal_template_nudge':         ['username', 'title', 'week_start', 'week_end', 'days_missing'],
    'signal_template_changes':       ['title', 'summary_date', 'changes', 'change_count',
                                      'available_count', 'unavailable_count', 'maybe_count',
                                      'no_response_count', 'total_count'],
}


def render_template(template, **kwargs):
    # Safely format a template string, leaving unknown placeholders untouched.
    class SafeDict(dict):
        def __missing__(self, key):
            return '{' + key + '}'
    try:
        return template.format_map(SafeDict(**kwargs))
    except Exception:
        return template


# ── Message builders (plain text for Signal) ──────────────────────

def build_event_announcement(event, db=None):
    start = fmt_date(event['week_start'])
    end = fmt_date(event['week_end'])
    desc = event.get('description') or ''

    template = None
    if db is not None:
        template = get_setting(db, 'signal_template_event_created')
    if not template:
        template = DEFAULT_TEMPLATE_EVENT_CREATED

    return render_template(
        template,
        title=event['title'],
        description=(desc + '\n') if desc else '',
        week_start=start,
        week_end=end,
    )


def build_daily_summary(event, availability_rows, users, summary_date, db=None):
    available   = [r for r in availability_rows if r['date'] == summary_date and r['status'] == 'available']
    unavailable = [r for r in availability_rows if r['date'] == summary_date and r['status'] == 'unavailable']
    maybe       = [r for r in availability_rows if r['date'] == summary_date and r['status'] == 'maybe']
    responded_ids = {r['user_id'] for r in availability_rows if r['date'] == summary_date}
    no_response = [u for u in users if u['id'] not in responded_ids]

    def names(items, key='username'):
        return ', '.join(r[key] for r in items) or '—'

    total = len(users)
    avail_count = len(available)

    no_response_line = f"⏳ No response ({len(no_response)}): {names(no_response)}" if no_response else ''

    template = None
    if db is not None:
        template = get_setting(db, 'signal_template_daily_summary')
    if not template:
        template = DEFAULT_TEMPLATE_DAILY_SUMMARY

    return render_template(
        template,
        title=event['title'],
        summary_date=fmt_date(summary_date),
        available_count=avail_count,
        unavailable_count=len(unavailable),
        maybe_count=len(maybe),
        no_response_count=len(no_response),
        total_count=total,
        available_names=names(available),
        unavailable_names=names(unavailable),
        maybe_names=names(maybe),
        no_response_names=names(no_response),
        no_response_line=no_response_line,
    )


def build_all_available(event, users, summary_date, db=None):
    names = ', '.join(u['username'] for u in users)

    template = None
    if db is not None:
        template = get_setting(db, 'signal_template_all_available')
    if not template:
        template = DEFAULT_TEMPLATE_ALL_AVAILABLE

    return render_template(
        template,
        title=event['title'],
        summary_date=fmt_date(summary_date),
        total_count=len(users),
        available_names=names,
    )


# ── Trigger functions ─────────────────────────────────────────────

def build_nudge(event, username, days_missing, db=None):
    template = None
    if db is not None:
        template = get_setting(db, 'signal_template_nudge')
    if not template:
        template = DEFAULT_TEMPLATE_NUDGE

    return render_template(
        template,
        username=username,
        title=event['title'],
        week_start=fmt_date(event['week_start']),
        week_end=fmt_date(event['week_end']),
        days_missing=days_missing,
    )


def _incomplete_users(db, event_id, event):
    """Return active users with a signal_number who haven't set all 7 days."""
    users = db.execute(
        'SELECT * FROM users WHERE is_active = 1 AND signal_number IS NOT NULL '
        "AND TRIM(signal_number) != '' ORDER BY username"
    ).fetchall()
    result = []
    for u in users:
        count = db.execute(
            'SELECT COUNT(*) FROM availability WHERE event_id = ? AND user_id = ? '
            "AND status IN ('available','unavailable','maybe')",
            (event_id, u['id'])
        ).fetchone()[0]
        if count < 7:
            result.append((u, 7 - count))
    return result


def notify_nudge(db, event_id, only_user_id=None):
    """DM each active user who hasn't completed their availability. Returns (sent, errors)."""
    if not signal_configured(db):
        return 0, ['Signal not configured or disabled']

    event = db.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
    if not event:
        return 0, ['Event not found']

    api_url = get_setting(db, 'signal_api_url')
    sender  = get_setting(db, 'signal_sender')

    targets = _incomplete_users(db, event_id, event)
    if only_user_id is not None:
        targets = [t for t in targets if t[0]['id'] == only_user_id]

    sent, errors = 0, []
    for user, days_missing in targets:
        message = build_nudge(dict(event), user['username'], days_missing, db=db)
        success, error = send_signal_message(api_url, sender, user['signal_number'], message)
        log_signal(db, 'nudge', success, event_id=event_id, error=error)
        if success:
            sent += 1
        else:
            errors.append(f"{user['username']}: {error}")
    return sent, errors


def auto_nudge_if_due(db, event_id):
    """Fire a nudge once, 1 day after the event was created."""
    if not signal_configured(db):
        return
    if get_setting(db, 'signal_nudge_enabled', 'false') != 'true':
        return

    event = db.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
    if not event:
        return

    # Only after 24h have passed since creation
    due = db.execute(
        "SELECT 1 FROM events WHERE id = ? AND created_at <= datetime('now', '-1 day')",
        (event_id,)
    ).fetchone()
    if not due:
        return

    # Only once per event
    already = db.execute(
        "SELECT id FROM signal_log WHERE event_id = ? AND message_type = 'nudge' AND success = 1",
        (event_id,)
    ).fetchone()
    if already:
        return

    notify_nudge(db, event_id)


def notify_event_created(db, event):
    if not signal_configured(db):
        return
    # Dedup: don't send if already sent for this event in the last 60 seconds
    recent = db.execute(
        "SELECT id FROM signal_log WHERE event_id = ? AND message_type = 'event_created' "
        "AND success = 1 AND sent_at > datetime('now', '-60 seconds')",
        (event['id'],)
    ).fetchone()
    if recent:
        return
    try:
        api_url   = get_setting(db, 'signal_api_url')
        sender    = get_setting(db, 'signal_sender')
        recipient = get_setting(db, 'signal_recipient')
        message   = build_event_announcement(event, db=db)
        success, error = send_signal_message(api_url, sender, recipient, message)
        log_signal(db, 'event_created', success, event_id=event['id'], error=error)
    except Exception as e:
        print(f'Signal notify_event_created error: {e}')
        try:
            log_signal(db, 'event_created', False, event_id=event.get('id'), error=str(e))
        except Exception:
            pass


def notify_daily_summary(db, event_id, summary_date):
    if not signal_configured(db):
        return False, 'Signal not configured or disabled'
    event = db.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
    if not event:
        return False, 'Event not found'
    users = db.execute('SELECT * FROM users WHERE is_active = 1 ORDER BY username').fetchall()
    active_ids = tuple(u['id'] for u in users)
    if not active_ids:
        return False, 'No active users'
    placeholders = ','.join('?' * len(active_ids))
    availability = db.execute(
        f'SELECT a.*, u.username FROM availability a JOIN users u ON a.user_id = u.id WHERE a.event_id = ? AND a.user_id IN ({placeholders})',
        (event_id, *active_ids)
    ).fetchall()
    api_url   = get_setting(db, 'signal_api_url')
    sender    = get_setting(db, 'signal_sender')
    recipient = get_setting(db, 'signal_recipient')
    message   = build_daily_summary(event, availability, users, summary_date, db=db)

    image = times_attachment(db, event, summary_date) if times_image_enabled(db) else None
    if image:
        success, error = send_signal_message(api_url, sender, recipient, message,
                                             attachments=[image])
        if not success:
            # The summary is the point; the picture is extra. If the image is
            # what got refused (an old signal-cli, a size limit), still send
            # the words, and keep the reason on the log row.
            image_error = error
            success, error = send_signal_message(api_url, sender, recipient, message)
            if success:
                error = f'Sent without the times image: {image_error}'
    else:
        success, error = send_signal_message(api_url, sender, recipient, message)
    log_signal(db, 'daily_summary', success, event_id=event_id, date_str=summary_date, error=error)
    return success, error


def times_image_enabled(db):
    """Admin setting: attach the Times chart to the daily summary. On by
    default — it only ever appears on days someone has given a time."""
    return get_setting(db, 'signal_times_image_enabled', 'true') == 'true'


def times_attachment(db, event, day):
    """The day's Times chart as an attachment, or None.

    None when nobody gave a time that day — an empty chart says nothing the
    text doesn't — and None if drawing it fails, which must never cost the
    group its summary.
    """
    try:
        import times_image
        png = times_image.png_for_day(db, event, day)
    except Exception as e:
        print(f'Times image error: {e}')
        return None
    if not png:
        return None
    return (f'times-{day}.png', 'image/png', png)


def everyone_available(db, event_id, changed_date):
    """All active users marked available that day, or None. Shared by channels."""
    users = db.execute('SELECT * FROM users WHERE is_active = 1').fetchall()
    if not users:
        return None
    active_ids = {u['id'] for u in users}
    rows = db.execute(
        'SELECT user_id, status FROM availability WHERE event_id = ? AND date = ?',
        (event_id, changed_date)
    ).fetchall()
    avail_ids = {r['user_id'] for r in rows if r['status'] == 'available' and r['user_id'] in active_ids}
    return users if avail_ids == active_ids else None


def check_and_notify_all_available(db, event_id, changed_date):
    if not signal_configured(db):
        return
    users = everyone_available(db, event_id, changed_date)
    if users is None:
        return
    already = db.execute(
        'SELECT id FROM signal_log WHERE event_id = ? AND date = ? AND message_type = ? AND success = 1',
        (event_id, changed_date, 'all_available')
    ).fetchone()
    if already:
        return
    event = db.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
    api_url   = get_setting(db, 'signal_api_url')
    sender    = get_setting(db, 'signal_sender')
    recipient = get_setting(db, 'signal_recipient')
    message   = build_all_available(event, users, changed_date, db=db)
    success, error = send_signal_message(api_url, sender, recipient, message)
    log_signal(db, 'all_available', success, event_id=event_id, date_str=changed_date, error=error)


# ── Late changes ──────────────────────────────────────────────────
# Once the daily summary has gone out, the numbers in it are a promise the
# group acts on. Someone dropping out an hour later silently invalidates it,
# so changes made after the summary are reported — batched behind a short
# delay so a run of edits is one message rather than a stream of them.

STATUS_WORDS = {
    'available': '✅ available',
    'unavailable': '❌ unavailable',
    'maybe': '🤔 maybe',
}

DEFAULT_CHANGE_DELAY_MINUTES = 5


def changes_enabled(db):
    """The admin setting, independent of which channels can deliver it."""
    return get_setting(db, 'signal_changes_enabled', 'false') == 'true'


def changes_configured(db):
    """True when Signal specifically can deliver late-change reports."""
    return signal_configured(db) and changes_enabled(db)


def change_delay_minutes(db):
    """Minutes to wait before reporting, so a flurry of edits is one message."""
    try:
        delay = int(get_setting(db, 'signal_changes_delay', DEFAULT_CHANGE_DELAY_MINUTES))
    except (TypeError, ValueError):
        return DEFAULT_CHANGE_DELAY_MINUTES
    return delay if delay >= 0 else DEFAULT_CHANGE_DELAY_MINUTES


def summary_already_sent(db, event_id, date_str):
    """True once today's summary for this event has gone out.

    Keyed on the summary's own date, which is what makes this only fire for
    the day people were just told about — editing next Friday changes nothing
    anyone has read yet.
    """
    row = db.execute(
        "SELECT 1 FROM signal_log WHERE event_id = ? AND date = ? "
        "AND message_type = 'daily_summary' AND success = 1 LIMIT 1",
        (event_id, date_str)
    ).fetchone()
    if row is not None:
        return True
    row = db.execute(
        "SELECT 1 FROM push_log WHERE event_id = ? AND date = ? "
        "AND message_type = 'daily_summary' LIMIT 1",
        (event_id, date_str)
    ).fetchone()
    return row is not None


def record_change(db, event_id, user_id, date_str, old_status, new_status):
    """Queue a post-summary change. No-ops and pre-summary edits are ignored."""
    if old_status == new_status:
        return
    if not changes_enabled(db):
        return
    if not summary_already_sent(db, event_id, date_str):
        return
    db.execute(
        'INSERT INTO availability_changes (event_id, user_id, date, old_status, new_status) '
        'VALUES (?, ?, ?, ?, ?)',
        (event_id, user_id, date_str, old_status, new_status)
    )
    db.commit()


def _describe(status):
    return STATUS_WORDS.get(status, 'no response' if not status else status)


def collapse_changes(rows):
    """One line per person: where they started, where they ended up.

    Rows arrive oldest first. Somebody who flips out and back within the delay
    has not actually changed anything, so they drop out entirely rather than
    generating noise.
    """
    first_old, last_new, order = {}, {}, []
    for row in rows:
        key = row['user_id']
        if key not in first_old:
            first_old[key] = row['old_status']
            order.append((key, row['username']))
        last_new[key] = row['new_status']

    net = []
    for user_id, username in order:
        if first_old[user_id] == last_new[user_id]:
            continue
        net.append({
            'username': username,
            'old_status': first_old[user_id],
            'new_status': last_new[user_id],
        })
    return net


def build_changes_message(db, event, date_str, changes):
    users = db.execute('SELECT * FROM users WHERE is_active = 1').fetchall()
    rows = db.execute(
        'SELECT user_id, status FROM availability WHERE event_id = ? AND date = ?',
        (event['id'], date_str)
    ).fetchall()
    active_ids = {u['id'] for u in users}
    by_status = {s: 0 for s in ('available', 'unavailable', 'maybe')}
    responded = 0
    for row in rows:
        if row['user_id'] in active_ids and row['status'] in by_status:
            by_status[row['status']] += 1
            responded += 1

    lines = '\n'.join(
        f"• {c['username']}: {_describe(c['old_status'])} → {_describe(c['new_status'])}"
        for c in changes
    )

    template = get_setting(db, 'signal_template_changes') or DEFAULT_TEMPLATE_CHANGES
    return render_template(
        template,
        title=event['title'],
        summary_date=fmt_date(date_str),
        changes=lines,
        change_count=len(changes),
        available_count=by_status['available'],
        unavailable_count=by_status['unavailable'],
        maybe_count=by_status['maybe'],
        no_response_count=max(len(users) - responded, 0),
        total_count=len(users),
    )


def flush_pending_changes(db):
    """Send any queued changes whose batch has waited out the delay.

    The delay is measured from the oldest unsent change in a batch, not the
    newest, so continuous edits can't hold a notification back indefinitely.
    """
    if not changes_enabled(db):
        return 0

    delay = change_delay_minutes(db)
    ready = db.execute(
        "SELECT event_id, date, MIN(changed_at) AS oldest FROM availability_changes "
        "WHERE notified_at IS NULL GROUP BY event_id, date "
        "HAVING MIN(changed_at) <= datetime('now', ?)",
        (f'-{delay} minutes',)
    ).fetchall()

    sent = 0
    for batch in ready:
        rows = db.execute(
            'SELECT c.*, u.username FROM availability_changes c '
            'JOIN users u ON c.user_id = u.id '
            'WHERE c.notified_at IS NULL AND c.event_id = ? AND c.date = ? '
            'ORDER BY c.changed_at, c.id',
            (batch['event_id'], batch['date'])
        ).fetchall()
        if not rows:
            continue

        # Claim them first: a send that throws must not leave the batch to be
        # retried forever, and the log row records whether it actually went.
        db.execute(
            'UPDATE availability_changes SET notified_at = CURRENT_TIMESTAMP '
            'WHERE notified_at IS NULL AND event_id = ? AND date = ?',
            (batch['event_id'], batch['date'])
        )
        db.commit()

        changes = collapse_changes(rows)
        if not changes:
            continue  # everyone ended up back where they started

        event = db.execute('SELECT * FROM events WHERE id = ?', (batch['event_id'],)).fetchone()
        if not event:
            continue

        if signal_configured(db):
            try:
                message = build_changes_message(db, event, batch['date'], changes)
                success, error = send_signal_message(
                    get_setting(db, 'signal_api_url'),
                    get_setting(db, 'signal_sender'),
                    get_setting(db, 'signal_recipient'),
                    message,
                )
            except Exception as e:
                success, error = False, str(e)

            log_signal(db, 'changes', success, event_id=batch['event_id'],
                       date_str=batch['date'], error=error)
            if success:
                sent += 1

        # Push is a separate channel: it reports the same batch even when
        # Signal is not set up at all.
        try:
            import push_triggers
            push_triggers.late_changes(db, event, batch['date'], changes)
        except Exception as e:
            print(f'Push late-change error: {e}')

    return sent


def notify_event_announcement(db, event_id):
    if not signal_configured(db):
        return False, 'Signal not configured or disabled'
    try:
        event = db.execute('SELECT * FROM events WHERE id = ?', (event_id,)).fetchone()
        if not event:
            return False, 'Event not found'
        api_url   = get_setting(db, 'signal_api_url')
        sender    = get_setting(db, 'signal_sender')
        recipient = get_setting(db, 'signal_recipient')
        message   = build_event_announcement(dict(event), db=db)
        success, error = send_signal_message(api_url, sender, recipient, message)
        log_signal(db, 'event_created', success, event_id=event_id, error=error)
        return success, error
    except Exception as e:
        print(f'Signal notify_event_announcement error: {e}')
        return False, str(e)


def fmt_date(iso):
    try:
        d = datetime.strptime(iso, '%Y-%m-%d')
        return f"{d.strftime('%a, %b')} {d.day}"
    except Exception:
        return iso
