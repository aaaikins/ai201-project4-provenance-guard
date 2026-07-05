import signals


def test_stylometric_signal_flags_uniform_text_as_more_ai_like():
    uniform = "This is a sentence. This is a sentence. This is a sentence too. This is a sentence again."
    varied = (
        "Rain hit the window. I didn't expect the storm to last so long, and honestly, "
        "by the third hour I'd stopped caring whether the power came back on at all."
    )
    uniform_score, _ = signals.stylometric_signal(uniform)
    varied_score, _ = signals.stylometric_signal(varied)
    assert uniform_score > varied_score


def test_stylometric_signal_short_text_returns_neutral():
    score, details = signals.stylometric_signal("Too short.")
    assert score == 0.5
    assert details["note"] == "insufficient_length_for_stylometrics"


def test_marker_signal_detects_cliche_phrases():
    text = (
        "In conclusion, it is important to note that, furthermore, this delves into "
        "the tapestry of modern life. In summary, when it comes to progress, this "
        "plays a crucial role."
    )
    score, details = signals.marker_signal(text)
    assert score > 0.5
    assert len(details["matched_phrases"]) >= 3


def test_marker_signal_clean_text_scores_low():
    text = "I walked the dog this morning and it started to rain halfway through."
    score, details = signals.marker_signal(text)
    assert score == 0.0
    assert details["matched_phrases"] == []


def test_llm_signal_returns_none_without_api_key(monkeypatch):
    monkeypatch.setattr("config.OPENAI_API_KEY", None)
    score, details = signals.llm_signal("some text")
    assert score is None
    assert details["error"] == "no_api_key"
