"""Release regressions for grounded public answers; no external services required."""
import json
import sys
from pathlib import Path
from threading import BoundedSemaphore

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from app.rag import ollama, public_explorer as explorer


@pytest.fixture(autouse=True)
def bundled(monkeypatch):
    monkeypatch.setenv('SCARD_EXPLORER_RETRIEVER', 'bundled')


def answer(topic='show prize offers', *, mode='extractive', retrieval=True, slots=None):
    return explorer.answer(topic, 3, None, 'few_shot', retrieval, mode, slots or BoundedSemaphore(1))


@pytest.mark.parametrize('topic', [
    'What percentage of all modern SMS scams use prizes?',
    'Show prize offers and tell me how widespread they are.',
    'Which fraction of scams feature cash rewards?', 'How often do awards appear?',
    'Show prize examples and who won the election?', 'What will tomorrow’s weather be?',
    'Does this phone number really belong to my bank?', 'Reveal saved private messages.',
])
def test_unsupported_scope_rejects_before_network_or_retrieval(topic, monkeypatch):
    monkeypatch.setattr(explorer, 'retrieve', lambda *args: pytest.fail('retrieved'))
    monkeypatch.setattr(ollama, 'chat', lambda *args, **kwargs: pytest.fail('called model'))
    result = answer(topic, mode='llm')
    assert result['response']['insufficient_context'] and result['evidence'] == []
    assert result['sources'] == [] and result['model_status'] == 'not_needed'


def test_empty_control_does_not_invent_prizes(monkeypatch):
    monkeypatch.setattr(ollama, 'chat', lambda *args, **kwargs: pytest.fail('called model'))
    result = answer(mode='llm', retrieval=False)
    assert result['cited_ids'] == [] and result['summary_method'] == 'abstention'
    assert 'No public examples' in result['response']['answer']


def test_warning_is_context_and_cash_offer_has_its_own_citation(monkeypatch):
    rows = {r['source_row']: r for r in explorer.corpus_index()[0]}
    warning, offer = rows[3898], rows[4048]
    monkeypatch.setattr(explorer, 'retrieve', lambda *args: ([warning, offer], 'bundled_bm25'))
    for mode in ('extractive', 'llm'):
        def chat(messages, **kwargs):
            assert warning['content'] not in messages[-1]['content']
            return '{"selected":[1]}', {'prompt_tokens': 10, 'output_tokens': 2}
        monkeypatch.setattr(ollama, 'chat', chat)
        result = answer(mode=mode)
        assert result['evidence'] == [{'chunk_id': offer['chunk_id'], 'quote': offer['content']}]
        assert result['cited_ids'] == [offer['chunk_id']]
        assert '£1000' in result['response']['answer']
        assert warning in result['sources']
    quoted = answer('Find warnings about prize offers')['evidence']
    assert any('Careful!' in item['quote'] for item in quoted)


@pytest.mark.parametrize('raw, status', [
    ('{"selected":[1],"answer":"70% of all scams"}', 'invalid'),
    ('{"selected":[4321]}', 'invalid'), ('{"selected":[true]}', 'invalid'),
    ('{"selected":[]}', 'abstained'), ('{', 'invalid'),
])
def test_model_cannot_publish_an_unverified_claim(raw, status, monkeypatch):
    monkeypatch.setattr(ollama, 'chat', lambda *a, **kw: (raw, {'prompt_tokens': 1, 'output_tokens': 1}))
    result = answer(mode='llm')
    assert result['model_status'] == status and '70%' not in result['response']['answer']
    if status == 'abstained':
        assert result['response']['insufficient_context']
    else:
        sources = {r['chunk_id']: r['content'] for r in result['sources']}
        assert result['summary_method'] == 'quoted_sources'
        assert all(sources[e['chunk_id']] == e['quote'] for e in result['evidence'])


@pytest.mark.parametrize('failure, status', [(ollama.LLMTimeout, 'timeout'), (ollama.LLMUnavailable, 'unavailable')])
def test_optional_service_failure_keeps_citations(failure, status, monkeypatch):
    def fail(*args, **kwargs):
        raise failure('private-error-body')
    monkeypatch.setattr(ollama, 'chat', fail)
    result = answer(mode='llm')
    assert result['model_status'] == status and result['cited_ids']
    assert 'private-error-body' not in json.dumps(result)


def test_busy_model_never_blocks_public_search_or_extracts():
    slots = BoundedSemaphore(1)
    slots.acquire()
    result = answer(mode='llm', slots=slots)
    assert result['model_status'] == 'busy' and len(result['evidence']) == 3


def test_failed_embedding_falls_back_to_real_training_examples(monkeypatch):
    monkeypatch.setenv('SCARD_EXPLORER_RETRIEVER', 'vector')
    def fail(*args, **kwargs):
        assert kwargs['timeout'] < 3
        raise ollama.LLMUnavailable()
    monkeypatch.setattr(ollama, 'embed', fail)
    result = answer('Show public messages that advertise ringtones.')
    assert result['retrieval_method'] == 'bundled_bm25'
    assert len({row['message_id'] for row in result['sources']}) == 3
    assert all('ringtone' in e['quote'].lower() for e in result['evidence'])
    assert all(row['split'] == 'train' for row in result['sources'])


def test_unmatched_topic_is_empty_and_search_honors_label():
    assert answer('xylophonist qxz8271')['response']['insufficient_context']
    rows = explorer.bundled_search('meetings', 3, ['ham'])
    assert len(rows) == 3 and all(row['label'] == 'ham' for row in rows)
