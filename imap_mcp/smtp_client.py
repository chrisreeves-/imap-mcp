"""SMTP client implementation for sending emails."""

import email.utils
import logging
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List, Optional, Sequence, Union

from imap_mcp.models import Email, EmailAddress

logger = logging.getLogger(__name__)


def create_reply_mime(
    original_email: Email,
    reply_to: EmailAddress,
    body: str,
    subject: Optional[str] = None,
    cc: Optional[List[EmailAddress]] = None,
    reply_all: bool = False,
    html_body: Optional[str] = None,
) -> EmailMessage:
    """Create a MIME message for replying to an email.
    
    Args:
        original_email: Original email to reply to
        reply_to: Address to send the reply from
        body: Plain text body of the reply
        subject: Subject for the reply (default: prepend "Re: " to original)
        cc: List of CC recipients (default: none)
        reply_all: Whether to reply to all recipients (default: False)
        html_body: Optional HTML version of the body
        
    Returns:
        MIME message ready for sending
    """
    # Start with a multipart/mixed message
    if html_body:
        message = MIMEMultipart("mixed")
    else:
        message = EmailMessage()
    
    # Set the From header
    message["From"] = str(reply_to)
    
    # Set the To header
    to_recipients = [original_email.from_]
    if reply_all and original_email.to:
        # Add original recipients excluding the sender
        to_recipients.extend([
            recipient for recipient in original_email.to 
            if recipient.address != reply_to.address
        ])
    
    message["To"] = ", ".join(str(recipient) for recipient in to_recipients)
    
    # Set the CC header if applicable
    cc_recipients = []
    if cc:
        cc_recipients.extend(cc)
    elif reply_all and original_email.cc:
        cc_recipients.extend([
            recipient for recipient in original_email.cc 
            if recipient.address != reply_to.address
        ])
    
    if cc_recipients:
        message["Cc"] = ", ".join(str(recipient) for recipient in cc_recipients)
    
    # Set the subject
    if subject:
        message["Subject"] = subject
    else:
        # Add "Re: " prefix if not already present
        original_subject = original_email.subject
        if not original_subject.startswith("Re:"):
            message["Subject"] = f"Re: {original_subject}"
        else:
            message["Subject"] = original_subject
    
    # Set references for threading
    references = []
    if "References" in original_email.headers:
        references.append(original_email.headers["References"])
    if original_email.message_id:
        references.append(original_email.message_id)
    
    if references:
        message["References"] = " ".join(references)
    
    # Set In-Reply-To header
    if original_email.message_id:
        message["In-Reply-To"] = original_email.message_id
    
    # Prepare content
    if html_body:
        # Create multipart/alternative for text and HTML
        alternative = MIMEMultipart("alternative")
        
        # Add plain text part
        plain_text = body
        if original_email.content.text:
            # Quote original plain text
            quoted_original = "\n".join(f"> {line}" for line in original_email.content.text.split("\n"))
            plain_text += f"\n\nOn {email.utils.format_datetime(original_email.date or datetime.now())}, {original_email.from_} wrote:\n{quoted_original}"
        
        text_part = MIMEText(plain_text, "plain", "utf-8")
        alternative.attach(text_part)
        
        # Add HTML part
        html_content = html_body
        if original_email.content.html:
            # Add original HTML with a divider
            html_content += (
                f'\n<div style="border-top: 1px solid #ccc; margin-top: 20px; padding-top: 10px;">'
                f'\n<p>On {email.utils.format_datetime(original_email.date or datetime.now())}, {original_email.from_} wrote:</p>'
                f'\n<blockquote style="margin: 0 0 0 .8ex; border-left: 1px solid #ccc; padding-left: 1ex;">'
                f'\n{original_email.content.html}'
                f'\n</blockquote>'
                f'\n</div>'
            )
        else:
            # Convert plain text to HTML for quoting
            original_text = original_email.content.get_best_content()
            if original_text:
                escaped_text = original_text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                escaped_text = escaped_text.replace("\n", "<br>")
                html_content += (
                    f'\n<div style="border-top: 1px solid #ccc; margin-top: 20px; padding-top: 10px;">'
                    f'\n<p>On {email.utils.format_datetime(original_email.date or datetime.now())}, {original_email.from_} wrote:</p>'
                    f'\n<blockquote style="margin: 0 0 0 .8ex; border-left: 1px solid #ccc; padding-left: 1ex;">'
                    f'\n{escaped_text}'
                    f'\n</blockquote>'
                    f'\n</div>'
                )
        
        html_part = MIMEText(html_content, "html", "utf-8")
        alternative.attach(html_part)
        
        # Attach the alternative part to the message
        message.attach(alternative)
    else:
        # Plain text only
        plain_text = body
        if original_email.content.text:
            # Quote original plain text
            quoted_original = "\n".join(f"> {line}" for line in original_email.content.text.split("\n"))
            plain_text += f"\n\nOn {email.utils.format_datetime(original_email.date or datetime.now())}, {original_email.from_} wrote:\n{quoted_original}"
        
        message.set_content(plain_text)
    
    # Add Date header
    message["Date"] = email.utils.formatdate(localtime=True)
    
    return message


