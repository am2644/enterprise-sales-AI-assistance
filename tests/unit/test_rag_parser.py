"""Unit tests for Persian normalization and knowledge-document parsing."""

from datetime import date
from pathlib import Path

import pytest

from app.rag.parser import (
    DocumentParseError,
    load_knowledge_documents,
    normalize_persian,
    parse_document_text,
    tokenize_persian,
)

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "erp" / "knowledge"

EXPECTED_METADATA = {
    "CRM-01": ("مشتری فعال", date(2025, 1, 1), None, False),
    "FIN-01": ("فروش خالص", date(2025, 1, 1), None, False),
    "FIN-02": ("مطالبات معوق", date(2025, 1, 1), None, False),
    "OPS-01": ("پیش‌فاکتور خدمات", date(2026, 1, 1), None, False),
    "OPS-02": ("تأیید عملیات", date(2026, 1, 1), None, False),
    "SAL-01": ("بایگانی", date(2025, 1, 1), date(2025, 12, 31), True),
    "SAL-02": ("تخفیف خدمات", date(2026, 1, 1), None, False),
}


def test_normalize_unifies_arabic_and_persian_characters():
    assert normalize_persian("كتاب ي ة") == "کتاب ی ه"


def test_normalize_converts_persian_and_arabic_digits_to_ascii():
    assert normalize_persian("۰۱۲۳۴۵۶۷۸۹") == "0123456789"
    assert normalize_persian("٠١٢٣٤٥٦٧٨٩") == "0123456789"
    assert normalize_persian("معتبر از ۲۰۲۵/۰۱/۰۱") == "معتبر از 2025/01/01"


def test_normalize_handles_zwnj_whitespace_diacritics_and_tatweel():
    assert normalize_persian("می‌شود") == "می شود"
    assert normalize_persian("  چند\tفاصله\n\nو   خط  ") == "چند فاصله و خط"
    assert normalize_persian("مُحَمَّد علــی") == "محمد علی"
    assert normalize_persian("") == ""


def test_tokenize_persian_normalizes_and_lowercases():
    tokens = tokenize_persian("سقف تخفیف مشتری طلایی در ۲۰۲۵ vs ۲۰۲۶!")
    assert tokens == ["سقف", "تخفیف", "مشتری", "طلایی", "در", "2025", "vs", "2026"]


def test_parse_all_real_knowledge_documents_metadata():
    documents = load_knowledge_documents(KNOWLEDGE_DIR)
    assert [document.doc_id for document in documents] == sorted(EXPECTED_METADATA)
    by_id = {document.doc_id: document for document in documents}
    assert set(by_id) == set(EXPECTED_METADATA)

    for doc_id, (title, effective_from, effective_to, is_archived) in (
        EXPECTED_METADATA.items()
    ):
        document = by_id[doc_id]
        assert document.title == title
        assert document.effective_from == effective_from
        assert document.effective_to == effective_to
        assert document.is_archived == is_archived
        assert len(document.content_hash) == 64
        assert len(document.chunks) == 1
        chunk = document.chunks[0]
        assert chunk.chunk_index == 0
        assert chunk.content == document.content
        assert chunk.content.startswith(f"# {doc_id} |")
        assert document.source_path.endswith(f"{doc_id}.md")


def test_parse_document_keeps_header_and_body_verbatim():
    path = KNOWLEDGE_DIR / "SAL-02.md"
    raw = path.read_text(encoding="utf-8").strip()
    document = parse_document_text(raw, source_path=str(path))
    assert document.doc_id == "SAL-02"
    assert document.title == "تخفیف خدمات"
    assert document.effective_from == date(2026, 1, 1)
    assert document.effective_to is None
    assert document.is_archived is False
    assert document.content == raw
    assert "سقف تخفیف برای مشتری طلایی (gold) ۱۰ درصد" in document.content
    assert "2026" in document.normalized_content
    assert "۲۰۲۶" not in document.normalized_content


def test_parse_archived_document_with_persian_digits_in_header():
    document = parse_document_text(
        "# SAL-01 | بایگانی | اعتبار از ۲۰۲۵/۰۱/۰۱ تا ۲۰۲۵/۱۲/۳۱\n"
        "سقف تخفیف خدمات برای مشتری طلایی ۱۵ درصد بود.",
        source_path="sal-01.md",
    )
    assert document.doc_id == "SAL-01"
    assert document.title == "بایگانی"
    assert document.effective_from == date(2025, 1, 1)
    assert document.effective_to == date(2025, 12, 31)
    assert document.is_archived is True


def test_parse_document_hash_is_deterministic_and_content_sensitive():
    first = parse_document_text(
        "# FIN-01 | فروش خالص | معتبر از ۲۰۲۵/۰۱/۰۱\nمتن اول", source_path="a.md"
    )
    second = parse_document_text(
        "# FIN-01 | فروش خالص | معتبر از ۲۰۲۵/۰۱/۰۱\nمتن اول", source_path="a.md"
    )
    changed = parse_document_text(
        "# FIN-01 | فروش خالص | معتبر از ۲۰۲۵/۰۱/۰۱\nمتن دوم", source_path="a.md"
    )
    assert first.content_hash == second.content_hash
    assert first.content_hash != changed.content_hash


def test_parse_document_rejects_malformed_headers():
    with pytest.raises(DocumentParseError):
        parse_document_text("بدون هدر\nمتن", source_path="bad.md")
    with pytest.raises(DocumentParseError):
        parse_document_text("# DOC-1 | عنوان | بدون تاریخ\nمتن", source_path="bad.md")
    with pytest.raises(DocumentParseError):
        parse_document_text(
            "# DOC-1 | عنوان | اعتبار از ۲۰۲۵/۱۲/۳۱ تا ۲۰۲۵/۰۱/۰۱\nمتن",
            source_path="bad.md",
        )
    with pytest.raises(DocumentParseError):
        parse_document_text("   ", source_path="empty.md")
