"""Test the feature to forward bookmarks to a Readeck service."""

from http import HTTPStatus
from unittest import mock
from unittest.mock import MagicMock
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from requests.exceptions import ConnectionError, HTTPError

from bookmarks.forms import NewReadeckIntegrationForm, ReadeckIntegrationForm
from bookmarks.models import ReadeckIntegration
from bookmarks.services.readeck_oauth import (
    pkce_code_challenge,
    pkce_code_verifier,
    readeck_authorization_path,
    request_access_token,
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

    def test_readeck_authorization_path_has_expected_params(self):
        """The request is redirected to the auth url with the expected params."""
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
        path, code_verifier = readeck_authorization_path(client_id)

        split_url = urlsplit(path)
        self.assertEqual(split_url.path, "/authorize")

        params = parse_qs(split_url.query)
        for key, expected_value in expected_params.items():
            self.assertEqual(params[key], [expected_value])
        self.assertEqual(len(params["code_challenge"]), 1)

        self.assertTrue(len(code_verifier), 64)

    def test_token_request_payload(self):
        """The request uses the expected endpoint and payload."""
        url = "https://readeck.example.com"
        expected_endpoint = urljoin(url, "/api/oauth/token")
        authorization_code = "123abc"
        code_verifier = "abcdef"
        expected_payload = {
            "grant_type": "authorization_code",
            "code": authorization_code,
            "code_verifier": code_verifier,
        }
        mock_request = MagicMock()
        with mock.patch("bookmarks.services.http_client.request", mock_request):
            request_access_token(url, authorization_code, code_verifier)
        self.assertTrue(mock_request.called)
        args = mock_request.call_args
        self.assertEqual(args.args[0], "POST")
        self.assertEqual(args.args[1], expected_endpoint)
        self.assertTrue("params" in args.kwargs)
        payload = args.kwargs["params"]
        for key, expected_value in expected_payload.items():
            self.assertEqual(payload[key], expected_value)

    def test_token_request_returns_access_token(self):
        """The access token is read from the response and returned."""
        expected_access_token = "12345"
        mock_payload = {
            "id": "abcde",
            "access_token": expected_access_token,
            "token_type": "Bearer",
            "scope": "bookmarks:write",
        }
        mock_request = self.mock_request_response(mock_payload, HTTPStatus.OK)
        with mock.patch(
            "bookmarks.services.http_client.request",
            mock_request,
        ):
            access_token = request_access_token(
                "https://readeck.example.com", "auth-code", "code-verifier"
            )
        self.assertEqual(access_token, expected_access_token)

    def test_token_request_raises_exception_on_missing_data(self):
        """A KeyError is raised if the access token is missing from the response."""
        mock_payload = {"id": "abcde", "scope": "bookmarks:write"}
        mock_request = self.mock_request_response(mock_payload, HTTPStatus.OK)
        with (
            mock.patch(
                "bookmarks.services.http_client.request",
                mock_request,
            ),
            self.assertRaises(KeyError),
        ):
            request_access_token("https://readeck.com", "auth-code", "code-verifier")

    def test_token_request_raises_exception_for_bad_request(self):
        """The bad request response is raised as an exception."""
        mock_payload = {
            "error": "expired_token",
            "error_description": "Request a new one.",
        }
        mock_request = self.mock_request_response(mock_payload, HTTPStatus.BAD_REQUEST)
        with (
            mock.patch(
                "bookmarks.services.http_client.request",
                mock_request,
            ),
            self.assertRaises(HTTPError) as e,
        ):
            request_access_token(
                "https://readeck.example.com", "auth-code", "code-verifier"
            )
        self.assertEqual(e.exception.response.json(), mock_payload)


class FormTestCase(TestCase, BookmarkFactoryMixin):
    """The ReadeckIntegrationForm handles creating and editing integrations."""

    def test_set_url_values(self):
        """The url field is populated."""
        user = self.get_or_create_test_user()
        url = quote("https://readeck.example.com", safe="")
        form = ReadeckIntegrationForm(user=user, url=url)
        self.assertEqual(form.fields["url"].initial, "https://readeck.example.com")

    def test_auth_token_required_with_data(self):
        """The form raises a TypeError if initiated with data but not the auth token."""
        user = self.get_or_create_test_user()
        data = {"name": "example", "tag_filter": "tag1"}
        with self.assertRaises(TypeError) as e:
            ReadeckIntegrationForm(
                data=data, user=user, url="https://readeck.example.com"
            )
        self.assertEqual(
            str(e.exception),
            "Missing 'auth_token' argument. Must provide auth token with data.",
        )

    def test_tag_filter_accepts_maximum_one_tag(self):
        """The form is invalid if more than one tag is supplied."""
        user = self.get_or_create_test_user()
        data = {"name": "example", "tag_filter": "tag1 tag2"}
        form = ReadeckIntegrationForm(
            data=data,
            user=user,
            url="https://readeck.example.com",
            auth_token="api-token",
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["tag_filter"], ["Only one tag, without spaces is allowed."]
        )

    def test_save_creates_new_integration(self):
        """The new integration is saved to the database."""
        user = self.get_or_create_test_user()
        data = {"name": "example", "tag_filter": ""}
        form = ReadeckIntegrationForm(
            data=data,
            user=user,
            url="https://readeck.example.com",
            auth_token="api-token",
        )
        self.assertTrue(form.is_valid())
        instance = form.save()
        self.assertIsNotNone(instance.pk)
        self.assertEqual(instance.auth_token, "api-token")


@override_settings(APP_URL="https://localhost:8000")
class CreateViewTestCase(TestCase, BookmarkFactoryMixin):
    """The view handles requesting a new Readeck auth token and saving."""

    def setUp(self):
        user = self.get_or_create_test_user()
        self.client.force_login(user)

    @property
    def view_url(self):
        return reverse(
            "linkding:settings.integrations.create_readeck_integration",
        )

    def patch_request_client_id(self, mock_request_client_id=None):
        mock_request_client_id = mock_request_client_id or MagicMock()
        return mock.patch(
            "bookmarks.views.settings.request_client_id", mock_request_client_id
        )

    def patch_request_access_token(self, mock_request_access_token=None):
        mock_request_access_token = mock_request_access_token or MagicMock()
        return mock.patch(
            "bookmarks.views.settings.request_access_token", mock_request_access_token
        )

    @override_settings(APP_URL="http://localhost:8000")
    def test_client_scheme_must_be_https(self):
        """The response is okay and displays an error message if linkding not https."""
        readeck_url = "https://readeck.example.com"
        with self.patch_request_client_id():
            response = self.client.get(self.view_url, data={"url": quote(readeck_url)})

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "Invalid client")
        self.assertContains(
            response, "Linkding must be served over HTTPS to authorize with Readeck."
        )

    def test_request_with_url_query_param_redirects_to_auth_url(self):
        """The request is redirected and the code_verifier is stored in the session."""
        readeck_url = "https://readeck.example.com"
        with self.patch_request_client_id():
            response = self.client.get(self.view_url, data={"url": quote(readeck_url)})

        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(self.client.session["readeck_url"], readeck_url)
        self.assertIsNotNone(self.client.session["readeck_oauth_code_verifier"])

    def test_handles_client_id_request_bad(self):
        """The response includes the error messages if the client id request is bad."""
        readeck_url = "https://readeck.example.com"
        response = MagicMock()
        response.json = lambda: {
            "error": "invalid_client",
            "error_description": "Please send a valid client.",
        }
        error = HTTPError(response=response)
        with self.patch_request_client_id(MagicMock(side_effect=error)):
            response = self.client.get(self.view_url, data={"url": quote(readeck_url)})

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "invalid_client")
        self.assertContains(response, "Please send a valid client.")

    def test_handles_client_id_request_connection_error(self):
        """The response includes error messages if there is a connection error."""
        readeck_url = "https://readeck.example.com"
        with self.patch_request_client_id(MagicMock(side_effect=ConnectionError())):
            response = self.client.get(self.view_url, data={"url": quote(readeck_url)})

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "Connection aborted")
        self.assertContains(response, "Connection to Readeck instance unsuccessful.")

    def test_handles_invalid_client_id_request_response(self):
        """The response includes the error messages if the client id is missing."""
        readeck_url = "https://readeck.example.com"
        with self.patch_request_client_id(MagicMock(side_effect=KeyError())):
            response = self.client.get(self.view_url, data={"url": quote(readeck_url)})

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "Invalid response")
        self.assertContains(response, "Readeck did not return the expected data.")

    def test_get_request_authorization_error(self):
        """The response is okay, and the errors are displayed."""
        readeck_params = {
            "error": "access_denied",
            "error_description": "You shall not pass!",
            "state": "authorizing",
        }
        response = self.client.get(self.view_url, data=readeck_params)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, readeck_params["error"])
        self.assertContains(response, readeck_params["error_description"])

    def test_request_access_token_arguments(self):
        """The request_access_token arguments are as expected."""
        readeck_url = "https://readeck.example.com"
        readeck_params = {"code": "123abc", "state": "authorizing"}
        code_verifier = "abc123"
        session = self.client.session
        session["readeck_oauth_code_verifier"] = code_verifier
        session["readeck_url"] = readeck_url
        session.save()
        mock_request_access_token = MagicMock(return_value="api-token")
        with self.patch_request_access_token(mock_request_access_token):
            self.client.get(self.view_url, data=readeck_params)

        self.assertTrue(mock_request_access_token.called)
        args = mock_request_access_token.call_args.args
        self.assertEqual(args[0], readeck_url)
        self.assertEqual(args[1], readeck_params["code"])
        self.assertEqual(args[2], code_verifier)

    def test_handles_token_request_bad(self):
        """The response includes the error messages if the token request is bad."""
        readeck_params = {"code": "123abc", "state": "authorizing"}
        response = MagicMock()
        response.json = lambda: {
            "error": "invalid_client",
            "error_description": "Please send a valid client.",
        }
        session = self.client.session
        session["readeck_oauth_code_verifier"] = "abc123"
        session["readeck_url"] = "https://readeck.example.com"
        session.save()
        error = HTTPError(response=response)
        with self.patch_request_access_token(MagicMock(side_effect=error)):
            response = self.client.get(self.view_url, data=readeck_params)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "invalid_client")
        self.assertContains(response, "Please send a valid client.")

    def test_handles_token_request_connection_error(self):
        """The response includes error messages if there is a connection error."""
        readeck_params = {"code": "123abc", "state": "authorizing"}
        session = self.client.session
        session["readeck_oauth_code_verifier"] = "abc123"
        session["readeck_url"] = "https://readeck.example.com"
        session.save()
        with self.patch_request_access_token(MagicMock(side_effect=ConnectionError())):
            response = self.client.get(self.view_url, data=readeck_params)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "Connection aborted")
        self.assertContains(response, "Connection to Readeck instance unsuccessful.")

    def test_missing_session_variable(self):
        """The response is okay and instructs the user to try again."""
        readeck_params = {"code": "123abc", "state": "authorizing"}
        with self.patch_request_access_token():
            response = self.client.get(self.view_url, data=readeck_params)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "Missing session variable")
        self.assertContains(
            response, "Please submit the url again on the integrations page."
        )

    def test_handles_invalid_token_request_response(self):
        """The response includes the error messages if the access token is missing."""
        readeck_params = {"code": "123abc", "state": "authorizing"}
        session = self.client.session
        session["readeck_oauth_code_verifier"] = "abc123"
        session["readeck_url"] = "https://readeck.example.com"
        session.save()
        with self.patch_request_access_token(MagicMock(side_effect=KeyError())):
            response = self.client.get(self.view_url, data=readeck_params)

        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertContains(response, "Invalid response")
        self.assertContains(response, "Readeck did not return the expected data.")

    def test_get_request_includes_form_with_url_and_token(self):
        """The response includes a form with the URL and token."""
        readeck_params = {"code": "123abc", "state": "authorizing"}
        readeck_url = "https://readeck.example.com"
        access_token = "api-token"
        session = self.client.session
        session["readeck_oauth_code_verifier"] = "abc123"
        session["readeck_url"] = readeck_url
        session.save()
        with self.patch_request_access_token(MagicMock(return_value=access_token)):
            response = self.client.get(self.view_url, data=readeck_params)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTemplateUsed(response, "settings/create_readeck_integration.html")
        self.assertContains(response, readeck_url)
        self.assertEqual(self.client.session["readeck_access_token"], access_token)

    def test_post_creates_new_integration(self):
        """The response redirects to integrations and a new integration is saved."""
        readeck_url = "https://readeck.example.com"
        session = self.client.session
        session["readeck_url"] = readeck_url
        session["readeck_access_token"] = "api-token"
        session.save()
        data = {
            "url": readeck_url,
            "name": "Example",
            "tag_filter": "",
        }
        response = self.client.post(self.view_url, data=data)
        self.assertRedirects(response, reverse("linkding:settings.integrations"))
        self.assertEqual(ReadeckIntegration.objects.count(), 1)

    def test_post_invalid_data(self):
        """The response is okay."""
        readeck_url = "https://readeck.example.com"
        session = self.client.session
        session["readeck_url"] = readeck_url
        session["readeck_access_token"] = "api-token"
        session.save()
        data = {
            "url": readeck_url,
            "name": "Example",
            "tag_filter": "tag1 tag2",
        }
        response = self.client.post(self.view_url, data=data)
        self.assertEqual(response.status_code, HTTPStatus.OK)
