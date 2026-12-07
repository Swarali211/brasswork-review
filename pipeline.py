"""Load applications, check makerspace rules, and produce reviewer drafts."""

import argparse
import csv
import json
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
TAGS = {
    'woodworking': r'wood|carpent|cabinet',
    'electronics': r'electronic|arduino|solder|circuit|sensor|raspberry pi',
    '3d_printing': r'3\s*d[ -]*print|filament|\bfusion 360\b',
    'laser_cutting': r'laser',
    'textiles': r'textile|sew|fabric|quilt|embroider',
    'metalwork': r'metal|weld|lathe|steel',
    'software': r'software|python|coding|programming',
    'repair': r'repair|fix|restore',
}


def string(value):
    return value.strip() if isinstance(value, str) else ''


def mapping(value):
    return value if isinstance(value, dict) else {}


def array(value):
    return value if isinstance(value, list) else []


def timestamp(value):
    parsed = datetime.fromisoformat(string(value).replace('Z', '+00:00'))
    if parsed.utcoffset() is None:
        raise ValueError('submitted_at needs a time-zone offset')
    return parsed


def identity_keys(person):
    email = string(person.get('email')).casefold()
    phone = re.sub(r'\D', '', string(person.get('phone')))
    if email:
        yield ('email', email)
    if phone:
        yield ('phone', phone)


