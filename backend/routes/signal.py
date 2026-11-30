from flask import Blueprint, request, jsonify
from database import get_db
from auth_utils import admin_required
from signal_service import (
    get_setting, send_signal_message, signal_configured,
    notify_daily_summary, notify_event_announcement,
    TEMPLATE_DEFAULTS, TEMPLATE_PLACEHOLDERS, render_template,
    build_event_announcement, build_daily_summary, build_all_available,
    notify_nudge, auto_nudge_if_due,
    flush_pending_changes, change_delay_minutes
)
from scheduler_utils import is_due, claim_daily_run
import push_service
import push_triggers
import threading
import time
from datetime import datetime, date

signal_bp = Blueprint('signal', __name__)


# ── Settings ──────────────────────────────────────────────────────

@signal_bp.route('/settings', methods=['GET'])
@admin_required
def get_signal_settings(current_user):
    db = get_db()
    return jsonify({
        'signal_api_url':   get_setting(db, 'signal_api_url', ''),
        'signal_sender':    get_setting(db, 'signal_sender', ''),
        'signal_recipient': get_setting(db, 'signal_recipient', ''),
        'signal_enabled':   get_setting(db, 'signal_enabled', 'false'),
        'signal_daily_time': get_setting(db, 'signal_daily_time', '09:00'),
        'signal_nudge_enabled': get_setting(db, 'signal_nudge_enabled', 'false'),
        'signal_changes_enabled': get_setting(db, 'signal_changes_enabled', 'false'),
        'signal_changes_delay': str(change_delay_minutes(db)),
        'signal_times_image_enabled': get_setting(db, 'signal_times_image_enabled', 'true'),
        'signal_configured': signal_configured(db),
    })


@signal_bp.route('/settings', methods=['POST'])
@admin_required
def save_signal_settings(current_user):
    data = request.get_json()
    db = get_db()
    allowed = ['signal_api_url', 'signal_sender', 'signal_recipient',
               'signal_enabled', 'signal_daily_time', 'signal_nudge_enabled',
               'signal_changes_enabled', 'signal_changes_delay',
               'signal_times_image_enabled']
    for key in allowed:
        if key in data:
            db.execute(
                'INSERT INTO settings (key, value) VALUES (?, ?) '
                'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
                (key, str(data[key]))
            )
    db.commit()
    return jsonify({'message': 'Settings saved'})


@signal_bp.route('/test', methods=['POST'])
@admin_required
def test_signal(current_user):
    db = get_db()
    api_url   = get_setting(db, 'signal_api_url')
    sender    = get_setting(db, 'signal_sender')
    recipient = get_setting(db, 'signal_recipient')
    if not api_url or not sender or not recipient:
        return jsonify({'error': 'API URL, sender number, and recipient are all required'}), 400
    success, error = send_signal_message(
        api_url, sender, recipient,
        '✅ Gamendar Signal integration is working correctly!'
    )
    if success:
        return jsonify({'message': 'Test message sent!'})
    return jsonify({'error': f'Failed: {error}'}), 400


# ── Message templates ─────────────────────────────────────────────

TEMPLATE_KEYS = ['signal_template_event_created', 'signal_template_daily_summary',
                  'signal_template_all_available', 'signal_template_nudge',
                  'signal_template_changes']


@signal_bp.route('/templates', methods=['GET'])
@admin_required
def get_templates(current_user):
    db = get_db()
    result = {}
    for key in TEMPLATE_KEYS:
        custom = get_setting(db, key)
        result[key] = {
            'value': custom or TEMPLATE_DEFAULTS[key],
            'is_custom': bool(custom),
            'default': TEMPLATE_DEFAULTS[key],
            'placeholders': TEMPLATE_PLACEHOLDERS[key],
        }
    return jsonify(result)


@signal_bp.route('/templates', methods=['POST'])
@admin_required
def save_templates(current_user):
    data = request.get_json() or {}
    db = get_db()
    for key in TEMPLATE_KEYS:
        if key not in data:
            continue
        val = str(data[key]).strip()
        if not val:
            # Empty means revert to default — delete the override
            db.execute('DELETE FROM settings WHERE key = ?', (key,))
        else:
            db.execute(
                'INSERT INTO settings (key, value) VALUES (?, ?) '
                'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
                (key, val)
            )
    db.commit()
    return jsonify({'message': 'Templates saved'})


