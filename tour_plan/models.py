import decimal
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models
from phonenumber_field.modelfields import PhoneNumberField

from core.choices import Status
from core.models import GuestUser, User

USER_TYPE_CHOICES = [
    ("user", "User"),
    ("guest", "Guest"),
]


class Location(models.Model):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class Image(models.Model):
    file = models.FileField(upload_to="tour_plan")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.status}"


class TourPlan(models.Model):
    title = models.CharField(max_length=255)
    description = models.TextField()
    max_adults = models.PositiveIntegerField(default=0, null=True, blank=True)
    price_adult = models.DecimalField(max_digits=10, decimal_places=2)
    adult_age_min = models.PositiveIntegerField(default=18)
    adult_age_max = models.PositiveIntegerField(default=99)

    max_children = models.PositiveIntegerField(default=0, null=True, blank=True)
    price_child = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    child_age_min = models.PositiveIntegerField(default=0)
    child_age_max = models.PositiveIntegerField(default=0)

    max_infants = models.PositiveIntegerField(default=0, null=True, blank=True)
    price_infant = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    infant_age_min = models.PositiveIntegerField(default=0)
    infant_age_max = models.PositiveIntegerField(default=0)

    max_youth = models.PositiveIntegerField(default=0, null=True, blank=True)
    price_youth = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    youth_age_min = models.PositiveIntegerField(default=0)
    youth_age_max = models.PositiveIntegerField(default=0)

    max_student_eu = models.PositiveIntegerField(default=0, null=True, blank=True)
    price_student_eu = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    student_eu_age_min = models.PositiveIntegerField(default=0)
    student_eu_age_max = models.PositiveIntegerField(default=0)
    contact_person_name = models.CharField(max_length=255, blank=True, default="")
    contact_person_whatsapp = models.CharField(max_length=32, blank=True, default="")
    contact_person_email = models.EmailField(blank=True, default="")
    free_cancellation = models.BooleanField(default=True)
    pickup_included = models.BooleanField(default=True)

    highlights = models.JSONField(default=list, blank=True, null=True)
    full_description = models.TextField(blank=True, null=True)

    includes = models.JSONField(default=list, blank=True, null=True)
    excludes = models.JSONField(default=list, blank=True, null=True)

    not_suitable_for = models.JSONField(default=list, blank=True, null=True)
    not_allowed = models.JSONField(default=list, blank=True, null=True)
    know_before_you_go = models.JSONField(default=list, blank=True, null=True)

    duration_days = models.PositiveIntegerField(null=True, blank=True)
    duration_hours_min = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True
    )
    duration_hours_max = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True
    )
    locations = models.ManyToManyField(Location, related_name="tour_plans", blank=True)
    images = models.ManyToManyField(Image, related_name="images_tour", blank=True)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title


class CompanyInfo(models.Model):
    # A fixed primary key and a database check also enforce the singleton for
    # scripts and concurrent first saves, rather than relying on the API alone.
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=32, blank=True, default="")
    facebook = models.URLField(max_length=500, blank=True, default="")
    instagram = models.URLField(max_length=500, blank=True, default="")
    tiktok = models.URLField(max_length=500, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="company_info_singleton_id")
        ]

    def __str__(self):
        return "Company info"


class TourDate(models.Model):
    tour_plan = models.ForeignKey(
        TourPlan, on_delete=models.CASCADE, related_name="tour_dates"
    )
    date = models.DateField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("tour_plan", "date")
        ordering = ["date"]

    def __str__(self):
        return f"{self.tour_plan.title} - {self.date}"


class TimeSlot(models.Model):
    tour_date = models.ForeignKey(
        TourDate, on_delete=models.CASCADE, related_name="time_slots"
    )
    sold_out = models.BooleanField(default=False)
    start_time = models.TimeField()
    end_time = models.TimeField(null=True, blank=True)
    available_adults = models.PositiveIntegerField(default=0)
    available_children = models.PositiveIntegerField(default=0)
    available_infants = models.PositiveIntegerField(default=0)
    available_youth = models.PositiveIntegerField(default=0)
    available_student_eu = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("tour_date", "start_time")
        ordering = ["start_time"]

    def __str__(self):
        return f"{self.tour_date} - {self.start_time} to {self.end_time}"

    def has_availability(self, adults, children, infants, youth=0, student_eu=0):
        return (
            self.available_adults >= adults
            and self.available_children >= children
            and self.available_infants >= infants
            and self.available_youth >= youth
        )


