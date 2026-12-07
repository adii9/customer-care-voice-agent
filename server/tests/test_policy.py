import pytest

from app.care.policy import EscalationGuard
from app.care.session import Assessment, CareSession
from app.observability.masking import mask_text


def kinds(text):
    g = EscalationGuard(CareSession())
    return {t.kind for t in g.check_utterance(text)}, g


@pytest.mark.parametrize("text", [
    "There's smoke coming from the charger", "the cable is sparking", "I got an electric shock from the plug",
    "my brakes failed on the highway", "चार्जर से धुआं निकल रहा है", "charger mein aag lag gayi",
])
def test_safety_is_immediate_and_urgent(text):
    found, g = kinds(text)
    assert "safety" in found and g.must_escalate and g.strongest().priority == "urgent"


@pytest.mark.parametrize("text", ["I will send a legal notice", "my lawyer will handle this", "see you in consumer court"])
def test_legal(text):
    found, g = kinds(text)
    assert "legal" in found and g.must_escalate


@pytest.mark.parametrize("text", ["let me talk to a human", "I want to speak to a manager", "are you a real person"])
def test_human_request(text):
    assert "human" in kinds(text)[0]


def test_refund_is_advise_not_immediate():
    found, g = kinds("I want my money back")
    assert "compensation" in found and not g.must_escalate and g.pending


@pytest.mark.parametrize("text", ["My delivery is late", "The app keeps logging me out", "what is the battery warranty",
                                  "the car's AC fires up slowly"])
def test_ordinary_complaints_do_not_trigger(text):
    found, g = kinds(text)
    assert not ({"safety", "legal", "human", "compensation"} & found) and not g.must_escalate


def test_abuse_once_is_noted_twice_escalates():
    g = EscalationGuard(CareSession())
    assert not g.check_utterance("this is useless")
    assert {t.kind for t in g.check_utterance("useless pathetic service")} == {"frustration"}


def test_low_confidence_twice_escalates():
    s = CareSession()
    g = EscalationGuard(s)
    s.update_assessment(Assessment(confidence=0.3))
    assert not g.check_assessment()
    s.update_assessment(Assessment(confidence=0.4))
    assert [t.kind for t in g.check_assessment()] == ["confusion"]


def test_unclear_speech_three_times_escalates():
    g = EscalationGuard(CareSession())
    assert g.unclear_speech() is None and g.unclear_speech() is None
    assert g.unclear_speech().kind == "confusion"


def test_notes_are_given_once_then_reminded():
    g = EscalationGuard(CareSession())
    g.check_utterance("I want a refund")
    assert len(g.take_notes()) == 1
    assert g.take_notes()  # still pending: reminded on the next turn


def test_masking():
    text = "call me on +91 98450 11001 or a@b.com, card 4111 1111 1111 1111, VIN MA1VS26EV00012345, on 2026-12-08"
    masked = mask_text(text)
    assert "98450 11001" not in masked and "1001" in masked
    assert "[email]" in masked and "[card]" in masked and "MA1VS26EV00012345" not in masked
    assert "2026-12-08" in masked
