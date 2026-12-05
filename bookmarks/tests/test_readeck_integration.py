"""Test the feature to forward bookmarks to a Readeck service."""

from django.test import TestCase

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
