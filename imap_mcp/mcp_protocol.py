"""MCP Protocol Implementation for IMAP MCP server.

This module implements the required MCP protocol methods that are not directly
supported by FastMCP but needed for Claude desktop compatibility.
"""

import json
import logging
from typing import Dict, List, Any, Optional

from mcp.server.fastmcp import FastMCP, Context

from imap_mcp.resources import get_client_from_context

logger = logging.getLogger(__name__)


def extend_server(server: FastMCP) -> FastMCP:
    """Extend a FastMCP server with additional MCP protocol methods.
    
    Args:
        server: The FastMCP server instance to extend
        
    Returns:
        The extended server instance
    """
    # Register resources methods
    @server.resource("email://folders")
    def email_folders() -> str:
        """List all available email folders."""
        logger.info("Accessing email folders resource")
        
        # Get the IMAP client from the server's context if available
        if hasattr(server, "_lifespan_context") and server._lifespan_context:
            imap_client = server._lifespan_context.get("imap_client")
            if imap_client:
                folders = imap_client.list_folders()
                return "\n".join(folders)
        
        return "No email folders available"
    
    # Register tools for Claude desktop compatibility
    @server.tool()
    def email_search(query: str, ctx: Context, limit: int = 10) -> Dict[str, Any]:
        """Search for emails using a free-text query string.

        Searches the message text across all available folders and returns
        summaries of the matching emails (newest first).

        Args:
            query: Search query string
            ctx: MCP context
            limit: Maximum number of results to return

        Returns:
            Dict containing a ``results`` list of email summaries (or an
            ``error`` string if the search failed).
        """
        logger.info(f"Searching emails with query: {query}")

        client = get_client_from_context(ctx)

        results: List[Dict[str, Any]] = []
        errors: List[str] = []
        for current_folder in client.list_folders():
            try:
                uids = client.search(["TEXT", query], folder=current_folder)
                uids = sorted(uids, reverse=True)[:limit]
                if not uids:
                    continue
                emails = client.fetch_emails(uids, folder=current_folder)
                for uid, email_obj in emails.items():
                    results.append({
                        "uid": uid,
                        "folder": current_folder,
                        "from": str(email_obj.from_) if email_obj.from_ else None,
                        "to": [str(addr) for addr in (email_obj.to or [])],
                        "subject": email_obj.subject,
                        "date": email_obj.date.isoformat() if email_obj.date else None,
                        "has_attachments": len(email_obj.attachments) > 0,
                    })
            except Exception as e:  # noqa: BLE001
                msg = f"Error searching folder {current_folder}: {e}"
                logger.warning(msg)
                errors.append(msg)

        if errors and not results:
            return {"error": "; ".join(errors)}

        results.sort(key=lambda x: x.get("date") or "0", reverse=True)
        return {"results": results[:limit]}
    
    # Register prompts
    @server.prompt()
    def search_emails(query: str) -> str:
        """Create prompt for searching emails.
        
        Args:
            query: Search query for emails
            
        Returns:
            Formatted prompt string
        """
        return f"Search for emails that match: {query}"
    
    @server.prompt()
    def compose_email(to: str, subject: str = "", body: str = "") -> str:
        """Create prompt for composing a new email.
        
        Args:
            to: Recipient email address
            subject: Email subject
            body: Email body content
            
        Returns:
            Formatted prompt string
        """
        return f"Compose an email to: {to}\nSubject: {subject}\n\n{body}"
    
    # Add Claude Desktop compatibility methods
    # These are added using direct registration since they may not fit
    # the standard FastMCP pattern, but are needed for Claude desktop
    
    # Low-level method registration if FastMCP doesn't have built-in support
    # for some methods needed by Claude Desktop
    if hasattr(server, "_low_level_server"):
        low_level = server._low_level_server
        
        # Register any additional methods that aren't directly supported by FastMCP
        # Only do this if the standard FastMCP decorators don't cover the method
        if not hasattr(low_level, "has_method") or not low_level.has_method("sampling/createMessage"):
            logger.info("Registering additional low-level methods for Claude desktop compatibility")
            
            # Note: This is a fallback approach that should rarely be needed
            # as FastMCP should handle most standard MCP methods
            
            # Implement any additional methods if needed here
    
    return server