# ---------------------------------------------------------------------------
# build_message + SmtpClient: SMTP transport added 2026-04-26
#
# `create_reply_mime` above stays untouched (it's covered by
# tests/test_smtp_client_composition.py). The additions below provide:
#   - build_message(): a generic MIME builder for new outgoing mail (not just
#     replies), including threading headers when supplied.
#   - SmtpClient: thin wrapper around smtplib that handles STARTTLS / implicit
#     TLS / SASL auth and exposes a single send() method.
# ---------------------------------------------------------------------------


def _ensure_address(value: Union[str, EmailAddress]) -> EmailAddress:
    """Coerce a raw 'Name <addr@host>' or 'addr@host' string to EmailAddress."""
    if isinstance(value, EmailAddress):
        return value
    name, addr = email.utils.parseaddr(value)
    if not addr:
        raise ValueError(f"Could not parse email address from: {value!r}")
    return EmailAddress(name=name or None, address=addr)


def build_message(
    from_address: Union[str, EmailAddress],
    to: Sequence[Union[str, EmailAddress]],
    subject: str,
    body: str,
    cc: Optional[Sequence[Union[str, EmailAddress]]] = None,
    bcc: Optional[Sequence[Union[str, EmailAddress]]] = None,
    body_html: Optional[str] = None,
    in_reply_to: Optional[str] = None,
    references: Optional[Union[str, Sequence[str]]] = None,
    extra_headers: Optional[dict] = None,
) -> EmailMessage:
    """Build a fresh outgoing MIME message.

    Args:
        from_address: Sender — string or EmailAddress.
        to: One or more recipients (strings or EmailAddress).
        subject: Subject line.
        body: Plain-text body.
        cc: Optional CC recipients.
        bcc: Optional BCC recipients (added to envelope only by SmtpClient.send;
            also written to a Bcc header which is removed before transmission).
        body_html: Optional HTML alternative. When supplied, the message is
            multipart/alternative with text and HTML parts.
        in_reply_to: Optional Message-ID to reference (creates In-Reply-To).
        references: Optional References header — either a single Message-ID
            string or a list which will be space-joined.
        extra_headers: Optional dict of additional RFC headers to set verbatim.

    Returns:
        EmailMessage ready to hand to SmtpClient.send().
    """
    from_addr = _ensure_address(from_address)
    to_addrs = [_ensure_address(a) for a in to] if to else []
    cc_addrs = [_ensure_address(a) for a in cc] if cc else []
    bcc_addrs = [_ensure_address(a) for a in bcc] if bcc else []

    if not to_addrs and not cc_addrs and not bcc_addrs:
        raise ValueError("At least one recipient (to/cc/bcc) is required")

    message = EmailMessage()
    message["From"] = str(from_addr)
    if to_addrs:
        message["To"] = ", ".join(str(a) for a in to_addrs)
    if cc_addrs:
        message["Cc"] = ", ".join(str(a) for a in cc_addrs)
    if bcc_addrs:
        # Bcc header is informational here; we strip it before transmission
        # in SmtpClient.send. Recipients still get the message via the
        # SMTP envelope.
        message["Bcc"] = ", ".join(str(a) for a in bcc_addrs)
    message["Subject"] = subject
    message["Date"] = email.utils.formatdate(localtime=True)
    message["Message-ID"] = email.utils.make_msgid(domain=from_addr.address.split("@", 1)[-1] or None)

    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
    if references:
        if isinstance(references, str):
            message["References"] = references
        else:
            message["References"] = " ".join(references)

    if extra_headers:
        for key, value in extra_headers.items():
            # Replace if already present
            if key in message:
                del message[key]
            message[key] = value

    # Body
    message.set_content(body)
    if body_html:
        message.add_alternative(body_html, subtype="html")

    return message


