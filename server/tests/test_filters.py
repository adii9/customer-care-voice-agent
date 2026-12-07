from pipecat.frames.frames import TranscriptionFrame, TTSSpeakFrame
from pipecat.tests.utils import run_test

from app.language import phrase
from app.voice.filters import UnclearSpeechFilter, is_unclear


def tf(text: str) -> TranscriptionFrame:
    return TranscriptionFrame(text=text, user_id="caller", timestamp="t")


def test_is_unclear():
    assert is_unclear("")
    assert is_unclear(" . ")
    assert is_unclear("a")
    assert is_unclear("Thanks for watching!")
    assert not is_unclear("hi")
    assert not is_unclear("हाँ")
    assert not is_unclear("Thank you")


async def test_clear_transcription_passes_through():
    down, _ = await run_test(UnclearSpeechFilter(current_language=lambda: "en"), frames_to_send=[tf("Where is my order?")],
                             expected_down_frames=[TranscriptionFrame])
    assert down[0].text == "Where is my order?"


async def test_single_unclear_is_dropped():
    await run_test(UnclearSpeechFilter(current_language=lambda: "en"), frames_to_send=[tf(".")], expected_down_frames=[])


async def test_two_unclear_in_a_row_asks_to_repeat_in_the_calls_current_language():
    # The phrase follows the call's current language (the language of the agent's last reply).
    down, _ = await run_test(
        UnclearSpeechFilter(current_language=lambda: "hi"),
        frames_to_send=[tf("hello there"), tf("."), tf("")],
        expected_down_frames=[TranscriptionFrame, TTSSpeakFrame],
    )
    assert down[1].text == phrase("repeat", "hi")


async def test_clear_turn_resets_counter():
    await run_test(
        UnclearSpeechFilter(current_language=lambda: "en"),
        frames_to_send=[tf("."), tf("hello"), tf(".")],
        expected_down_frames=[TranscriptionFrame],
    )


def test_lone_digit_is_clear():
    assert not is_unclear("1")
    assert not is_unclear("5.")


async def test_first_two_unclear_use_default_language_phrase():
    down, _ = await run_test(
        UnclearSpeechFilter(current_language=lambda: "en"),
        frames_to_send=[tf("."), tf("")],
        expected_down_frames=[TTSSpeakFrame],
    )
    assert down[0].text == phrase("repeat", "en")


async def test_streak_resets_after_repeat_prompt():
    await run_test(
        UnclearSpeechFilter(current_language=lambda: "en"),
        frames_to_send=[tf("."), tf(""), tf(".")],
        expected_down_frames=[TTSSpeakFrame],
    )


async def test_repeat_prompts_are_reported_to_the_guard():
    calls = []

    async def on_unclear():
        calls.append(1)

    await run_test(UnclearSpeechFilter(current_language=lambda: "en", on_unclear=on_unclear),
                   frames_to_send=[tf("."), tf("")], expected_down_frames=[TTSSpeakFrame])
    assert calls == [1]
