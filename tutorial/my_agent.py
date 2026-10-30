"""Stand-in for your AI agent.

It is plain if/else so the tutorial runs with no API key. In real use you would
call a model here. agent-eval does not care which — it only needs a callable
that takes a string and returns a string.
"""


def agent(question: str) -> str:
    q = question.lower()
    if "refund" in q:
        return "You can get a refund within 30 days."
    if "shipping" in q:
        return "Shipping takes 3-5 days."
    return "Let me get a human to help."
