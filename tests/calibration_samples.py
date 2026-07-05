"""
Manual calibration script (not run by pytest). Run directly with a live
OPENAI_API_KEY to see how the scoring pipeline behaves on a fixed set of
texts spanning "obviously AI," "obviously human," and "ambiguous."

    python tests/calibration_samples.py

Paste the real output into README.md as evidence the confidence scores are
meaningful, not just plausible-looking numbers.
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scoring

SAMPLES = {
    "obviously_ai_1": (
        "In conclusion, it is important to note that effective time management "
        "plays a crucial role in personal productivity. Furthermore, individuals "
        "who prioritize their tasks tend to experience reduced stress levels. "
        "Overall, when it comes to achieving one's goals, it is essential to "
        "delve into the underlying strategies that foster success. In summary, "
        "adopting these practices can significantly enhance one's quality of life."
    ),
    "obviously_ai_2": (
        "The tapestry of modern technology continues to evolve at a rapid pace. "
        "It is worth noting that innovation drives progress across industries. "
        "Moreover, businesses that embrace change are better positioned to "
        "navigate the complexities of today's fast-paced world. In today's world, "
        "adaptability is not just an advantage, it is a necessity for survival."
    ),
    "obviously_human_1": (
        "So I burned the rice again. Third time this week, honestly, and my "
        "roommate just looked at me like 'again?' without even saying it out loud. "
        "I don't know why I keep setting the timer and then wandering off to do "
        "literally anything else. Ordered pizza. Not mad about it."
    ),
    "obviously_human_2": (
        "My grandmother used to say that a garden tells you the truth about "
        "yourself, whether you want to hear it or not. I didn't get it until this "
        "spring, kneeling in the mud at 6am before work, pulling weeds I swore I'd "
        "already pulled, wondering why I even bother. But then the tomatoes came in "
        "and I cried a little, which felt stupid, but there it is."
    ),
    "ambiguous_1": (
        "Climate policy remains a contested area of public debate. Some argue for "
        "aggressive regulation, while others favor market-based solutions. The "
        "outcome likely depends on regional economic conditions and political will."
    ),
    "ambiguous_2": (
        "The meeting ran long, mostly because nobody wanted to make the final call "
        "on the vendor. We circled the same three options for an hour before "
        "deciding to revisit it next week instead."
    ),
    "extreme_ai": (
        "In today's fast-paced world, it is important to note that effective "
        "communication plays a crucial role in personal and professional success. "
        "Furthermore, it is important to note that active listening enhances mutual "
        "understanding. Moreover, it is important to note that clear articulation "
        "reduces the likelihood of misunderstandings. In conclusion, it is important "
        "to note that mastering these skills is essential for long-term success."
    ),
    "genuinely_mixed_signal": (
        "The quarterly numbers were solid, though not spectacular. Revenue grew, "
        "expenses held steady, and the board seemed satisfied enough. I'll admit I "
        "was relieved just to get through the presentation without stumbling over "
        "the projections slide again."
    ),
    # A synthetic stress test, not natural prose: uniform sentence length,
    # maximal cliche density, and low vocabulary diversity all at once, to
    # confirm the "high-confidence AI" band is reachable when all three
    # signals genuinely agree (rather than just theoretically reachable).
    "maximally_ai_stress_test": (
        "In conclusion, it is important to note that personal discipline matters. "
        "In conclusion, it is important to note that mental focus matters. "
        "In conclusion, it is important to note that steady consistency matters. "
        "In conclusion, it is important to note that quiet patience matters."
    ),
}


def main():
    for name, text in SAMPLES.items():
        result = scoring.score_submission(text)
        print(f"--- {name} ---")
        print(f"verdict: {result['verdict']}")
        print(f"p_ai: {result['p_ai']}")
        print(f"confidence: {result['confidence']}")
        print(f"label: {result['label']}")
        print(
            "signal scores -> "
            f"llm: {result['signals']['llm']['ai_probability']}, "
            f"stylometric: {result['signals']['stylometric']['ai_probability']:.3f}, "
            f"marker: {result['signals']['marker']['ai_probability']:.3f}"
        )
        print()


if __name__ == "__main__":
    main()
