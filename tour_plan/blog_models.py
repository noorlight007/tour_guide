from django.db import IntegrityError, models, transaction
from django.utils import timezone
from django.utils.text import slugify


class Blog(models.Model):
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, blank=True)
    excerpt = models.TextField()
    content = models.TextField()
    cover_image = models.ImageField(upload_to="blog/")
    author = models.CharField(max_length=255, blank=True)
    category = models.CharField(max_length=255, blank=True)
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        updated_fields = set(kwargs["update_fields"]) if kwargs.get("update_fields") else None
        if self.is_published and self.published_at is None:
            self.published_at = timezone.now()
            if updated_fields is not None:
                updated_fields.add("published_at")

        if self.slug:
            if updated_fields is not None:
                kwargs["update_fields"] = updated_fields
            return super().save(*args, **kwargs)

        base_slug = slugify(self.title) or "blog"
        maximum_length = self._meta.get_field("slug").max_length
        suffix_number = 1
        while True:
            suffix = "" if suffix_number == 1 else f"-{suffix_number}"
            self.slug = f"{base_slug[:maximum_length - len(suffix)]}{suffix}"
            if not type(self).objects.exclude(pk=self.pk).filter(slug=self.slug).exists():
                if updated_fields is not None:
                    kwargs["update_fields"] = updated_fields | {"slug"}
                try:
                    # Keep a concurrent slug collision inside a savepoint so an
                    # outer request transaction can retry with the next suffix.
                    with transaction.atomic():
                        return super().save(*args, **kwargs)
                except IntegrityError:
                    if not type(self).objects.exclude(pk=self.pk).filter(slug=self.slug).exists():
                        raise
            suffix_number += 1
