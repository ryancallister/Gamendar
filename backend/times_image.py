"""Draw a day's Times chart as a PNG, for the Signal daily summary.

The server-side twin of buildTimesPanel() in frontend/index.html: the same
cropped axis (the times on show, an hour either side, whole hours, at least
four hours wide), the same overlap band and note, the same colours and fonts.
Two differences are deliberate:

* No blocked-out (busy) bars. In the app each person sees only their own;
  a message to the whole group has no "own", and labels such as "Work" are
  private to the person who wrote them.
* The day chips are a static strip — a picture can't be clicked — kept so the
  image reads like the panel people already know.

Everything is drawn at SCALE times the CSS pixel sizes, so it stays sharp on
a phone screen.
"""
import io
import math
import os
from datetime import date as _date, timedelta

from PIL import Image, ImageDraw, ImageFont

SCALE = 2
WIDTH = 560                      # CSS px; the panel is ~470 in the app
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'fonts')
SANS = os.path.join(FONT_DIR, 'DMSans-Variable.ttf')
MONO = os.path.join(FONT_DIR, 'DMMono-Regular.ttf')

MINUTES_IN_DAY = 24 * 60
MIN_AXIS_SPAN = 4 * 60

# The app's colour tokens (frontend/index.html :root)
BG = (15, 17, 23, 255)
SURFACE = (24, 28, 39, 255)
BORDER = (255, 255, 255, 20)          # rgba(255,255,255,0.08)
BORDER2 = (255, 255, 255, 36)         # rgba(255,255,255,0.14)
TEXT2 = (139, 147, 170, 255)
TEXT3 = (84, 93, 119, 255)
ACCENT = (108, 142, 245, 255)
ACCENT2 = (61, 91, 212, 255)
ACCENT_GLOW = (108, 142, 245, 38)     # 0.15
GREEN = (62, 207, 142, 255)
AMBER = (245, 166, 35, 255)
WHITE = (255, 255, 255, 255)

def _over_bg(rgba):
    """An rgba colour as it looks laid over the track background."""
    a = rgba[3] / 255
    return tuple(round(BG[i] + (rgba[i] - BG[i]) * a) for i in range(3)) + (255,)


BLOCK_STYLE = {
    'available': {'fill': (62, 207, 142, 71), 'line': (62, 207, 142, 128), 'text': GREEN},
    'maybe':     {'fill': (245, 166, 35, 64), 'line': (245, 166, 35, 128), 'text': AMBER},
}
# A thin outline in the block's own colour around its label, so the overlap
# band's dashed edge — which often lands mid-block — doesn't cut the text.
for _style in BLOCK_STYLE.values():
    _style['halo'] = _over_bg(_style['fill'])
OVERLAP_FILL = (108, 142, 245, 41)    # 0.16
OVERLAP_LINE = (108, 142, 245, 179)   # 0.7

DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


# ── Time arithmetic, mirroring the client ────────────────────────

def to_minutes(hhmm):
    try:
        h, m = str(hhmm).split(':')
        h, m = int(h), int(m)
    except (ValueError, AttributeError):
        return None
    if not (0 <= h < 24 and 0 <= m < 60):
        return None
    return h * 60 + m


def fmt_short(mins):
    """'5p', '7:30p', '12a' — the label inside a block and on the axis."""
    m = mins % MINUTES_IN_DAY
    h24, mm = divmod(m, 60)
    h12 = h24 % 12 or 12
    return f"{h12}{':%02d' % mm if mm else ''}{'a' if h24 < 12 else 'p'}"


def fmt_time(mins):
    m = mins % MINUTES_IN_DAY
    h24, mm = divmod(m, 60)
    return f"{h24 % 12 or 12}:{mm:02d} {'AM' if h24 < 12 else 'PM'}"


def fmt_dur(mins):
    h, m = divmod(mins, 60)
    if h:
        return f'{h}h {m}m' if m else f'{h}h'
    return f'{m}m'


def axis_for(blocks):
    """(lo, hi) in minutes: the times on show, an hour either side, whole
    hours, at least MIN_AXIS_SPAN wide, never outside the day."""
    lo = max(0, math.floor((min(b['start'] for b in blocks) - 60) / 60) * 60)
    hi = min(MINUTES_IN_DAY, math.ceil((max(b['end'] for b in blocks) + 60) / 60) * 60)
    while hi - lo < MIN_AXIS_SPAN and (lo > 0 or hi < MINUTES_IN_DAY):
        if lo > 0:
            lo -= 60
        if hi - lo < MIN_AXIS_SPAN and hi < MINUTES_IN_DAY:
            hi += 60
    return lo, hi


