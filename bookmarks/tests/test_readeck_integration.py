"""Test the feature to forward bookmarks to a Readeck service."""

from http import HTTPStatus
from unittest import mock
from unittest.mock import MagicMock
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from requests.exceptions import HTTPError

from bookmarks.forms import NewReadeckIntegrationForm
from bookmarks.models import ReadeckIntegration
from bookmarks.services.readeck_oauth import (
    pkce_code_challenge,
    pkce_code_verifier,
    request_client_id,
)
from bookmarks.tests.helpers import BookmarkFactoryMixin
from bookmarks.utils import app_version


class ModelTestCase(TestCase, BookmarkFactoryMixin):
    """Test the ReadeckIntegration model."""

    def test_init(self):
        """The instance is valid."""
        user = self.get_or_create_test_user()
        instance = ReadeckIntegration(
            owner=user,
            name="Readeck",
            url="https://readeck.example.com/",
            auth_token="bacdef",
            tag_filter="readeck",
        )
        instance.full_clean()
        self.assertEqual(instance.name, "Readeck")

    def test_tag_filter_is_optional(self):
        """The instance is valid without a tag."""
        user = self.get_or_create_test_user()
        instance = ReadeckIntegration(
            owner=user,
            name="Readeck",
            url="https://readeck.com/",
            auth_token="bacdef",
        )
        instance.full_clean()
        self.assertEqual(instance.tag_filter, "")


class NewFormTestCase(SimpleTestCase):
    """The NewReadeckIntegrationForm triggers the OAUTH flow and does not save."""

    def test_url_is_valid(self):
        """The form has a url field."""
        form = NewReadeckIntegrationForm(data={"url": "https://readeck.example.com"})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["url"], "https://readeck.example.com")


class ServicesTestCase(SimpleTestCase):
    """Services handle the Readeck OAuth client authorization flow."""

    def test_client_id_request_payload(self):
        """The request uses the expected endpoint and payload."""
        url = "https://readeck.example.com"
        expected_endpoint = urljoin(url, "/api/oauth/client")
        expected_payload = {
            "client_name": "linkding",
            "client_uri": settings.APP_URL,
            "software_version": app_version,
            "redirect_uris": [
                urljoin(
                    settings.APP_URL,
                    reverse(
                        "linkding:settings.integrations.create_readeck_integration"
                    ),
                )
            ],
        }
        mock_request = MagicMock()
        with mock.patch("bookmarks.services.http_client.request", mock_request):
            request_client_id(url)
        self.assertTrue(mock_request.called)
        args = mock_request.call_args
        self.assertEqual(args.args[0], "POST")
        self.assertEqual(args.args[1], expected_endpoint)
        self.assertTrue("params" in args.kwargs)
        payload = args.kwargs["params"]
        for key, expected_value in expected_payload.items():
            self.assertEqual(payload[key], expected_value)

    def mock_request_response(self, json_data, status_code):
        """Mock a requests request to return a response with the given data and status."""
        mock_request = MagicMock()
        # return response via context manager
        mock_response = mock_request.return_value.__enter__.return_value
        mock_response.json_data = json_data
        mock_response.status_code = status_code
        mock_response.json.return_value = json_data
        return mock_request

    def test_client_id_request_returns_client_id(self):
        """The client id is read from the response and returned."""
        expected_client_id = "12345"
        client_uri = "http://localhost:8000"
        mock_payload = {
            "client_id": expected_client_id,
            "client_name": "linkding",
            "client_uri": client_uri,
            "logo_uri": "",
            "redirect_uris": [
                urljoin(
                    client_uri,
                    reverse(
                        "linkding:settings.integrations.create_readeck_integration"
                    ),
                )
            ],
            "software_id": "54321",
            "software_version": "1.0.0",
            "token_endpoint_auth_method": "",
            "grant_types": "authorization_code",
            "response_types": "code",
        }
        mock_request = self.mock_request_response(mock_payload, HTTPStatus.OK)
        with mock.patch(
            "bookmarks.services.http_client.request",
            mock_request,
        ):
            client_id = request_client_id("https://readeck.example.com")
        self.assertEqual(client_id, expected_client_id)

    def test_client_id_request_raises_exception_on_missing_data(self):
        """A KeyError is raised if the client id is missing from the response."""
        mock_payload = {}
        mock_request = self.mock_request_response(mock_payload, HTTPStatus.OK)
        with (
            mock.patch(
                "bookmarks.services.http_client.request",
                mock_request,
            ),
            self.assertRaises(KeyError),
        ):
            request_client_id("https://readeck.example.com")

    def test_client_id_request_raises_exception_for_bad_request(self):
        """The bad request response is raised as an exception."""
        mock_payload = {
            "error": "invalid_client",
            "error_description": "Missing client name.",
        }
        mock_request = self.mock_request_response(mock_payload, HTTPStatus.BAD_REQUEST)
        with (
            mock.patch(
                "bookmarks.services.http_client.request",
                mock_request,
            ),
            self.assertRaises(HTTPError) as e,
        ):
            request_client_id("https://readeck.example.com")
        self.assertEqual(e.exception.response.json(), mock_payload)

    def test_generate_code_verifier(self):
        length = 64
        verifier1 = pkce_code_verifier()
        verifier2 = pkce_code_verifier()
        assert len(verifier1) == length
        assert len(verifier2) == length
        assert verifier1 != verifier2

    def test_get_code_challenge(self):
        abc = "abcdefghijklmnopqrstuvwxyz"
        challenge = pkce_code_challenge(abc + abc.upper())
        assert challenge == "OWQpS2ZGE3mNGkd-uK0CEYtI0MVzjEJ2EyAvLtEjtfE"


