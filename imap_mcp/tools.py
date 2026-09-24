"""MCP tools implementation for email operations."""

import json
import logging
import os
from datetime import datetime
from typing import Dict, List, Optional, Union, Any


from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp import Context

from imap_mcp.imap_client import ImapClient
from imap_mcp.models import EmailAddress
from imap_mcp.resources import get_client_from_context, get_smtp_client_from_context

from typing import Dict
from datetime import datetime

logger = logging.getLogger(__name__)

# Define the path for storing tasks
TASKS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "tasks.json")

def register_tools(mcp: FastMCP, imap_client: ImapClient) -> None:
    """Register MCP tools.
    
    Args:
        mcp: MCP server
        imap_client: IMAP client
    """

    # Using decorator pattern to register tools
    @mcp.tool()
    async def draft_meeting_reply_tool(invite_details: Dict[str, Any], availability_status: bool, ctx: Context) -> Dict[str, str]:
        """Drafts a meeting reply (accept/decline) based on calendar invite details and availability.
        
        Args:
            invite_details: Dictionary containing invite details (subject, start_time, end_time, organizer, location)
            availability_status: Whether the user is available for the meeting (True=available/accept, False=unavailable/decline)
            ctx: MCP context
            
        Returns:
            Dictionary with reply text and additional metadata
        """
        return await draft_meeting_reply(invite_details, availability_status, ctx)
    
    @mcp.tool()
    async def identify_meeting_invite_tool(folder: str, uid: int, ctx: Context) -> Dict[str, Any]:
        """Identifies if an email is a meeting invite and extracts relevant details.
        
        Args:
            folder: Email folder name
            uid: Email UID
            ctx: MCP context
            
        Returns:
            Dictionary with invite details if it's a meeting invite, or status information if not
        """
        return await identify_meeting_invite(folder, uid, ctx)
    
    @mcp.tool()
    async def check_calendar_availability_tool(start_time: str, end_time: str, ctx: Context) -> Dict[str, Any]:
        """Checks calendar availability for a given time slot.
        
        Args:
            start_time: Meeting start time (ISO format)
            end_time: Meeting end time (ISO format)
            ctx: MCP context
            
        Returns:
            Dictionary with availability status and additional information
        """
        return await check_calendar_availability(start_time, end_time, ctx)
    
    @mcp.tool()
    async def process_invite_email_tool(folder: str, uid: int, ctx: Context) -> Dict[str, Any]:
        """Processes a meeting invitation email: identifies invite, checks availability, drafts reply, saves draft.
        
        Args:
            folder: Email folder name
            uid: Email UID
            ctx: MCP context
            
        Returns:
            Dictionary with processing results and status information
        """
        return await process_invite_email(folder, uid, ctx)
    
    @mcp.tool()
    async def create_task(description: str, ctx: Context, due_date: Optional[str] = None, 
                          priority: Optional[int] = None) -> str:
        """Creates a new task and saves it to a local file.
        
        Args:
            description: Task description
            ctx: MCP context
            due_date: Optional due date in ISO format
            priority: Optional priority (1=high, 2=medium, 3=low)
            
        Returns:
            Success message or error information
        """
        # Call the internal implementation
        return await _create_task_impl(description, ctx, due_date, priority)
    
    @mcp.tool()
    async def draft_reply_tool(folder: str, uid: int, reply_body: str, ctx: Context,
                           reply_all: bool = False, cc: Optional[List[str]] = None,
                           body_html: Optional[str] = None) -> Dict[str, Any]:
        """Creates a draft reply to an email and saves it to the drafts folder.
        
        Args:
            folder: Email folder name
            uid: Email UID
            reply_body: Reply text content
            ctx: MCP context
            reply_all: Whether to reply to all recipients
            cc: Optional CC recipients
            body_html: Optional HTML version of the reply
            
        Returns:
            Dictionary with status and the UID of the created draft
        """
        # Avoid recursion by calling the internal implementation
        return await _draft_reply_impl(folder, uid, reply_body, ctx, reply_all, cc, body_html)
    
    # Move email to a different folder
    @mcp.tool()
    async def move_email(
        folder: str, 
        uid: int, 
        target_folder: str,
        ctx: Context,
    ) -> str:
        """Move email to another folder.
        
        Args:
            folder: Source folder
            uid: Email UID
            target_folder: Target folder
            ctx: MCP context
            
        Returns:
            Success message or error message
        """
        client = get_client_from_context(ctx)
        
        try:
            success = client.move_email(uid, folder, target_folder)
            if success:
                return f"Email moved from {folder} to {target_folder}"
            else:
                return "Failed to move email"
        except Exception as e:
            logger.error(f"Error moving email: {e}")
            return f"Error: {e}"
    
    # Mark email as read
    @mcp.tool()
    async def mark_as_read(
        folder: str,
        uid: int,
        ctx: Context,
    ) -> str:
        """Mark email as read.
        
        Args:
            folder: Folder name
            uid: Email UID
            ctx: MCP context
            
        Returns:
            Success message or error message
        """
        client = get_client_from_context(ctx)
        
        try:
            success = client.mark_email(uid, folder, r"\Seen", True)
            if success:
                return "Email marked as read"
            else:
                return "Failed to mark email as read"
        except Exception as e:
            logger.error(f"Error marking email as read: {e}")
            return f"Error: {e}"
    
    # Mark email as unread
    @mcp.tool()
    async def mark_as_unread(
        folder: str,
        uid: int,
        ctx: Context,
    ) -> str:
        """Mark email as unread.
        
        Args:
            folder: Folder name
            uid: Email UID
            ctx: MCP context
            
        Returns:
            Success message or error message
        """
        client = get_client_from_context(ctx)
        
        try:
            success = client.mark_email(uid, folder, r"\Seen", False)
            if success:
                return "Email marked as unread"
            else:
                return "Failed to mark email as unread"
        except Exception as e:
            logger.error(f"Error marking email as unread: {e}")
            return f"Error: {e}"
    
    # Flag email (important/starred)
    @mcp.tool()
    async def flag_email(
        folder: str,
        uid: int,
        ctx: Context,
        flag: bool = True,
    ) -> str:
        """Flag or unflag email.
        
        Args:
            folder: Folder name
            uid: Email UID
            flag: True to flag, False to unflag
            ctx: MCP context
            
        Returns:
            Success message or error message
        """
        client = get_client_from_context(ctx)
        
        try:
            success = client.mark_email(uid, folder, r"\Flagged", flag)
            if success:
                return f"Email {'flagged' if flag else 'unflagged'}"
            else:
                return f"Failed to {'flag' if flag else 'unflag'} email"
        except Exception as e:
            logger.error(f"Error flagging email: {e}")
            return f"Error: {e}"
    
    # Delete email
    @mcp.tool()
    async def delete_email(
        folder: str,
        uid: int,
        ctx: Context,
    ) -> str:
        """Delete email.
        
        Args:
            folder: Folder name
            uid: Email UID
            ctx: MCP context
            
        Returns:
            Success message or error message
        """
        client = get_client_from_context(ctx)
        
        try:
            success = client.delete_email(uid, folder)
            if success:
                return "Email deleted"
            else:
                return "Failed to delete email"
        except Exception as e:
            logger.error(f"Error deleting email: {e}")
            return f"Error: {e}"
    
    # Search for emails
    @mcp.tool()
    async def create_folder(
        folder_name: str,
        ctx: Context,
    ) -> str:
        """Create a new IMAP folder.
        
        Args:
            folder_name: Full folder path using dot notation (e.g., 'Folders.NewService')
            ctx: MCP context
            
        Returns:
            Success message or error message
        """
        client = get_client_from_context(ctx)
        
        try:
            success = client.create_folder(folder_name)
            if success:
                return f"Successfully created folder: {folder_name}"
            else:
                return "Failed to create folder"
        except ValueError as ve:
            logger.error(f"Validation error: {ve}")
            return f"Error: {ve}"
        except Exception as e:
            logger.error(f"Error creating folder: {e}")
            return f"Error: {e}"


    @mcp.tool()
    async def list_folders(
        ctx: Context,
        refresh: bool = False,
        prefix: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> str:
        """List available IMAP folders.

        Returns the full folder hierarchy using dot notation (e.g. 'Folders.AWS',
        'Friends and Family.David Reeves'). Cached on the client between calls
        unless refresh=True.

        Args:
            refresh: Force refresh the folder cache from the server (default: False)
            prefix: Optional prefix filter (e.g. 'Folders.AWS' returns only paths
                whose name starts with that string, case-sensitive, exact match)
            limit: Optional maximum number of folder paths to return after filtering
            ctx: MCP context

        Returns:
            JSON-formatted object with 'count' (total matching), 'returned' (after
            limit), and 'folders' (list of folder path strings).
        """
        client = get_client_from_context(ctx)

        try:
            folders = client.list_folders(refresh=refresh)

            if prefix:
                folders = [f for f in folders if f.startswith(prefix)]

            total = len(folders)

            if limit is not None and limit >= 0:
                folders = folders[:limit]

            return json.dumps({
                "count": total,
                "returned": len(folders),
                "folders": folders,
            }, indent=2)
        except Exception as e:
            logger.error(f"Error listing folders: {e}")
            return f"Error: {e}"

    # Get folder metadata via read-only IMAP SELECT
    @mcp.tool()
    async def get_folder(
        folder: str,
        ctx: Context,
    ) -> str:
        """Get folder metadata: message counts, UID info, flags.

        Performs a read-only IMAP SELECT on the folder. Useful for checking
        whether a folder exists, how many messages it contains, and how many
        are unread, without fetching any email bodies.

        Args:
            folder: Full folder path using dot notation (e.g. 'INBOX',
                'Folders.AWS', 'Reports.Backup Reports.Vanguard')
            ctx: MCP context

        Returns:
            JSON-formatted object with folder name and IMAP SELECT response
            fields: exists (total messages), recent, uidnext, uidvalidity,
            unseen, flags, permanentflags. Includes a 'raw' field with the
            full normalized SELECT response.
        """
        client = get_client_from_context(ctx)

        def _normalize(value):
            if isinstance(value, bytes):
                return value.decode("utf-8", errors="replace")
            if isinstance(value, (list, tuple)):
                return [_normalize(v) for v in value]
            if isinstance(value, dict):
                return {_normalize(k): _normalize(v) for k, v in value.items()}
            return value

        try:
            result = client.select_folder(folder, readonly=True)
            normalized = _normalize(result)

            output = {"folder": folder, "raw": normalized}

            for key in ("EXISTS", "RECENT", "UIDNEXT", "UIDVALIDITY", "UNSEEN",
                        "FLAGS", "PERMANENTFLAGS"):
                if key in normalized:
                    output[key.lower()] = normalized[key]

            return json.dumps(output, indent=2, default=str)
        except ValueError as ve:
            logger.error(f"Validation error for folder {folder}: {ve}")
            return f"Error: {ve}"
        except ConnectionError as ce:
            logger.error(f"Connection error selecting folder {folder}: {ce}")
            return f"Error: {ce}"
        except Exception as e:
            logger.error(f"Error getting folder {folder}: {e}")
            return f"Error: {e}"

    @mcp.tool()
    async def get_email(
        folder: str,
        uid: int,
        ctx: Context,
        include_html: bool = False,
        include_headers: bool = False,
        max_body_chars: Optional[int] = None,
    ) -> str:
        """Get full email content (body, headers, metadata) by UID.

        Fetches the full email body using IMAP BODY.PEEK[] so the message is
        NOT marked as read. Returns plain text body by default; set
        include_html=True to also include HTML.

        Args:
            folder: Folder containing the email (e.g. 'INBOX', 'Folders.AWS')
            uid: Email UID (from search_emails results)
            ctx: MCP context
            include_html: Include the HTML body alongside text (default False)
            include_headers: Include all RFC headers as a dict (default False)
            max_body_chars: Truncate text/html bodies to this many characters
                (default None = no limit)

        Returns:
            JSON object with: uid, folder, message_id, subject, from, to, cc,
            bcc, date, flags, in_reply_to, references, body_text, attachments
            (filename/type/size/content_id, no content), and optionally
            body_html and headers when requested.
        """
        client = get_client_from_context(ctx)

        try:
            email_obj = client.fetch_email(uid, folder)
            if not email_obj:
                return json.dumps({
                    "error": f"Email with UID {uid} not found in folder {folder}"
                }, indent=2)

            body_text_full = email_obj.content.text or ""
            body_html_full = email_obj.content.html or ""

            body_text = body_text_full
            body_html = body_html_full

            if max_body_chars is not None and max_body_chars > 0:
                if len(body_text_full) > max_body_chars:
                    remaining = len(body_text_full) - max_body_chars
                    body_text = (
                        body_text_full[:max_body_chars]
                        + f"\n\n[...truncated, {remaining} more chars]"
                    )
                if include_html and len(body_html_full) > max_body_chars:
                    remaining = len(body_html_full) - max_body_chars
                    body_html = (
                        body_html_full[:max_body_chars]
                        + f"\n\n[...truncated, {remaining} more chars]"
                    )

            result = {
                "uid": email_obj.uid,
                "folder": email_obj.folder,
                "message_id": email_obj.message_id,
                "subject": email_obj.subject,
                "from": str(email_obj.from_),
                "to": [str(a) for a in email_obj.to],
                "cc": [str(a) for a in email_obj.cc],
                "bcc": [str(a) for a in email_obj.bcc],
                "date": email_obj.date.isoformat() if email_obj.date else None,
                "flags": email_obj.flags,
                "in_reply_to": email_obj.in_reply_to,
                "references": email_obj.references,
                "body_text": body_text,
                "attachments": [
                    {
                        "filename": a.filename,
                        "content_type": a.content_type,
                        "size": a.size,
                        "content_id": a.content_id,
                    }
                    for a in email_obj.attachments
                ],
            }

            if include_html:
                result["body_html"] = body_html

            if include_headers:
                result["headers"] = email_obj.headers

            return json.dumps(result, indent=2, default=str)

        except ValueError as ve:
            logger.error(f"Validation error fetching email: {ve}")
            return json.dumps({"error": f"Validation error: {ve}"}, indent=2)
        except ConnectionError as ce:
            logger.error(f"Connection error fetching email: {ce}")
            return json.dumps({"error": f"Connection error: {ce}"}, indent=2)
        except Exception as e:
            logger.error(f"Error fetching email UID {uid} from {folder}: {e}")
            return json.dumps({"error": f"Error: {e}"}, indent=2)

    @mcp.tool()
    async def download_attachment(
        folder: str,
        uid: int,
        ctx: Context,
        attachment_index: Optional[int] = None,
        filename: Optional[str] = None,
        save_dir: Optional[str] = None,
        overwrite: bool = False,
    ) -> str:
        """Download one attachment from an email to local disk.

        Fetches the email with IMAP BODY.PEEK[] (does NOT mark it read),
        selects an attachment, and writes its decoded bytes to a file.

        Identify the attachment by either ``attachment_index`` (0-based,
        matching the order in ``get_email``'s ``attachments`` array) or
        ``filename`` (case-insensitive exact match). If the email has exactly
        one attachment, both may be omitted.

        Args:
            folder: Folder containing the email (e.g. 'INBOX', 'Folders.AWS')
            uid: Email UID (from search_emails results)
            ctx: MCP context
            attachment_index: 0-based index into the email's attachment list
            filename: Attachment filename to match (case-insensitive)
            save_dir: Directory to write into. Defaults to the
                IMAP_ATTACHMENT_DIR env var, else ~/Downloads. Created if
                missing.
            overwrite: Overwrite an existing file. When False (default) a
                numeric suffix is added so existing files are never clobbered.

        Returns:
            JSON with: saved_path, filename, content_type, size_bytes,
            attachment_index, and the email's subject/uid/folder. On failure,
            a JSON object with an "error" key (and "attachments" listing the
            available choices when selection is ambiguous).
        """
        client = get_client_from_context(ctx)

        try:
            email_obj = client.fetch_email(uid, folder)
            if not email_obj:
                return json.dumps({
                    "error": f"Email with UID {uid} not found in folder {folder}"
                }, indent=2)

            attachments = email_obj.attachments or []
            if not attachments:
                return json.dumps({
                    "error": f"Email UID {uid} in {folder} has no attachments"
                }, indent=2)

            def _choices() -> List[Dict[str, Any]]:
                return [
                    {
                        "attachment_index": i,
                        "filename": a.filename,
                        "content_type": a.content_type,
                        "size": a.size,
                    }
                    for i, a in enumerate(attachments)
                ]

            # Resolve which attachment to download.
            if attachment_index is not None:
                if attachment_index < 0 or attachment_index >= len(attachments):
                    return json.dumps({
                        "error": (
                            f"attachment_index {attachment_index} out of range "
                            f"(email has {len(attachments)} attachment(s))"
                        ),
                        "attachments": _choices(),
                    }, indent=2)
                idx = attachment_index
            elif filename is not None:
                matches = [
                    i for i, a in enumerate(attachments)
                    if (a.filename or "").lower() == filename.lower()
                ]
                if not matches:
                    return json.dumps({
                        "error": f"No attachment named {filename!r}",
                        "attachments": _choices(),
                    }, indent=2)
                if len(matches) > 1:
                    return json.dumps({
                        "error": (
                            f"{len(matches)} attachments named {filename!r}; "
                            "use attachment_index to disambiguate"
                        ),
                        "attachments": _choices(),
                    }, indent=2)
                idx = matches[0]
            elif len(attachments) == 1:
                idx = 0
            else:
                return json.dumps({
                    "error": (
                        "Email has multiple attachments; specify "
                        "attachment_index or filename"
                    ),
                    "attachments": _choices(),
                }, indent=2)

            att = attachments[idx]
            if att.content is None:
                return json.dumps({
                    "error": (
                        f"Attachment {idx} ({att.filename!r}) has no decodable "
                        "content"
                    ),
                }, indent=2)

            # Resolve and create the destination directory.
            target_dir = (
                save_dir
                or os.environ.get("IMAP_ATTACHMENT_DIR")
                or os.path.join(os.path.expanduser("~"), "Downloads")
            )
            target_dir = os.path.abspath(os.path.expanduser(target_dir))
            os.makedirs(target_dir, exist_ok=True)

            # Sanitize the filename: basename only, no path separators or
            # parent refs, so a crafted attachment name cannot escape the dir.
            safe_name = os.path.basename(att.filename or f"attachment_{idx}")
            safe_name = safe_name.replace("\x00", "").strip().lstrip(".")
            if not safe_name or safe_name in (".", ".."):
                safe_name = f"attachment_{idx}"

            dest = os.path.join(target_dir, safe_name)
            if not overwrite:
                root, ext = os.path.splitext(safe_name)
                n = 1
                while os.path.exists(dest):
                    dest = os.path.join(target_dir, f"{root} ({n}){ext}")
                    n += 1

            with open(dest, "wb") as fh:
                fh.write(att.content)

            logger.info(
                "Downloaded attachment uid=%s %r -> %s (%d bytes)",
                uid, att.filename, dest, len(att.content),
            )

            return json.dumps({
                "saved_path": dest,
                "filename": att.filename,
                "content_type": att.content_type,
                "size_bytes": len(att.content),
                "attachment_index": idx,
                "uid": email_obj.uid,
                "folder": email_obj.folder,
                "subject": email_obj.subject,
            }, indent=2, default=str)

        except ValueError as ve:
            logger.error(f"Validation error downloading attachment: {ve}")
            return json.dumps({"error": f"Validation error: {ve}"}, indent=2)
        except ConnectionError as ce:
            logger.error(f"Connection error downloading attachment: {ce}")
            return json.dumps({"error": f"Connection error: {ce}"}, indent=2)
        except OSError as oe:
            logger.error(f"Filesystem error downloading attachment: {oe}")
            return json.dumps({"error": f"Filesystem error: {oe}"}, indent=2)
        except Exception as e:
            logger.error(
                f"Error downloading attachment uid={uid} from {folder}: {e}"
            )
            return json.dumps({"error": f"Error: {e}"}, indent=2)

    @mcp.tool()
    async def search_emails(
        query: str,
        ctx: Context,
        folder: Optional[str] = None,
        criteria: str = "text",
        limit: int = 10,
    ) -> str:
        """Search for emails.
        
        Args:
            query: Search query
            folder: Folder to search in (None for all folders)
            criteria: Search criteria (text, from, to, subject, all, unseen, seen)
            limit: Maximum number of results
            ctx: MCP context
            
        Returns:
            JSON-formatted list of search results
        """
        client = get_client_from_context(ctx)
        
        # Define search criteria
        search_criteria_map = {
            "text": ["TEXT", query],
            "from": ["FROM", query],
            "to": ["TO", query],
            "subject": ["SUBJECT", query],
            "all": "ALL",
            "unseen": "UNSEEN",
            "seen": "SEEN",
            "today": "today",
            "week": "week",
            "month": "month",
        }
        
        if criteria.lower() not in search_criteria_map:
            return f"Invalid search criteria: {criteria}"
        
        search_criteria = search_criteria_map[criteria.lower()]
        
        folders_to_search = [folder] if folder else client.list_folders()
        results = []
        
        errors = []
        for current_folder in folders_to_search:
            attempts = 0
            while True:
                attempts += 1
                try:
                    # Search for emails
                    uids = client.search(search_criteria, folder=current_folder)
                    
                    # Limit results and sort by newest first
                    uids = sorted(uids, reverse=True)[:limit]
                    
                    if uids:
                        # Fetch emails
                        emails = client.fetch_emails(uids, folder=current_folder)
                        
                        # Create summaries
                        for uid, email_obj in emails.items():
                            results.append({
                                "uid": uid,
                                "folder": current_folder,
                                "from": str(email_obj.from_),
                                "to": [str(to) for to in email_obj.to],
                                "subject": email_obj.subject,
                                "date": email_obj.date.isoformat() if email_obj.date else None,
                                "flags": email_obj.flags,
                                "has_attachments": len(email_obj.attachments) > 0,
                            })
                    break
                except Exception as e:
                    msg = f"Error searching folder {current_folder}: {e}"
                    logger.warning(msg)
                    # On the first failure force a reconnect and retry once;
                    # this rescues the common case where the IMAP socket has
                    # been silently killed by the server (idle timeout).
                    if attempts == 1:
                        try:
                            client.disconnect()
                            client.connect()
                            logger.info("Reconnected after IMAP error, retrying once")
                            continue
                        except Exception as reconnect_err:
                            logger.error(f"Reconnect failed: {reconnect_err}")
                    errors.append(msg)
                    break
        # Surface errors to the caller instead of returning [] silently — the
        # original behaviour made connection problems look like empty mailboxes.
        if errors and not results:
            return json.dumps({"error": "; ".join(errors)}, indent=2)
        
        # Sort results by date (newest first)
        results.sort(
            key=lambda x: x.get("date") or "0", 
            reverse=True
        )
        
        # Apply global limit
        results = results[:limit]
        
        return json.dumps(results, indent=2)
    
    # Process email interactive session
    @mcp.tool()
    async def process_email(
        folder: str,
        uid: int,
        action: str,
        ctx: Context,
        notes: Optional[str] = None,
        target_folder: Optional[str] = None,
    ) -> str:
        """Process an email with specified action.
        
        This is a higher-level tool that combines multiple actions and records
        the decision for learning purposes.
        
        Args:
            folder: Folder name
            uid: Email UID
            action: Action to take (move, read, unread, flag, unflag, delete)
            notes: Optional notes about the decision
            target_folder: Target folder for move action
            ctx: MCP context
            
        Returns:
            Success message or error message
        """
        client = get_client_from_context(ctx)
        
        # Fetch the email first to have context for learning
        email_obj = client.fetch_email(uid, folder)
        if not email_obj:
            return f"Email with UID {uid} not found in folder {folder}"
        
        # Process the action
        result = ""
        try:
            if action.lower() == "move":
                if not target_folder:
                    return "Target folder must be specified for move action"
                client.move_email(uid, folder, target_folder)
                result = f"Email moved from {folder} to {target_folder}"
            elif action.lower() == "read":
                client.mark_email(uid, folder, r"\Seen", True)
                result = "Email marked as read"
            elif action.lower() == "unread":
                client.mark_email(uid, folder, r"\Seen", False)
                result = "Email marked as unread"
            elif action.lower() == "flag":
                client.mark_email(uid, folder, r"\Flagged", True)
                result = "Email flagged"
            elif action.lower() == "unflag":
                client.mark_email(uid, folder, r"\Flagged", False)
                result = "Email unflagged"
            elif action.lower() == "delete":
                client.delete_email(uid, folder)
                result = "Email deleted"
            else:
                return f"Invalid action: {action}"
            
            # TODO: Record the action for learning in a separate module
            
            return result
        except Exception as e:
            logger.error(f"Error processing email: {e}")
            return f"Error: {e}"

    # Process meeting invite and generate a draft reply
    @mcp.tool()
    async def process_meeting_invite(
        folder: str,
        uid: int,
        ctx: Context,
        availability_mode: str = "random",
    ) -> dict:
        """Process a meeting invite email and create a draft reply.
        
        This tool orchestrates the full workflow:
        1. Identifies if the email is a meeting invite
        2. Checks calendar availability for the meeting time
        3. Generates an appropriate reply (accept/decline)
        4. Creates a MIME message for the reply
        5. Saves the reply as a draft
        
        Args:
            folder: Folder containing the invite email
            uid: UID of the invite email
            ctx: MCP context
            availability_mode: Mode for availability check (random, always_available, 
                              always_busy, business_hours, weekdays)
            
        Returns:
            Dictionary with the processing result:
              - status: "success", "not_invite", or "error"
              - message: Description of the result
              - draft_uid: UID of the saved draft (if successful)
              - draft_folder: Folder where the draft was saved (if successful)
              - availability: Whether the time slot was available
        """
        from imap_mcp.workflows.invite_parser import identify_meeting_invite_details
        from imap_mcp.workflows.calendar_mock import check_mock_availability
        from imap_mcp.workflows.meeting_reply import generate_meeting_reply_content
        from imap_mcp.smtp_client import create_reply_mime

        client = get_client_from_context(ctx)
        result = {
            "status": "error",
            "message": "An error occurred during processing",
            "draft_uid": None,
            "draft_folder": None,
            "availability": None
        }
        
        try:
            # Step 1: Fetch the original email
            logger.info(f"Fetching email UID {uid} from folder {folder}")
            email_obj = client.fetch_email(uid, folder)
            
            if not email_obj:
                result["message"] = f"Email with UID {uid} not found in folder {folder}"
                return result
            
            # Step 2: Identify if it's a meeting invite
            logger.info(f"Analyzing email for meeting invite details: {email_obj.subject}")
            invite_result = identify_meeting_invite_details(email_obj)
            
            if not invite_result["is_invite"]:
                result["status"] = "not_invite"
                result["message"] = "The email is not a meeting invite"
                return result
            
            invite_details = invite_result["details"]
            
            # Step 3: Check calendar availability
            logger.info(f"Checking calendar availability for meeting: {invite_details['subject']}")
            availability_result = check_mock_availability(
                invite_details.get("start_time"),
                invite_details.get("end_time"),
                availability_mode
            )
            
            result["availability"] = availability_result["available"]
            
            # Step 4: Generate reply content
            logger.info(f"Generating {'accept' if availability_result['available'] else 'decline'} reply")
            reply_content = generate_meeting_reply_content(invite_details, availability_result)
            
            # Step 5: Create MIME message for reply
            logger.info("Creating MIME message for reply")
            # Create EmailAddress object for the reply sender (use the original recipient)
            if email_obj.to and len(email_obj.to) > 0:
                reply_from = email_obj.to[0]
            else:
                # Fallback to a default if no recipient in original email
                reply_from = EmailAddress(
                    name="Me",
                    address=client.config.username
                )
            
            # Create the reply MIME message - using the standalone function
            mime_message = create_reply_mime(
                original_email=email_obj,
                reply_to=reply_from,
                body=reply_content["reply_body"],
                subject=reply_content["reply_subject"],
                # Don't use reply_all for meeting responses
                reply_all=False
            )
            
            # Step 6: Save as draft
            logger.info("Saving reply as draft")
            draft_uid = client.save_draft_mime(mime_message)
            
            if draft_uid:
                drafts_folder = client._get_drafts_folder()
                result["status"] = "success"
                result["message"] = f"Draft reply created: {reply_content['reply_type']}"
                result["draft_uid"] = draft_uid
                result["draft_folder"] = drafts_folder
                logger.info(f"Draft saved successfully with UID {draft_uid} in folder {drafts_folder}")
            else:
                result["message"] = "Failed to save draft"
            
        except Exception as e:
            logger.error(f"Error processing meeting invite: {e}")
            result["message"] = f"Error: {e}"
        
        return result


    # ---------------------------------------------------------------
    # send_email — added 2026-04-26
    # Builds a fresh outgoing message and transmits it via SMTP. The
    # SmtpClient is pulled from the lifespan context, which is None
    # unless an `smtp:` block is present in config.yaml (or SMTP_*
    # env vars are set). When sending succeeds and append_to_sent
    # is true, a copy is APPENDed to the Sent folder via IMAP so the
    # message lands where mail clients expect.
    # ---------------------------------------------------------------
    @mcp.tool()
    async def send_email(
        to: List[str],
        subject: str,
        body: str,
        ctx: Context,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        body_html: Optional[str] = None,
        in_reply_to: Optional[str] = None,
        references: Optional[List[str]] = None,
        from_address: Optional[str] = None,
        append_to_sent: bool = True,
        delete_draft_uid: Optional[int] = None,
        delete_draft_folder: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send an email via SMTP, optionally APPEND to Sent and delete a draft.

        Builds a fresh RFC-5322 message from the supplied fields and submits it
        to the configured SMTP server. On success, the message is also
        APPENDed to the Sent folder via IMAP (matching what a mail client
        does) so it appears in the user's normal mail folder structure.

        Args:
            to: List of recipient addresses (strings, e.g. ['a@b.com',
                'Name <c@d.com>']). At least one of to/cc/bcc must be set.
            subject: Subject line.
            body: Plain-text body.
            ctx: MCP context (injected).
            cc: Optional CC recipients.
            bcc: Optional BCC recipients (header is stripped before
                transmission; recipients still receive it via the
                envelope).
            body_html: Optional HTML alternative; produces a
                multipart/alternative message.
            in_reply_to: Optional Message-ID being replied to (creates the
                In-Reply-To header).
            references: Optional list of Message-IDs forming the References
                header (for thread continuity).
            from_address: Override From address. Defaults to the SMTP
                config's from_address (which itself defaults to the SMTP
                username, which defaults to the IMAP username).
            append_to_sent: If True (default), APPEND a copy of the sent
                message to the Sent folder via IMAP.
            delete_draft_uid: If set, delete this UID from the Drafts (or
                specified) folder after a successful send. Use this when
                you've drafted via draft_reply_tool and now want to send +
                clean up.
            delete_draft_folder: Folder containing the draft to delete.
                Defaults to the IMAP server's drafts folder.

        Returns:
            Dict with status, message_id, recipients, sent_folder,
            sent_uid, append_error, draft_deleted.
        """
        try:
            smtp = get_smtp_client_from_context(ctx)
        except RuntimeError:
            return {
                "status": "error",
                "error": (
                    "SMTP send is not configured. Add an `smtp:` block to "
                    "config.yaml (or set SMTP_HOST/SMTP_USERNAME/SMTP_PASSWORD "
                    "env vars) and restart the MCP server."
                ),
            }

        imap = get_client_from_context(ctx)

        # Determine effective From
        effective_from = (
            from_address
            or smtp.config.from_address
            or smtp.config.username
            or imap.config.username
        )
        if not effective_from:
            return {"status": "error", "error": "No usable From address available"}

        # Build the message using the new helper in smtp_client
        from imap_mcp.smtp_client import build_message
        try:
            message = build_message(
                from_address=effective_from,
                to=to or [],
                subject=subject,
                body=body,
                cc=cc,
                bcc=bcc,
                body_html=body_html,
                in_reply_to=in_reply_to,
                references=references,
            )
        except ValueError as exc:
            return {"status": "error", "error": f"Failed to build message: {exc}"}

        # Send it
        try:
            send_result = smtp.send(
                message,
                imap_client=imap if append_to_sent else None,
                append_to_sent=append_to_sent,
            )
        except Exception as exc:  # noqa: BLE001 - surface the SMTP error
            logger.exception("SMTP send failed")
            return {"status": "error", "error": f"SMTP send failed: {exc}"}

        # Optional: delete the draft we just superseded
        draft_deleted = None
        if delete_draft_uid is not None:
            draft_folder = delete_draft_folder
            if draft_folder is None:
                try:
                    draft_folder = imap._get_drafts_folder()
                except Exception:  # noqa: BLE001
                    draft_folder = "Drafts"
            try:
                imap.delete_email(delete_draft_uid, draft_folder)
                draft_deleted = {"folder": draft_folder, "uid": delete_draft_uid}
                logger.info("Deleted superseded draft uid=%s in %s", delete_draft_uid, draft_folder)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not delete draft uid=%s: %s", delete_draft_uid, exc)
                draft_deleted = {"folder": draft_folder, "uid": delete_draft_uid, "error": str(exc)}

        return {
            "status": send_result["status"],
            "message_id": send_result["message_id"],
            "from": send_result["from"],
            "recipients": send_result["recipients"],
            "sent_folder": send_result["sent_folder"],
            "sent_uid": send_result["sent_uid"],
            "append_error": send_result["append_error"],
            "draft_deleted": draft_deleted,
        }


    # ------------------------------------------------------------------
    # Attachment tools
    # ------------------------------------------------------------------
    def _select_attachment(email_obj, attachment_index, filename):
        """Resolve which attachment to act on.

        Returns (attachment, index, error_dict); exactly one of
        (attachment, error_dict) is non-None.
        """
        atts = email_obj.attachments or []
        listing = [
            {
                "attachment_index": i,
                "filename": a.filename,
                "content_type": a.content_type,
                "size": a.size,
            }
            for i, a in enumerate(atts)
        ]
        if not atts:
            return None, None, {"error": "Email has no attachments", "attachments": []}
        if attachment_index is not None:
            if attachment_index < 0 or attachment_index >= len(atts):
                return None, None, {
                    "error": (
                        f"attachment_index {attachment_index} out of range "
                        f"(email has {len(atts)} attachment(s))"
                    ),
                    "attachments": listing,
                }
            return atts[attachment_index], attachment_index, None
        if filename is not None:
            matches = [
                i for i, a in enumerate(atts)
                if (a.filename or "").lower() == filename.lower()
            ]
            if not matches:
                return None, None, {
                    "error": f"No attachment named '{filename}' found",
                    "attachments": listing,
                }
            if len(matches) > 1:
                return None, None, {
                    "error": (
                        f"Multiple attachments named '{filename}'; "
                        f"use attachment_index instead"
                    ),
                    "attachments": listing,
                }
            return atts[matches[0]], matches[0], None
        if len(atts) == 1:
            return atts[0], 0, None
        return None, None, {
            "error": (
                f"Email has multiple attachments ({len(atts)}); specify "
                f"attachment_index or filename"
            ),
            "attachments": listing,
        }

    def _safe_save(content, save_dir, filename, overwrite):
        """Write bytes to save_dir using only the basename; dedupe unless overwrite."""
        base = os.path.basename(filename or "") or "attachment"
        target_dir = os.path.abspath(os.path.expanduser(save_dir))
        os.makedirs(target_dir, exist_ok=True)
        path = os.path.join(target_dir, base)
        if not overwrite:
            root, ext = os.path.splitext(base)
            n = 1
            while os.path.exists(path):
                path = os.path.join(target_dir, f"{root} ({n}){ext}")
                n += 1
        with open(path, "wb") as fh:
            fh.write(content or b"")
        return path

    @mcp.tool()
    async def download_attachment(
        folder: str,
        uid: int,
        ctx: Context,
        attachment_index: Optional[int] = None,
        filename: Optional[str] = None,
        save_dir: Optional[str] = None,
        overwrite: bool = False,
    ) -> str:
        """Download an email attachment to disk.

        Fetches the message with BODY.PEEK[] (so it is NOT marked read), selects
        one attachment, and writes its bytes to ``save_dir``.

        Selection rules: if the email has exactly one attachment, no selector is
        needed. Otherwise pass ``attachment_index`` (0-based) or ``filename``
        (case-insensitive). If neither is given and there are multiple
        attachments, returns an error object listing them.

        Args:
            folder: Folder containing the email (e.g. 'INBOX', 'Folders.AWS')
            uid: Email UID (from search_emails)
            ctx: MCP context
            attachment_index: 0-based index to pick a specific attachment
            filename: Pick an attachment by name (case-insensitive)
            save_dir: Directory to save into (default: a fresh temp dir)
            overwrite: Overwrite an existing same-named file (default False,
                which de-duplicates as 'name (1).ext')

        Returns:
            JSON with filename, content_type, size_bytes, attachment_index and
            saved_path -- or an error object.
        """
        import tempfile

        client = get_client_from_context(ctx)
        try:
            email_obj = client.fetch_email(uid, folder)
            if not email_obj:
                return json.dumps(
                    {"error": f"Email with UID {uid} not found in folder {folder}"},
                    indent=2,
                )
            att, idx, err = _select_attachment(email_obj, attachment_index, filename)
            if err is not None:
                return json.dumps(err, indent=2)
            if save_dir is None:
                save_dir = tempfile.mkdtemp(prefix="imap_attach_")
            saved_path = _safe_save(att.content, save_dir, att.filename, overwrite)
            return json.dumps(
                {
                    "filename": att.filename,
                    "content_type": att.content_type,
                    "size_bytes": att.size,
                    "attachment_index": idx,
                    "saved_path": saved_path,
                },
                indent=2,
                default=str,
            )
        except ConnectionError as ce:
            logger.error(f"Connection error downloading attachment: {ce}")
            return json.dumps({"error": f"Connection error: {ce}"}, indent=2)
        except Exception as e:
            logger.error(
                f"Error downloading attachment (uid={uid}, folder={folder}): {e}"
            )
            return json.dumps({"error": f"Error: {e}"}, indent=2)

    @mcp.tool()
    async def read_attachment(
        folder: str,
        uid: int,
        ctx: Context,
        attachment_index: Optional[int] = None,
        filename: Optional[str] = None,
        max_chars: int = 50000,
    ) -> str:
        """Read an email attachment and return its extracted text.

        Fetches the message with BODY.PEEK[] (NOT marked read), selects one
        attachment (same selection rules as download_attachment), and extracts
        readable text based on type:
          - PDF -> text via pypdf (per page)
          - .docx -> paragraphs and table cells via python-docx
          - .xlsx -> cell values via openpyxl (per sheet)
          - text / csv / json / html / xml / calendar -> decoded text
          - anything else -> not extractable; use download_attachment instead

        To list an email's attachments, call this on an email that has several
        without a selector -- the error object returns the full attachment list.

        Args:
            folder: Folder containing the email
            uid: Email UID (from search_emails)
            ctx: MCP context
            attachment_index: 0-based index to pick a specific attachment
            filename: Pick an attachment by name (case-insensitive)
            max_chars: Truncate returned text to this many characters (default 50000)

        Returns:
            JSON with filename, content_type, size_bytes, attachment_index,
            extraction_method, truncated, text and (where relevant) page_count /
            sheet_names -- or an error object.
        """
        client = get_client_from_context(ctx)
        try:
            email_obj = client.fetch_email(uid, folder)
            if not email_obj:
                return json.dumps(
                    {"error": f"Email with UID {uid} not found in folder {folder}"},
                    indent=2,
                )
            att, idx, err = _select_attachment(email_obj, attachment_index, filename)
            if err is not None:
                return json.dumps(err, indent=2)

            data = att.content or b""
            ctype = (att.content_type or "").lower()
            name_lower = (att.filename or "").lower()
            method = None
            text = None
            extra = {}

            def _is(ext, *ctypes):
                return name_lower.endswith(ext) or any(c in ctype for c in ctypes)

            if _is(".pdf", "application/pdf", "pdf"):
                import io as _io
                from pypdf import PdfReader

                reader = PdfReader(_io.BytesIO(data))
                pages = []
                for p in reader.pages:
                    try:
                        pages.append(p.extract_text() or "")
                    except Exception as pe:
                        pages.append(f"[page extraction error: {pe}]")
                text = "\n\n".join(
                    f"--- page {i + 1} ---\n{pg}" for i, pg in enumerate(pages)
                )
                method = "pypdf"
                extra["page_count"] = len(reader.pages)
            elif _is(".docx", "wordprocessingml", "officedocument.wordprocessing"):
                import io as _io
                import docx as _docx

                doc = _docx.Document(_io.BytesIO(data))
                lines = [p.text for p in doc.paragraphs]
                for tbl in doc.tables:
                    for row in tbl.rows:
                        lines.append("\t".join(c.text for c in row.cells))
                text = "\n".join(lines)
                method = "python-docx"
            elif _is(".xlsx", "spreadsheetml", "officedocument.spreadsheet"):
                import io as _io
                import openpyxl as _openpyxl

                wb = _openpyxl.load_workbook(
                    _io.BytesIO(data), read_only=True, data_only=True
                )
                out = []
                for ws in wb.worksheets:
                    out.append(f"=== sheet: {ws.title} ===")
                    for row in ws.iter_rows(values_only=True):
                        cells = ["" if v is None else str(v) for v in row]
                        if any(c != "" for c in cells):
                            out.append("\t".join(cells))
                text = "\n".join(out)
                method = "openpyxl"
                extra["sheet_names"] = list(wb.sheetnames)
            elif (
                ctype.startswith("text/")
                or _is(".txt")
                or _is(".csv", "csv")
                or _is(".json", "json")
                or _is(".html", "html")
                or _is(".htm")
                or _is(".xml", "xml")
                or _is(".ics", "calendar")
                or _is(".md")
                or _is(".log")
            ):
                for enc in ("utf-8", "utf-16", "latin-1"):
                    try:
                        text = data.decode(enc)
                        method = f"decode:{enc}"
                        break
                    except Exception:
                        continue
                if text is None:
                    text = data.decode("utf-8", errors="replace")
                    method = "decode:utf-8-replace"
            else:
                return json.dumps(
                    {
                        "error": (
                            f"Attachment '{att.filename}' ({att.content_type}) is not "
                            f"a text-extractable type; use download_attachment to save it"
                        ),
                        "filename": att.filename,
                        "content_type": att.content_type,
                        "size_bytes": att.size,
                        "attachment_index": idx,
                    },
                    indent=2,
                )

            truncated = False
            if text is not None and len(text) > max_chars:
                text = (
                    text[:max_chars]
                    + f"\n\n[...truncated, {len(text) - max_chars} more chars]"
                )
                truncated = True

            result = {
                "filename": att.filename,
                "content_type": att.content_type,
                "size_bytes": att.size,
                "attachment_index": idx,
                "extraction_method": method,
                "truncated": truncated,
                "text": text,
            }
            result.update(extra)
            return json.dumps(result, indent=2, default=str)
        except ConnectionError as ce:
            logger.error(f"Connection error reading attachment: {ce}")
            return json.dumps({"error": f"Connection error: {ce}"}, indent=2)
        except Exception as e:
            logger.error(
                f"Error reading attachment (uid={uid}, folder={folder}): {e}"
            )
            return json.dumps({"error": f"Error extracting attachment: {e}"}, indent=2)


# ---------------------------------------------------------------------------
# Module-level meeting-invite helpers.
#
# The thin @mcp.tool() wrappers registered above (identify_meeting_invite_tool,
# check_calendar_availability_tool, draft_meeting_reply_tool,
# process_invite_email_tool) delegate to the functions below. They are defined
# at module scope so they resolve as globals at call time and can be patched in
# tests as imap_mcp.tools.<name>. Each one delegates to the existing, tested
# workflow implementations rather than re-implementing the logic.
# ---------------------------------------------------------------------------

async def identify_meeting_invite(folder: str, uid: int, ctx: Context) -> Dict[str, Any]:
    """Fetch an email and identify whether it is a meeting invite.

    Args:
        folder: Email folder name
        uid: Email UID
        ctx: MCP context

    Returns:
        Dictionary with keys:
            - is_invite: True if the email is a meeting invite
            - invite_details: Extracted meeting details (empty if not an invite)
            - email: The fetched Email object
    """
    from imap_mcp.workflows.invite_parser import identify_meeting_invite_details

    client = get_client_from_context(ctx)
    email_obj = client.fetch_email(uid, folder)
    if not email_obj:
        raise ValueError(f"Email with UID {uid} not found in folder {folder}")

    result = identify_meeting_invite_details(email_obj)
    # Return a JSON-serializable summary of the email rather than the raw Email
    # object, whose content/attachments may contain non-UTF8 bytes that break
    # JSON serialization of the tool response.
    email_summary = {
        "uid": email_obj.uid,
        "folder": folder,
        "message_id": email_obj.message_id,
        "subject": email_obj.subject,
        "from": str(email_obj.from_) if email_obj.from_ else None,
        "to": [str(addr) for addr in (email_obj.to or [])],
        "date": email_obj.date.isoformat() if email_obj.date else None,
        "flags": list(email_obj.flags or []),
    }
    return {
        "is_invite": result.get("is_invite", False),
        "invite_details": result.get("details", {}),
        "email": email_summary,
    }


async def check_calendar_availability(
    start_time: str, end_time: str, ctx: Context, availability_mode: str = "random"
) -> Dict[str, Any]:
    """Check calendar availability for a given time slot.

    Args:
        start_time: Meeting start time (datetime or ISO format string)
        end_time: Meeting end time (datetime or ISO format string)
        ctx: MCP context
        availability_mode: Availability check mode (random, always_available,
            always_busy, business_hours, weekdays)

    Returns:
        Dictionary with availability details (available, reason, alternative_times).
    """
    from imap_mcp.workflows.calendar_mock import check_mock_availability

    return check_mock_availability(start_time, end_time, availability_mode)


async def draft_meeting_reply(
    invite_details: Dict[str, Any], availability_status: Any, ctx: Context
) -> Dict[str, Any]:
    """Draft a meeting reply (accept/decline) from invite details and availability.

    Args:
        invite_details: Dictionary with meeting invite details
        availability_status: Availability result. Accepts either the dictionary
            returned by check_calendar_availability or a plain boolean.
        ctx: MCP context

    Returns:
        Dictionary with reply_subject, reply_body and reply_type.
    """
    from imap_mcp.workflows.meeting_reply import generate_meeting_reply_content

    if isinstance(availability_status, bool):
        # For a boolean decline there is no caller-supplied reason; provide a
        # sensible default so the generated reply does not read "Reason: " with
        # nothing after it.
        reason = "" if availability_status else "Schedule conflict"
        availability_status = {"available": availability_status, "reason": reason}

    return generate_meeting_reply_content(invite_details, availability_status)


async def process_invite_email(folder: str, uid: int, ctx: Context) -> Dict[str, Any]:
    """Process a meeting invitation email end to end.

    Identifies the invite, checks availability, drafts a reply and saves it as a
    draft message.

    Args:
        folder: Email folder name
        uid: Email UID
        ctx: MCP context

    Returns:
        Dictionary describing the outcome (status, message, draft_uid, ...).
    """
    from imap_mcp.smtp_client import create_reply_mime

    try:
        identify_result = await identify_meeting_invite(folder, uid, ctx)
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "message": str(exc)}

    if not identify_result.get("is_invite"):
        return {
            "status": "not_invite",
            "message": f"Email UID {uid} in folder {folder} is not a meeting invite",
        }

    invite_details = identify_result["invite_details"]
    # identify_meeting_invite returns a JSON summary dict under "email"; the MIME
    # reply builder below needs the real Email object, so re-fetch it.
    imap = get_client_from_context(ctx)
    email_obj = imap.fetch_email(uid, folder)
    if not email_obj:
        return {
            "status": "error",
            "message": f"Email with UID {uid} not found in folder {folder}",
        }

    try:
        availability = await check_calendar_availability(
            invite_details.get("start_time"),
            invite_details.get("end_time"),
            ctx,
        )
        reply_content = await draft_meeting_reply(invite_details, availability, ctx)
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "message": str(exc)}

    is_available = availability.get("available", False) if isinstance(availability, dict) else bool(availability)
    reply_type = "accept" if is_available else "decline"

    try:
        imap = get_client_from_context(ctx)
        if email_obj.to and len(email_obj.to) > 0:
            reply_from = email_obj.to[0]
        else:
            reply_from = EmailAddress(name="Me", address=imap.config.username)

        mime_message = create_reply_mime(
            original_email=email_obj,
            reply_to=reply_from,
            body=reply_content["reply_body"],
            subject=reply_content["reply_subject"],
            reply_all=False,
        )
        draft_uid = imap.save_draft_mime(mime_message)
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "message": str(exc)}

    if not draft_uid:
        return {"status": "error", "message": "Failed to save draft message"}

    return {
        "status": "draft_saved",
        "draft_uid": draft_uid,
        "reply_type": reply_type,
        "summary": f"{reply_type.capitalize()} reply drafted for '{invite_details.get('subject', 'Meeting')}'",
    }
