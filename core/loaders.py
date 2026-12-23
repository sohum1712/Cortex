"""core/loaders.py — Turn PDF, Word, text files and web pages into LangChain Documents."""

import io
import ipaddress
import shutil
import socket
import subprocess
import zipfile
from pathlib import PurePosixPath
from typing import List
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup
from langchain_core.documents import Document
from pypdf import PdfReader

from config import settings

MAX_PAGE_BYTES = 3 * 1024 * 1024
MAX_REDIRECTS = 4
USER_AGENT = "Cortex-RAG/2.0"
MAX_XML_BYTES = 20 * 1024 * 1024
FILE_TYPES = (".pdf", ".docx", ".txt", ".md")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class LoadError(ValueError):
    """A problem whose message is safe to show to the user."""


def ocr_available() -> bool:
    return settings.OCR_MAX_PAGES > 0 and shutil.which("tesseract") is not None


def _ocr(image: bytes) -> str:
    try:
        done = subprocess.run(["tesseract", "stdin", "stdout"], input=image,
                              capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.decode("utf-8", errors="replace").strip()


def _ocr_page(page) -> str:
    """Read the pictures on a page that has no text layer (a scan)."""
    try:
        return "\n".join(filter(None, (_ocr(image.data) for image in page.images[:3])))
    except Exception:  # unsupported image encodings are simply skipped
        return ""


MAX_LINKS = 40


def _with_links(text: str, links) -> str:
    """Add link targets that are clickable in the file but not written in its text."""
    hidden = []
    for link in links:
        address = str(link or "").strip().removeprefix("mailto:")
        bare = address.split("//")[-1].rstrip("/")
        if (address.startswith(("http://", "https://")) or "@" in address) \
                and bare not in text and address not in hidden:
            hidden.append(address)
    return f"{text}\n\nLinks:\n" + "\n".join(hidden[:MAX_LINKS]) if hidden else text


def _pdf_links(page) -> list:
    try:
        return [a.get_object().get("/A", {}).get("/URI") for a in (page.get("/Annots") or [])]
    except Exception:  # a broken annotation must not stop the whole file
        return []


def load_pdf(data: bytes) -> List[Document]:
    if not data.startswith(b"%PDF"):
        raise LoadError("This file is not a valid PDF.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise LoadError("This PDF is password protected.")
        pages, scanned = [], 0
        for number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text and scanned < settings.OCR_MAX_PAGES and ocr_available():
                scanned += 1
                text = _ocr_page(page)
            if text:
                text = _with_links(text, _pdf_links(page))
                pages.append(Document(page_content=text, metadata={"page": number}))
    except LoadError:
        raise
    except Exception as exc:
        raise LoadError("This PDF could not be read. It may be damaged.") from exc
    if not pages:
        raise LoadError("No readable text found. Scanned pages need OCR, which "
                        + ("could not read this file." if ocr_available() else "is not enabled here."))
    return pages


def load_docx(data: bytes) -> List[Document]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_XML_BYTES:
                raise LoadError("This Word file is too large.")
            xml = archive.read(info)
            rels = b""
            if "word/_rels/document.xml.rels" in archive.namelist() \
                    and archive.getinfo("word/_rels/document.xml.rels").file_size <= MAX_XML_BYTES:
                rels = archive.read("word/_rels/document.xml.rels")
        if b"<!DOCTYPE" in xml or b"<!DOCTYPE" in rels:
            raise LoadError("This Word file could not be read.")
        root = ElementTree.fromstring(xml)
        links = [r.get("Target") for r in (ElementTree.fromstring(rels) if rels else [])
                 if r.get("TargetMode") == "External"]
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise LoadError("This is not a valid Word (.docx) file.") from exc
    paragraphs = ("".join(t.text or "" for t in p.iter(f"{_W}t")).strip()
                  for p in root.iter(f"{_W}p"))
    return _text_document(_with_links("\n".join(p for p in paragraphs if p), links))


def load_text(data: bytes) -> List[Document]:
    if b"\0" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise LoadError("This does not look like a text file.")
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return _text_document(data.decode(encoding, errors="replace"))


def _text_document(text: str) -> List[Document]:
    if not text.strip():
        raise LoadError("This file has no text.")
    return [Document(page_content=text.strip())]


def load_file(name: str, data: bytes) -> List[Document]:
    suffix = PurePosixPath(name.lower()).suffix
    if suffix not in FILE_TYPES:
        raise LoadError("Supported files: PDF, Word (.docx), text and Markdown.")
    loader = {".pdf": load_pdf, ".docx": load_docx}.get(suffix, load_text)
    return loader(data)


def _check_public_url(url: str) -> None:
    """Block non-web schemes and private/internal addresses (SSRF protection)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise LoadError("Only http:// and https:// links are supported.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443)
    except (OSError, ValueError) as exc:
        raise LoadError("That address could not be found.") from exc
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise LoadError("Private or internal addresses are not allowed.")


def _download(url: str) -> str:
    for _ in range(MAX_REDIRECTS + 1):
        _check_public_url(url)
        try:
            with requests.get(
                url, stream=True, timeout=15, allow_redirects=False,
                headers={"User-Agent": USER_AGENT},
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status_code != 200:
                    raise LoadError(f"The site answered with error {response.status_code}.")
                content_type = response.headers.get("Content-Type", "")
                if "html" not in content_type and "text/plain" not in content_type:
                    raise LoadError("Only web pages can be added by link. Upload documents as files.")
                body = b""
                for block in response.iter_content(65536):
                    body += block
                    if len(body) > MAX_PAGE_BYTES:
                        raise LoadError("That page is too large.")
                declared = response.encoding if "charset" in content_type else "utf-8"
                return body.decode(declared or "utf-8", errors="replace")
        except requests.RequestException as exc:
            raise LoadError("The page could not be downloaded.") from exc
    raise LoadError("Too many redirects.")


def extract_page(html: str) -> tuple[str, str]:
    """Return (title, readable text)."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "svg", "nav", "header",
                     "footer", "aside", "form", "iframe"]):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    lines = (line.strip() for line in root.get_text("\n").splitlines())
    return title, "\n".join(line for line in lines if line)


def load_url(url: str) -> tuple[str, List[Document]]:
    title, text = extract_page(_download(url))
    if len(text) < 100:
        raise LoadError("No readable text found (the page may require JavaScript or a login).")
    return title or url, [Document(page_content=text, metadata={"url": url})]
