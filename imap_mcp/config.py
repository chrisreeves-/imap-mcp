"""Configuration handling for IMAP MCP server."""
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Load environment variables from .env file if it exists
load_dotenv()


@dataclass
class OAuth2Config:
    """OAuth2 configuration for IMAP authentication."""
    
    client_id: str
    client_secret: str
    refresh_token: Optional[str] = None
    access_token: Optional[str] = None
    token_expiry: Optional[int] = None
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Optional["OAuth2Config"]:
        """Create OAuth2 configuration from dictionary."""
        if not data:
            return None
        
        # OAuth2 credentials can be specified in environment variables
        client_id = data.get("client_id") or os.environ.get("GMAIL_CLIENT_ID")
        client_secret = data.get("client_secret") or os.environ.get("GMAIL_CLIENT_SECRET")
        refresh_token = data.get("refresh_token") or os.environ.get("GMAIL_REFRESH_TOKEN")
        
        if not client_id or not client_secret:
            return None
        
        return cls(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            access_token=data.get("access_token"),
            token_expiry=data.get("token_expiry"),
        )


@dataclass
class ImapConfig:
    """IMAP server configuration."""
    
    host: str
    port: int
    username: str
    password: Optional[str] = None
    oauth2: Optional[OAuth2Config] = None
    use_ssl: bool = True
    verify_ssl: bool = True
    
    @property
    def is_gmail(self) -> bool:
        """Check if this is a Gmail configuration."""
        return self.host.endswith("gmail.com") or self.host.endswith("googlemail.com")
    
    @property
    def requires_oauth2(self) -> bool:
        """Check if this configuration requires OAuth2."""
        return self.is_gmail and self.oauth2 is not None
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ImapConfig":
        """Create configuration from dictionary."""
        # Create OAuth2 config if present
        oauth2_config = OAuth2Config.from_dict(data.get("oauth2", {}))
        
        # Password can be specified in environment variable
        password = data.get("password") or os.environ.get("IMAP_PASSWORD")
        
        # For Gmail, we need either password (for app-specific password) or OAuth2 credentials
        host = data.get("host", "")
        is_gmail = host.endswith("gmail.com") or host.endswith("googlemail.com")
        
        if is_gmail and not oauth2_config and not password:
            raise ValueError(
                "Gmail requires either an app-specific password or OAuth2 credentials"
            )
        elif not is_gmail and not password:
            raise ValueError(
                "IMAP password must be specified in config or IMAP_PASSWORD environment variable"
            )
        
        return cls(
            host=data["host"],
            port=data.get("port", 993 if data.get("use_ssl", True) else 143),
            username=data["username"],
            password=password,
            oauth2=oauth2_config,
            use_ssl=data.get("use_ssl", True),
            verify_ssl=data.get("verify_ssl", True),
        )


