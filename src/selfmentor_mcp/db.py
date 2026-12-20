"""Database connection settings and connections.

The connection string comes from DATABASE_URL, set in the environment or in the
repo's .env file. A connection that can't be made becomes a `storage_unavailable`
error whose message never contains the password.
"""

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from selfmentor_mcp.errors import SelfMentorError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL_VAR = "DATABASE_URL"
TEST_DATABASE_URL_VAR = "TEST_DATABASE_URL"
CONNECT_TIMEOUT_SECONDS = 5

# Load .env from the repo root, not the working directory: Claude Code may start
# the server from anywhere. Real environment variables win over the file.
load_dotenv(PROJECT_ROOT / ".env", override=False)


def database_url(var: str = DATABASE_URL_VAR) -> str:
    """The connection string in `var`, or `storage_unavailable` if it isn't set."""
    url = os.environ.get(var, "").strip()
    if not url:
        raise SelfMentorError(
            "storage_unavailable",
            f"{var} is not set. Add it to .env (see .env.example).",
        )
    return url


HIDDEN_URL = "<database URL hidden>"


def redact(url: str) -> str:
    """The connection string with its password replaced by ***, safe to show or log.

    Handles both URL form (postgresql://...) and key=value form. Anything that
    can't be parsed is hidden completely.
    """
    try:
        parts = urlsplit(url)
        if parts.scheme in ("postgresql", "postgres"):
            if parts.password is None:
                return url
            host = parts.hostname or ""
            if parts.port is not None:  # raises ValueError on a non-numeric port
                host = f"{host}:{parts.port}"
            user = parts.username or ""
            return urlunsplit(parts._replace(netloc=f"{user}:***@{host}"))
        info = conninfo_to_dict(url)
    except (ValueError, psycopg.ProgrammingError):
        return HIDDEN_URL
    if "password" in info:
        info["password"] = "***"
    return make_conninfo("", **info)


def _password(url: str) -> str | None:
    try:
        return conninfo_to_dict(url).get("password")
    except psycopg.ProgrammingError:
        return None


def _scrub(text: str, password: str | None) -> str:
    """Remove the password from a driver message, in case it was echoed back."""
    return text.replace(password, "***") if password else text


def connect(url: str | None = None) -> psycopg.Connection:
    """Open a connection to `url` (default: DATABASE_URL), with the session in UTC."""
    url = url or database_url()
    password = _password(url)
    try:
        conn = psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_SECONDS)
    except psycopg.ProgrammingError:
        # A malformed connection string. Don't echo it: it may hold the password.
        raise SelfMentorError(
            "storage_unavailable", "The database URL is not a valid connection string."
        ) from None
    except psycopg.OperationalError as error:
        reason = _scrub(str(error).strip(), password)
        raise SelfMentorError(
            "storage_unavailable",
            f"Can't connect to the database at {redact(url)}: {reason}",
        ) from None
    # Times are stored and returned in UTC, whatever the server's own time zone.
    conn.execute("SET TIME ZONE 'UTC'")
    conn.commit()
    return conn


def same_database(a: str, b: str) -> bool:
    """True when two connection strings point at the same host, port and database."""

    def key(url: str) -> tuple[str, str, str]:
        info = conninfo_to_dict(url)
        host = info.get("host", "localhost")
        if host in ("127.0.0.1", "::1"):
            host = "localhost"
        return (host, str(info.get("port", "5432")), info.get("dbname", ""))

    return key(a) == key(b)
