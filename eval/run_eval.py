"""
Measure how well Cortex finds (and optionally answers from) the right passage.

    python eval/run_eval.py              # retrieval only, no API calls
    python eval/run_eval.py --answers    # also asks the model (uses Groq quota)

The documents are small and fictional. Add your own questions to questions.json.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="cortex-eval-")
os.environ["CHUNK_SIZE"], os.environ["CHUNK_OVERLAP"] = "160", "20"  # many small passages

from langchain_core.documents import Document  # noqa: E402

from config import settings  # noqa: E402
from core import llm_rag  # noqa: E402
from core.database import init  # noqa: E402
from core.vector_store import VectorStore  # noqa: E402

os.environ["DATABASE_URL"] = ""  # never write test data to a hosted database

TOP = 3


def ask(messages: list, attempts: int = 6) -> str:
    """One answer, waiting and retrying when the free tier's rate limit is hit."""
    for attempt in range(attempts):
        try:
            return "".join(llm_rag.stream_answer(messages))
        except Exception as exc:
            if type(exc).__name__ != "RateLimitError" or attempt == attempts - 1:
                raise
            time.sleep(20)
    return ""


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    data = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))
    init()
    store = VectorStore("eval")
    for name, text in data["documents"].items():
        store.add(name, "file", [Document(page_content=text)])
    total = len(data["questions"])
    passages = sum(s["chunks"] for s in store.sources())
    print(f"{total} questions, {passages} passages, top {TOP}")

    for label, hybrid in (("vectors only", False), ("hybrid", True)):
        first = hit = 0
        missed = []
        for item in data["questions"]:
            found = [d.page_content.lower() for d in store.search(item["q"], TOP, hybrid=hybrid)]
            expected = item["expect"].lower()
            first += bool(found) and expected in found[0]
            if any(expected in text for text in found):
                hit += 1
            else:
                missed.append(item["q"])
        print(f"{label:13} found in top {TOP}: {hit}/{total}   ranked first: {first}/{total}")
        for question in missed:
            print(f"    missed: {question}")

    if "--answers" in sys.argv:
        correct = 0
        for item in data["questions"]:
            found = llm_rag.retrieve(store, item["q"], [])
            reply = ask(llm_rag.build_messages(item["q"], found, []))
            cited = "[" in reply or "【" in reply
            ok = cited and "could not find" not in reply.lower()
            correct += ok
            if not ok:
                print(f"    no cited answer: {item['q']} -> {reply[:80]!r}")
            print(f"  {correct} cited so far ({item['q']})", flush=True)
            time.sleep(2)  # stay under free-tier rate limits
        print(f"answered with a citation: {correct}/{total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
