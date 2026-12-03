from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from core.models import User
from tour_plan.blog_models import Blog


class BlogTests(APITestCase):
    image_bytes = b64decode(
        "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
    )

    def setUp(self):
        self.media_directory = TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        media_settings = override_settings(MEDIA_ROOT=self.media_directory.name)
        media_settings.enable()
        self.addCleanup(media_settings.disable)
        self.admin = User.objects.create(
            username="blog-admin@example.com",
            email="blog-admin@example.com",
            is_staff=True,
        )
        self.customer = User.objects.create(
            username="blog-reader@example.com", email="blog-reader@example.com"
        )
        self.list_url = reverse("blog-list-create")

    def create_blog(self, **values):
        defaults = {
            "title": "Rome travel guide",
            "excerpt": "Plan a memorable visit to Rome.",
            "content": "First paragraph.\n\n## Explore Rome\n- Visit the Colosseum",
            "cover_image": "blog/existing.gif",
        }
        return Blog.objects.create(**{**defaults, **values})

    def detail_url(self, lookup):
        return reverse("blog-detail", args=[lookup])

    def image_upload(self):
        return SimpleUploadedFile("cover.gif", self.image_bytes, content_type="image/gif")

    def test_public_list_is_paginated_published_only_newest_first_and_searchable(self):
        older = self.create_blog(title="Colosseum guide", is_published=True)
        newest = self.create_blog(title="Vatican guide", is_published=True)
        self.create_blog(title="Private draft")

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 2)
        self.assertIn("next", response.data)
        self.assertIn("previous", response.data)
        self.assertEqual(
            [entry["id"] for entry in response.data["results"]], [newest.pk, older.pk]
        )

        response = self.client.get(self.list_url, {"search": "Vatican", "page": 1})

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], newest.pk)

    def test_public_detail_uses_slug_and_hides_drafts(self):
        published = self.create_blog(is_published=True)
        draft = self.create_blog(title="Draft guide")

        response = self.client.get(self.detail_url(published.slug))

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["id"], published.pk)
        self.assertEqual(self.client.get(self.detail_url(draft.slug)).status_code, 404)
        self.assertEqual(self.client.get(self.detail_url(draft.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.detail_url(published.pk)).status_code, 404)

    def test_staff_and_admin_roles_can_read_drafts_by_id_or_slug(self):
        draft = self.create_blog()
        role_admin = User.objects.create(
            username="role-admin@example.com", email="role-admin@example.com", role="ADMIN"
        )
        super_admin = User.objects.create(
            username="super-admin@example.com",
            email="super-admin@example.com",
            role="SUPER_ADMIN",
        )
        for actor in (self.admin, role_admin, super_admin):
            with self.subTest(actor=actor.email):
                self.client.force_authenticate(actor)
                response = self.client.get(self.list_url)
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(response.data["count"], 1)
                self.assertEqual(self.client.get(self.detail_url(draft.pk)).status_code, 200)
                self.assertEqual(self.client.get(self.detail_url(draft.slug)).status_code, 200)

    def test_ordinary_authenticated_readers_cannot_read_drafts(self):
        draft = self.create_blog()
        self.client.force_authenticate(self.customer)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 0)
        self.assertEqual(self.client.get(self.detail_url(draft.slug)).status_code, 404)

    def test_anonymous_and_ordinary_users_cannot_create_edit_or_delete(self):
        blog = self.create_blog(is_published=True)
        for actor in (None, self.customer):
            self.client.force_authenticate(actor)
            with self.subTest(actor=actor):
                response = self.client.post(self.list_url, {"title": "Unauthorized"})
                self.assertIn(response.status_code, (401, 403))
                response = self.client.patch(
                    self.detail_url(blog.pk), {"title": "Unauthorized"}, format="json"
                )
                self.assertIn(response.status_code, (401, 403))
                response = self.client.delete(self.detail_url(blog.pk))
                self.assertIn(response.status_code, (401, 403))
        blog.refresh_from_db()
        self.assertEqual(blog.title, "Rome travel guide")
        self.assertEqual(Blog.objects.count(), 1)

    def test_admin_multipart_create_returns_absolute_https_cover_url_and_plain_content(self):
        self.client.force_authenticate(self.admin)
        content = "First paragraph.\n\n## Rome highlights\n- Colosseum\n- Vatican"

        response = self.client.post(
            self.list_url,
            {
                "title": "A first visit to Rome",
                "slug": "",
                "excerpt": "Practical advice for your visit.",
                "content": content,
                "author": "Rome Tickets",
                "category": "Travel",
                "cover_image": self.image_upload(),
                "published_at": "2000-01-01T00:00:00Z",
            },
            format="multipart",
            HTTP_HOST="testserver",
            HTTP_X_FORWARDED_PROTO="https",
        )

        self.assertEqual(response.status_code, 201, response.data)
        blog = Blog.objects.get(pk=response.data["id"])
        self.assertEqual(blog.slug, "a-first-visit-to-rome")
        self.assertEqual(blog.content, content)
        self.assertFalse(blog.is_published)
        self.assertIsNone(blog.published_at)
        self.assertEqual(Path(blog.cover_image.path).read_bytes(), self.image_bytes)
        self.assertEqual(
            response.data["cover_image"], f"https://testserver{blog.cover_image.url}"
        )

    def test_cover_upload_must_be_an_image(self):
        self.client.force_authenticate(self.admin)

        response = self.client.post(
            self.list_url,
            {
                "title": "Rome guide",
                "excerpt": "An excerpt",
                "content": "Article content",
                "cover_image": SimpleUploadedFile(
                    "invalid.jpg", b"This is not an image", content_type="image/jpeg"
                ),
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("cover_image", response.data)
        self.assertFalse(Blog.objects.exists())

    def test_patch_without_new_cover_preserves_it_and_first_publication_timestamp(self):
        blog = self.create_blog()
        original_cover = blog.cover_image.name
        self.client.force_authenticate(self.admin)

        response = self.client.patch(
            self.detail_url(blog.pk),
            {"title": "Updated Rome guide", "is_published": "true"},
            format="multipart",
        )

        self.assertEqual(response.status_code, 200, response.data)
        blog.refresh_from_db()
        first_published = blog.published_at
        self.assertIsNotNone(first_published)
        self.assertEqual(blog.cover_image.name, original_cover)
        self.assertEqual(blog.slug, "rome-travel-guide")

        for published in (False, True):
            response = self.client.patch(
                self.detail_url(blog.pk), {"is_published": published}, format="json"
            )
            self.assertEqual(response.status_code, 200, response.data)
            blog.refresh_from_db()
            self.assertEqual(blog.published_at, first_published)

    def test_admin_can_replace_cover_and_delete_blog(self):
        blog = self.create_blog()
        self.client.force_authenticate(self.admin)

        response = self.client.patch(
            self.detail_url(blog.pk), {"cover_image": self.image_upload()}, format="multipart"
        )

        self.assertEqual(response.status_code, 200, response.data)
        blog.refresh_from_db()
        self.assertEqual(Path(blog.cover_image.path).read_bytes(), self.image_bytes)

        response = self.client.delete(self.detail_url(blog.pk))

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Blog.objects.filter(pk=blog.pk).exists())

    def test_generated_slugs_are_unique_and_fit_the_field(self):
        first = self.create_blog()
        second = self.create_blog()
        long_first = self.create_blog(title="a" * 255)
        long_second = self.create_blog(title="a" * 255)
        fallback = self.create_blog(title="!!!")

        self.assertEqual(first.slug, "rome-travel-guide")
        self.assertEqual(second.slug, "rome-travel-guide-2")
        self.assertEqual(len(long_first.slug), 255)
        self.assertEqual(len(long_second.slug), 255)
        self.assertTrue(long_second.slug.endswith("-2"))
        self.assertEqual(fallback.slug, "blog")

    def test_explicit_duplicate_slug_returns_validation_error(self):
        self.create_blog(slug="rome-guide")
        second = self.create_blog(title="Another guide")
        self.client.force_authenticate(self.admin)

        response = self.client.patch(
            self.detail_url(second.pk), {"slug": "rome-guide"}, format="json"
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("slug", response.data)
        second.refresh_from_db()
        self.assertEqual(second.slug, "another-guide")

    def test_create_accepts_an_explicit_legacy_slug_and_preserves_public_url(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(self.list_url, {
            "title": "New title for an existing article",
            "slug": "colosseum-tickets-guide",
            "excerpt": "An existing article restored from the old website.",
            "content": "The original guide.",
            "cover_image": self.image_upload(),
            "is_published": True,
        }, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["slug"], "colosseum-tickets-guide")
        self.client.force_authenticate(None)
        public_response = self.client.get(self.detail_url("colosseum-tickets-guide"))
        self.assertEqual(public_response.status_code, 200, public_response.data)
        self.assertEqual(public_response.data["id"], response.data["id"])

    def test_numeric_slug_is_available_publicly_and_as_admin_fallback(self):
        blog = self.create_blog(slug="9999999", is_published=True)

        response = self.client.get(self.detail_url(blog.slug))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["id"], blog.pk)

        self.client.force_authenticate(self.admin)
        response = self.client.get(self.detail_url(blog.slug))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["id"], blog.pk)
