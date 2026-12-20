"""Tests for database settings, password redaction and connection errors."""

import pytest

from selfmentor_mcp import db
from selfmentor_mcp.errors import SelfMentorError


def test_redact_hides_the_password() -> None:
    url = "postgresql://pulsar:s3cret@localhost:5433/pulsar"
    assert db.redact(url) == "postgresql://pulsar:***@localhost:5433/pulsar"


def test_redact_leaves_a_url_without_password_alone() -> None:
    url = "postgresql://pulsar@localhost:5433/pulsar"
    assert db.redact(url) == url


def test_redact_hides_a_key_value_password() -> None:
    redacted = db.redact("host=localhost port=5433 dbname=pulsar password=s3cret")
    assert "s3cret" not in redacted
    assert "dbname=pulsar" in redacted


def test_redact_hides_an_unparseable_url_completely() -> None:
    assert db.redact("postgresql://u:s3cret@localhost:notaport/db") == db.HIDDEN_URL


def test_missing_url_is_storage_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(db.DATABASE_URL_VAR, raising=False)
    with pytest.raises(SelfMentorError) as caught:
        db.database_url()
    assert caught.value.code == "storage_unavailable"
    assert db.DATABASE_URL_VAR in caught.value.message


def test_blank_url_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(db.DATABASE_URL_VAR, "   ")
    with pytest.raises(SelfMentorError) as caught:
        db.database_url()
    assert caught.value.code == "storage_unavailable"


def test_unreachable_database_hides_the_password() -> None:
    # Port 1 on localhost refuses connections, so this fails fast without a server.
    url = "postgresql://pulsar:s3cret-pw@localhost:1/pulsar"
    with pytest.raises(SelfMentorError) as caught:
        db.connect(url)
    assert caught.value.code == "storage_unavailable"
    assert "s3cret-pw" not in caught.value.message
    assert "localhost:1" in caught.value.message


def test_malformed_url_hides_the_password() -> None:
    with pytest.raises(SelfMentorError) as caught:
        db.connect("postgresql://pulsar:s3cret-pw@localhost:notaport/pulsar")
    assert caught.value.code == "storage_unavailable"
    assert "s3cret-pw" not in caught.value.message


def test_error_body_leaves_out_empty_parts() -> None:
    error = SelfMentorError("invalid_input", "Title is blank.", field="title")
    assert error.to_dict() == {
        "code": "invalid_input",
        "message": "Title is blank.",
        "field": "title",
    }


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        (
            "postgresql://u:p@localhost:5433/pulsar",
            "postgresql://x:y@127.0.0.1:5433/pulsar",
            True,
        ),
        (
            "postgresql://u:p@localhost:5433/pulsar",
            "postgresql://u:p@localhost:5433/pulsar_test",
            False,
        ),
        (
            "postgresql://u:p@localhost:5433/pulsar",
            "postgresql://u:p@localhost:5432/pulsar",
            False,
        ),
    ],
)
def test_same_database(a: str, b: str, same: bool) -> None:
    assert db.same_database(a, b) is same
