import os
from dotenv import load_dotenv

load_dotenv()

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
OPENAI_MODEL = "gpt-4o-mini"

DB_PATH = os.environ.get("PROVENANCE_DB_PATH", "provenance.db")

# Signal weights (must sum to 1.0 when all three signals are available).
# LLM gets the most weight because it captures holistic semantic/stylistic
# coherence that the two structural heuristics can't see. Stylometrics and
# markers are weighted lower individually but together give the ensemble
# robustness against the LLM signal being wrong or unavailable.
SIGNAL_WEIGHTS = {
    "llm": 0.5,
    "stylometric": 0.3,
    "marker": 0.2,
}

# Confidence bands are intentionally ASYMMETRIC: it takes a higher p_ai to
# accuse content of being AI-generated than it does to clear it as human.
# A false positive (flagging a human's work as AI) is worse than a false
# negative on a creative-writing platform, so the "uncertain" band is wider
# on the AI side than the human side.
AI_THRESHOLD = 0.75
HUMAN_THRESHOLD = 0.30

# Rate limiting for POST /submissions, keyed by remote IP.
# 10/minute: a legitimate creator drafting/resubmitting rarely exceeds a
# handful of submissions per minute; this still blocks scripted burst-flooding.
# 100/day: caps sustained scraping/abuse from one source across a session
# without punishing a genuinely prolific single user.
RATE_LIMIT_SUBMISSIONS = "10 per minute;100 per day"
