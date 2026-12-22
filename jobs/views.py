from datetime import date, timedelta
from urllib.parse import urlencode

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Min, Q
from django.db.models.functions import TruncMonth
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, TemplateView, UpdateView

from .forms import InterviewForm, JobForm, find_duplicates
from .importer import ImportFailed, import_from_text, import_from_url
from .models import Interview, Job


def is_htmx(request):
    return request.headers.get("HX-Request") == "true"


class OwnedJobMixin(LoginRequiredMixin):
    """Restrict every query to the logged-in user's own jobs (others get a 404)."""

    model = Job
    success_url = reverse_lazy("job_list")

    def get_queryset(self):
        return Job.objects.filter(owner=self.request.user)


class JobListView(OwnedJobMixin, ListView):
    context_object_name = "jobs"
    paginate_by = 20

    def get_template_names(self):
        # HTMX requests only need the results fragment, not the whole page.
        return ["jobs/_job_results.html"] if is_htmx(self.request) else ["jobs/job_list.html"]

    def render_to_response(self, context, **kwargs):
        response = super().render_to_response(context, **kwargs)
        patch_vary_headers(response, ["HX-Request"])  # keep cached full/partial pages apart
        return response

    def get_queryset(self):
        qs = super().get_queryset()
        status = self.request.GET.get("status")
        platform = self.request.GET.get("platform")
        q = self.request.GET.get("q")
        if status:
            qs = qs.filter(status=status)
        if platform:
            qs = qs.filter(platform=platform)
        if q:
            qs = qs.filter(Q(company__icontains=q) | Q(position__icontains=q) | Q(location__icontains=q) | Q(recruiter_name__icontains=q))
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        q = self.request.GET.get("q", "")
        status = self.request.GET.get("status", "")
        platform = self.request.GET.get("platform", "")
        ctx["statuses"] = Job.Status.choices
        ctx["platforms"] = Job.Platform.choices
        ctx["current_status"] = status
        ctx["current_platform"] = platform
        ctx["q"] = q
        ctx["qs"] = urlencode({"q": q, "status": status, "platform": platform})
        return ctx


