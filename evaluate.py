"""Evaluate the same drafting implementation used by the pipeline."""

import argparse
import json
from collections import Counter
from itertools import combinations
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from drafting import ModelDrafter
from pipeline import offline_draft


def score(correct, denominator):
    return f'{correct}/{denominator} ({correct / denominator:.1%})' if denominator else 'n/a'


def evaluate(rows, draft, repeats):
    counts = Counter()
    mismatch = []
    elapsed = []
    for sample in rows:
        expected = set(sample['expected_tags'])
        expected_review = sample['expected_needs_review']
        predictions = []
        for repeat in range(1, repeats + 1):
            start = perf_counter()
            result = draft({key: sample[key] for key in ('sample_id', 'experience', 'project_idea')})
            elapsed.append(perf_counter() - start)
            tags, review = set(result['tags']), result['needs_review']
            counts[result['drafted_by']] += 1
            counts['exact'] += tags == expected
            counts['review'] += review == expected_review
            counts['tp'] += len(tags & expected)
            counts['fp'] += len(tags - expected)
            counts['fn'] += len(expected - tags)
            if tags != expected or review != expected_review:
                missing = ', '.join(sorted(expected - tags)) or '—'
                extra = ', '.join(sorted(tags - expected)) or '—'
                case = str(sample['sample_id']).replace('|', '/')
                mismatch.append(f'| {case} | {repeat} | {missing} | {extra} | {expected_review} → {review} |')
            predictions.append((tags, review, result['summary']))
        for first, second in combinations(predictions, 2):
            counts['pairs'] += 1
            counts['tag_changes'] += first[0] != second[0]
            counts['flag_changes'] += first[1] != second[1]
            counts['summary_changes'] += first[2] != second[2]
    total = len(elapsed)
    tp, fp, fn = (counts[key] for key in ('tp', 'fp', 'fn'))
    modes = ', '.join(f'{key}={counts[key]}' for key in ('llm', 'offline', 'offline_fallback'))
    report = [
        '# Draft evaluation', '',
        f'{len(rows)} labelled cases × {repeats} runs. Sources: {modes}.',
        f'Model: {getattr(draft, "model", "none")}', '',
        f'- Exact tag-set agreement: {score(counts["exact"], total)}',
        f'- Micro tag precision: {score(tp, tp + fp)}',
        f'- Micro tag recall: {score(tp, tp + fn)}',
        f'- Micro tag F1: {score(2 * tp, 2 * tp + fp + fn)}',
        f'- Review flag agreement: {score(counts["review"], total)}',
        f'- Run pairs with different tags: {score(counts["tag_changes"], counts["pairs"])}',
        f'- Run pairs with different review flags: {score(counts["flag_changes"], counts["pairs"])}',
        f'- Run pairs with different summaries: {score(counts["summary_changes"], counts["pairs"])}',
        f'- Draft latency: mean {mean(elapsed) * 1000:.2f} ms, median {median(elapsed) * 1000:.2f} ms, '
        f'max {max(elapsed) * 1000:.2f} ms',
        '', '## Cases with mismatches', '',
        '| Sample | Run | Missing tags | Extra tags | Review flag (expected → actual) |',
        '| --- | ---: | --- | --- | --- |',
        *mismatch,
    ]
    return '\n'.join(report) + '\n', counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', default=Path('output/eval.md'), type=Path)
    parser.add_argument('--runs', type=int, default=2)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    if args.runs < 2:
        parser.error('--runs must be at least 2')
    entries = [json.loads(line) for line in
               (args.input / 'labelled_sample.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    if not entries:
        parser.error('No labelled samples')
    draft = offline_draft
    if not args.offline:
        config = json.loads((args.input / 'areas.json').read_text(encoding='utf-8'))
        try:
            draft = ModelDrafter(area['area_id'] for area in config['areas'])
        except ValueError as error:
            parser.error(str(error))
    report, counts = evaluate(entries, draft, args.runs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding='utf-8')
    print(args.output)
    if not args.offline and not counts['llm']:
        parser.exit(1, 'Evaluation contains only offline fallback drafts. Check the endpoint settings.\n')


if __name__ == '__main__':
    main()