@signal_bp.route('/templates/<string:key>/reset', methods=['POST'])
@admin_required
def reset_template(current_user, key):
    if key not in TEMPLATE_KEYS:
        return jsonify({'error': 'Unknown template'}), 400
    db = get_db()
    db.execute('DELETE FROM settings WHERE key = ?', (key,))
    db.commit()
    return jsonify({'message': 'Reset to default', 'value': TEMPLATE_DEFAULTS[key]})


@signal_bp.route('/templates/preview', methods=['POST'])
@admin_required
def preview_template(current_user):
    """Render a template with realistic sample data so the admin can see the output."""
    data = request.get_json() or {}
    key = data.get('key')
    template = data.get('template', '')
    if key not in TEMPLATE_KEYS:
        return jsonify({'error': 'Unknown template'}), 400

    sample_event = {'title': 'Game Night Week', 'description': 'Weekly co-op session',
                     'week_start': '2026-06-22', 'week_end': '2026-06-28'}

    if key == 'signal_template_event_created':
        rendered = render_template(
            template, title=sample_event['title'],
            description=sample_event['description'] + '\n',
            week_start='Mon, Jun 22', week_end='Sun, Jun 28'
        )
    elif key == 'signal_template_daily_summary':
        rendered = render_template(
            template, title=sample_event['title'], summary_date='Thu, Jun 25',
            available_count=3, unavailable_count=1, maybe_count=1, no_response_count=0,
            total_count=5, available_names='admin, plat, chubb',
            unavailable_names='Volve', maybe_names='Wank',
            no_response_names='—', no_response_line=''
        )
    elif key == 'signal_template_all_available':
        rendered = render_template(
            template, title=sample_event['title'], summary_date='Thu, Jun 25',
            total_count=5, available_names='admin, plat, chubb, Volve, Wank'
        )
    elif key == 'signal_template_changes':
        rendered = render_template(
            template, title=sample_event['title'], summary_date='Thu, Jun 25',
            changes='• plat: ✅ available → ❌ unavailable\n• Volve: 🤔 maybe → ✅ available',
            change_count=2, available_count=3, unavailable_count=1, maybe_count=0,
            no_response_count=1, total_count=5
        )
    else:  # nudge
        rendered = render_template(
            template, username='plat', title=sample_event['title'],
            week_start='Mon, Jun 22', week_end='Sun, Jun 28', days_missing=3
        )

    return jsonify({'preview': rendered})


# ── Manual triggers ───────────────────────────────────────────────

@signal_bp.route('/send/announcement/<int:event_id>', methods=['POST'])
@admin_required
def send_announcement(current_user, event_id):
    db = get_db()
    success, error = notify_event_announcement(db, event_id)
    if success:
        return jsonify({'message': 'Announcement sent via Signal!'})
    return jsonify({'error': error or 'Failed to send'}), 400


@signal_bp.route('/send/summary/<int:event_id>', methods=['POST'])
@admin_required
def send_summary(current_user, event_id):
    data = request.get_json() or {}
    summary_date = data.get('date', date.today().isoformat())
    db = get_db()
    success, error = notify_daily_summary(db, event_id, summary_date)
    if success:
        return jsonify({'message': f'Summary for {summary_date} sent!'})
    return jsonify({'error': error or 'Failed to send'}), 400


@signal_bp.route('/send/nudge/<int:event_id>', methods=['POST'])
@admin_required
def send_nudge(current_user, event_id):
    data = request.get_json() or {}
    only_user_id = data.get('user_id')
    db = get_db()
    sent, errors = notify_nudge(db, event_id, only_user_id=only_user_id)
    if sent and not errors:
        return jsonify({'message': f'Nudged {sent} user{"s" if sent != 1 else ""}'})
    if sent and errors:
        return jsonify({'message': f'Nudged {sent}, {len(errors)} failed', 'errors': errors})
    if errors:
        return jsonify({'error': '; '.join(errors)}), 400
    return jsonify({'message': 'Nobody needs nudging — everyone is up to date'})


