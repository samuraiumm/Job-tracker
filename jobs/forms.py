import datetime

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.urls import reverse

from .models import Interview, Job

INPUT_CLASS = "input"


def find_duplicates(owner, company, position, exclude_pk=None):
    """Same company + position (ignoring case/spacing) among this user's jobs."""
    company, position = (company or "").strip(), (position or "").strip()
    if not company or not position:
        return Job.objects.none()
    qs = Job.objects.filter(owner=owner, company__iexact=company, position__iexact=position)
    return qs.exclude(pk=exclude_pk) if exclude_pk else qs


def duplicate_key(company, position):
    return f"{(company or '').strip().lower()}|{(position or '').strip().lower()}"


class JobForm(forms.ModelForm):
    class Meta:
        model = Job
        fields = [
            "company", "position", "platform", "status", "applied_date", "follow_up_date",
            "location", "work_mode", "salary_currency", "salary_min", "salary_max", "salary_period",
            "recruiter_name", "recruiter_email", "recruiter_phone",
            "url", "notes",
        ]
        labels = {
            "follow_up_date": "Follow-up date", "url": "Job posting URL", "work_mode": "Work mode",
            "salary_currency": "Currency", "salary_min": "Min salary", "salary_max": "Max salary",
            "salary_period": "Period", "recruiter_name": "Recruiter name",
            "recruiter_email": "Recruiter email", "recruiter_phone": "Recruiter phone",
        }
        widgets = {
            "applied_date": forms.DateInput(attrs={"type": "date"}),
            "follow_up_date": forms.DateInput(attrs={"type": "date"}),
            "location": forms.TextInput(attrs={"placeholder": "e.g. Kuala Lumpur"}),
            "recruiter_name": forms.TextInput(attrs={"placeholder": "e.g. Aisyah Rahman"}),
            "recruiter_email": forms.EmailInput(attrs={"placeholder": "name@company.com"}),
            "recruiter_phone": forms.TextInput(attrs={"placeholder": "+60 12-345 6789"}),
            "salary_min": forms.NumberInput(attrs={"min": 0, "step": 100, "placeholder": "e.g. 4000"}),
            "salary_max": forms.NumberInput(attrs={"min": 0, "step": 100, "placeholder": "e.g. 6000"}),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner = owner
        self.duplicates = []
        for field in self.fields.values():
            field.widget.attrs["class"] = INPUT_CLASS
        if not self.instance.pk:
            self.fields["applied_date"].initial = datetime.date.today()

        # Live "you already have this" hint while typing company / position.
        url = reverse("job_check_duplicate")
        if self.instance.pk:
            url += f"?exclude={self.instance.pk}"
        for name in ("company", "position"):
            self.fields[name].widget.attrs.update({
                "hx-get": url,
                "hx-trigger": "input changed delay:400ms",
                "hx-target": "#dup-hint",
                "hx-include": "[name=company],[name=position]",
            })

    @property
    def duplicate_key(self):
        return duplicate_key(self.data.get("company"), self.data.get("position"))

    def clean(self):
        cleaned = super().clean()
        lo, hi = cleaned.get("salary_min"), cleaned.get("salary_max")
        if lo is not None and hi is not None and lo > hi:
            self.add_error("salary_max", "Max salary must be at least the min salary.")
        if not self.owner or not cleaned.get("company") or not cleaned.get("position"):
            return cleaned
        # When editing, only warn if the company/position was actually changed.
        if self.instance.pk and not ({"company", "position"} & set(self.changed_data)):
            return cleaned

        dupes = list(find_duplicates(self.owner, cleaned["company"], cleaned["position"], self.instance.pk))
        key = duplicate_key(cleaned["company"], cleaned["position"])
        if dupes and self.data.get("confirm_duplicate") != key:
            self.duplicates = dupes
            raise ValidationError("You already have this job.", code="duplicate")
        return cleaned


class StyledAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = INPUT_CLASS


class InterviewForm(forms.ModelForm):
    class Meta:
        model = Interview
        fields = ["scheduled_at", "kind", "where", "notes"]
        labels = {"scheduled_at": "Date & time", "kind": "Type"}
        widgets = {
            "scheduled_at": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "where": forms.TextInput(attrs={"placeholder": "Office address or Zoom/Meet link"}),
            "notes": forms.Textarea(attrs={"rows": 2, "placeholder": "Interviewer, topics to prepare…"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["scheduled_at"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M"]
        for field in self.fields.values():
            field.widget.attrs["class"] = INPUT_CLASS
