from app.falkor.cypher_builder import sanitize_label


def test_sanitize_label_extracts_local_from_hash() -> None:
    assert sanitize_label("http://example.com/ns#Person") == "Person"


def test_sanitize_label_extracts_local_from_slash() -> None:
    assert sanitize_label("https://example.com/ns/Product") == "Product"


def test_sanitize_label_replaces_illegal_chars() -> None:
    assert sanitize_label("https://example.com/ns/Order-line") == "Order_line"


def test_sanitize_label_prepends_underscore_if_starts_with_digit() -> None:
    assert sanitize_label("https://example.com/ns/1Class") == "_1Class"


def test_sanitize_label_handles_empty() -> None:
    assert sanitize_label("") == "Unnamed"
