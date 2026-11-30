"""Run release checks through the FastAPI routes using the actual bundled corpus.

From the repository root: python scripts/check_showcase_explorer.py
Use --output path.json to save a new verification record. No external services
are used. Timings measure in-process HTTP, excluding container and network cost.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    os.environ.update(PROJECT_ROOT=str(ROOT), SCARD_PUBLIC_DB='sqlite',
                      SCARD_EXPLORER_RETRIEVER='bundled', BOOTSTRAP_DB='false')
    from fastapi.testclient import TestClient
    from app.main import app
    from app.rag.public_explorer import corpus_status

    questions = json.loads((ROOT / 'evaluation/explorer_questions.json').read_text())['questions']
    frozen = {r['chunk_id']: r for r in map(json.loads, (ROOT / 'data/processed/explorer/prepared_chunks.jsonl')
                                             .read_text(encoding='utf-8').splitlines())}
    checks = []
    with TestClient(app) as client:
        for retrieval in (True, False):
            for q in questions:
                start = time.perf_counter()
                response = client.post('/explorer/ask', json={'question': q['query'], 'label': q['label'],
                                                               'k': 3, 'use_retrieval': retrieval})
                elapsed = round(1000 * (time.perf_counter() - start), 2)
                response.raise_for_status()
                result = response.json()
                expected = not retrieval or q['expected_abstention_with_retrieval']
                assert result['response']['insufficient_context'] is expected, q['id']
                cards = {row['chunk_id']: row for row in result['sources']}
                assert len(result['sources']) == len({r['message_id'] for r in result['sources']})
                assert result['cited_ids'] == [e['chunk_id'] for e in result['evidence']]
                assert bool(result['evidence']) is not expected
                for item in result['evidence']:
                    source = cards[item['chunk_id']]
                    assert item['quote'] == source['content'] == frozen[item['chunk_id']]['content']
                    assert source['split'] == 'train' and (q['label'] == 'all' or source['label'] == q['label'])
                checks.append({'question_id': q['id'], 'query': q['query'], 'use_retrieval': retrieval,
                               'method': result['summary_method'], 'retriever': result['retrieval_method'],
                               'model_status': result['model_status'], 'abstained': expected,
                               'body_if_abstained': result['response']['answer'] if expected else None,
                               'sources': [{'source_row': cards[e['chunk_id']]['source_row'], **e}
                                           for e in result['evidence']], 'request_ms': elapsed})
    times = [c['request_ms'] for c in checks if c['sources']]
    record = {'timestamp_utc': datetime.now(timezone.utc).isoformat(), 'scope':
              'In-process FastAPI, default bundled retriever, extractive answers; no LLM or deployment benchmark.',
              'corpus': corpus_status(), 'questions': len(questions), 'requests': len(checks),
              'expected_abstentions_observed': sum(c['abstained'] for c in checks),
              'exact_quote_citation_pairs': sum(len(c['sources']) for c in checks),
              'median_answered_request_ms_including_first': round(statistics.median(times), 2), 'checks': checks}
    payload = json.dumps(record, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding='utf-8')
    else:
        print(payload, end='')


if __name__ == '__main__':
    main()
