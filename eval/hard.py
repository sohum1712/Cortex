"""
Harder accuracy check: similar documents, follow-ups, comparisons and questions
with no answer. Scores whether the reply contains the right facts.

    python eval/hard.py              # asks the model (14 requests of your Groq quota)
    python eval/hard.py --retrieval  # only checks the model is given the right text; free

All documents are fictional and generated here.
"""

import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cortex-hard-")

from langchain_core.documents import Document  # noqa: E402

from config import settings  # noqa: E402
from core import llm_rag  # noqa: E402
from core.database import init  # noqa: E402
from core.vector_store import VectorStore  # noqa: E402

os.environ["DATABASE_URL"] = ""  # never write test data to a hosted database

# region: leave days, meal allowance, hotel cap, notice weeks, laptop years, opening time
REGIONS = {
    "Norway": (31, 52, 210, 12, 3, "07:45"),
    "Portugal": (23, 29, 120, 8, 4, "09:15"),
    "Japan": (19, 44, 165, 4, 5, "09:45"),
    "Canada": (17, 38, 180, 2, 2, "08:15"),
}
FILLER = ("Managers review requests in the order they arrive. Keep a written record, "
          "ask early when plans are uncertain, and tell your team about any change. ")


def handbook(region: str, values: tuple) -> str:
    leave, meal, hotel, notice, laptop, opening = values
    sections = [
        ("Time off", f"Full-time staff receive {leave} days of paid leave each year."),
        ("Travel", f"The daily meal allowance is {meal} euros. Hotels are capped at {hotel} euros a night."),
        ("Leaving the company", f"Either side must give {notice} weeks of written notice."),
        ("Equipment", f"Laptops are replaced every {laptop} years."),
        ("Office", f"The office opens at {opening}."),
    ]
    body = "\n\n".join(f"## {title}\n{fact}\n{FILLER * 4}" for title, fact in sections)
    return f"# {region} staff handbook (fictional)\n\n{body}"


# (question, facts that must all appear, earlier questions)
CASES = [
    ("How many days of paid leave do staff in Japan get?", ["19"], []),
    ("What is the meal allowance in Portugal?", ["29"], []),
    ("How much notice is required in Norway?", ["12"], []),
    ("What is the hotel cap in Canada?", ["180"], []),
    ("How often are laptops replaced in Japan?", ["5"], []),
    ("When does the Portugal office open?", ["9:15"], []),
    ("Which country gives the most paid leave, and how many days?", ["Norway", "31"], []),
    ("Compare the meal allowance in Japan and Canada.", ["44", "38"], []),
    ("List the notice period for every country.", ["12", "8", "4", "2"], []),
    ("What about Norway?", ["210"], ["What is the hotel cap in Japan?"]),
    ("And in Canada?", ["17"], ["How many days of paid leave do staff in Portugal get?"]),
    ("What documents do I have?", ["Norway", "Portugal", "Japan", "Canada"], []),
    ("What is the parental leave policy in Japan?", [None], []),
    ("What is the salary of the CEO?", [None], []),
]


def needed(question: str, facts: list, earlier: list) -> list[str]:
    """The handbook sentences a model must be given to answer."""
    asked = " ".join(earlier + [question])
    topics = {"paid leave": (0, "receive {} days"), "meal": (1, "allowance is {} euros"),
              "notice": (3, "give {} weeks"), "hotel": (2, "capped at {} euros"),
              "laptops": (4, "every {} years"), "office open": (5, "opens at {}")}
    index, sentence = next(v for k, v in topics.items() if k in asked.lower())
    if re.search(r"every|most", question):
        regions = list(REGIONS)
    else:  # the latest question's countries win over an earlier one's
        regions = [r for r in REGIONS if r in question] or [r for r in REGIONS if r in asked]
    return [(r, sentence.format(REGIONS[r][index])) for r in regions]


def check_retrieval(store: VectorStore) -> None:
    score = total = 0
    for question, facts, earlier in CASES:
        if facts == [None] or "documents" in question:
            continue
        found = llm_rag.retrieve(store, question, [{"role": "user", "content": q} for q in earlier])
        missing = [f"{r}: {text}" for r, text in needed(question, facts, earlier)
                   if not any(p["source"].startswith(r) and text in p["content"] for p in found)]
        total += 1
        score += not missing
        print(f"{'PASS' if not missing else 'FAIL'}  {question}" + (f"  missing {missing}" if missing else ""))
    print(f"right text given to the model: {score}/{total}")


def ask(messages: list) -> str:
    for attempt in range(8):
        try:
            return "".join(llm_rag.stream_answer(messages))
        except Exception as exc:
            if type(exc).__name__ != "RateLimitError" or attempt == 7:
                raise
            time.sleep(15)
    return ""


def passed(reply: str, facts: list) -> bool:
    plain = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]|【[^】]*】", "", reply).split("NEXT:")[0]
    plain = re.sub(r"\b0(\d:\d\d)", r"\1", plain)  # 09:15 and 9:15 are the same time
    if facts == [None]:
        return bool(re.search(r"could not find|do(es)? not (say|mention|include|cover)|no information|"
                              r"not (mentioned|covered|stated|specified)", plain, re.I))
    return all(re.search(rf"(?<!\d){re.escape(f)}(?!\d)", plain, re.I) for f in facts)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    init()
    store = VectorStore("hard")
    for region, values in REGIONS.items():
        store.add(f"{region} handbook.md", "file", [Document(page_content=handbook(region, values))])
    if "--retrieval" in sys.argv:
        check_retrieval(store)
        return 0
    score, started = 0, time.time()
    for question, facts, earlier in CASES:
        history = [{"role": "user", "content": q} for q in earlier]
        found = llm_rag.retrieve(store, question, history)
        if earlier:
            history.append({"role": "assistant", "content": "(answered)"})
        reply = ask(llm_rag.build_messages(question, found, history))
        ok = passed(reply, facts)
        score += ok
        print(f"{'PASS' if ok else 'FAIL'}  {question}" + ("" if ok else f"  -> {reply[:120]!r}"), flush=True)
    print(f"correct: {score}/{len(CASES)}  ({time.time() - started:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
