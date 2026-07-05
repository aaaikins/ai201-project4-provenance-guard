import scoring


def _signals(llm=None, stylometric=0.5, marker=0.5):
    return {
        "llm": {"ai_probability": llm, "details": {}},
        "stylometric": {"ai_probability": stylometric, "details": {}},
        "marker": {"ai_probability": marker, "details": {}},
    }


def test_combine_signals_weighted_average():
    results = _signals(llm=1.0, stylometric=1.0, marker=1.0)
    assert scoring.combine_signals(results) == 1.0


def test_combine_signals_redistributes_weight_when_llm_missing():
    results = _signals(llm=None, stylometric=0.8, marker=0.2)
    p_ai = scoring.combine_signals(results)
    # weights renormalize to stylometric 0.6, marker 0.4 of remaining 0.5 total
    expected = 0.8 * (0.3 / 0.5) + 0.2 * (0.2 / 0.5)
    assert abs(p_ai - expected) < 1e-6


def test_classify_high_ai():
    assert scoring.classify(0.95) == scoring.VERDICT_AI


def test_classify_high_human():
    assert scoring.classify(0.05) == scoring.VERDICT_HUMAN


def test_classify_uncertain_band():
    assert scoring.classify(0.51) == scoring.VERDICT_UNCERTAIN
    assert scoring.classify(0.5) == scoring.VERDICT_UNCERTAIN


def test_051_and_095_produce_different_labels():
    label_uncertain = scoring.build_label(0.51, scoring.classify(0.51))
    label_ai = scoring.build_label(0.95, scoring.classify(0.95))
    assert label_uncertain != label_ai
    assert "Uncertain Origin" in label_uncertain
    assert "Likely AI-Generated" in label_ai


def test_human_label_confidence_is_inverted():
    verdict = scoring.classify(0.1)
    assert verdict == scoring.VERDICT_HUMAN
    conf = scoring.confidence_for_display(0.1, verdict)
    assert conf == 0.9
