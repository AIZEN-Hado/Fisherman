"""Same agent, but someone 'improved the wording'."""


def agent(question: str) -> str:
    q = question.lower()
    if "refund" in q:
        return "You can get a refund within a month."   # was "30 days"
    if "shipping" in q:
        return "Shipping takes 3-5 days."
    return "Let me get a human to help."