class CartItem(models.Model):
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="cart_items", null=True, blank=True
    )
    tour_plan = models.ForeignKey(
        TourPlan, on_delete=models.CASCADE, related_name="cart_items"
    )
    time_slot = models.ForeignKey(
        TimeSlot, on_delete=models.CASCADE, related_name="cart_items"
    )
    num_adults = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    num_children = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    num_infants = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    item_price = models.DecimalField(max_digits=10, decimal_places=2)
    num_youth = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    num_student_eu = models.PositiveIntegerField(default=0)
    inventory_reserved = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "tour_plan", "time_slot")

    def __str__(self):
        return f"Cart Item- {self.tour_plan.title}"

    def calculate_item_price(self):
        total = (
            self.num_adults * self.tour_plan.price_adult
            + self.num_children * self.tour_plan.price_child
            + self.num_infants * self.tour_plan.price_infant
            + self.num_youth * self.tour_plan.price_youth
        )
        return total

    def clean(self):
        if not any((self.num_adults, self.num_children, self.num_infants, self.num_youth)):
            raise ValidationError("Select at least one ticket.")

    @property
    def expires_at(self):
        return self.created_at + timedelta(minutes=30)

    def save(self, *args, **kwargs):
        self.item_price = self.calculate_item_price()
        super().save(*args, **kwargs)


class Booking(models.Model):
    STATUS_CHOICES = [
        ("processing", "Processing"),
        ("confirmed", "Confirmed"),
        ("completed", "Completed"),
        ("cancelled", "Cancelled"),
    ]

    user_type = models.CharField(
        max_length=10, choices=USER_TYPE_CHOICES, default="user"
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="user_tour_plans",
    )
    guest_user = models.ForeignKey(
        GuestUser,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guest_tour_plans",
    )

    # Contact details captured at checkout, independent of later profile changes.
    # Empty values are retained only for bookings made before these were required.
    email = models.EmailField(blank=True, default="")
    whatsapp = PhoneNumberField(blank=True, null=True)

    total_price = models.DecimalField(
        max_digits=10, decimal_places=2, default=decimal.Decimal(0)
    )
    traveler_details = models.JSONField(default=list)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="processing")
    cancelled_reason = models.TextField(null=True, blank=True)
    booked_by_admin = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Booking #{self.id}"


class BookingItem(models.Model):
    status = models.CharField(max_length=16, default="active", choices=[("active", "Active"), ("cancelled", "Cancelled")])
    cancelled_reason = models.TextField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    booking = models.ForeignKey(
        Booking, on_delete=models.CASCADE, related_name="booking_items"
    )
    tour_plan = models.ForeignKey(
        TourPlan, on_delete=models.CASCADE, related_name="booking_items"
    )
    time_slot = models.ForeignKey(
        TimeSlot, on_delete=models.CASCADE, related_name="booking_items"
    )
    num_adults = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    num_children = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    num_infants = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    num_youth = models.PositiveIntegerField(default=0, validators=[MaxValueValidator(5)])
    num_student_eu = models.PositiveIntegerField(default=0)
    item_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Booking Item - {self.booking.id} - {self.tour_plan.title}"

    def calculate_item_price(self):
        return (
            self.num_adults * self.tour_plan.price_adult
            + self.num_children * self.tour_plan.price_child
            + self.num_infants * self.tour_plan.price_infant
            + self.num_youth * self.tour_plan.price_youth
        )

    def save(self, *args, **kwargs):
        self.item_price = self.calculate_item_price()
        super().save(*args, **kwargs)


class Notice(models.Model):
    title = models.CharField(max_length=255)
    description = models.TextField()
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if self.is_active:
            Notice.objects.filter().exclude(id=self.id).update(is_active=False)
        super().save(*args, **kwargs)


class Contact(models.Model):
    STATUS_CHOICES = [
        ("open", "Open"),
        ("in_review", "In Review"),
        ("cancelled", "Cancelled"),
        ("completed", "Completed"),
    ]
    first_name = models.CharField(max_length=255)
    last_name = models.CharField(max_length=255)
    email = models.CharField(max_length=255)
    phone = models.CharField(max_length=255, null=True, blank=True)
    subject = models.CharField(max_length=255)
    message = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open")
    cancelled_reason = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


from .blog_models import Blog  # noqa: E402, F401


class StatusLog(models.Model):
    entity_type = models.CharField(max_length=16)
    entity_id = models.PositiveIntegerField()
    from_status = models.CharField(max_length=32, null=True)
    to_status = models.CharField(max_length=32)
    reason = models.TextField(null=True, blank=True)
    actor_type = models.CharField(max_length=16, default="admin")
    actor_name = models.CharField(max_length=255, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['entity_type', 'entity_id'])]
