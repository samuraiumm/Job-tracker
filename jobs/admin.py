from django.contrib import admin

from .models import Interview, Job


class InterviewInline(admin.TabularInline):
    model = Interview
    extra = 0


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("position", "company", "platform", "location", "owner", "status", "applied_date", "follow_up_date")
    list_filter = ("status", "platform", "work_mode", "owner")
    search_fields = ("company", "position", "location", "recruiter_name")
    inlines = [InterviewInline]
