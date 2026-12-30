import re

import requests

from .rules import CARRIERS

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = "gemini-3.5-flash-lite"
TASK = (
    "You explain one delivery or billing problem to a VP of Operations who is not technical. "
    "In 3 or 4 short sentences say what happened, the root cause, what it costs and what to do next. "
    "Use only the facts given. Copy every ID, amount, date and time exactly as written. "
    "Do not calculate, count, round or guess. Plain text in one paragraph, no headings or lists.")

DIGITS = {word: str(n) for n, word in enumerate("two three four five six seven eight nine ten".split(), 2)}
VALUE = re.compile(r"(?:ORD-|INV-|EVT-|\$)?\d[\d,]*(?:\.\d+)?")


def ask(facts, key):
    reply = requests.post(URL, timeout=20, headers={"x-goog-api-key": key, "Api-Revision": "2026-05-20"}, json={
        "model": MODEL, "system_instruction": TASK, "input": facts, "store": False,
        "generation_config": {"max_output_tokens": 1000}})
    reply.raise_for_status()
    answer = reply.json()
    text = " ".join(part["text"] for step in answer["steps"] if step["type"] == "model_output"
                    for part in step["content"] if part["type"] == "text").strip()
    if answer["status"] != "completed" or not text:
        raise ValueError("no complete answer")
    return text


def values(text):
    for word, digit in DIGITS.items():
        text = re.sub(rf"\b{word}\b", digit, text, flags=re.I)
    found = {v.replace(",", "").lstrip("0") for v in VALUE.findall(text)}
    return found | {name for name in CARRIERS.values() if name in text}


def diagnose(facts, ask):
    """(text, note). No text means the answer cannot be used, so the template stays."""
    try:
        text = ask(facts)
    except (requests.RequestException, KeyError, ValueError):
        return "", "The AI service did not answer, so this is the template."
    wrong = sorted(values(text) - values(facts))
    if wrong:
        return "", f"The AI answer was thrown away, so this is the template. Not in the records: {', '.join(wrong)}."
    return text, "Written by AI. Every ID, amount, date and number in it was found in the records."