def ticks_for(lo, hi):
    span = hi - lo
    step = 60 if span <= 300 else 120 if span <= 600 else 180
    at = list(range(lo, hi + 1, step))
    # The step rarely lands on the end; label it so a block reaching the edge
    # still has a time against it.
    if at[-1] < hi:
        if hi - at[-1] < step / 2:
            at[-1] = hi
        else:
            at.append(hi)
    return at


def timed_blocks(availability_rows, users, day):
    """Everyone who gave a time on `day`, as chart blocks, plus how many more
    are free without one. Rows are availability joined to nothing; `users`
    decides who counts (the summary's active members)."""
    names = {u['id']: u['username'] for u in users}
    blocks, untimed = [], 0
    for r in availability_rows:
        if r['date'] != day or r['user_id'] not in names:
            continue
        if r['status'] not in ('available', 'maybe'):
            continue
        start, end = to_minutes(r['start_time']), to_minutes(r['end_time'])
        if start is None or end is None:
            untimed += 1
            continue
        if end <= start:                 # runs past midnight
            end += MINUTES_IN_DAY
        blocks.append({'username': names[r['user_id']], 'status': r['status'],
                       'start': start, 'end': end})
    blocks.sort(key=lambda b: (b['start'], b['end']))
    return blocks, untimed


# ── Drawing ──────────────────────────────────────────────────────

_font_cache = {}


def _font(size, weight=400, mono=False):
    """DM Sans at a weight (variable font), or DM Mono, at CSS px `size`."""
    key = (size, weight, mono)
    if key not in _font_cache:
        f = ImageFont.truetype(MONO if mono else SANS, round(size * SCALE))
        if not mono:
            # Optical size tracks the text size, the way the browser sets it
            f.set_variation_by_axes([max(9, min(40, size)), weight])
        _font_cache[key] = f
    return _font_cache[key]


def _s(v):
    return round(v * SCALE)


class _Canvas:
    """RGBA drawing with real alpha blending. ImageDraw replaces pixels
    rather than blending them, so translucent shapes go on a scratch layer
    that is composited down."""

    def __init__(self, w, h):
        self.img = Image.new('RGBA', (_s(w), _s(h)), (0, 0, 0, 0))

    def _layer(self):
        layer = Image.new('RGBA', self.img.size, (0, 0, 0, 0))
        return layer, ImageDraw.Draw(layer)

    def rect(self, x0, y0, x1, y1, radius=0, fill=None, line=None, width=1):
        layer, d = self._layer()
        box = [_s(x0), _s(y0), _s(x1) - 1, _s(y1) - 1]
        d.rounded_rectangle(box, radius=_s(radius), fill=fill,
                            outline=line, width=max(1, _s(width)) if line else 0)
        self.img.alpha_composite(layer)

    def circle(self, cx, cy, r, fill):
        layer, d = self._layer()
        d.ellipse([_s(cx - r), _s(cy - r), _s(cx + r) - 1, _s(cy + r) - 1], fill=fill)
        self.img.alpha_composite(layer)

    def dashed_vline(self, x, y0, y1, color, dash=3, gap=3, width=1):
        layer, d = self._layer()
        y = y0
        while y < y1:
            d.line([(_s(x), _s(y)), (_s(x), _s(min(y + dash, y1)))], fill=color, width=_s(width))
            y += dash + gap
        self.img.alpha_composite(layer)

    def hline(self, x0, x1, y, color, width=1):
        layer, d = self._layer()
        d.line([(_s(x0), _s(y)), (_s(x1), _s(y))], fill=color, width=_s(width))
        self.img.alpha_composite(layer)

    def clock(self, cx, cy, r, color):
        layer, d = self._layer()
        w = max(1, round(1.6 * SCALE * r / 7))
        d.ellipse([_s(cx - r), _s(cy - r), _s(cx + r), _s(cy + r)], outline=color, width=w)
        d.line([(_s(cx), _s(cy - r * 0.55)), (_s(cx), _s(cy)), (_s(cx + r * 0.38), _s(cy + r * 0.24))],
               fill=color, width=w, joint='curve')
        self.img.alpha_composite(layer)

    def text(self, x, y, s, font, fill, anchor='la', halo=None):
        layer, d = self._layer()
        kw = {'stroke_width': _s(2), 'stroke_fill': halo} if halo else {}
        if halo:                         # knock out what's behind, then the glyphs
            d.text((_s(x), _s(y)), s, font=font, fill=halo, anchor=anchor, **kw)
        d.text((_s(x), _s(y)), s, font=font, fill=fill, anchor=anchor)
        self.img.alpha_composite(layer)

    def text_width(self, s, font):
        return font.getlength(s) / SCALE


