"""Test the feature to forward bookmarks to a Readeck service."""

from django.test import SimpleTestCase, TestCase

from bookmarks.forms import NewReadeckIntegrationForm
from bookmarks.models import ReadeckIntegration
from bookmarks.tests.helpers import BookmarkFactoryMixin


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