@signal_bp.route('/incomplete/<int:event_id>', methods=['GET'])
@admin_required
def get_incomplete(current_user, event_id):
    """List active users who haven't completed all 7 days for this event."""
    db = get_db()
    users = db.execute(
        'SELECT id, username, signal_number FROM users WHERE is_active = 1 ORDER BY username'
    ).fetchall()
    result = []
    for u in users:
        count = db.execute(
            'SELECT COUNT(*) FROM availability WHERE event_id = ? AND user_id = ? '
            "AND status IN ('available','unavailable','maybe')",
            (event_id, u['id'])
        ).fetchone()[0]
        if count < 7:
            result.append({
                'id': u['id'],
                'username': u['username'],
                'days_set': count,
                'days_missing': 7 - count,
                'has_signal': bool(u['signal_number'] and u['signal_number'].strip()),
            })
    return jsonify(result)


@signal_bp.route('/log', methods=['GET'])
@admin_required
def get_signal_log(current_user):
    db = get_db()
    rows = db.execute('''
        SELECT sl.*, e.title as event_title
        FROM signal_log sl
        LEFT JOIN events e ON sl.event_id = e.id
        ORDER BY sl.sent_at DESC
        LIMIT 50
    ''').fetchall()
    return jsonify([dict(r) for r in rows])


# ── Daily summary scheduler ───────────────────────────────────────

_scheduler_started = False
_scheduler_lock = threading.Lock()


def start_signal_scheduler(app):
    global _scheduler_started
    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True

    def run():
        while True:
            time.sleep(60)
            try:
                with app.app_context():
                    db = get_db()
                    signal_on = signal_configured(db)
                    # Push is its own channel — this loop has to keep running
                    # for groups that use notifications and no Signal.
                    push_on = push_service.available() and push_service.anyone_subscribed(db)
                    if not signal_on and not push_on:
                        continue
                    daily_time = get_setting(db, 'signal_daily_time', '09:00')
                    now = datetime.now()
                    today_date = now.date().isoformat()

                    # Auto-nudge: check every cycle for events created >24h ago
                    # with users who still haven't filled in their availability.
                    # Signal-only — it targets people by phone number.
                    if signal_on:
                        try:
                            recent_events = db.execute(
                                "SELECT id FROM events WHERE created_at <= datetime('now', '-1 day') "
                                "AND week_end >= ?", (today_date,)
                            ).fetchall()
                            for ev in recent_events:
                                auto_nudge_if_due(db, ev['id'])
                        except Exception as e:
                            print(f'Auto-nudge error: {e}')

                    # Late-change reports are time-sensitive and unrelated to
                    # the daily time, so flush before the daily-summary guards
                    # below — those `continue` on every cycle but one.
                    try:
                        flush_pending_changes(db)
                    except Exception as e:
                        print(f'Signal change-flush error: {e}')

                    if not is_due(now, daily_time):
                        continue
                    # Each channel claims its own day, so turning one on later
                    # doesn't make the other skip its summary.
                    do_signal = signal_on and claim_daily_run(db, 'signal_daily_last_run', today_date)
                    do_push = push_on and claim_daily_run(db, 'push_daily_last_run', today_date)
                    if not do_signal and not do_push:
                        continue

                    events = db.execute(
                        'SELECT * FROM events WHERE week_start <= ? AND week_end >= ?',
                        (today_date, today_date)
                    ).fetchall()
                    for event in events:
                        if do_signal:
                            # Dedup: skip if already sent in the last 10 minutes
                            recent = db.execute(
                                "SELECT id FROM signal_log WHERE event_id = ? AND date = ? "
                                "AND message_type = 'daily_summary' AND success = 1 "
                                "AND sent_at > datetime('now', '-10 minutes')",
                                (event['id'], today_date)
                            ).fetchone()
                            if not recent:
                                notify_daily_summary(db, event['id'], today_date)
                        if do_push:
                            try:
                                push_triggers.daily_summary(db, event['id'], today_date)
                            except Exception as e:
                                print(f'Push daily summary error: {e}')
            except Exception as e:
                print(f'Signal scheduler error: {e}')

    threading.Thread(target=run, daemon=True).start()