class JobFormMixin:
    """Gives JobForm the current user so it can spot duplicate applications."""

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["owner"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if getattr(self, "object", None) and self.object.pk:
            ctx["interview_form"] = InterviewForm()
        return ctx


class JobCreateView(JobFormMixin, OwnedJobMixin, CreateView):
    form_class = JobForm

    def form_valid(self, form):
        form.instance.owner = self.request.user
        return super().form_valid(form)


class JobUpdateView(JobFormMixin, OwnedJobMixin, UpdateView):
    form_class = JobForm


class JobDeleteView(OwnedJobMixin, DeleteView):
    def form_valid(self, form):
        if is_htmx(self.request):
            self.object.delete()
            return HttpResponse("")  # the row is swapped out for nothing
        return super().form_valid(form)


class JobStatusView(LoginRequiredMixin, View):
    """Inline status change from the list; returns the refreshed table row."""

    http_method_names = ["post"]

    def post(self, request, pk):
        job = get_object_or_404(Job, pk=pk, owner=request.user)
        status = request.POST.get("status")
        if status in Job.Status.values:
            job.status = status
            job.save(update_fields=["status"])
        return render(request, "jobs/_job_row.html", {"job": job})


STATUS_COLORS = {
    "wishlist": "#94a3b8",
    "applied": "#3b82f6",
    "interview": "#f59e0b",
    "offer": "#22c55e",
    "rejected": "#ef4444",
}


def _last_months(n):
    """First day of each of the last n months, oldest first."""
    today = date.today()
    y, m = today.year, today.month
    months = []
    for _ in range(n):
        months.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return months[::-1]


class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = "jobs/dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        jobs = Job.objects.filter(owner=self.request.user)

        counts = {s: 0 for s in Job.Status.values}
        for row in jobs.values("status").annotate(n=Count("id")):
            counts[row["status"]] = row["n"]
        total = sum(counts.values())

        responded = counts["interview"] + counts["offer"] + counts["rejected"]
        submitted = counts["applied"] + responded
        rate = round(responded / submitted * 100) if submitted else 0

        months = _last_months(6)
        per_month = {
            row["m"].date() if hasattr(row["m"], "date") else row["m"]: row["n"]
            for row in jobs.filter(applied_date__gte=months[0])
            .annotate(m=TruncMonth("applied_date"))
            .values("m")
            .annotate(n=Count("id"))
        }
        this_month = per_month.get(months[-1], 0)

        ctx["total"] = total
        ctx["stats"] = [
            {"label": "Total applications", "value": total, "note": f"{this_month} this month",
             "chip": "bg-blue-500/15 text-blue-400", "icon": "M20 7H4a1 1 0 00-1 1v10a1 1 0 001 1h16a1 1 0 001-1V8a1 1 0 00-1-1zM16 7V5a2 2 0 00-2-2h-4a2 2 0 00-2 2v2"},
            {"label": "Interviews", "value": counts["interview"], "note": "In progress",
             "chip": "bg-amber-500/15 text-amber-400", "icon": "M17 20h5v-2a4 4 0 00-3-3.87M9 20H4v-2a4 4 0 013-3.87m6-4.13a4 4 0 100-8 4 4 0 000 8z"},
            {"label": "Offers", "value": counts["offer"], "note": "Congratulations!" if counts["offer"] else "Keep going",
             "chip": "bg-green-500/15 text-green-400", "icon": "M5 13l4 4L19 7"},
            {"label": "Response rate", "value": f"{rate}%", "note": f"{responded} of {submitted} replied",
             "chip": "bg-fuchsia-500/15 text-fuchsia-400", "icon": "M3 17l6-6 4 4 8-8M14 7h7v7"},
        ]
        ctx["breakdown"] = [
            {"label": label, "count": counts[value], "color": STATUS_COLORS[value]}
            for value, label in Job.Status.choices
        ]
        ctx["recent"] = jobs[:5]
        ctx["upcoming_interviews"] = (
            Interview.objects.filter(job__owner=self.request.user, scheduled_at__gte=timezone.now())
            .select_related("job")[:5]
        )

        # Per-platform volume and reply rate (a reply = interview, offer or rejection)
        replied = Q(status__in=[Job.Status.INTERVIEW, Job.Status.OFFER, Job.Status.REJECTED])
        by_platform = jobs.values("platform").annotate(n=Count("id"), r=Count("id", filter=replied)).order_by("-n")
        labels = dict(Job.Platform.choices)
        top = max((row["n"] for row in by_platform), default=0)
        ctx["platform_rows"] = [
            {
                "label": labels.get(row["platform"], row["platform"]),
                "count": row["n"],
                "reply_rate": round(row["r"] / row["n"] * 100),
                "width": round(row["n"] / top * 100),
            }
            for row in by_platform
        ]

        # Open applications whose follow-up is overdue or due within a week
        ctx["follow_ups"] = jobs.filter(
            status__in=[Job.Status.APPLIED, Job.Status.INTERVIEW],
            follow_up_date__isnull=False,
            follow_up_date__lte=date.today() + timedelta(days=7),
        ).order_by("follow_up_date")[:6]
        ctx["chart_data"] = {
            "months": {
                "labels": [m.strftime("%b") for m in months],
                "values": [per_month.get(m, 0) for m in months],
            },
            "status": {
                "labels": [label for _, label in Job.Status.choices],
                "values": [counts[v] for v, _ in Job.Status.choices],
                "colors": [STATUS_COLORS[v] for v, _ in Job.Status.choices],
            },
        }
        return ctx


class JobDuplicateCheckView(LoginRequiredMixin, View):
    """HTMX hint shown while typing company / position on the job form."""

    http_method_names = ["get"]

    def get(self, request):
        exclude = request.GET.get("exclude")
        dupes = find_duplicates(
            request.user,
            request.GET.get("company"),
            request.GET.get("position"),
            int(exclude) if exclude and exclude.isdigit() else None,
        )
        return render(request, "jobs/_duplicate_hint.html", {"duplicates": dupes})


def _render_interviews(request, job, form=None):
    return render(request, "jobs/_interviews.html", {
        "job": job,
        "interviews": job.interviews.all(),
        "form": form or InterviewForm(),
    })


class InterviewAddView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        job = get_object_or_404(Job, pk=pk, owner=request.user)
        form = InterviewForm(request.POST)
        if form.is_valid():
            interview = form.save(commit=False)
            interview.job = job
            interview.save()
            return _render_interviews(request, job)
        return _render_interviews(request, job, form)


class InterviewDeleteView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        interview = get_object_or_404(Interview, pk=pk, job__owner=request.user)
        job = interview.job
        interview.delete()
        return _render_interviews(request, job)


class BoardView(LoginRequiredMixin, TemplateView):
    template_name = "jobs/board.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        q = self.request.GET.get("q", "")
        platform = self.request.GET.get("platform", "")

        jobs = Job.objects.filter(owner=self.request.user).order_by("board_order", "-created_at").annotate(
            next_interview=Min("interviews__scheduled_at", filter=Q(interviews__scheduled_at__gte=timezone.now()))
        )
        if q:
            jobs = jobs.filter(
                Q(company__icontains=q) | Q(position__icontains=q)
                | Q(location__icontains=q) | Q(recruiter_name__icontains=q)
            )
        if platform:
            jobs = jobs.filter(platform=platform)

        by_status = {value: [] for value in Job.Status.values}
        for job in jobs:
            by_status[job.status].append(job)

        ctx["columns"] = [
            {"value": value, "label": label, "color": STATUS_COLORS[value], "jobs": by_status[value]}
            for value, label in Job.Status.choices
        ]
        ctx["platforms"] = Job.Platform.choices
        ctx["q"] = q
        ctx["current_platform"] = platform
        return ctx


class BoardReorderView(LoginRequiredMixin, View):
    """Saves a column after a drag: the status and the order of the cards in it."""

    http_method_names = ["post"]

    def post(self, request):
        status = request.POST.get("status")
        if status not in Job.Status.values:
            return JsonResponse({"ok": False, "error": "Invalid status"}, status=400)
        try:
            ids = [int(x) for x in request.POST.get("ids", "").split(",") if x]
        except ValueError:
            return JsonResponse({"ok": False, "error": "Invalid ids"}, status=400)

        jobs = {j.pk: j for j in Job.objects.filter(owner=request.user, pk__in=ids)}
        if len(jobs) != len(set(ids)):
            return JsonResponse({"ok": False, "error": "Unknown job"}, status=404)

        for index, pk in enumerate(ids):
            jobs[pk].status = status
            jobs[pk].board_order = index
        Job.objects.bulk_update(jobs.values(), ["status", "board_order"])
        return JsonResponse({"ok": True})


class JobImportView(LoginRequiredMixin, View):
    """Fetches a pasted job link (or reads pasted text) and returns form values as JSON."""

    http_method_names = ["post"]

    def post(self, request):
        url = (request.POST.get("url") or "").strip()
        text = (request.POST.get("text") or "").strip()
        try:
            if url:
                result = import_from_url(url)
            elif text:
                result = import_from_text(text)
            else:
                return JsonResponse({"ok": False, "error": "Paste a job link or the job description."}, status=400)
        except ImportFailed as exc:
            return JsonResponse({"ok": False, "error": str(exc)}, status=422)
        return JsonResponse({"ok": True, **result})
