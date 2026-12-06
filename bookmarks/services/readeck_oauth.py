"""Request an access token via the Readeck OAuth Authorization Flow

1. Request a client id via the oauth api.
2. Generate a PKCE verifier and challenger.
3. Redirect the user to the Readeck authorization url.
4. Receive the authorization code from the redirect request back to linkding.
5. Use the authorization code to request an access token from the oauth api.
"""

import logging
import uuid
from http import HTTPStatus
from urllib.parse import urljoin

from django.conf import settings
from django.urls import reverse

from bookmarks.services.http_client import HTTPError, post
from bookmarks.utils import app_version

logger = logging.getLogger(__name__)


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
        client_id = response.json()["client_id"]

    return client_id
