"""Request an access token via the Readeck OAuth Authorization Flow

1. Request a client id via the oauth api.
2. Generate a PKCE verifier and challenger.
3. Redirect the user to the Readeck authorization url.
4. Receive the authorization code from the redirect request back to linkding.
5. Use the authorization code to request an access token from the oauth api.
"""

import base64
import hashlib
import logging
import secrets
import uuid
from http import HTTPStatus
from urllib.parse import urlencode, urljoin

from django.conf import settings
from django.urls import reverse

from bookmarks.services.http_client import HTTPError, post
from bookmarks.utils import app_version

logger = logging.getLogger(__name__)


def request_access_token(url: str, authorization_code: str, code_verifier: str):
    """Request an access token from the Readeck instance."""
    api_path = "api/oauth/token"
    endpoint = urljoin(url, api_path)
    payload = {
        "grant_type": "authorization_code",
        "code": authorization_code,
        "code_verifier": code_verifier,
    }
    with post(url=endpoint, params=payload) as response:
        if response.status_code == HTTPStatus.BAD_REQUEST:
            raise HTTPError(response=response)
        try:
            access_token = response.json()["access_token"]
            logger.debug(
                f"Bad access token request: {response.json()}\n\tRequest payload: {payload}"
            )
        except KeyError as e:
            logger.error(
                f"Missing 'access_token' from Readeck response: {response.json()}",
                exc_info=e,
            )
            raise e

    return access_token


def readeck_authorization_path(client_id: str) -> tuple[str, str]:
    """Build the authorization url path and save the code verifier to the session."""
    code_verifier = pkce_code_verifier()
    code_challenge = pkce_code_challenge(code_verifier)

    # Readeck authorization required parameters
    # https://readeck.jonathanbiemond.com/docs/api#overview--oauth-authorization-code-flow
    params = {
        "client_id": client_id,
        "redirect_uri": urljoin(
            settings.APP_URL,
            reverse("linkding:settings.integrations.create_readeck_integration"),
        ),
        "scope": "bookmarks:write",
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "state": "authorizing",
    }
    query_string = urlencode(params)
    return f"/authorize?{query_string}", code_verifier


def request_client_id(url: str) -> str:
    """Request a client id from the Readeck instance.

    The client id is required to request permissions and receive a token.
    https://readeck.jonathanbiemond.com/docs/api#post-/oauth/client
    """
    api_path = "/api/oauth/client"
    endpoint = urljoin(url, api_path)
    redirect_uris = [
        urljoin(
            settings.APP_URL,
            reverse("linkding:settings.integrations.create_readeck_integration"),
        )
    ]
    payload = {
        "client_name": "linkding",
        "client_uri": settings.APP_URL,
        "software_id": uuid.uuid4(),
        "software_version": app_version,
        "redirect_uris": redirect_uris,
    }
    with post(url=endpoint, params=payload) as response:
        if response.status_code == HTTPStatus.BAD_REQUEST:
            logger.debug(
                f"Bad client id request: {response.json()}\n\tRequest payload: {payload}"
            )
            raise HTTPError(response=response)
        try:
            client_id = response.json()["client_id"]
        except KeyError as e:
            logger.error(
                f"Missing 'client_id' from Readeck response: {response.json()}",
                exc_info=e,
            )
            raise e

    return client_id


def pkce_code_verifier() -> str:
    """PKCE code verifier."""
    return secrets.token_urlsafe(96)[:64]


def pkce_code_challenge(code_verifier) -> str:
    """PKCE code challenge for the given verifier."""
    hashed = hashlib.sha256(code_verifier.encode("ascii")).digest()
    encoded = base64.urlsafe_b64encode(hashed)
    return encoded.decode("ascii")[:-1]
