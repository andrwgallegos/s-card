"""Compare frozen character readers on a source held out from all model development."""
import argparse
import csv
import hashlib
import json
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ml'))
from transfer_data import checked, digest, families, template

SOURCE = 'https://doi.org/10.17632/znsk27yk3h.2'
CHECKSUM = '58ec802e4de8768643e3be0badbaedb3ae5017a273e8f3898e72f6a29cbc96ad'


def retained(source, excluded):
    grouped = defaultdict(list)
    audit = Counter()
    with checked(source, CHECKSUM).open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            audit['source_rows'] += 1
            text = row['message'].strip()
            letters = [c for c in text if c.isalpha()]
            if not letters or any('LATIN' not in unicodedata.name(c, '') for c in letters):
                audit['other_script_or_no_letters'] += 1
                continue
            key = template(text)
            if not key:
                audit['no_usable_template'] += 1
                continue
            grouped[key].append(({'scam': 'spam', 'ham': 'ham'}[row['label'].strip().lower()], text))

    joined = families(set(grouped) | excluded)
    blocked = {joined[k] for k in excluded}
    groups = defaultdict(list)
    for key, rows in grouped.items():
        if joined[key] in blocked:
            audit['overlap_rows'] += len(rows)
        else:
            groups[joined[key]].extend(rows)
    examples = {'spam': [], 'ham': []}
    for group in groups.values():
        if len({label for label, _ in group}) > 1:
            audit['conflicting_rows'] += len(group)
            continue
        label, text = min(group, key=lambda item: digest(item[1]))
        examples[label].append(text)
        audit['other_rows_in_same_family'] += len(group) - 1
    return examples, dict(audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Original Ahmed and Islam version 2 CSV')
    parser.add_argument('excluded', type=Path, help='Evaluation exclusion templates from train_transfer.py')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    blocked = set(args.excluded.read_text(encoding='utf-8').splitlines())
    if not blocked:
        raise ValueError('The training exclusion list is empty')
    examples, counts = retained(args.source, blocked)
    report = {
        'source': SOURCE, 'source_sha256': CHECKSUM,
        'exclusion_file_sha256': hashlib.sha256(args.excluded.read_bytes()).hexdigest(),
        'scope': 'Ahmed and Islam (2025), labeled financial scam and ordinary messages. Source includes SMS, email and chats without a row-level channel; Latin-script subset, one example per retained template family. Review stays in the denominator. Not an estimate of performance on a modern SMS inbox.',
        'filter_counts': counts, 'by_original_label': {}
    }
    for label, texts in examples.items():
        paired = subprocess.run(
            ['node', str(ROOT / 'evaluation/compare_character_external.mjs')],
            input=json.dumps(texts), text=True, capture_output=True, check=True)
        results = json.loads(paired.stdout)
        for name in ('incumbent', 'candidate'):
            if report.setdefault(name, results[name]) != results[name]:
                raise ValueError('Weights changed during evaluation')
        for profile in results['profiles'].values():
            if sum(sum(row.values()) for row in profile['incumbent_to_candidate'].values()) != len(texts):
                raise ValueError('Incomplete paired counts')
        report['by_original_label'][label] = {'n': len(texts), 'profiles': results['profiles']}
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
