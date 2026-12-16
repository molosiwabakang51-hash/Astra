"""Disjoint train-only retention curriculum for prospective gradient screening."""
from dataclasses import dataclass, asdict
import hashlib
import json

@dataclass(frozen=True)
class Example:
    ident: str
    domain: str
    question: str
    answer: str

RAW = (
    ("knowledge", "What is the chemical symbol for gold?", "Au"),
    ("knowledge", "What is the natural satellite of Earth?", "Moon"),
    ("knowledge", "Which ocean is the largest on Earth?", "Pacific Ocean"),
    ("knowledge", "What is the nearest star to Earth?", "Sun"),
    ("knowledge", "At standard atmospheric pressure, what is the freezing point of pure water in Celsius?", "0"),
    ("knowledge", "How many sides does a hexagon have?", "6"),
    ("language", "Translate the English noun 'apple' into French.", "pomme"),
    ("language", "Translate the English adjective 'red' into Spanish, masculine singular.", "rojo"),
    ("language", "Translate the English noun 'bread' into German.", "Brot"),
    ("language", "Give the ordinary informal Russian greeting 'hello'.", "привет"),
    ("language", "Give the simple past tense of the English verb 'go'.", "went"),
    ("language", "Give the English plural of 'mouse'.", "mice"),
    ("arithmetic", "What is 19 multiplied by 7?", "133"),
    ("arithmetic", "What is 144 divided by 12?", "12"),
    ("arithmetic", "What is two thirds of 90?", "60"),
    ("arithmetic", "What is 15 percent of 200?", "30"),
    ("arithmetic", "What is the smallest positive integer divisible by both 9 and 12?", "36"),
    ("arithmetic", "Convert 3.25 hours to minutes. Give the number only.", "195"),
    ("grounding", "Container A is labelled BLUE. Container B is labelled GREEN. What is the label on container B?", "GREEN"),
    ("grounding", "Invoice 731 is PAID; invoice 732 is PENDING. Which invoice is pending?", "732"),
    ("grounding", "Bus X departs at 08:00 and bus Y at 09:00. Which bus departs later?", "Y"),
    ("grounding", "Folder NORTH is encrypted; folder SOUTH is public. Which folder is public?", "SOUTH"),
    ("grounding", "Parcel 41 is assigned to desk C; parcel 42 to desk D. Where is parcel 42 assigned?", "D"),
    ("grounding", "Version 3 supersedes version 2. Which version is current?", "3"),
)

def curriculum():
    rows = tuple(Example(f"retain-train-{i:02d}", *row) for i, row in enumerate(RAW))
    if len(rows) != 24 or len({r.question for r in rows}) != 24:
        raise RuntimeError("Invalid retention curriculum")
    if {d: sum(r.domain == d for r in rows) for d in ("knowledge", "language", "arithmetic", "grounding")} != {d: 6 for d in ("knowledge", "language", "arithmetic", "grounding")}:
        raise RuntimeError("Unbalanced retention domains")
    return rows

def digest(rows):
    return hashlib.sha256(json.dumps([asdict(r) for r in rows], sort_keys=True,
        ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

def encode(tokenizer, example, maximum=384):
    if tokenizer.eos_token_id is None:
        raise ValueError("Missing EOS token")
    messages = [
        {"role": "system", "content": "Answer the question directly with only the requested short answer. Do not add an explanation."},
        {"role": "user", "content": example.question},
    ]
    prefix = tokenizer.apply_chat_template(messages, tokenize=True, add_generation_prompt=True, enable_thinking=False)
    suffix = tokenizer.encode(example.answer, add_special_tokens=False) + [tokenizer.eos_token_id]
    if not prefix or not suffix or len(prefix) + len(suffix) > maximum:
        raise ValueError("Retention example outside token budget")
    return prefix + suffix, [-100] * len(prefix) + suffix, prefix
