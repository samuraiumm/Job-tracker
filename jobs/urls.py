from django.urls import path

from . import views

urlpatterns = [
    path("", views.DashboardView.as_view(), name="dashboard"),
    path("jobs/", views.JobListView.as_view(), name="job_list"),
    path("board/", views.BoardView.as_view(), name="job_board"),
    path("board/reorder/", views.BoardReorderView.as_view(), name="board_reorder"),
    path("jobs/new/", views.JobCreateView.as_view(), name="job_create"),
    path("jobs/import/", views.JobImportView.as_view(), name="job_import"),
    path("jobs/check-duplicate/", views.JobDuplicateCheckView.as_view(), name="job_check_duplicate"),
    path("jobs/<int:pk>/edit/", views.JobUpdateView.as_view(), name="job_edit"),
    path("jobs/<int:pk>/status/", views.JobStatusView.as_view(), name="job_status"),
    path("jobs/<int:pk>/interviews/add/", views.InterviewAddView.as_view(), name="interview_add"),
    path("interviews/<int:pk>/delete/", views.InterviewDeleteView.as_view(), name="interview_delete"),
    path("jobs/<int:pk>/delete/", views.JobDeleteView.as_view(), name="job_delete"),
]
