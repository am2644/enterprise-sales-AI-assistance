"""Persian text normalization and Markdown knowledge-document parsing.

Knowledge files begin with a pipe-delimited header line, e.g.:

    # FIN-01 | فروش خالص | معتبر از ۲۰۲۵/۰۱/۰۱
    # SAL-01 | بایگانی | اعتبار از ۲۰۲۵/۰۱/۰۱ تا ۲۰۲۵/۱۲/۳۱

The header carries the document id, title, and temporal validity window.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_CHAR_TRANSLATION = str.maketrans(
    {
        # Arabic -> Persian letter variants
        "ي": "ی",
        "ك": "ک",
        "ة": "ه",
        "ى": "ی",
        # Persian (U+06F0-U+06F9) and Arabic-Indic (U+0660-U+0669) digits -> ASCII
        "۰": "0",
        "۱": "1",
        "۲": "2",
        "۳": "3",
        "۴": "4",
        "۵": "5",
        "۶": "6",
        "۷": "7",
        "۸": "8",
        "۹": "9",
        "٠": "0",
        "١": "1",
        "٢": "2",
        "٣": "3",
        "٤": "4",
        "٥": "5",
        "٦": "6",
        "٧": "7",
        "٨": "8",
        "٩": "9",
    }
)

_DIACRITICS_PATTERN = re.compile(r"[ً-ٰٟ]")
_TATWEEL_PATTERN = re.compile(r"ـ")
# ZWNJ/ZWNJ-like joiners and directional marks become spaces for lexical search.
_ZERO_WIDTH_PATTERN = re.compile(r"[​‌‍‎‏﻿­]")
_WHITESPACE_PATTERN = re.compile(r"\s+")
_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)

_HEADER_DATE_PATTERN = re.compile(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})")

DEFAULT_CHUNK_MAX_CHARS = 2000

# High-frequency function words that carry no policy meaning; excluded from
# BM25 scoring and lexical evidence checks so queries like "X یا Y چیست؟" do
# not match unrelated documents through "یا"/"است".
PERSIAN_STOPWORDS: frozenset[str] = frozenset(
    {
        "و",
        "در",
        "از",
        "به",
        "برای",
        "با",
        "تا",
        "که",
        "این",
        "آن",
        "را",
        "بر",
        "است",
        "هست",
        "هستند",
        "بود",
        "بوده",
        "شد",
        "شده",
        "شود",
        "شوند",
        "می",
        "یا",
        "اگر",
        "نیز",
        "هم",
        "هر",
        "یک",
        "چه",
        "چیست",
        "چگونه",
        "چقدر",
        "کدام",
        "آیا",
        "نه",
        "اما",
        "ولی",
        "پس",
        "چون",
        "زیرا",
        "همان",
        "مورد",
        "بین",
        "روی",
        "بعد",
        "قبل",
        "دیگر",
        "بسیار",
        "خیلی",
        "فقط",
        "همه",
        "هیچ",
        "خود",
        "ما",
        "شما",
        "آنها",
        "او",
        "من",
        "تو",
        "کن",
        "کنید",
        "دهید",
        "باشد",
        "باشند",
        "دارد",
        "دارند",
        "نیست",
        "کرد",
        "کرده",
        "کنیم",
        "بگیرید",
        "دهد",
        "نماید",
        "طور",
        "حال",
    }
)


class DocumentParseError(ValueError):
    """Raised when a knowledge Markdown file has an invalid header/date."""


def normalize_persian(text: str) -> str:
    """Normalize Persian text for deterministic lexical matching.

    Unifies Arabic/Persian character variants, converts Persian/Arabic digits
    to ASCII, strips diacritics/tatweel, replaces ZWNJ and other zero-width
    marks with spaces, and collapses whitespace.
    """
    if not text:
        return ""
    normalized = text.translate(_CHAR_TRANSLATION)
    normalized = _DIACRITICS_PATTERN.sub("", normalized)
    normalized = _TATWEEL_PATTERN.sub("", normalized)
    normalized = _ZERO_WIDTH_PATTERN.sub(" ", normalized)
    normalized = _WHITESPACE_PATTERN.sub(" ", normalized)
    return normalized.strip()


def tokenize_persian(text: str) -> list[str]:
    """Return normalized lowercased tokens for BM25/lexical search."""
    normalized = normalize_persian(text).lower()
    return _TOKEN_PATTERN.findall(normalized)


@dataclass(frozen=True)
class ParsedChunk:
    chunk_index: int
    content: str
    normalized_content: str


@dataclass(frozen=True)
class ParsedDocument:
    doc_id: str
    title: str
    effective_from: date
    effective_to: date | None
    is_archived: bool
    source_path: str
    content_hash: str
    content: str
    normalized_content: str
    chunks: tuple[ParsedChunk, ...]


def _parse_date(year: str, month: str, day: str, *, source_path: str) -> date:
    try:
        return date(int(year), int(month), int(day))
    except ValueError as exc:
        raise DocumentParseError(
            f"Invalid date {year}/{month}/{day} in knowledge document {source_path}"
        ) from exc


def _parse_header(
    header_line: str, *, source_path: str
) -> tuple[str, str, date, date | None, bool]:
    if not header_line.startswith("#"):
        raise DocumentParseError(
            f"Knowledge document {source_path} must start with a '# ' header line"
        )
    parts = [part.strip() for part in header_line.lstrip("#").split("|")]
    if len(parts) < 3 or not parts[0] or not parts[1]:
        raise DocumentParseError(
            f"Malformed header in {source_path}: expected "
            "'# <DOC_ID> | <TITLE> | <VALIDITY>'"
        )
    doc_id, title = parts[0], parts[1]
    validity = normalize_persian(" | ".join(parts[2:]))

    raw_dates = _HEADER_DATE_PATTERN.findall(validity)
    if not raw_dates:
        raise DocumentParseError(
            f"Missing effective date in header of {source_path}: {header_line!r}"
        )
    effective_from = _parse_date(*raw_dates[0], source_path=source_path)
    effective_to = (
        _parse_date(*raw_dates[1], source_path=source_path)
        if len(raw_dates) > 1
        else None
    )
    if effective_to is not None and effective_to < effective_from:
        raise DocumentParseError(
            f"effective_to precedes effective_from in {source_path}"
        )
    is_archived = effective_to is not None or "بایگانی" in title
    return doc_id, title, effective_from, effective_to, is_archived


def _build_chunks(
    content: str, header_line: str, *, max_chars: int = DEFAULT_CHUNK_MAX_CHARS
) -> tuple[ParsedChunk, ...]:
    if len(content) <= max_chars:
        return (
            ParsedChunk(
                chunk_index=0,
                content=content,
                normalized_content=normalize_persian(content),
            ),
        )

    body = content[len(header_line) :].strip()
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", body) if part.strip()]
    pieces: list[str] = []
    for paragraph in paragraphs:
        while len(paragraph) > max_chars:
            pieces.append(paragraph[:max_chars])
            paragraph = paragraph[max_chars:]
        if paragraph:
            pieces.append(paragraph)
    if not pieces:
        pieces = [body]

    chunks: list[ParsedChunk] = []
    buffer = ""
    for piece in pieces:
        candidate = f"{buffer}\n{piece}".strip() if buffer else piece
        if buffer and len(candidate) > max_chars:
            chunk_text = f"{header_line}\n{buffer}".strip()
            chunks.append(
                ParsedChunk(
                    chunk_index=len(chunks),
                    content=chunk_text,
                    normalized_content=normalize_persian(chunk_text),
                )
            )
            buffer = piece
        else:
            buffer = candidate
    final_text = f"{header_line}\n{buffer}".strip()
    chunks.append(
        ParsedChunk(
            chunk_index=len(chunks),
            content=final_text,
            normalized_content=normalize_persian(final_text),
        )
    )
    return tuple(chunks)


def parse_document_text(text: str, *, source_path: str = "<memory>") -> ParsedDocument:
    """Parse a knowledge document (header metadata + body) from raw Markdown."""
    raw = text.lstrip("﻿")
    content = raw.strip()
    if not content:
        raise DocumentParseError(f"Knowledge document {source_path} is empty")
    lines = content.splitlines()
    header_line = lines[0].strip()
    doc_id, title, effective_from, effective_to, is_archived = _parse_header(
        header_line, source_path=source_path
    )
    content_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    chunks = _build_chunks(content, header_line)
    return ParsedDocument(
        doc_id=doc_id,
        title=title,
        effective_from=effective_from,
        effective_to=effective_to,
        is_archived=is_archived,
        source_path=source_path,
        content_hash=content_hash,
        content=content,
        normalized_content=normalize_persian(content),
        chunks=chunks,
    )


def parse_document_file(path: str | Path) -> ParsedDocument:
    file_path = Path(path)
    return parse_document_text(
        file_path.read_text(encoding="utf-8"), source_path=str(file_path)
    )


parse_document = parse_document_file


def load_knowledge_documents(directory: str | Path) -> list[ParsedDocument]:
    """Parse every ``*.md`` document in ``directory`` sorted by filename."""
    directory_path = Path(directory)
    if not directory_path.is_dir():
        raise FileNotFoundError(f"Knowledge directory not found: {directory_path}")
    files = sorted(directory_path.glob("*.md"), key=lambda item: item.name)
    return [parse_document_file(file_path) for file_path in files]
