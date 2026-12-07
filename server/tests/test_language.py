from app.language import detect_language, phrase


def test_english_text():
    assert detect_language("Where is my order?") == "en"


def test_hindi_text():
    assert detect_language("मेरा ऑर्डर कहाँ है?") == "hi"


def test_mostly_english_with_one_hindi_word_is_english():
    assert detect_language("Please check my order status, धन्यवाद") == "en"


def test_mostly_hindi_with_brand_name_is_hindi():
    assert detect_language("Acme का रिफंड कब आएगा?") == "hi"


def test_empty_defaults_to_english():
    assert detect_language("") == "en"


def test_phrase_lookup():
    assert phrase("repeat", "hi").startswith("माफ़")
    assert "repeat" in phrase("repeat", "en")


def test_phrase_unknown_language_falls_back_to_english():
    assert phrase("fallback", "fr") == phrase("fallback", "en")
