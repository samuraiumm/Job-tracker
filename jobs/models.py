import datetime

from django.conf import settings
from django.db import models


class Job(models.Model):
    class Status(models.TextChoices):
        WISHLIST = "wishlist", "Wishlist"
        APPLIED = "applied", "Applied"
        INTERVIEW = "interview", "Interview"
        OFFER = "offer", "Offer"
        REJECTED = "rejected", "Rejected"

    class Platform(models.TextChoices):
        JOBSTREET = "jobstreet", "JobStreet"
        LINKEDIN = "linkedin", "LinkedIn"
        INDEED = "indeed", "Indeed"
        COMPANY = "company", "Company website"
        REFERRAL = "referral", "Referral"
        OTHER = "other", "Other"

    class WorkMode(models.TextChoices):
        ONSITE = "onsite", "On-site"
        HYBRID = "hybrid", "Hybrid"
        REMOTE = "remote", "Remote"

    class Currency(models.TextChoices):
        MYR = "MYR", "MYR"
        SGD = "SGD", "SGD"
        USD = "USD", "USD"
        GBP = "GBP", "GBP"
        EUR = "EUR", "EUR"
        AUD = "AUD", "AUD"

    class SalaryPeriod(models.TextChoices):
        MONTH = "month", "per month"
        YEAR = "year", "per year"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="jobs")
    company = models.CharField(max_length=200)
    position = models.CharField(max_length=200)
    platform = models.CharField(max_length=20, choices=Platform.choices, default=Platform.OTHER)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.APPLIED)
    applied_date = models.DateField(null=True, blank=True)
    follow_up_date = models.DateField(null=True, blank=True)
    board_order = models.PositiveIntegerField(default=0)
    location = models.CharField(max_length=120, blank=True)
    work_mode = models.CharField(max_length=10, choices=WorkMode.choices, blank=True)
    salary_currency = models.CharField(max_length=3, choices=Currency.choices, default=Currency.MYR)
    salary_min = models.PositiveIntegerField(null=True, blank=True)
    salary_max = models.PositiveIntegerField(null=True, blank=True)
    salary_period = models.CharField(max_length=5, choices=SalaryPeriod.choices, default=SalaryPeriod.MONTH)
    url = models.URLField(blank=True)
    notes = models.TextField(blank=True)
    recruiter_name = models.CharField(max_length=120, blank=True)
    recruiter_email = models.EmailField(blank=True)
    recruiter_phone = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.position} @ {self.company}"

    @property
    def follow_up_overdue(self):
        """A follow-up only matters while the application is still open."""
        open_status = self.status in (self.Status.APPLIED, self.Status.INTERVIEW)
        return bool(self.follow_up_date and open_status and self.follow_up_date < datetime.date.today())

    @property
    def salary_display(self):
        """e.g. 'MYR 4,000 – 6,000 / month'; empty string when no salary was entered."""
        lo, hi = self.salary_min, self.salary_max
        if lo is None and hi is None:
            return ""
        if lo is not None and hi is not None:
            amount = f"{lo:,}" if lo == hi else f"{lo:,} – {hi:,}"
        elif lo is not None:
            amount = f"from {lo:,}"
        else:
            amount = f"up to {hi:,}"
        return f"{self.salary_currency} {amount} / {self.get_salary_period_display().removeprefix('per ')}"

    @property
    def location_display(self):
        parts = [p for p in (self.location, self.get_work_mode_display()) if p]
        return " · ".join(parts)


class Interview(models.Model):
    class Kind(models.TextChoices):
        PHONE = "phone", "Phone screen"
        TECHNICAL = "technical", "Technical"
        HR = "hr", "HR / culture"
        FINAL = "final", "Final round"
        OTHER = "other", "Other"

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="interviews")
    scheduled_at = models.DateTimeField()
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.PHONE)
    where = models.CharField("Location / meeting link", max_length=300, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["scheduled_at"]

    def __str__(self):
        return f"{self.get_kind_display()} – {self.job} ({self.scheduled_at:%Y-%m-%d %H:%M})"

    @property
    def is_upcoming(self):
        from django.utils import timezone

        return self.scheduled_at >= timezone.now()

    @property
    def where_is_link(self):
        return self.where.startswith(("http://", "https://"))
