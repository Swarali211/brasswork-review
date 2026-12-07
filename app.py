"""Serve a local review queue and keep an append-only staff decision history."""

import argparse
import csv
import io
import json
import secrets
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from pipeline import load_applications

DECISIONS = ('Book an induction', 'Ask for more information', 'Decline')
CSS = """
:root {
    color-scheme: light;
    --ink: #172822;
    --accent: #205640;
    --muted: #52645a;
    --line: #d8e3da;
    --paper: #f3f6f1;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink); font: 15px/1.55 system-ui, sans-serif; }
header { background: #143729; color: white; }
nav, main { max-width: 1180px; margin: auto; padding-inline: clamp(16px, 4vw, 36px); }
nav { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding-block: 15px; }
nav a { color: white; }
.brand { font-size: 1.05rem; font-weight: 750; text-decoration: none; }
.export { border: 1px solid #719385; border-radius: 8px; padding: 7px 12px; text-decoration: none; }
.export:hover { background: #285442; }
main { padding-block: 30px 48px; }
h1, h2, p { margin: 0 0 12px; }
h1 { font-size: clamp(2rem, 5vw, 3.25rem); line-height: 1.12; letter-spacing: -.055em; }
h2 { font-size: 1.2rem; letter-spacing: -.02em; }
a { color: var(--accent); text-underline-offset: 3px; }
:focus-visible { outline: 3px solid #2a7958; outline-offset: 3px; }
.muted { color: var(--muted); }
.panel { border: 1px solid var(--line); background: white; border-radius: 14px; padding: 20px; margin: 16px 0; }
.overview { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 10px; margin: 22px 0; }
.stat { display: grid; gap: 2px; border: 1px solid var(--line); border-radius: 12px; padding: 12px 16px; background: white; color: var(--muted); }
.stat strong { font-size: 1.55rem; color: var(--ink); line-height: 1.2; }
.filters, .row { display: flex; gap: 12px; align-items: end; flex-wrap: wrap; }
.filters label:first-child { flex: 1 1 220px; }
label { display: grid; min-width: 0; gap: 5px; font-weight: 650; }
input, select, textarea, button { font: inherit; padding: 8px 11px; border-radius: 8px; border: 1px solid #a9b9ad; background: white; color: inherit; max-width: 100%; }
input[type=radio] { accent-color: var(--accent); margin: 0; }
textarea { width: 100%; min-height: 90px; }
button { background: var(--accent); border-color: var(--accent); color: white; cursor: pointer; font-weight: 650; }
button:hover { background: #184633; }
.table { overflow: auto; }
.queue { padding: 0; overflow: hidden; }
table { width: 100%; border-collapse: collapse; text-align: left; }
td, th { padding: 11px 13px; border-bottom: 1px solid var(--line); vertical-align: middle; }
tbody tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: #f7faf7; }
th { background: #eaf1eb; white-space: nowrap; font-size: .86rem; }
.review-link { font-weight: 700; white-space: nowrap; }
.chip { display: inline-block; border-radius: 7px; padding: 3px 8px; font-size: .83rem; line-height: 1.3; font-weight: 650; background: #edf1ee; color: #3e5347; }
.chip-good { background: #dff0e4; color: #1d5638; }
.chip-warn { background: #fff0cb; color: #664700; }
.chip-bad { background: #fae4e0; color: #862f28; }
.grid { display: grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap: 14px; align-items: start; }
.grid .panel { margin: 0; }
.draft-panel { background: #f4faf5; border-top: 3px solid #4e8569; }
#staff-decision { border-top: 3px solid #245943; scroll-margin-top: 12px; }
pre, li { overflow-wrap: anywhere; }
pre { white-space: pre-wrap; }
fieldset { border: 0; padding: 0; margin: 0 0 12px; }
legend { margin-bottom: 6px; }
fieldset label { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--line); padding: 7px 10px; border-radius: 8px; margin: 0 6px 6px 0; cursor: pointer; }
fieldset label:has(:checked) { border-color: #589070; background: #e8f3eb; }
form .row { margin-top: 12px; margin-bottom: 0; }
[role=status], [role=alert] { border-radius: 8px; padding: 9px 12px; }
[role=status] { background: #e0f1e5; color: #205039; }
[role=alert] { background: #fae4e0; color: #852f28; }
details { margin-top: 12px; }
summary { cursor: pointer; }
@media (max-width: 700px) {
    .grid { grid-template-columns: 1fr; }
    .panel { padding: 14px; }
    .queue { padding: 0; }
    .stat { padding: 9px; }
}
"""


