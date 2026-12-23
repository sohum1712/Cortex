"""core/chunking.py — Split documents into passages that remember their heading."""

import re
from typing import List

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

_MARKDOWN = re.compile(r"^(#{1,6})\s+(.+)$")


def _headings(text: str) -> list[tuple[int, str]]:
    """(position, heading path) for every line that looks like a heading."""
    found, stack, position, blank = [], {}, 0, True
    for line in text.splitlines(keepends=True):
        bare = line.strip()
        match = _MARKDOWN.match(bare)
        plain = (not match and 2 < len(bare) <= 60 and bare[-1] not in ".,;:!?"
                 and any(c.isalpha() for c in bare)
                 and (bare.isupper() or (blank and bare[0].isupper() and len(bare.split()) <= 6)))
        if match or plain:
            level = len(match[1]) if match else 6
            stack = {k: v for k, v in stack.items() if k < level}
            stack[level] = match[2].strip() if match else bare
            found.append((position, " > ".join(stack[k] for k in sorted(stack))[:120]))
        position += len(line)
        blank = not bare
    return found


def split(documents: List[Document], size: int, overlap: int) -> List[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=size, chunk_overlap=overlap, add_start_index=True)
    chunks: List[Document] = []
    section = ""  # carries over from page to page
    for document in documents:
        headings = _headings(document.page_content)
        for chunk in splitter.split_documents([document]):
            start = chunk.metadata.pop("start_index", 0)
            # a heading near the top of a passage describes it better than the one before
            here = [path for at, path in headings if at <= start + size // 4]
            chunk.metadata["section"] = here[-1] if here else section
            if chunk.page_content.strip():
                chunks.append(chunk)
        section = headings[-1][1] if headings else section
    return chunks


def searchable(text: str, metadata: dict) -> str:
    """What gets embedded and keyword-matched: the passage plus where it came from."""
    where = " > ".join(filter(None, (metadata.get("source"), metadata.get("section"))))
    return f"{where}\n{text}"
