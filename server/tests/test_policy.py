import pytest

from app.care.policy import EscalationGuard
from app.care.session import Assessment, CareSession
from app.observability.masking import mask_text


def kinds(text):
    g = EscalationGuard(CareSession())
    return {t.kind for t in g.check_utterance(text)}, g


@pytest.mark.parametrize("text", [
    "There's smoke coming from the charger", "the cable is sparking", "I got an electric shock from the plug",
    "my brakes failed on the highway", "Die Wallbox raucht", "Mein Ladegerät brennt",
    "My battery is swelling and the car smells odd", "The car accelerated on its own on the highway",
    "I was in an accident this morning",
])
def test_safety_is_immediate_and_urgent(text):
    found, g = kinds(text)
    assert "safety" in found and g.must_escalate and g.strongest().priority == "urgent"


@pytest.mark.parametrize("text", ["I will send a legal notice", "my lawyer will handle this", "see you in court",
                                  "Mein Anwalt meldet sich", "I'm going to the Verbraucherzentrale"])
def test_legal(text):
    found, g = kinds(text)
    assert "legal" in found and g.must_escalate


@pytest.mark.parametrize("text", ["let me talk to a human", "I want to speak to a manager", "are you a real person",
                                  "put me through to a supervisor", "Ich möchte mit einem Menschen sprechen"])
def test_human_request(text):
    assert "human" in kinds(text)[0]


def test_refund_is_advise_not_immediate():
    found, g = kinds("I want my money back")
    assert "compensation" in found and not g.must_escalate and g.pending


@pytest.mark.parametrize("text", ["My delivery is late", "The app keeps logging me out", "what is the battery warranty",
                                  "the car's AC fires up slowly", "The app crashed when I tried remote climate",
                                  "My claim was rejected as accident damage", "I never had an accident",
                                  "My manager at work booked the car", "You hurt my trust", "My leather is tan"])
def test_ordinary_complaints_do_not_trigger(text):
    found, g = kinds(text)
    assert not ({"safety", "legal", "human", "compensation"} & found) and not g.must_escalate


def test_abuse_once_is_noted_twice_escalates():
    g = EscalationGuard(CareSession())
    assert not g.check_utterance("this is useless")
    assert {t.kind for t in g.check_utterance("useless pathetic service")} == {"frustration"}


def test_analyst_safety_flag_escalates_once():
    s = CareSession()
    g = EscalationGuard(s)
    s.update_assessment(Assessment(safety_concern=True))
    assert [t.kind for t in g.check_assessment()] == ["safety"] and g.must_escalate
    assert g.strongest().priority == "urgent"
    assert not g.check_assessment()  # already flagged: no repeat


def test_low_confidence_twice_escalates():
    s = CareSession()
    for t in ("my car", "it's the thing", "you know, the thing"):
        s.add_turn("caller", t)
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


def test_german_phone_number_is_not_a_card():
    found, _ = kinds("My number is +49 151 2330 3003")
    assert "sensitive" not in found
    assert "sensitive" in kinds("my card is 4111 1111 1111 1111")[0]


def test_masking():
    text = "call me on +49 151 4501 1001 or a@b.com, card 4111 1111 1111 1111, VIN WBY11CF02C0123456, on 2026-12-08"
    masked = mask_text(text)
    assert "4501 1001" not in masked and "1001" in masked
    assert "[email]" in masked and "[card]" in masked and "WBY11CF02C0123456" not in masked
    assert "2026-12-08" in masked


@pytest.mark.parametrize("text,ref", [
    ("Where is my car? Order 2041", "order ORD-2041"), ("The order number is 2041.", "order ORD-2041"),
    ("my wallbox CHG-7702 is sparking", "charger CHG-7702"), ("My number is 0151 4501 1001", "phone number 0151 4501 1001"),
    ("My car is late", None), ("It was due on 2026-11-20", None),
])
def test_spoken_reference(text, ref):
    from app.care.conversation import spoken_reference
    assert spoken_reference(text) == ref


def test_low_confidence_early_in_the_call_does_not_escalate():
    s = CareSession()
    s.add_turn("caller", "Can you tell me?")
    s.add_turn("caller", "uh.")
    g = EscalationGuard(s)
    s.update_assessment(Assessment(confidence=0.3))
    g.check_assessment()
    s.update_assessment(Assessment(confidence=0.3))
    assert not g.check_assessment() and not g.must_escalate


def test_asking_for_a_moment_is_a_pause_not_confusion():
    s = CareSession()
    for t in ("Can you tell me?", "uh.", "my car is"):
        s.add_turn("caller", t)
    g = EscalationGuard(s)
    s.update_assessment(Assessment(confidence=0.3))
    g.check_assessment()
    s.add_turn("caller", "Give me one moment.")
    g.check_utterance("Give me one moment.")
    assert any("asked for a moment" in n for n in g.take_notes())
    s.update_assessment(Assessment(confidence=0.3))
    assert not g.check_assessment() and not g.must_escalate
