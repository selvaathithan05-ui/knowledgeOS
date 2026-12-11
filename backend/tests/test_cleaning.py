from app.services.text_processing.cleaner import clean_text


def test_clean_text_normalizes_line_breaks_and_whitespace():
    raw = "Hello   world\r\n\r\n\r\nThis   is\ta   test.\rNext line."
    cleaned = clean_text(raw)
    assert cleaned == "Hello world\n\nThis is a test.\nNext line."


def test_clean_text_removes_control_characters():
    raw = "Valid\x00Text\x07With\x1fControls"
    cleaned = clean_text(raw)
    assert cleaned == "ValidTextWithControls"


def test_clean_text_empty_input():
    assert clean_text("") == ""
    assert clean_text("   \n\t  ") == ""
