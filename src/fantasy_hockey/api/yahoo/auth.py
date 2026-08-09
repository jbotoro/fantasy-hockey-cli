"""Yahoo OAuth 2.0 authentication handler."""

import http.server
import socketserver
import ssl
import threading
import webbrowser
from datetime import datetime, timedelta
from typing import Dict, Optional
from urllib.parse import parse_qs, urlparse

from requests_oauthlib import OAuth2Session

from fantasy_hockey.config.settings import settings
from fantasy_hockey.db.connection import get_db_session
from fantasy_hockey.db.models import OAuthToken
from fantasy_hockey.utils.exceptions import AuthenticationError, TokenExpiredError
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)


class CallbackHandler(http.server.BaseHTTPRequestHandler):
    """HTTP request handler for OAuth callback."""

    auth_code = None

    def do_GET(self):
        """Handle GET request from OAuth callback."""
        # Parse the authorization code from the URL
        query = urlparse(self.path).query
        params = parse_qs(query)

        # Log what we received for debugging
        from fantasy_hockey.utils.logger import get_logger
        logger = get_logger(__name__)
        logger.info(f"Callback received - Path: {self.path}")
        logger.info(f"Query params: {params}")

        if "code" in params:
            CallbackHandler.auth_code = params["code"][0]
            logger.info("Authorization code received successfully")
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(
                b"""
                <html>
                <head><title>Authentication Successful</title></head>
                <body>
                    <h1>Authentication Successful!</h1>
                    <p>You can close this window and return to the terminal.</p>
                </body>
                </html>
                """
            )
        else:
            logger.warning(f"No authorization code in callback. Params received: {params}")
            self.send_response(400)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            error_msg = f"<html><body><h1>Authentication Failed</h1><p>No authorization code received.</p><p>Params: {list(params.keys())}</p></body></html>"
            self.wfile.write(error_msg.encode())

        # Schedule server shutdown
        threading.Thread(target=self.server.shutdown).start()

    def log_message(self, format, *args):
        """Suppress HTTP server logs."""
        pass