def load_applications(path):
    rejected = []
    valid = []
    seen = set()
    with path.open('rb') as source:
        for number, line in enumerate(source, 1):
            app_id = ''
            try:
                item = json.loads(line)
                if not isinstance(item, dict):
                    raise ValueError('expected a JSON object')
                app_id = string(item.get('application_id'))
                if not app_id:
                    raise ValueError('application_id is required')
                if app_id in seen:
                    raise ValueError('duplicate application_id')
                person = mapping(item.get('applicant'))
                if not string(person.get('name')):
                    raise ValueError('applicant name is required')
                contacts = list(identity_keys(person))
                if not contacts:
                    raise ValueError('applicant email or phone is required')
                areas = item.get('requested_areas')
                if not isinstance(areas, list) or not areas or any(not string(a) for a in areas):
                    raise ValueError('requested_areas must contain area IDs')
                try:
                    submitted = timestamp(item.get('submitted_at'))
                except ValueError as error:
                    raise ValueError('invalid submitted_at or missing time-zone offset') from error
            except (ValueError, UnicodeError) as error:
                rejected.append((number, app_id, str(error)))
                continue
            seen.add(app_id)
            item['application_id'] = app_id
            item['requested_areas'] = list(dict.fromkeys(map(string, areas)))
            valid.append((submitted, number, item, contacts))

    # An application can connect earlier submissions through either contact.
    parents = list(range(len(valid)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    owners = {}
    for index, (_, _, _, contacts) in enumerate(valid):
        for contact in contacts:
            other = owners.setdefault(contact, index)
            parents[root(index)] = root(other)

    winners = {}
    for index, row in enumerate(valid):
        group = root(index)
        if group not in winners or row[:2] > valid[winners[group]][:2]:
            winners[group] = index
    current, superseded = [], []
    for index, (_, _, item, _) in enumerate(valid):
        winner = winners[root(index)]
        if winner == index:
            current.append(item)
        else:
            superseded.append((item['application_id'], valid[winner][2]['application_id']))
    return current, rejected, superseded


def check_age(item, area, as_of):
    person = item['applicant']
    dob = string(person.get('date_of_birth'))
    if dob:
        try:
            birth = date.fromisoformat(dob)
            if birth > as_of:
                raise ValueError('future date')
        except ValueError:
            return 'unclear', 'Date of birth is invalid'
        age = as_of.year - birth.year - ((as_of.month, as_of.day) < (birth.month, birth.day))
        source = 'date of birth'
    else:
        age = person.get('stated_age')
        if isinstance(age, str) and age.strip().isascii() and age.strip().isdecimal():
            age = int(age.strip())
        if type(age) is not int or age < 0:
            return 'unclear', 'No usable age information'
        source = 'stated age'
    if age < area['min_age']:
        return 'fail', f'Age {age} from {source} is below {area["min_age"]}'
    threshold = area.get('guardian_below')
    if threshold is not None and age < threshold and not string(mapping(item.get('guardian')).get('name')):
        return 'fail', f'Age {age} from {source} requires a named guardian'
    return 'pass', f'Age {age} from {source} meets the age and guardian rules'


def check_induction(item, area, as_of):
    entries = item.get('inductions', [])
    if not isinstance(entries, list):
        return 'unclear', 'Induction records are malformed'
    invalid = False
    for record in entries:
        if not isinstance(record, dict):
            invalid = True
            continue
        if record.get('induction') != area['induction']:
            continue
        try:
            completed = date.fromisoformat(string(record.get('completed_on')))
            try:
                expiry = completed.replace(year=completed.year + 1)
            except ValueError:
                expiry = completed.replace(year=completed.year + 1, day=28)
        except (ValueError, OverflowError):
            invalid = True
            continue
        if completed > as_of:
            invalid = True
        elif as_of < expiry:
            return 'pass', f'{area["induction"]} is valid until {expiry}'
    if invalid:
        return 'unclear', 'Induction records include an unusable entry'
    return 'fail', f'No current {area["induction"]} on record'


def interval(day, start, end, monday, zone):
    weekday = DAYS.index(string(day).casefold()[:3])
    day_date = monday + timedelta(days=weekday)
    clock = []
    for value in (start, end):
        if not re.fullmatch(r'[0-9]{2}:[0-9]{2}', string(value)):
            raise ValueError('expected HH:MM')
        clock.append(time.fromisoformat(value))
    first, last = clock
    finish_date = day_date + timedelta(days=last < first)
    return tuple(
        datetime.combine(on, at, zone).astimezone(timezone.utc)
        for on, at in ((day_date, first), (finish_date, last))
    )


def check_availability(item, area, as_of, slot_zone):
    availability = mapping(item.get('availability'))
    try:
        app_zone = ZoneInfo(string(availability.get('timezone')))
    except (ValueError, ZoneInfoNotFoundError):
        return 'unclear', 'Applicant time zone is missing or invalid'
    windows = array(availability.get('windows'))
    if not windows:
        return 'unclear', 'No structured availability windows'
    monday = as_of - timedelta(days=as_of.weekday())
    slots = [
        interval(*slot, monday + timedelta(weeks=offset), slot_zone)
        for slot in area['open_slots'] for offset in (-1, 0, 1)
    ]
    longest = timedelta()
    invalid = False
    for window in windows:
        window = mapping(window)
        try:
            start, end = interval(window.get('day'), window.get('from'), window.get('to'), monday, app_zone)
        except ValueError:
            invalid = True
            continue
        for slot_start, slot_end in slots:
            longest = max(longest, min(end, slot_end) - max(start, slot_start))
    if longest >= timedelta(hours=1):
        return 'pass', f'Longest overlap: {int(longest.total_seconds() / 60)} minutes'
    if invalid:
        return 'unclear', 'An unusable availability window may affect the result'
    return 'fail', f'Longest overlap: {int(longest.total_seconds() / 60)} minutes; requires 60'


def check_application(item, config):
    as_of = date.fromisoformat(config['as_of'])
    slot_zone = ZoneInfo(config['slot_timezone'])
    areas = {area['area_id']: area for area in config['areas']}
    for area_id in item['requested_areas']:
        prefix = (item['application_id'], area_id)
        area = areas.get(area_id)
        if area is None:
            yield (*prefix, 'area_open', 'unclear', 'Unknown area')
        elif area['status'] != 'open':
            yield (*prefix, 'area_open', 'fail', f'Area status: {area["status"]}')
        else:
            yield (*prefix, 'area_open', 'pass', 'Area accepts new applications')
            yield (*prefix, 'age', *check_age(item, area, as_of))
            yield (*prefix, 'induction', *check_induction(item, area, as_of))
            yield (*prefix, 'availability', *check_availability(item, area, as_of, slot_zone))


def offline_draft(item):
    fields = {field: string(item.get(field)) for field in ('experience', 'project_idea')}
    tags = [tag for tag, pattern in TAGS.items()
            if any(re.search(pattern, value, re.I) for value in fields.values())]
    reasons = []
    if not fields['project_idea']:
        reasons.append('Project description is missing')
    if not tags:
        reasons.append('No supported topic could be identified from the supplied text')
    raw_idea = fields['project_idea']
    return {
        'application_id': item.get('application_id', item.get('sample_id')),
        'tags': tags,
        'summary': f'Applicant describes this project: {raw_idea[:180]}' if raw_idea
                   else 'The application does not include a project description.',
        'suggested_areas': [],
        'evidence': [{'field': 'project_idea', 'quote': raw_idea[:100]}] if raw_idea else [],
        'questions_for_staff': ['Ask the applicant to describe their project.'] if not raw_idea else [],
        'needs_review': bool(reasons),
        'review_reasons': reasons,
        'drafted_by': 'offline',
        'model': '',
    }


def write_csv(path, headers, rows):
    with path.open('w', encoding='utf-8', newline='') as output:
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)


def run(input_dir, output_dir, draft):
    if input_dir.resolve() == output_dir.resolve():
        raise ValueError('Choose an output folder separate from the supplied data')
    config = json.loads((input_dir / 'areas.json').read_text(encoding='utf-8'))
    current, rejected, superseded = load_applications(input_dir / 'applications.jsonl')
    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / 'rejected.csv', ('line_number', 'application_id', 'reason'), rejected)
    write_csv(output_dir / 'superseded.csv', ('application_id', 'replaced_by'), superseded)
    write_csv(output_dir / 'rule_checks.csv', ('application_id', 'area_id', 'check', 'result', 'detail'),
              (row for item in current for row in check_application(item, config)))
    with (output_dir / 'drafts.jsonl').open('w', encoding='utf-8') as output:
        for item in current:
            output.write(json.dumps(draft(item), ensure_ascii=False) + '\n')
    return len(current), len(rejected), len(superseded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    draft = offline_draft
    if not args.offline:
        from drafting import ModelDrafter

        config = json.loads((args.input / 'areas.json').read_text(encoding='utf-8'))
        try:
            draft = ModelDrafter(area['area_id'] for area in config['areas'])
        except ValueError as error:
            parser.error(str(error))
    current, rejected, superseded = run(args.input, args.output, draft)
    print(f'{current} current, {rejected} rejected, {superseded} superseded')
    if not args.offline:
        with (args.output / 'drafts.jsonl').open(encoding='utf-8') as drafts:
            fallback_count = sum(json.loads(line)['drafted_by'] != 'llm' for line in drafts)
        if fallback_count:
            print(f'{fallback_count} drafts used offline fallback. Check the draft review reasons.')
        if current and fallback_count == current:
            parser.exit(1, 'No model-backed drafts were generated. Check the endpoint settings.\n')


if __name__ == '__main__':
    main()
