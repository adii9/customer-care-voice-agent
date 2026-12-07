"""Short phrases spoken while a tool runs, so the caller never hears dead air on a lookup."""

import random

FILLERS: dict[str, list[str]] = {
    "en": [
        "One moment, let me check.",
        "Sure, let me look that up.",
        "Just a second, checking now.",
        "Give me a moment.",
    ],
    "hi": [
        # Gender-neutral on purpose: every agent says these, whatever its voice (the Sarvam voice is male).
        "एक सेकंड, चेक कर लेते हैं।",
        "ज़रा रुकिए, देख लेते हैं।",
        "बस एक पल दीजिए।",
        "एक मिनट, अभी पता करके बताते हैं।",
    ],
}


class FillerRotator:
    """Picks a filler for a language, never the same one twice in a row."""

    def __init__(self, rng: random.Random | None = None):
        self._rng = rng or random.Random()
        self._last: str | None = None

    def next(self, language: str) -> str:
        options = FILLERS.get(language) or FILLERS["en"]
        choices = [o for o in options if o != self._last] or options
        self._last = self._rng.choice(choices)
        return self._last
