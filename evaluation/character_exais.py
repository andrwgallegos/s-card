"""Compare the two frozen character readers on the output of prepare_exais.py.

Only summary counts go to disk. The input to Node stays in memory.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'https://github.com/AbayomiAlli/SMS-Spam-Dataset/tree/228408132fe5ab4edd884e8111c693bc1eabe385'
SOURCE_SHA = '5911f5bb8ec6a6bf29068de1a44f27cad660d2334a446f2e3cf11220d8bdf222'
HOLDOUT_SHA = '96b3e9e69be5dd6e87fd4a8643f6b25bb4ca735f02f2c48191e3fc9ac02dfe39'


def evaluate(source):
    checksum = hashlib.sha256(source.read_bytes()).hexdigest()
    if checksum != HOLDOUT_SHA:
        raise ValueError('Expected the pinned output of prepare_exais.py')
    with source.open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    if {row['label'] for row in rows} != {'ham', 'spam'} or not all(row['text'].strip() for row in rows):
        raise ValueError('Invalid class or empty message in the prepared holdout')
    result = {
        'source_url': SOURCE, 'source_zip_sha256': SOURCE_SHA, 'evaluated_csv_sha256': checksum,
        'sample_n': len(rows),
        'scope': ('Historical English-context SMS from one Nigerian university community (20 contributors, observed years 2010–2016). '
                  'Contact details are masked before scoring. Different people and message mix from the original training corpus. '
                  'Each denominator includes messages the reader sent to review. '
                  'Results describe the prepared unique examples, not the frequency in ordinary inboxes.'),
        'by_original_label': {}
    }
    for label in ('ham', 'spam'):
        texts = [r['text'] for r in rows if r['label'] == label]
        scored = subprocess.run(
            ['node', str(ROOT / 'evaluation/compare_character_external.mjs')], input=json.dumps(texts),
            text=True, capture_output=True, check=True
        )
        paired = json.loads(scored.stdout)
        for profile in paired['profiles'].values():
            if sum(sum(row.values()) for row in profile['incumbent_to_candidate'].values()) != len(texts):
                raise ValueError('Paired counts do not cover the selected messages')
        for side in ('incumbent', 'candidate'):
            if result.setdefault(side, paired[side]) != paired[side]:
                raise ValueError('Model artifact changed during scoring')
        result['by_original_label'][label] = {'n': len(texts), 'profiles': paired['profiles']}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Prepared, de-duplicated CSV from prepare_exais.py')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(evaluate(args.source), indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
