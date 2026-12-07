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
:root{color-scheme:light;--ink:#192922;--accent:#245943;--line:#d8e1d9;--muted:#52645a}
*{box-sizing:border-box}
body{margin:0;background:#f5f7f2;color:var(--ink);font:16px/1.55 system-ui,sans-serif}
header{background:#173c2e;color:white}
nav{max-width:1120px;margin:auto;display:flex;justify-content:space-between;gap:16px;padding:16px 24px}
nav a{color:white}
main{max-width:1120px;margin:auto;padding:28px 24px 44px}
h1,h2,p{margin:0 0 12px}
h1{font-size:clamp(1.8rem,4vw,2.6rem);letter-spacing:-.035em}
h2{font-size:1.25rem}
a{color:var(--accent);text-underline-offset:3px}
.panel{border:1px solid var(--line);background:white;border-radius:12px;padding:18px;margin:16px 0}
.filters,.row{display:flex;gap:12px;align-items:end;flex-wrap:wrap}
label{display:grid;gap:4px;font-weight:600}
input,select,textarea,button{font:inherit;padding:8px 10px;border-radius:6px;border:1px solid #a9b9ad;background:white;color:inherit}
textarea{width:100%;min-height:90px}
button{background:var(--accent);color:white;cursor:pointer}
.table{overflow:auto}
table{width:100%;border-collapse:collapse;text-align:left}
td,th{padding:9px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#edf3eb;white-space:nowrap}
small,.muted{color:var(--muted)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}
.grid .panel{margin:0}
pre{white-space:pre-wrap;overflow-wrap:anywhere}
fieldset{border:0;padding:0;margin:0 0 12px}
fieldset label{display:inline-flex;align-items:center;margin-right:12px}
details{margin-top:12px}
summary{cursor:pointer}
li{overflow-wrap:anywhere}
@media(max-width:750px){.grid{grid-template-columns:1fr}nav,main{padding-inline:15px}}
"""


def h(value):
    return escape(str(value), quote=True)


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
<header><nav><a href="/">Brasswork Makerspace</a>
<a href="/decisions.csv">Export decisions CSV</a></nav></header>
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
    source = draft['drafted_by'].replace('_', ' ')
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
            flag = 'Flagged' if draft and draft['needs_review'] else '—'
            rows.append((f'<a href="{h(link(app_id))}">{h(app_id)}</a>', h(name),
                         h(', '.join(requested)), h(flag), h(decision),
                         f'<a href="{h(link(app_id))}" aria-label="Review {h(app_id)}">Review</a>'))
        area_options = option('', 'All areas', area) + ''.join(option(a, a, area) for a in sorted(areas))
        status_options = option('', 'All decisions', status) + ''.join(
            option(s, s, status) for s in ('Undecided', *DECISIONS))
        if rows:
            results = table(('Application', 'Applicant', 'Requested areas', 'Draft flag', 'Staff decision', 'Action'), rows)
        else:
            search_only = '/?' + urlencode({'q': search}) if search else '/'
            results = ('<p>No matching applications.</p>'
                       f'<a href="{h(search_only)}">Show results across all areas and decisions</a>')
        return f"""<h1>Application review</h1>
<form class="panel filters" method="get">
<label>Search <input name="q" value="{h(search)}" placeholder="Name or application ID"></label>
<label>Area <select name="area">{area_options}</select></label>
<label>Saved decision <select name="status">{status_options}</select></label>
<button>Apply filters</button><a href="/">Clear</a></form>
<p class="muted">Open an application to review its draft and record a decision.</p>
<p class="muted">{len(rows)} of {len(self.server.applications)} current applications</p>
<section class="panel">{results}</section>"""

    def detail(self, app_id, message='', saved=False, choice='', reason=''):
        item = self.server.applications[app_id]
        name = item['applicant']['name']
        checks = self.server.checks[app_id]
        check_rows = ([h(row[k]) for k in ('area_id', 'check', 'result', 'detail')] for row in checks)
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
<section class="panel"><h2>Reviewer draft</h2>{draft}</section></div>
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
