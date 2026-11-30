"""Core data model: candidate Profile, pasted JobPosting, generated Application."""

import secrets
from datetime import timedelta
from typing import ClassVar

from django.conf import settings
from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.ids import new_id

# Only these schemes are accepted for a pasted source URL; the value is rendered
# as a link, so javascript:/data: must never get through.
HTTP_URL_VALIDATOR = URLValidator(schemes=["http", "https"])

EMAIL_VERIFICATION_TTL = timedelta(hours=24)


class Account(models.Model):
    """The user's role: candidate (applies for jobs) or recruiter (publishes
    job offers). Created at registration; existing users default to candidate."""

    class Role(models.TextChoices):
        CANDIDATE = "candidate", _("Candidate")
        RECRUITER = "recruiter", _("Recruiter")

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="account"
    )
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CANDIDATE)

    def __str__(self) -> str:
        return f"{self.user.username} ({self.role})"


class Profile(models.Model):
    """The candidate's one master profile. Exactly one per user."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    headline = models.CharField(max_length=200, blank=True)
    skills = models.TextField(blank=True)
    experience = models.TextField(blank=True)
    education = models.TextField(blank=True)
    links = models.TextField(blank=True)
    cv_text = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Profile of {self.user.username}"


class JobPosting(models.Model):
    """A job posting pasted by the candidate (or published by a recruiter as an
    offer). No scraping: postings arrive by paste. The public ID is a 25-char
    Crockford base32 `uid`; the serial PK never appears in URLs."""

    uid = models.CharField(max_length=25, unique=True, default=new_id, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="job_postings"
    )
    title = models.CharField(max_length=300)
    company = models.CharField(max_length=200, blank=True)
    description = models.TextField()
    source_url = models.URLField(blank=True, validators=[HTTP_URL_VALIDATOR])
    # Opt-in visibility on the public jobs board (/jobs/). Private postings are
    # visible only to their owner; everyone else gets a 404.
    is_public = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.title} at {self.company}".strip()


class Application(models.Model):
    """The agent-generated application package for one job posting.

    Nothing here is final until the candidate reviews and edits it; the status
    is tracked by the candidate and v0 never submits anything anywhere.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        READY = "ready", _("Ready")
        SUBMITTED = "submitted", _("Submitted")
        INTERVIEW = "interview", _("Interview")
        OFFER = "offer", _("Offer")
        REJECTED = "rejected", _("Rejected")

    class AgentMode(models.TextChoices):
        MISTRAL = "mistral", "Mistral"
        DEMO = "demo", "Demo"

    uid = models.CharField(max_length=25, unique=True, default=new_id, editable=False)
    job = models.OneToOneField(JobPosting, on_delete=models.CASCADE, related_name="application")
    # The public board offer this application was created from (None when the
    # candidate pasted the posting themselves). Used to notify the recruiter.
    source_posting = models.ForeignKey(
        JobPosting,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="applications_from",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="applications"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)

    # Agent package fields (human-editable: the review pass happens in the edit view).
    tailored_summary = models.TextField(blank=True)
    cover_letter = models.TextField(blank=True)
    screening_answers = models.JSONField(default=list, blank=True)
    match_score = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    match_reasons = models.JSONField(default=list, blank=True)
    red_flags = models.JSONField(default=list, blank=True)

    # Provenance: how this package was produced.
    agent_mode = models.CharField(max_length=20, choices=AgentMode.choices, default=AgentMode.DEMO)
    agent_model = models.CharField(max_length=100, blank=True)
    generated_at = models.DateTimeField(null=True, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["-updated_at"]

    def __str__(self) -> str:
        return f"Application for {self.job} ({self.status})"


class EmailVerification(models.Model):
    """Single-use, expiring token proving ownership of the account email.

    Accounts are created with is_active=False and can only log in after the
    token in the emailed link is visited (ASVS V2.1).
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="email_verification"
    )
    token = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering: ClassVar[list[str]] = ["-created_at"]

    def __str__(self) -> str:
        return f"EmailVerification for {self.user.username}"

    @property
    def is_expired(self) -> bool:
        return timezone.now() > self.created_at + EMAIL_VERIFICATION_TTL

    @classmethod
    def create_for(cls, user: User) -> "EmailVerification":
        """Create (or rotate, on resend) the verification token for a user."""
        verification, _created = cls.objects.update_or_create(
            user=user, defaults={"token": secrets.token_urlsafe(32)}
        )
        return verification
