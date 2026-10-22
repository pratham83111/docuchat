from types import SimpleNamespace

from eval.judge import Verdict, is_refusal, judge_answer, parse_verdict


def test_is_refusal():
    assert is_refusal("I could not find the CEO’s name in the provided documents.")
    assert not is_refusal("Express shipping costs $15 [1].")
    assert not is_refusal("You can find the policy on page 1.")


def test_parse_verdict_plain_fenced_and_prose():
    assert parse_verdict('{"faithful": true, "relevant": false}') == Verdict(True, False)
    assert parse_verdict('```json\n{"faithful": false, "relevant": true}\n```') == Verdict(False, True)
    text = 'Thinking {"faithful": false, "relevant": false} hmm.\nFinal: {"faithful": true, "relevant": true}'
    assert parse_verdict(text) == Verdict(True, True)


def test_parse_verdict_rejects_bad_input():
    assert parse_verdict('{"faithful": true}') is None
    assert parse_verdict('{"faithful": "yes", "relevant": true}') is None
    assert parse_verdict("no json here") is None


def _fake_client(replies):
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        content = replies[len(calls) - 1]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client, calls


def test_judge_retries_parse_once_then_succeeds():
    client, calls = _fake_client(["garbage", '{"faithful": true, "relevant": true}'])
    v = judge_answer("q", "ref", "ans", [{"doc_name": "d", "page": 1, "text": "t"}], client=client)
    assert v == Verdict(True, True)
    assert len(calls) == 2


def test_judge_returns_none_after_two_garbage():
    client, calls = _fake_client(["garbage", "more garbage"])
    assert judge_answer("q", "ref", "ans", [], client=client) is None
    assert len(calls) == 2


def test_judge_call_uses_judge_model_at_temperature_zero():
    from app.config import settings

    client, calls = _fake_client(['{"faithful": true, "relevant": true}'])
    judge_answer("q", "ref", "ans", [], client=client)
    assert calls[0]["model"] == settings.judge_model
    assert calls[0]["temperature"] == 0
    assert calls[0]["max_tokens"] == 2048
