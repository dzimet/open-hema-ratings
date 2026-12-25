from django.urls import path

from . import views

urlpatterns = [
    path("", views.Home.as_view(), name="home"),
    path("about/", views.About.as_view(), name="about"),
    path("ratings/<int:pk>/", views.RatingsTable.as_view(), name="ratings"),
    path("fighters/", views.FighterList.as_view(), name="fighter_list"),
    path("fighter/<int:pk>/", views.FighterDetail.as_view(), name="fighter"),
    path("events/", views.EventList.as_view(), name="event_list"),
    path("event/<int:pk>/", views.EventDetail.as_view(), name="event"),
    path("clubs/", views.ClubList.as_view(), name="club_list"),
    path("submit/", views.SubmitView.as_view(), name="submit"),
    path("submissions/", views.SubmissionList.as_view(),
         name="submission_list"),
    path("submissions/<int:pk>/", views.SubmissionDetail.as_view(),
         name="submission_detail"),
    path("staff/fights/<int:pk>/edit/", views.FightEdit.as_view(),
         name="fight_edit"),
    path("staff/fighters/merge/", views.FighterMerge.as_view(),
         name="fighter_merge"),
    path("staff/fighters/merge/undo/<int:pk>/", views.MergeUndo.as_view(),
         name="merge_undo"),
]
