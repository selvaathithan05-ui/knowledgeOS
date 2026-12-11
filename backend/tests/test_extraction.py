import fitz
import pytest

from app.services.extraction.pdf_extractor import ExtractionError, extract_pdf_text
from app.services.extraction.text_extractor import extract_txt_text


def test_extract_pdf_text_success(tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text((72, 72), "Page one content for KnowledgeOS.")
    page2 = doc.new_page()
    page2.insert_text((72, 72), "Page two content.")
    doc.save(str(pdf_path))
    doc.close()

    result = extract_pdf_text(pdf_path)
    assert result.page_count == 2
    assert len(result.pages) == 2
    assert "Page one content" in result.pages[0].text
    assert result.pages[0].page_number == 1
    assert result.pages[1].page_number == 2


def test_extract_pdf_corrupted(tmp_path):
    bad_pdf = tmp_path / "corrupted.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\nnot-a-valid-pdf-body")
    with pytest.raises(ExtractionError):
        extract_pdf_text(bad_pdf)


def test_extract_pdf_password_protected(tmp_path):
    enc_pdf = tmp_path / "encrypted.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Secret")
    doc.save(str(enc_pdf), encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
    doc.close()

    with pytest.raises(ExtractionError, match="password-protected"):
        extract_pdf_text(enc_pdf)


def test_extract_pdf_no_extractable_text(tmp_path):
    blank_pdf = tmp_path / "blank.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(blank_pdf))
    doc.close()

    with pytest.raises(ExtractionError, match="no extractable text"):
        extract_pdf_text(blank_pdf)


def test_extract_txt_text_success_and_empty(tmp_path):
    txt_path = tmp_path / "sample.txt"
    txt_path.write_text("Hello KnowledgeOS\nSecond line.", encoding="utf-8")
    result = extract_txt_text(txt_path)
    assert result.page_count == 1
    assert "Hello KnowledgeOS" in result.pages[0].text

    empty_txt = tmp_path / "empty.txt"
    empty_txt.write_text("   \n ", encoding="utf-8")
    with pytest.raises(ExtractionError):
        extract_txt_text(empty_txt)