@dataclass
class SmtpConfig:
    """SMTP server configuration for sending mail.

    Defaults assume the SMTP server lives on the same host as IMAP and uses
    submission port 587 with STARTTLS, authenticated with the same
    credentials as IMAP. Override any of these via the ``smtp:`` block in
    config.yaml or ``SMTP_*`` environment variables.
    """

    host: str
    port: int = 587
    username: Optional[str] = None
    password: Optional[str] = None
    use_starttls: bool = True
    use_ssl: bool = False  # Implicit TLS (port 465). Mutually exclusive with use_starttls.
    verify_ssl: bool = True
    sent_folder: Optional[str] = None  # IMAP folder to APPEND sent mail to. None = auto-detect / skip.
    from_address: Optional[str] = None  # Default From address. Falls back to username.

    @classmethod
    def from_dict(
        cls,
        data: Optional[Dict[str, Any]],
        imap_config: Optional["ImapConfig"] = None,
    ) -> Optional["SmtpConfig"]:
        """Create SMTP configuration from dictionary.

        If ``data`` is empty/None and no SMTP env vars are set, returns None
        (SMTP send is disabled). If ``imap_config`` is supplied, missing
        host/username/password fall back to IMAP equivalents so users on
        servers that share Dovecot SASL auth (Postfix + Dovecot) get a working
        SMTP client with zero extra config.
        """
        data = data or {}

        host = (
            data.get("host")
            or os.environ.get("SMTP_HOST")
            or (imap_config.host if imap_config else None)
        )
        # If nothing at all is configured and IMAP didn't provide a fallback,
        # skip SMTP entirely.
        if not host and not data and not os.environ.get("SMTP_HOST"):
            return None
        if not host:
            return None

        port_raw = data.get("port") or os.environ.get("SMTP_PORT")
        port = int(port_raw) if port_raw else 587

        username = (
            data.get("username")
            or os.environ.get("SMTP_USERNAME")
            or (imap_config.username if imap_config else None)
        )
        password = (
            data.get("password")
            or os.environ.get("SMTP_PASSWORD")
            or (imap_config.password if imap_config else None)
        )

        # Encryption mode: prefer explicit YAML value, else env, else inferred from port.
        use_ssl_raw = data.get("use_ssl")
        if use_ssl_raw is None:
            env_ssl = os.environ.get("SMTP_USE_SSL")
            if env_ssl is not None:
                use_ssl_raw = env_ssl.lower() == "true"
            else:
                use_ssl_raw = port == 465  # implicit TLS port
        use_ssl = bool(use_ssl_raw)

        use_starttls_raw = data.get("use_starttls")
        if use_starttls_raw is None:
            env_st = os.environ.get("SMTP_USE_STARTTLS")
            if env_st is not None:
                use_starttls_raw = env_st.lower() == "true"
            else:
                use_starttls_raw = not use_ssl  # STARTTLS unless implicit TLS
        use_starttls = bool(use_starttls_raw)

        verify_ssl = data.get("verify_ssl")
        if verify_ssl is None and imap_config is not None:
            verify_ssl = imap_config.verify_ssl
        if verify_ssl is None:
            verify_ssl = True

        return cls(
            host=host,
            port=port,
            username=username,
            password=password,
            use_starttls=use_starttls,
            use_ssl=use_ssl,
            verify_ssl=bool(verify_ssl),
            sent_folder=data.get("sent_folder") or os.environ.get("SMTP_SENT_FOLDER"),
            from_address=(
                data.get("from_address")
                or os.environ.get("SMTP_FROM_ADDRESS")
                or username
            ),
        )


@dataclass
class ServerConfig:
    """MCP server configuration."""
    
    imap: ImapConfig
    allowed_folders: Optional[List[str]] = None
    smtp: Optional[SmtpConfig] = None
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ServerConfig":
        """Create configuration from dictionary."""
        imap = ImapConfig.from_dict(data.get("imap", {}))
        return cls(
            imap=imap,
            allowed_folders=data.get("allowed_folders"),
            smtp=SmtpConfig.from_dict(data.get("smtp"), imap_config=imap),
        )


def load_config(config_path: Optional[str] = None) -> ServerConfig:
    """Load configuration from file or environment variables.
    
    Args:
        config_path: Path to configuration file
    
    Returns:
        Server configuration
    
    Raises:
        FileNotFoundError: If configuration file is not found
        ValueError: If configuration is invalid
    """
    # Default locations to check for config file
    default_locations = [
        Path("config.yaml"),
        Path("config.yml"),
        Path("~/.config/imap-mcp/config.yaml"),
        Path("/etc/imap-mcp/config.yaml"),
    ]
    
    # Load from specified path or try default locations
    config_data = {}
    if config_path:
        try:
            with open(config_path, "r") as f:
                config_data = yaml.safe_load(f) or {}
            logger.info(f"Loaded configuration from {config_path}")
        except FileNotFoundError:
            logger.warning(f"Configuration file not found: {config_path}")
    else:
        for path in default_locations:
            expanded_path = path.expanduser()
            if expanded_path.exists():
                with open(expanded_path, "r") as f:
                    config_data = yaml.safe_load(f) or {}
                logger.info(f"Loaded configuration from {expanded_path}")
                break
    
    # If environment variables are set, they take precedence
    if not config_data:
        logger.info("No configuration file found, using environment variables")
        if not os.environ.get("IMAP_HOST"):
            raise ValueError(
                "No configuration file found and IMAP_HOST environment variable not set"
            )
        
        config_data = {
            "imap": {
                "host": os.environ.get("IMAP_HOST"),
                "port": int(os.environ.get("IMAP_PORT", "993")),
                "username": os.environ.get("IMAP_USERNAME"),
                "password": os.environ.get("IMAP_PASSWORD"),
                "use_ssl": os.environ.get("IMAP_USE_SSL", "true").lower() == "true",
            }
        }
        
        if os.environ.get("IMAP_ALLOWED_FOLDERS"):
            config_data["allowed_folders"] = os.environ.get("IMAP_ALLOWED_FOLDERS").split(",")
    
    # Create config object
    try:
        return ServerConfig.from_dict(config_data)
    except KeyError as e:
        raise ValueError(f"Missing required configuration: {e}")

