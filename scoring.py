"""
Combines the three independent signals into one confidence score, classifies
it into a verdict via asymmetric bands, and renders the transparency label.
"""
import config
import signals as signal_fns

VERDICT_AI = "ai-generated"
VERDICT_HUMAN = "human-written"
VERDICT_UNCERTAIN = "uncertain"

LABEL_TEMPLATES = {
    VERDICT_AI: (
        "Likely AI-Generated (Confidence: {pct}%) — Our detection system found "
        "strong evidence that this content was created by an AI tool, based on "
        "writing style and pattern analysis."
    ),
    VERDICT_HUMAN: (
        "Likely Human-Written (Confidence: {pct}%) — Our detection system found "
        "strong evidence that this content was written by a human, based on "
        "writing style and pattern analysis."
    ),
    VERDICT_UNCERTAIN: (
        "Uncertain Origin (Confidence: {pct}%) — Our detection system could not "
        "confidently determine whether this content is AI-generated or "
        "human-written. This label reflects genuine uncertainty, not a "
        "negative judgment."
    ),
}


def run_signals(text, client_factory=None):
    """Runs all three signals over the same raw text and returns a dict."""
    llm_score, llm_details = signal_fns.llm_signal(text, client_factory=client_factory)
    stylometric_score, stylometric_details = signal_fns.stylometric_signal(text)
    marker_score, marker_details = signal_fns.marker_signal(text)

    return {
        "llm": {"ai_probability": llm_score, "details": llm_details},
        "stylometric": {"ai_probability": stylometric_score, "details": stylometric_details},
        "marker": {"ai_probability": marker_score, "details": marker_details},
    }


def combine_signals(signal_results):
    """
    Weighted sum of available signal scores. If a signal is unavailable
    (e.g. LLM call failed), its weight is redistributed proportionally
    across the remaining signals so the pipeline never hard-fails.
    """
    available = {
        name: result["ai_probability"]
        for name, result in signal_results.items()
        if result["ai_probability"] is not None
    }

    if not available:
        raise RuntimeError("No signals available to score this submission")

    total_weight = sum(config.SIGNAL_WEIGHTS[name] for name in available)
    p_ai = sum(
        available[name] * (config.SIGNAL_WEIGHTS[name] / total_weight)
        for name in available
    )
    return round(p_ai, 4)


def classify(p_ai):
    """Maps p_ai to a verdict using the asymmetric confidence bands."""
    if p_ai >= config.AI_THRESHOLD:
        return VERDICT_AI
    if p_ai <= config.HUMAN_THRESHOLD:
        return VERDICT_HUMAN
    return VERDICT_UNCERTAIN


def confidence_for_display(p_ai, verdict):
    """
    Confidence is always expressed as confidence *in the stated verdict*,
    not raw p_ai. For a human verdict, that's (1 - p_ai); for AI/uncertain
    verdicts, it's p_ai itself.
    """
    if verdict == VERDICT_HUMAN:
        return round(1 - p_ai, 4)
    return round(p_ai, 4)


def build_label(p_ai, verdict):
    display_confidence = confidence_for_display(p_ai, verdict)
    pct = round(display_confidence * 100)
    return LABEL_TEMPLATES[verdict].format(pct=pct)


def score_submission(text, client_factory=None):
    """Full pipeline: run signals -> combine -> classify -> label."""
    signal_results = run_signals(text, client_factory=client_factory)
    p_ai = combine_signals(signal_results)
    verdict = classify(p_ai)
    label = build_label(p_ai, verdict)
    display_confidence = confidence_for_display(p_ai, verdict)
    return {
        "verdict": verdict,
        "p_ai": p_ai,
        "confidence": display_confidence,
        "label": label,
        "signals": signal_results,
    }
