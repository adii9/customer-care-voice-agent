import re

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_LATIN = re.compile(r"[A-Za-z]")

LANGUAGE_NAMES = {"en": "English", "hi": "Hindi"}

PHRASES: dict[str, dict[str, str]] = {
    "fallback": {
        "en": "Sorry, I'm having trouble right now. Please try again shortly.",
        "hi": "माफ़ कीजिए, अभी कुछ दिक्कत आ रही है। कृपया थोड़ी देर बाद फिर से कोशिश करें।",
    },
    "repeat": {
        "en": "Sorry, I didn't catch that. Could you please repeat?",
        "hi": "माफ़ कीजिए, मैं ठीक से सुन नहीं पाई। क्या आप दोबारा बोल सकते हैं?",
    },
    "goodbye": {
        "en": "We've reached the time limit for this call. Thank you for calling, goodbye!",
        "hi": "इस कॉल का समय पूरा हो गया है। कॉल करने के लिए धन्यवाद, नमस्ते!",
    },
}


def detect_language(text: str) -> str:
    """Return "hi" when Devanagari letters are at least as common as Latin letters."""
    devanagari = len(_DEVANAGARI.findall(text))
    latin = len(_LATIN.findall(text))
    return "hi" if devanagari > 0 and devanagari >= latin else "en"


def phrase(key: str, language: str) -> str:
    options = PHRASES[key]
    return options.get(language, options["en"])
