"""Tests for the read_attachment MCP tool."""
import io
import json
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
        message_id="<ra-test@example.com>",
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
    return MagicMock(spec=ImapClient)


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


async def _call(tools, ctx, **kw):
    return json.loads(await tools["read_attachment"]("INBOX", 42, ctx, **kw))


@pytest.mark.asyncio
async def test_text_attachment_decoded(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = _make_email(
        [_att("note.txt", "hello world".encode(), "text/plain")]
    )
    result = await _call(tools, mock_context)
    assert "error" not in result, result
    assert result["filename"] == "note.txt"
    assert result["text"] == "hello world"
    assert result["extraction_method"].startswith("decode")
    assert result["truncated"] is False


@pytest.mark.asyncio
async def test_csv_by_filename_case_insensitive(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = _make_email(
        [
            _att("a.txt", b"AAA", "text/plain"),
            _att("Report.CSV", b"x,y\n1,2", "application/octet-stream"),
        ]
    )
    result = await _call(tools, mock_context, filename="report.csv")
    assert result["filename"] == "Report.CSV"
    assert result["attachment_index"] == 1
    assert "1,2" in result["text"]


@pytest.mark.asyncio
async def test_truncation(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = _make_email(
        [_att("big.txt", ("A" * 100).encode(), "text/plain")]
    )
    result = await _call(tools, mock_context, max_chars=10)
    assert result["truncated"] is True
    assert result["text"].startswith("AAAAAAAAAA")
    assert "truncated" in result["text"]


@pytest.mark.asyncio
async def test_non_extractable_type(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = _make_email(
        [_att("logo.png", b"\x89PNG\r\n", "image/png")]
    )
    result = await _call(tools, mock_context)
    assert "not" in result["error"].lower()
    assert result["content_type"] == "image/png"


@pytest.mark.asyncio
async def test_no_attachments(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = _make_email([])
    result = await _call(tools, mock_context)
    assert "no attachments" in result["error"]


@pytest.mark.asyncio
async def test_ambiguous_requires_selector(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = _make_email(
        [_att("a.txt", b"AAA", "text/plain"), _att("b.txt", b"BBB", "text/plain")]
    )
    result = await _call(tools, mock_context)
    assert "multiple attachments" in result["error"]
    assert len(result["attachments"]) == 2


@pytest.mark.asyncio
async def test_index_out_of_range(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = _make_email(
        [_att("a.txt", b"AAA", "text/plain")]
    )
    result = await _call(tools, mock_context, attachment_index=9)
    assert "out of range" in result["error"]


@pytest.mark.asyncio
async def test_email_not_found(tools, mock_client, mock_context):
    mock_client.fetch_email.return_value = None
    result = await _call(tools, mock_context)
    assert "not found" in result["error"]


@pytest.mark.asyncio
async def test_pdf_routes_to_pypdf(tools, mock_client, mock_context):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    mock_client.fetch_email.return_value = _make_email(
        [_att("invoice.pdf", buf.getvalue(), "application/pdf")]
    )
    result = await _call(tools, mock_context)
    assert result["extraction_method"] == "pypdf"
    assert result["page_count"] == 1


@pytest.mark.asyncio
async def test_xlsx_routes_to_openpyxl(tools, mock_client, mock_context):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["name", "amount"])
    ws.append(["coffee", 5])
    buf = io.BytesIO()
    wb.save(buf)
    mock_client.fetch_email.return_value = _make_email(
        [
            _att(
                "sheet.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        ]
    )
    result = await _call(tools, mock_context)
    assert result["extraction_method"] == "openpyxl"
    assert "Data" in result["sheet_names"]
    assert "coffee" in result["text"]