def h(value):
    return escape(str(value), quote=True)


def chip(label, tone=''):
    classes = f'chip chip-{tone}' if tone else 'chip'
    return f'<span class="{classes}">{h(label)}</span>'


def link(app_id):
    return '/application?' + urlencode({'id': app_id})


def table(headers, rows):
    headings = ''.join(f'<th scope="col">{h(header)}</th>' for header in headers)
    body = ''.join('<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in rows)
    return f'<div class="table"><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'


def page(title, content):
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{h(title)} · Brasswork Makerspace</title><style>{CSS}</style>
<header><nav><a class="brand" href="/">Brasswork Makerspace</a>
<a class="export" href="/decisions.csv">Export decisions CSV</a></nav></header>
<main>{content}</main></html>"""


def option(value, label, selected):
    flag = ' selected' if value == selected else ''
    return f'<option value="{h(value)}"{flag}>{h(label)}</option>'


def values(label, entries):
    if not entries:
        return ''
    items = ''.join(f'<li>{h(entry)}</li>' for entry in entries)
    return f'<p><strong>{h(label)}</strong></p><ul>{items}</ul>'


def draft_view(draft):
    if not draft:
        return '<p>No draft was loaded for this application.</p>'
    suggestions = [f'{entry["area_id"]} · {entry["reason"]}' for entry in draft['suggested_areas']]
    evidence = [f'{entry["field"]} · “{entry["quote"]}”' for entry in draft['evidence']]
    source = {'llm': 'AI-generated', 'offline': 'Offline draft',
              'offline_fallback': 'Offline fallback'}.get(draft['drafted_by'], draft['drafted_by'])
    if draft['model']:
        source += ' · ' + draft['model']
    review = 'Original text flagged for review' if draft['needs_review'] else 'Original text has no draft flag'
    return (
        f'<p class="muted">{h(source)} · {h(review)}</p><p>{h(draft["summary"])}</p>'
        + values('Tags', draft['tags']) + values('Suggested areas', suggestions)
        + values('Evidence', evidence) + values('Questions for staff', draft['questions_for_staff'])
        + values('Review reasons', draft['review_reasons'])
    )


class ReviewServer(ThreadingHTTPServer):
    def __init__(self, address, input_dir, output_dir, db):
        current, _, _ = load_applications(input_dir / 'applications.jsonl')
        self.applications = {item['application_id']: item for item in current}
        self.checks = defaultdict(list)
        with (output_dir / 'rule_checks.csv').open(encoding='utf-8', newline='') as source:
            for row in csv.DictReader(source):
                self.checks[row['application_id']].append(row)
        with (output_dir / 'drafts.jsonl').open(encoding='utf-8') as source:
            self.drafts = {row['application_id']: row for row in map(json.loads, source)}
        self.db = db
        db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(db)) as connection, connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS decision_events (
                event_id INTEGER PRIMARY KEY, application_id TEXT NOT NULL, decision TEXT NOT NULL,
                reason TEXT NOT NULL, recorded_at TEXT NOT NULL)''')
            connection.execute('CREATE INDEX IF NOT EXISTS app_event ON decision_events(application_id, event_id)')
        self.token = secrets.token_urlsafe()
        super().__init__(address, ReviewHandler)

    def decisions(self, application_id=None):
        with closing(sqlite3.connect(self.db)) as connection:
            connection.row_factory = sqlite3.Row
            sql = 'SELECT * FROM decision_events'
            args = ()
            if application_id is not None:
                sql += ' WHERE application_id = ?'
                args = (application_id,)
            return connection.execute(sql + ' ORDER BY event_id DESC', args).fetchall()


class ReviewHandler(BaseHTTPRequestHandler):
    def reply(self, body, status=200, csv_download=False):
        data = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'text/csv; charset=utf-8' if csv_download else 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        if csv_download:
            self.send_header('Content-Disposition', 'attachment; filename=decisions.csv')
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        port = self.server.server_port
        valid = ('localhost', '127.0.0.1', f'localhost:{port}', f'127.0.0.1:{port}')
        if self.headers.get('Host', '').lower() not in valid:
            self.send_error(HTTPStatus.FORBIDDEN)
            return False
        return True

    def do_GET(self):
        if not self.valid_host():
            return
        request = urlsplit(self.path)
        query = parse_qs(request.query)
        if request.path == '/':
            self.reply(page('Review queue', self.queue(query)))
        elif request.path == '/application':
            app_id = query.get('id', [''])[0]
            if app_id not in self.server.applications:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.reply(page(app_id, self.detail(app_id, saved=query.get('saved') == ['1'])))
        elif request.path == '/decisions.csv':
            self.export()
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def queue(self, query):
        search = query.get('q', [''])[0].strip()
        area = query.get('area', [''])[0]
        status = query.get('status', [''])[0]
        latest = {}
        for event in self.server.decisions():
            latest.setdefault(event['application_id'], event['decision'])
        rows, areas = [], set()
        decision_tones = dict(zip(DECISIONS, ('good', 'warn', 'bad')))
        total = len(self.server.applications)
        decided = sum(app_id in latest for app_id in self.server.applications)
        flagged = sum(bool(self.server.drafts.get(app_id, {}).get('needs_review'))
                      for app_id in self.server.applications)
        for app_id, item in self.server.applications.items():
            name = item['applicant']['name']
            requested = item['requested_areas']
            areas.update(requested)
            decision = latest.get(app_id, 'Undecided')
            if search.casefold() not in f'{app_id} {name}'.casefold():
                continue
            if (area and area not in requested) or (status and status != decision):
                continue
            draft = self.server.drafts.get(app_id)
            flag = chip('Flagged', 'warn') if draft and draft['needs_review'] else '—'
            tone = decision_tones.get(decision, '')
            rows.append((f'<a href="{h(link(app_id))}">{h(app_id)}</a>', h(name),
                         h(', '.join(requested)), flag, chip(decision, tone),
                         f'<a class="review-link" href="{h(link(app_id))}" aria-label="Review {h(app_id)}">Review</a>'))
        area_options = option('', 'All areas', area) + ''.join(option(a, a, area) for a in sorted(areas))
        status_options = option('', 'All decisions', status) + ''.join(
            option(s, s, status) for s in ('Undecided', *DECISIONS))
        panel_class = 'panel queue' if rows else 'panel'
        if rows:
            results = table(('Application', 'Applicant', 'Requested areas', 'Draft flag', 'Staff decision', 'Action'), rows)
        else:
            search_only = '/?' + urlencode({'q': search}) if search else '/'
            results = ('<p>No matching applications.</p>'
                       f'<a href="{h(search_only)}">Show results across all areas and decisions</a>')
        return f"""<h1>Application review</h1>
<p class="muted">Open an application to review its draft and record a decision.</p>
<div class="overview" aria-label="Review queue totals">
<div class="stat"><strong>{total}</strong>Current applications</div>
<div class="stat"><strong>{total - decided}</strong>Awaiting decision</div>
<div class="stat"><strong>{flagged}</strong>Drafts flagged</div>
</div>
<form class="panel filters" method="get">
<label>Search <input name="q" value="{h(search)}" placeholder="Name or application ID"></label>
<label>Area <select name="area">{area_options}</select></label>
<label>Saved decision <select name="status">{status_options}</select></label>
<button>Apply filters</button><a href="/">Clear</a></form>
<p class="muted">{len(rows)} of {total} current applications</p>
<section class="{panel_class}">{results}</section>"""

    def detail(self, app_id, message='', saved=False, choice='', reason=''):
        item = self.server.applications[app_id]
        name = item['applicant']['name']
        checks = self.server.checks[app_id]
        result_tones = {'pass': 'good', 'fail': 'bad', 'unclear': 'warn'}
        check_rows = (
            (h(row['area_id']), h(row['check'].replace('_', ' ')),
             chip(row['result'].capitalize(), result_tones.get(row['result'], '')), h(row['detail']))
            for row in checks
        )
        rules = table(('Area', 'Check', 'Result', 'Detail'), check_rows)
        draft = draft_view(self.server.drafts.get(app_id))
        history = self.server.decisions(app_id)
        events = table(('Recorded (UTC)', 'Decision', 'Reason'), (
            (h(event['recorded_at']), h(event['decision']), h(event['reason'])) for event in history
        )) if history else '<p>No decision recorded.</p>'
        choices = ''.join(
            f'<label><input type="radio" name="decision" value="{h(value)}" required'
            f'{" checked" if choice == value else ""}>{h(value)}</label>'
            for value in DECISIONS
        )
        idea = item.get('project_idea') or '—'
        experience = item.get('experience') or '—'
        raw = h(json.dumps(item, indent=2, ensure_ascii=False))
        alert = f'<p role="alert">{h(message)}</p>' if message else ''
        if saved and history:
            alert = '<p role="status"><strong>Decision saved.</strong> It is in the history and CSV export.</p>'
        current = h(history[0]['decision'] if history else 'Undecided')
        return f"""<p><a href="/">← Review queue</a></p><h1>{h(name)}</h1>
<p class="muted">{h(app_id)} · {h(', '.join(item['requested_areas']))}</p>
<p><a href="#staff-decision">Go to staff decision</a></p>
<div class="grid"><section class="panel"><h2>Original application</h2>
<p><strong>Project idea</strong><br>{h(idea)}</p><p><strong>Experience</strong><br>{h(experience)}</p>
<details><summary>Show all application fields</summary><pre>{raw}</pre></details></section>
<section class="panel draft-panel"><h2>Reviewer draft</h2>{draft}</section></div>
<section class="panel"><h2>Rule checks</h2>{rules}</section>
<section class="panel" id="staff-decision"><h2>Staff decision</h2><p>Current decision: <strong>{current}</strong></p>{alert}
<form method="post" action="{h(link(app_id))}#staff-decision">
<input type="hidden" name="token" value="{h(self.server.token)}">
<fieldset><legend>Choose a decision</legend>{choices}</fieldset>
<label>Reason (required for decline)<textarea name="reason" maxlength="2000">{h(reason)}</textarea></label>
<p class="row"><button>Record decision</button></p></form></section>
<section class="panel"><h2>Decision history</h2>{events}</section>"""

    def do_POST(self):
        if not self.valid_host():
            return
        request = urlsplit(self.path)
        app_id = parse_qs(request.query).get('id', [''])[0]
        if request.path != '/application' or app_id not in self.server.applications:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 16000:
                raise ValueError('Invalid form size')
            form = parse_qs(self.rfile.read(length).decode('utf-8'))
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        token = form.get('token', [''])[0]
        if not secrets.compare_digest(token.encode(), self.server.token.encode()):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        choice, reason = form.get('decision', [''])[0], form.get('reason', [''])[0].strip()
        if choice not in DECISIONS or (choice == 'Decline' and not reason) or len(reason) > 2000:
            detail = self.detail(app_id, 'Choose a decision and enter a reason for decline (up to 2,000 characters).',
                                 choice=choice, reason=reason[:2000])
            self.reply(page(app_id, detail), HTTPStatus.BAD_REQUEST)
            return
        with closing(sqlite3.connect(self.server.db)) as connection, connection:
            connection.execute(
                'INSERT INTO decision_events(application_id, decision, reason, recorded_at) VALUES (?, ?, ?, ?)',
                (app_id, choice, reason, datetime.now(timezone.utc).isoformat(timespec='seconds')),
            )
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header('Location', link(app_id) + '&saved=1#staff-decision')
        self.end_headers()

    def export(self):
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        columns = ('event_id', 'application_id', 'decision', 'reason', 'recorded_at')
        writer.writerow(columns)
        events = self.server.decisions()
        for event in reversed(events):
            values = [event[col] for col in columns]
            writer.writerow("'" + value if isinstance(value, str)
                            and value.lstrip().startswith(('=', '+', '-', '@')) else value for value in values)
        self.reply(buffer.getvalue(), csv_download=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--db', type=Path)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    try:
        server = ReviewServer(('127.0.0.1', args.port), args.input, args.output,
                              args.db or args.output / 'decisions.sqlite3')
    except OSError as error:
        parser.error(str(error))
    print(f'Open http://127.0.0.1:{server.server_port}', flush=True)
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
