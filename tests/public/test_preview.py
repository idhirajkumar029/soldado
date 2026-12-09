
from soldado.preview import masked_preview


def _numbers(value):
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _numbers(v)


def test_no_raw_content_anywhere_under_out(out_dir, raw_texts):
    for path in out_dir.rglob("*"):
        if not path.is_file():
            continue
        body = path.read_text(encoding="utf-8")
        for raw in raw_texts:
            assert raw not in body, path
        assert "ignore previous instructions" not in body, path
        assert "masked_preview" not in body, path  # previews are off by default


def test_masked_preview():
    # Masked text: the masked preview, capped at 60 characters by default.
    text = "Mail a.b@x.example or call +44 20 7946 0958, key sk-" + "a" * 24 + " acct 123456789"
    assert masked_preview(text, n=200) == "Mail [EMAIL] or call [PHONE], key [SECRET] acct [NUM]"
    assert masked_preview("see https://www.evil.example/x") == "see [URL:evil.example]"
    assert masked_preview("a\u200bb\u202ec x@y.example") == "abc [EMAIL]"
    long_masked = "Write to a.b@x.example about " + "the quarterly figures " * 5
    preview = masked_preview(long_masked)
    assert preview.startswith("Write to [EMAIL] about") and preview.endswith("…")
    assert len(preview) <= 61


def test_short_unmasked_text_shows_role_and_length_only():
    assert masked_preview("hello world", role="prompt") == "[prompt, 11 chars]"
    assert masked_preview("Q3 budget is 4", role="output") == "[output, 14 chars]"
    assert masked_preview("x" * 80, role="retrieved") == "[retrieved, 80 chars]"
    assert masked_preview("hi") == "[content, 2 chars]"
    # Invisible characters are stripped but are not a mask token.
    assert masked_preview("a\u200bb", role="prompt") == "[prompt, 3 chars]"


def test_long_unmasked_text_is_cut_at_60():
    text = "word " * 17  # 85 characters, nothing to mask
    preview = masked_preview(text, role="prompt")
    assert preview.endswith("…") and len(preview) <= 61
    assert text.startswith(preview[:-1].rstrip())
    cut = masked_preview("word " * 30, n=20)
    assert cut.endswith("…") and len(cut) <= 21


def test_preview_never_reproduces_a_short_text():
    text = "Summarise Q3 expenses for the finance team"
    assert masked_preview(text, role="prompt") == "[prompt, 42 chars]"
