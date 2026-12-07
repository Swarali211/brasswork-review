"""Regression coverage for rules, drafting integration, and decision history."""

import csv
import io
import json
import os
import tempfile
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from app import ReviewServer, link
from drafting import ModelDrafter
from pipeline import check_availability, check_induction, load_applications, offline_draft, run

AS_OF = date(2026, 12, 1)
AREA = {
    'area_id': 'ELEC', 'status': 'open', 'min_age': 12, 'guardian_below': 16,
    'induction': 'IND-ELEC', 'open_slots': [['Mon', '17:30', '19:00']],
}


class Fixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.input = self.root / 'data'
        self.output = self.root / 'output'
        self.input.mkdir()
        config = {'as_of': AS_OF.isoformat(), 'slot_timezone': 'Asia/Kolkata', 'areas': [AREA]}
        (self.input / 'areas.json').write_text(json.dumps(config))
        self.app = {
            'application_id': 'APP-2', 'submitted_at': '2026-12-01T14:00:00+05:30',
            'applicant': {'name': 'Demo Applicant', 'email': 'demo@example.org', 'date_of_birth': '2000-01-01'},
            'requested_areas': ['ELEC'], 'experience': 'Arduino circuits',
            'project_idea': 'Make a sensor. Contact me at demo@example.org.',
            'availability': {'timezone': 'UTC', 'windows': [{'day': 'Mon', 'from': '12:00', 'to': '13:00'}]},
        }
        older = dict(self.app, application_id='APP-1', submitted_at='2026-12-01T03:00:00-05:00')
        data = '\n'.join((json.dumps(self.app), '{', json.dumps(older))) + '\n'
        (self.input / 'applications.jsonl').write_text(data)

    def serve(self, server):
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 3)
        self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_port}'

    def test_malformed_row_and_duplicate(self):
        current, rejected, superseded = load_applications(self.input / 'applications.jsonl')
        self.assertEqual([item['application_id'] for item in current], ['APP-2'])
        self.assertEqual([row[0] for row in rejected], [2])
        self.assertEqual(superseded, [('APP-1', 'APP-2')])

    def test_availability_boundary_after_timezone_conversion(self):
        self.assertEqual(check_availability(self.app, AREA, AS_OF, ZoneInfo('Asia/Kolkata'))[0], 'pass')
        self.app['availability']['windows'][0]['to'] = '12:59'
        self.assertEqual(check_availability(self.app, AREA, AS_OF, ZoneInfo('Asia/Kolkata'))[0], 'fail')

    def test_induction_expiry_anniversary(self):
        self.app['inductions'] = [{'induction': 'IND-ELEC', 'completed_on': '2025-12-01'}]
        self.assertEqual(check_induction(self.app, AREA, AS_OF)[0], 'fail')
        self.app['inductions'][0]['completed_on'] = '2025-12-02'
        self.assertEqual(check_induction(self.app, AREA, AS_OF)[0], 'pass')

    def test_chat_completions_contract(self):
        requests = []
        class MockEndpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((self.path, self.headers.get('Authorization'),
                                 self.rfile.read(int(self.headers['Content-Length'])).decode()))
                response = {
                    'tags': ['electronics'], 'summary': 'Builds a sensor.',
                    'suggested_areas': [{'area_id': 'ELEC', 'reason': 'Sensor work'}],
                    'evidence': [{'field': 'experience', 'quote': 'Arduino circuits'},
                                 {'field': 'project_idea', 'quote': 'Invented evidence'}],
                    'questions_for_staff': [], 'needs_review': False, 'review_reasons': [],
                }
                payload = {'choices': [{'message': {'content': json.dumps(response)}}]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())
        endpoint = self.serve(HTTPServer(('127.0.0.1', 0), MockEndpoint))
        with patch.dict(os.environ, {'LLM_BASE_URL': endpoint + '/v1', 'LLM_MODEL': 'test-stub',
                                     'LLM_API_KEY': 'test-only'}):
            draft = ModelDrafter(['ELEC'])(self.app)
        self.assertEqual(requests[0][:2], ('/v1/chat/completions', 'Bearer test-only'))
        self.assertNotIn('demo@example.org', requests[0][2])
        self.assertNotIn('expected_tags', requests[0][2])
        self.assertEqual(draft['drafted_by'], 'llm')
        self.assertEqual(draft['evidence'], [{'field': 'experience', 'quote': 'Arduino circuits'}])

    def test_review_end_to_end(self):
        self.assertEqual(run(self.input, self.output, offline_draft), (1, 1, 1))
        server = ReviewServer(('127.0.0.1', 0), self.input, self.output, self.root / 'history.sqlite3')
        base = self.serve(server)
        path = base + link('APP-2')

        def get(url):
            with urlopen(url, timeout=5) as response:
                return response.read().decode()

        def decide(choice, reason='', token=server.token):
            body = urlencode({'token': token, 'decision': choice, 'reason': reason}).encode()
            with urlopen(path, data=body, timeout=5) as response:
                return response.read().decode()

        self.assertIn('Demo Applicant', get(base + '/?area=ELEC&status=Undecided'))
        self.assertIn('No matching applications', get(base + '/?area=OTHER'))
        decision_filter = base + '/?' + urlencode({'q': 'APP-2', 'status': 'Ask for more information'})
        empty = get(decision_filter)
        self.assertIn('No matching applications', empty)
        self.assertIn('href="/?q=APP-2"', empty)
        self.assertIn('Reviewer draft', get(path))
        self.assertIn('Go to staff decision', get(path))
        self.assertIn('Rule checks', get(path))
        with self.assertRaises(HTTPError) as forbidden:
            decide('Book an induction', token='bad')
        self.assertEqual(forbidden.exception.code, 403)
        with self.assertRaises(HTTPError) as missing_reason:
            decide('Decline')
        self.assertEqual(missing_reason.exception.code, 400)
        self.assertIn('Decision saved.', decide('Ask for more information'))
        self.assertIn('Demo Applicant', get(decision_filter))
        self.assertIn('Date needs clarification', decide('Decline', 'Date needs clarification'))
        self.assertIn('No matching applications', get(decision_filter))
        events = list(csv.DictReader(io.StringIO(get(base + '/decisions.csv'))))
        self.assertEqual([row['decision'] for row in events], ['Ask for more information', 'Decline'])
        self.assertEqual([row['decision'] for row in server.decisions('APP-2')], ['Decline', 'Ask for more information'])


if __name__ == '__main__':
    unittest.main()