def _ellipsize(canvas, s, font, max_w):
    if canvas.text_width(s, font) <= max_w:
        return s
    while s and canvas.text_width(s + '…', font) > max_w:
        s = s[:-1]
    return s + '…' if s else ''


def _wrap_segments(canvas, segments, max_w):
    """Greedy word wrap over (text, font, colour) runs, for the overlap note."""
    lines, line, width = [], [], 0.0
    for text, font, color in segments:
        for i, word in enumerate(text.split(' ')):
            piece = word if i == 0 else ' ' + word
            w = canvas.text_width(piece, font)
            if line and width + w > max_w and piece.startswith(' '):
                lines.append(line)
                piece, w = word, canvas.text_width(word, font)
                line, width = [], 0.0
            line.append((piece, font, color))
            width += w
    if line:
        lines.append(line)
    return lines


def render_png(day, week_days, blocks, untimed=0, days_with_times=()):
    """PNG bytes for `day`'s chart, or None when nobody gave a time.

    day            'YYYY-MM-DD'
    week_days      the event's seven 'YYYY-MM-DD' keys, for the chip strip
    blocks         from timed_blocks()
    untimed        people free that day without a time
    days_with_times  days in the week that have at least one time (chip dots)
    """
    if not blocks:
        return None

    pad_x, pad_y = 18, 16
    name_col, col_gap = 78, 10
    row_h, row_gap = 26, 6
    inner_w = WIDTH - 2 * pad_x
    track_x0 = pad_x + name_col + col_gap
    track_x1 = WIDTH - pad_x
    track_w = track_x1 - track_x0

    lo, hi = axis_for(blocks)
    span = hi - lo

    def px(m):
        return track_x0 + (min(max(m, lo), hi) - lo) / span * track_w

    # The overlap: the window that works for everyone who gave a time
    ol_start = max(b['start'] for b in blocks)
    ol_end = min(b['end'] for b in blocks)
    has_overlap = len(blocks) > 1 and ol_end > ol_start

    # The note under the chart, as styled runs
    f_note, f_note_b = _font(12), _font(12, 600)
    if len(blocks) == 1:
        note = [('Only ', f_note, TEXT2), (blocks[0]['username'], f_note_b, TEXT3),
                (' has given a time', f_note, TEXT2)]
    elif has_overlap:
        note = [(f'All {len(blocks)} overlap ', f_note, TEXT2),
                (f'{fmt_time(ol_start)} – {fmt_time(ol_end)}', f_note_b, ACCENT),
                (f' ({fmt_dur(ol_end - ol_start)})', f_note, TEXT2)]
    else:
        note = [('No window works for ', f_note, TEXT2),
                (f'all {len(blocks)}', f_note_b, TEXT3), (' on this day', f_note, TEXT2)]
    if untimed:
        note.append((f' · {untimed} more free, no time given', f_note, TEXT3))

    # Measure first so the canvas is exactly as tall as it needs to be
    probe = _Canvas(1, 1)
    note_lines = _wrap_segments(probe, note, inner_w)
    head_h = 22
    rows_top = pad_y + head_h + 14
    rows_h = len(blocks) * row_h + (len(blocks) - 1) * row_gap
    axis_top = rows_top + rows_h + 4
    note_rule = axis_top + 15 + 13
    note_top = note_rule + 12
    line_h = 17
    height = note_top + len(note_lines) * line_h + pad_y - 2

    c = _Canvas(WIDTH, height)
    c.rect(0, 0, WIDTH, height, radius=16, fill=SURFACE, line=BORDER2)

    # ── Header: clock, title, day chips ─────────────────────────
    cy = pad_y + head_h / 2
    c.clock(pad_x + 6, cy, 5.6, TEXT2)
    d = _date.fromisoformat(day)
    title = f"TIMES — {d.strftime('%a, %b').upper()} {d.day}"
    f_title = _font(12, 600)
    tx = pad_x + 18
    for ch in title:                 # letter-spacing: 0.8px
        c.text(tx, cy, ch, f_title, TEXT2, anchor='lm')
        tx += c.text_width(ch, f_title) + 0.8

    f_chip = _font(11, 600)
    chip_w = [c.text_width(DAY_NAMES[_date.fromisoformat(k).weekday()], f_chip) + 14
              for k in week_days]
    x = WIDTH - pad_x - (sum(chip_w) + 2 * (len(chip_w) - 1))
    for key, w in zip(week_days, chip_w):
        label = DAY_NAMES[_date.fromisoformat(key).weekday()]
        top, bottom = cy - 10, cy + 10
        if key == day:
            c.rect(x, top, x + w, bottom, radius=6, fill=ACCENT_GLOW, line=(108, 142, 245, 102))
        c.text(x + w / 2, cy - 0.5, label, f_chip, ACCENT if key == day else TEXT3, anchor='mm')
        if key in days_with_times:
            c.circle(x + w / 2, bottom - 2.5, 1.5, GREEN)
        x += w + 2

    # ── Rows ────────────────────────────────────────────────────
    f_name, f_avatar, f_block = _font(12), _font(9, 700), _font(10, 600)
    for i, b in enumerate(blocks):
        top = rows_top + i * (row_h + row_gap)
        mid = top + row_h / 2

        c.circle(pad_x + 10, mid, 10, ACCENT2)
        c.text(pad_x + 10, mid, b['username'][:1].upper(), f_avatar, WHITE, anchor='mm')
        c.text(pad_x + 25, mid, _ellipsize(c, b['username'], f_name, name_col - 25),
               f_name, TEXT2, anchor='lm')

        c.rect(track_x0, top, track_x1, top + row_h, radius=6, fill=BG, line=BORDER)
        if has_overlap:
            x0, x1 = px(ol_start), px(ol_end)
            c.rect(x0, top + 1, x1, top + row_h - 1, fill=OVERLAP_FILL)
            c.dashed_vline(x0, top + 1, top + row_h - 1, OVERLAP_LINE)
            c.dashed_vline(x1, top + 1, top + row_h - 1, OVERLAP_LINE)

        style = BLOCK_STYLE[b['status']]
        x0, x1 = px(b['start']), px(b['end'])
        if x1 - x0 > 0:
            c.rect(x0 + 0.5, top + 2, x1 - 0.5, top + row_h - 2, radius=4,
                   fill=style['fill'], line=style['line'])
            label = f"{fmt_short(b['start'])}–{fmt_short(b['end'])}"
            if c.text_width(label, f_block) + 8 <= x1 - x0:
                c.text((x0 + x1) / 2, mid, label, f_block, style['text'], anchor='mm',
                       halo=style['halo'])

    # ── Axis ────────────────────────────────────────────────────
    f_tick = _font(10, mono=True)
    for m in ticks_for(lo, hi):
        x = px(m)
        anchor = 'la' if x <= track_x0 + 0.5 else 'ra' if x >= track_x1 - 0.5 else 'ma'
        c.text(x, axis_top, fmt_short(m), f_tick, TEXT3, anchor=anchor)

    # ── Note ────────────────────────────────────────────────────
    c.hline(pad_x, WIDTH - pad_x, note_rule, BORDER)
    for n, line in enumerate(note_lines):
        x = pad_x
        y = note_top + n * line_h
        for piece, font, color in line:
            c.text(x, y, piece, font, color)
            x += c.text_width(piece, font)

    # Flatten onto the page colour: Signal shows transparency as white
    out = Image.new('RGBA', c.img.size, BG)
    out.alpha_composite(c.img)
    buf = io.BytesIO()
    out.convert('RGB').save(buf, format='PNG', optimize=True)
    return buf.getvalue()


def png_for_day(db, event, day):
    """The chart for one day of an event, or None when nobody gave a time.

    Counts only active members, like the summary it travels with.
    """
    users = db.execute('SELECT id, username FROM users WHERE is_active = 1').fetchall()
    rows = db.execute(
        'SELECT user_id, date, status, start_time, end_time FROM availability WHERE event_id = ?',
        (event['id'],)
    ).fetchall()
    blocks, untimed = timed_blocks(rows, users, day)
    if not blocks:
        return None

    first = _date.fromisoformat(event['week_start'])
    last = _date.fromisoformat(event['week_end'])
    week = []
    d = first
    while d <= last:
        week.append(d.isoformat())
        d += timedelta(days=1)
    with_times = {k for k in week if timed_blocks(rows, users, k)[0]}
    return render_png(day, week, blocks, untimed, with_times)