@override_settings(APP_URL="https://localhost:8000")
class CreateViewTestCase(TestCase, BookmarkFactoryMixin):
    """The view handles requesting a new Readeck auth token and saving."""

    def setUp(self):
        user = self.get_or_create_test_user()
        self.client.force_login(user)

    @override_settings(APP_URL="http://localhost:8000")
    def test_client_scheme_must_be_https(self):
        """The response is okay and displays an error message if linkding not https."""
        readeck_url = "https://readeck.example.com"
        with mock.patch("bookmarks.views.settings.request_client_id", MagicMock()):
            response = self.client.get(
                reverse(
                    "linkding:settings.integrations.create_readeck_integration",
                ),
                data={"url": quote(readeck_url)},
            )

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "Invalid client")
        self.assertContains(
            response, "Linkding must be served over HTTPS to authorize with Readeck."
        )

    def test_request_with_url_query_param_redirects_to_auth_url(self):
        """The request is redirected to the auth url with the expected params."""
        readeck_url = "https://readeck.example.com"
        client_id = "abc123"
        expected_params = {
            "client_id": client_id,
            "redirect_uri": urljoin(
                settings.APP_URL,
                reverse("linkding:settings.integrations.create_readeck_integration"),
            ),
            "scope": "bookmarks:write",
            "code_challenge_method": "S256",
            "state": "authorizing",
        }
        with mock.patch(
            "bookmarks.views.settings.request_client_id",
            MagicMock(return_value=client_id),
        ):
            response = self.client.get(
                reverse(
                    "linkding:settings.integrations.create_readeck_integration",
                ),
                data={"url": quote(readeck_url)},
            )

        # the view redirects to the readeck auth url
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        split_url = urlsplit(response.url)  # ty: ignore[missing-attribute]
        self.assertEqual(split_url.path, "/authorize")

        # the expected params are included in the url query string
        params = parse_qs(split_url.query)
        for key, expected_value in expected_params.items():
            self.assertEqual(params[key], [expected_value])
        self.assertEqual(len(params["code_challenge"]), 1)

        # the code verifier is saved to the session for later
        session = self.client.session
        self.assertTrue("readeck_oauth_code_verifier" in session)

    def test_handles_client_id_request_bad(self):
        """The response includes the error messages if the client id request is bad."""
        readeck_url = "https://readeck.example.com"
        response = MagicMock()
        response.json = lambda: {
            "error": "invalid_client",
            "error_description": "Please send a valid client.",
        }
        error = HTTPError(response=response)
        with mock.patch(
            "bookmarks.views.settings.request_client_id",
            MagicMock(side_effect=error),
        ):
            response = self.client.get(
                reverse(
                    "linkding:settings.integrations.create_readeck_integration",
                ),
                data={"url": quote(readeck_url)},
            )

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "invalid_client")
        self.assertContains(response, "Please send a valid client.")
