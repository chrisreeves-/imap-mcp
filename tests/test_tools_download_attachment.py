"""Tests for the download_attachment MCP tool."""

import json
import os
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from mcp.server.fastmcp import FastMCP, Context

from imap_mcp.imap_client import ImapClient
from imap_mcp.models import Email, EmailAddress, EmailAttachment, EmailContent
from imap_mcp.tools import register_tools


@pytest.fixture(autouse=True)
def patch_get_client():
    with patch("imap_mcp.tools.get_client_from_context") as mock_get_client:
        yield mock_get_client


def _make_email(attachments):
    return Email(
        message_id="<dl-test@example.com>",
        subject="Email with attachments",
        from_=EmailAddress(name="Sender", address="sender@example.com"),
        to=[EmailAddress(name="Recipient", address="recipient@example.com")],
        cc=[],
        bcc=[],
        date=datetime.now(),
        content=EmailContent(text="body", html="<p>body</p>"),
        attachments=attachments,
        flags=["\\Seen"],
        headers={},
        folder="INBOX",
        uid=42,
    )


def _att(filename, data, ctype="application/octet-stream"):
    return EmailAttachment(
        filename=filename,
        content_type=ctype,
        size=len(data),
        content_id=None,
        content=data,
    )


@pytest.fixture
def mock_client():
    client = MagicMock(spec=ImapClient)
    return client


@pytest.fixture
def tools(mock_client):
    mcp = MagicMock(spec=FastMCP)
    stored = {}

    def mock_tool_decorator():
        def decorator(func):
            stored[func.__name__] = func
            return func
        return decorator

    mcp.tool = mock_tool_decorator
    register_tools(mcp, mock_client)
    return stored


@pytest.fixture
def mock_context(mock_client, patch_get_client):
    context = MagicMock(spec=Context)
    patch_get_client.return_value = mock_client
    return context


@pytest.mark.asyncio
async def test_single_attachment_no_selector(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email(
        [_att("invoice.pdf", b"PDFDATA", "application/pdf")]
    )
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, save_dir=str(tmp_path)
        )
    )
    assert "error" not in result, result
    assert result["filename"] == "invoice.pdf"
    assert result["size_bytes"] == 7
    assert result["attachment_index"] == 0
    saved = result["saved_path"]
    assert os.path.dirname(saved) == str(tmp_path)
    with open(saved, "rb") as fh:
        assert fh.read() == b"PDFDATA"


@pytest.mark.asyncio
async def test_select_by_index(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email(
        [_att("a.txt", b"AAA"), _att("b.txt", b"BBBB")]
    )
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, attachment_index=1, save_dir=str(tmp_path)
        )
    )
    assert result["filename"] == "b.txt"
    assert result["size_bytes"] == 4
    with open(result["saved_path"], "rb") as fh:
        assert fh.read() == b"BBBB"


@pytest.mark.asyncio
async def test_select_by_filename_case_insensitive(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email(
        [_att("a.txt", b"AAA"), _att("Report.CSV", b"x,y")]
    )
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, filename="report.csv", save_dir=str(tmp_path)
        )
    )
    assert result["filename"] == "Report.CSV"
    assert result["attachment_index"] == 1


@pytest.mark.asyncio
async def test_no_attachments(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email([])
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, save_dir=str(tmp_path)
        )
    )
    assert "no attachments" in result["error"]


@pytest.mark.asyncio
async def test_ambiguous_requires_selector(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email(
        [_att("a.txt", b"AAA"), _att("b.txt", b"BBB")]
    )
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, save_dir=str(tmp_path)
        )
    )
    assert "multiple attachments" in result["error"]
    assert len(result["attachments"]) == 2


@pytest.mark.asyncio
async def test_index_out_of_range(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email([_att("a.txt", b"AAA")])
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, attachment_index=5, save_dir=str(tmp_path)
        )
    )
    assert "out of range" in result["error"]


@pytest.mark.asyncio
async def test_path_traversal_filename_is_contained(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email(
        [_att("../../etc/evil.conf", b"PWNED")]
    )
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, save_dir=str(tmp_path)
        )
    )
    saved = result["saved_path"]
    # Must stay inside the requested directory; only the basename survives.
    assert os.path.dirname(saved) == str(tmp_path)
    assert os.path.basename(saved) == "evil.conf"
    assert not os.path.exists(os.path.join(str(tmp_path), "..", "..", "etc", "evil.conf"))


@pytest.mark.asyncio
async def test_no_overwrite_dedupes(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email([_att("dup.txt", b"NEW")])
    existing = tmp_path / "dup.txt"
    existing.write_bytes(b"OLD")
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, save_dir=str(tmp_path)
        )
    )
    assert os.path.basename(result["saved_path"]) == "dup (1).txt"
    assert existing.read_bytes() == b"OLD"


@pytest.mark.asyncio
async def test_overwrite_true_replaces(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = _make_email([_att("dup.txt", b"NEW")])
    existing = tmp_path / "dup.txt"
    existing.write_bytes(b"OLD")
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 42, mock_context, save_dir=str(tmp_path), overwrite=True
        )
    )
    assert os.path.basename(result["saved_path"]) == "dup.txt"
    assert existing.read_bytes() == b"NEW"


@pytest.mark.asyncio
async def test_email_not_found(tools, mock_client, mock_context, tmp_path):
    mock_client.fetch_email.return_value = None
    result = json.loads(
        await tools["download_attachment"](
            "INBOX", 999, mock_context, save_dir=str(tmp_path)
        )
    )
    assert "not found" in result["error"]