class YahooOAuthManager:
    """Manages Yahoo OAuth 2.0 authentication and token refresh."""

    AUTHORIZATION_URL = "https://api.login.yahoo.com/oauth2/request_auth"
    TOKEN_URL = "https://api.login.yahoo.com/oauth2/get_token"
    SCOPES = ["fspt-r"]  # Fantasy Sports read only

    def __init__(self):
        """Initialize OAuth manager."""
        self.client_id = settings.yahoo_client_id
        self.client_secret = settings.yahoo_client_secret
        self.redirect_uri = settings.yahoo_redirect_uri

    def get_authorization_url(self) -> str:
        """
        Generate the OAuth authorization URL.

        Returns:
            Authorization URL for user to visit
        """
        oauth = OAuth2Session(
            self.client_id,
            redirect_uri=self.redirect_uri,
            scope=self.SCOPES,
        )
        authorization_url, state = oauth.authorization_url(self.AUTHORIZATION_URL)
        logger.info(f"Generated authorization URL")
        return authorization_url

    def start_callback_server(self) -> Optional[str]:
        """
        Start a local HTTPS server to handle the OAuth callback.

        Returns:
            Authorization code from callback or None if failed
        """
        # Parse port from redirect URI
        parsed = urlparse(self.redirect_uri)
        port = parsed.port or 8000
        use_https = parsed.scheme == "https"

        CallbackHandler.auth_code = None

        try:
            with socketserver.TCPServer(("", port), CallbackHandler) as httpd:
                # If redirect URI uses HTTPS, wrap with SSL
                if use_https:
                    # Create SSL context with self-signed certificate
                    # This allows localhost HTTPS without a real certificate
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    context.check_hostname = False
                    context.verify_mode = ssl.CERT_NONE

                    # Use adhoc self-signed certificate
                    # Python will generate a temporary certificate for localhost
                    try:
                        # Try to create a temporary self-signed cert
                        import tempfile
                        import os
                        from pathlib import Path

                        cert_file = Path(settings.data_dir) / ".oauth_cert.pem"
                        key_file = Path(settings.data_dir) / ".oauth_key.pem"

                        # Generate certificate if it doesn't exist
                        if not cert_file.exists() or not key_file.exists():
                            logger.info("Generating self-signed certificate for HTTPS...")
                            self._generate_self_signed_cert(cert_file, key_file)

                        context.load_cert_chain(cert_file, key_file)
                        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
                        logger.info(f"HTTPS callback server listening on port {port}")
                    except Exception as cert_error:
                        logger.warning(f"Failed to setup HTTPS: {cert_error}")
                        logger.info(f"Falling back to HTTP on port {port}")
                else:
                    logger.info(f"HTTP callback server listening on port {port}")

                httpd.serve_forever()
                return CallbackHandler.auth_code
        except Exception as e:
            logger.error(f"Failed to start callback server: {e}")
            return None

    def authenticate(self) -> Dict[str, str]:
        """
        Perform the full OAuth authentication flow.

        Returns:
            Dictionary containing access token and metadata

        Raises:
            AuthenticationError: If authentication fails
        """
        try:
            # Generate and open authorization URL
            auth_url = self.get_authorization_url()
            logger.info("Opening browser for Yahoo authentication...")
            webbrowser.open(auth_url)

            # Start callback server to receive authorization code
            logger.info("Waiting for OAuth callback...")
            auth_code = self.start_callback_server()

            if not auth_code:
                raise AuthenticationError("Failed to receive authorization code")

            # Exchange authorization code for access token
            logger.info("Exchanging authorization code for access token...")
            oauth = OAuth2Session(self.client_id, redirect_uri=self.redirect_uri)
            token = oauth.fetch_token(
                self.TOKEN_URL,
                code=auth_code,
                client_secret=self.client_secret,
            )

            # Save token to database
            self._save_token(token)

            logger.info("Yahoo authentication successful")
            return token

        except Exception as e:
            logger.error(f"Authentication failed: {e}")
            raise AuthenticationError(f"Yahoo authentication failed: {e}")

    def get_valid_token(self) -> Optional[Dict[str, str]]:
        """
        Get a valid access token, refreshing if necessary.

        Returns:
            Dictionary containing access token or None if not authenticated

        Raises:
            TokenExpiredError: If token is expired and refresh fails
        """
        # Load token from database
        token_data = self._load_token()

        if not token_data:
            logger.warning("No stored token found. Please authenticate.")
            return None

        # Check if token is expired
        if datetime.utcnow() >= token_data["expires_at"]:
            logger.info("Token expired, attempting to refresh...")
            token_data = self.refresh_token(token_data)

        return {
            "access_token": token_data["access_token"],
            "token_type": token_data["token_type"],
        }

    def refresh_token(self, token_data: Dict) -> Dict[str, str]:
        """
        Refresh an expired access token.

        Args:
            token_data: Current token data including refresh_token

        Returns:
            New token dictionary

        Raises:
            TokenExpiredError: If refresh fails
        """
        try:
            if not token_data.get("refresh_token"):
                raise TokenExpiredError("No refresh token available")

            oauth = OAuth2Session(self.client_id)
            token = oauth.refresh_token(
                self.TOKEN_URL,
                refresh_token=token_data["refresh_token"],
                client_id=self.client_id,
                client_secret=self.client_secret,
            )

            # Save refreshed token
            self._save_token(token)

            logger.info("Token refreshed successfully")
            return token

        except Exception as e:
            logger.error(f"Token refresh failed: {e}")
            raise TokenExpiredError(f"Failed to refresh token: {e}")

    def _save_token(self, token: Dict) -> None:
        """
        Save OAuth token to database.

        Args:
            token: Token dictionary from OAuth flow
        """
        expires_at = datetime.utcnow() + timedelta(seconds=token["expires_in"])

        with get_db_session() as session:
            # Check if token exists
            oauth_token = session.query(OAuthToken).filter_by(provider="yahoo").first()

            if oauth_token:
                # Update existing token
                oauth_token.access_token = token["access_token"]
                oauth_token.refresh_token = token.get("refresh_token", oauth_token.refresh_token)
                oauth_token.token_type = token.get("token_type", "Bearer")
                oauth_token.expires_at = expires_at
                oauth_token.scope = " ".join(token.get("scope", self.SCOPES))
            else:
                # Create new token
                oauth_token = OAuthToken(
                    provider="yahoo",
                    access_token=token["access_token"],
                    refresh_token=token.get("refresh_token"),
                    token_type=token.get("token_type", "Bearer"),
                    expires_at=expires_at,
                    scope=" ".join(token.get("scope", self.SCOPES)),
                )
                session.add(oauth_token)

            session.commit()
            logger.debug("Token saved to database")

    def _load_token(self) -> Optional[Dict]:
        """
        Load OAuth token from database.

        Returns:
            Token dictionary or None if not found
        """
        with get_db_session() as session:
            oauth_token = session.query(OAuthToken).filter_by(provider="yahoo").first()

            if not oauth_token:
                return None

            return {
                "access_token": oauth_token.access_token,
                "refresh_token": oauth_token.refresh_token,
                "token_type": oauth_token.token_type,
                "expires_at": oauth_token.expires_at,
                "scope": oauth_token.scope.split() if oauth_token.scope else [],
            }

    def is_authenticated(self) -> bool:
        """
        Check if user is currently authenticated with a valid token.

        Returns:
            True if authenticated, False otherwise
        """
        try:
            token = self.get_valid_token()
            return token is not None
        except Exception:
            return False

    def logout(self) -> None:
        """Remove stored OAuth tokens (logout)."""
        with get_db_session() as session:
            oauth_token = session.query(OAuthToken).filter_by(provider="yahoo").first()
            if oauth_token:
                session.delete(oauth_token)
                session.commit()
                logger.info("Logged out successfully")
            else:
                logger.warning("No token found to remove")

    def _generate_self_signed_cert(self, cert_file, key_file):
        """
        Generate a self-signed certificate for localhost HTTPS.

        Args:
            cert_file: Path to certificate file
            key_file: Path to private key file
        """
        import subprocess

        try:
            # Use openssl to generate a self-signed certificate
            # Valid for 365 days, for localhost only
            subprocess.run([
                "openssl", "req", "-x509", "-newkey", "rsa:4096",
                "-keyout", str(key_file),
                "-out", str(cert_file),
                "-days", "365",
                "-nodes",
                "-subj", "/CN=localhost"
            ], check=True, capture_output=True)
            logger.info("Self-signed certificate generated successfully")
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to generate certificate with openssl: {e}")
            raise AuthenticationError("Could not generate SSL certificate for HTTPS callback")
        except FileNotFoundError:
            logger.error("openssl command not found")
            raise AuthenticationError("openssl is required for HTTPS authentication")