class SmtpClient:
    """Minimal SMTP transport with optional auto-append to Sent.

    Usage:
        client = SmtpClient(smtp_config)
        client.send(message)                  # send only
        client.send(message, imap_client=ic)  # send + APPEND to Sent

    A new SMTP connection is opened per send() call. That's deliberate —
    the cost is negligible for human-driven sends and it sidesteps idle-
    timeout bookkeeping.
    """

    def __init__(self, config) -> None:  # config: SmtpConfig
        self.config = config

    # -- internal helpers ------------------------------------------------

    def _open(self) -> smtplib.SMTP:
        """Open and authenticate an SMTP connection per the config."""
        cfg = self.config
        ssl_context = ssl.create_default_context()
        if not cfg.verify_ssl:
            ssl_context.check_hostname = False
            ssl_context.verify_mode = ssl.CERT_NONE

        if cfg.use_ssl:
            logger.debug("Opening SMTP_SSL connection to %s:%s", cfg.host, cfg.port)
            smtp: smtplib.SMTP = smtplib.SMTP_SSL(
                cfg.host, cfg.port, context=ssl_context, timeout=30
            )
        else:
            logger.debug("Opening SMTP connection to %s:%s", cfg.host, cfg.port)
            smtp = smtplib.SMTP(cfg.host, cfg.port, timeout=30)
            smtp.ehlo()
            if cfg.use_starttls:
                logger.debug("Issuing STARTTLS")
                smtp.starttls(context=ssl_context)
                smtp.ehlo()

        if cfg.username and cfg.password:
            logger.debug("SMTP AUTH as %s", cfg.username)
            smtp.login(cfg.username, cfg.password)
        else:
            logger.warning(
                "SMTP credentials missing (username or password unset); "
                "skipping AUTH. Submission is likely to fail."
            )
        return smtp

    @staticmethod
    def _envelope_recipients(message: EmailMessage) -> List[str]:
        """Extract envelope recipients from To/Cc/Bcc headers."""
        recipients: List[str] = []
        for header in ("To", "Cc", "Bcc"):
            raw = message.get_all(header) or []
            for entry in raw:
                for _, addr in email.utils.getaddresses([entry]):
                    if addr:
                        recipients.append(addr)
        # Dedupe while preserving order
        seen = set()
        deduped: List[str] = []
        for addr in recipients:
            if addr.lower() not in seen:
                seen.add(addr.lower())
                deduped.append(addr)
        return deduped

    @staticmethod
    def _envelope_sender(message: EmailMessage, fallback: Optional[str]) -> str:
        from_header = message.get("From")
        if from_header:
            _, addr = email.utils.parseaddr(from_header)
            if addr:
                return addr
        if fallback:
            return fallback
        raise ValueError("No usable From address on message and no fallback configured")

    # -- public API ------------------------------------------------------

    def send(
        self,
        message: EmailMessage,
        imap_client=None,
        append_to_sent: bool = True,
    ) -> dict:
        """Send a MIME message and optionally APPEND it to the Sent folder.

        Args:
            message: A fully-formed EmailMessage.
            imap_client: Optional ImapClient. If supplied AND append_to_sent
                is True AND a sent folder is configured/discoverable, a copy
                is APPENDed there with the \\Seen flag.
            append_to_sent: Set False to skip the IMAP APPEND even when an
                imap_client is supplied.

        Returns:
            dict with: status ('sent'), message_id, recipients (list),
            sent_folder (str or None), sent_uid (int or None),
            append_error (str or None).
        """
        cfg = self.config
        sender = self._envelope_sender(message, cfg.from_address or cfg.username)
        recipients = self._envelope_recipients(message)
        if not recipients:
            raise ValueError("No recipients on message (To/Cc/Bcc all empty)")

        # Strip Bcc before transmission per RFC 5322 / 6854.
        if "Bcc" in message:
            del message["Bcc"]

        # Send.
        with self._open() as smtp:
            smtp.send_message(message, from_addr=sender, to_addrs=recipients)
        logger.info("Sent message %s to %d recipient(s)", message.get("Message-ID"), len(recipients))

        result = {
            "status": "sent",
            "message_id": message.get("Message-ID"),
            "from": sender,
            "recipients": recipients,
            "sent_folder": None,
            "sent_uid": None,
            "append_error": None,
        }

        # Append to Sent.
        if append_to_sent and imap_client is not None:
            try:
                sent_folder, sent_uid = self._append_to_sent(message, imap_client)
                result["sent_folder"] = sent_folder
                result["sent_uid"] = sent_uid
            except Exception as exc:  # noqa: BLE001 - log and continue
                logger.warning("Failed to APPEND sent message to Sent folder: %s", exc)
                result["append_error"] = str(exc)

        return result

    def _append_to_sent(self, message: EmailMessage, imap_client):
        """APPEND a copy of `message` to the Sent folder, return (folder, uid)."""
        cfg = self.config
        folder = cfg.sent_folder or self._discover_sent_folder(imap_client)
        if not folder:
            raise RuntimeError("Could not determine Sent folder (configure smtp.sent_folder)")

        raw = message.as_bytes()
        # Use the underlying imapclient instance the same way save_draft_mime does.
        try:
            response = imap_client.client.append(
                folder,
                raw,
                flags=("\\Seen",),
                msg_time=datetime.now(),
            )
        except TypeError:
            # Older imapclient signatures — fall back to positional flags arg
            response = imap_client.client.append(folder, raw, ("\\Seen",), datetime.now())

        # Try to extract APPENDUID like save_draft_mime does
        uid = None
        try:
            import re
            if isinstance(response, bytes) and b"APPENDUID" in response:
                match = re.search(rb"APPENDUID\s+\d+\s+(\d+)", response)
                if match:
                    uid = int(match.group(1))
        except Exception:  # noqa: BLE001
            pass

        return folder, uid

    @staticmethod
    def _discover_sent_folder(imap_client) -> Optional[str]:
        """Best-effort autodetect of the Sent folder.

        Strategy: list folders, prefer one with the \\Sent special-use flag,
        otherwise fall back to common names ('Sent', 'Sent Messages',
        'Sent Items', '[Gmail]/Sent Mail').
        """
        candidates = ["Sent", "Sent Messages", "Sent Items", "[Gmail]/Sent Mail"]
        try:
            # imapclient list_folders returns (flags, delimiter, name) tuples
            folders = imap_client.client.list_folders()
            for flags, _delim, name in folders:
                norm_flags = {f.decode().lower() if isinstance(f, bytes) else str(f).lower() for f in (flags or ())}
                if "\\sent" in norm_flags:
                    return name
            # Fallback: name match
            names = {(name if isinstance(name, str) else name.decode()) for _f, _d, name in folders}
            for cand in candidates:
                if cand in names:
                    return cand
        except Exception as exc:  # noqa: BLE001
            logger.debug("Sent-folder discovery failed: %s", exc)
        return None
