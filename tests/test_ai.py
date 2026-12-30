import pytest
import requests

from swiftship import ai, write_up


@pytest.fixture
def facts(full):
    return write_up.root_cause(full, write_up.top_exceptions(full)[0])  # ORD-1019


def test_an_answer_with_the_right_values_is_used(facts):
    answer = ("ORD-1019 arrived five days late, on December 14, 2026. It sat at Reno NV for one hundred and twenty-four hours "
              "with Meridian Cargo. No one scanned it. You owe the customer $1,445.04.")
    assert ai.diagnose(facts, lambda f: answer)[0] == answer


@pytest.mark.parametrize("answer,wrong", [
    ("ORD-1019 costs $1,445.", "$1445"), ("ORD-1016 is late.", "ORD-1016"), ("INV-5099 is wrong.", "INV-5099"),
    ("It was six days late.", "6"), ("It sat for seventy hours.", "70"), ("It sat for ninety-three hours.", "93"),
    ("You owe seven hundred eighty-six dollars.", "786"), ("It arrived on 15 Dec.", "15"),
    ("Kestrel Express lost it.", "Kestrel Express")])
def test_a_wrong_value_means_the_template_stays(facts, answer, wrong):
    text, note = ai.diagnose(facts, lambda f: answer)
    assert text == "" and note.endswith(f"Not in the records: {wrong}.")


def test_no_answer_means_the_template_stays(facts, monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError
    monkeypatch.setattr(requests, "post", fail)
    assert ai.diagnose(facts, lambda f: ai.ask(f, "key")) == ("", "The AI service did not answer, so this is the template.")


@pytest.mark.parametrize("status,steps", [("incomplete", [{"type": "thought"}]), ("completed", [])])
def test_half_an_answer_is_not_used(monkeypatch, status, steps):
    reply(monkeypatch, {"status": status, "steps": steps})
    with pytest.raises(ValueError):
        ai.ask("facts", "key")


def test_the_answer_is_read_without_the_thinking(monkeypatch):
    reply(monkeypatch, {"status": "completed", "steps": [
        {"type": "thought", "summary": []}, {"type": "model_output", "content": [{"type": "text", "text": "It was late."}]}]})
    assert ai.ask("facts", "key") == "It was late."


@pytest.mark.parametrize("busy,answer", [(2, "It was late."), (3, "")])
def test_a_busy_service_is_asked_three_times(monkeypatch, busy, answer):
    reply(monkeypatch, {"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": "It was late."}]}]}, busy)
    monkeypatch.setattr(ai, "sleep", lambda seconds: None)
    assert ai.diagnose("facts", lambda f: ai.ask(f, "key"))[0] == answer


def reply(monkeypatch, body, busy=0):
    codes = iter([503] * busy + [200])

    def post(*args, **kwargs):
        answer = requests.Response()
        answer.status_code = next(codes)
        answer.json = lambda: body
        return answer
    monkeypatch.setattr(requests, "post", post)
