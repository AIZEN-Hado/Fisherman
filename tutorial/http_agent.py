"""Adapter for an agent that runs as a service in any language."""
import json
import urllib.request


def agent(question: str) -> str:
    req = urllib.request.Request(
        "http://127.0.0.1:9099/",
        data=json.dumps({"message": question}).encode(),
        headers={"content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["reply"]
