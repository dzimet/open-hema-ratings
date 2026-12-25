from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.urls import reverse_lazy
from django.views.generic import (CreateView, DetailView,
                              ListView, TemplateView, UpdateView, View)

from .glicko2 import expected
from .models import (AuditLog, Club, Event, Fight, Fighter,
                     FighterAlias, Rating, RatingSet, Submission)
from .services import (accept_submission, correct_fight_result,
                       merge_fighters, name_candidates, undo_merge,
                       validate_submission, void_fight)


class Home(ListView):
    template_name = "ratings/home.html"

    def get_queryset(self):
        from django.db.models import Count
        return (RatingSet.objects.annotate(n_ratings=Count("ratings"))
                .order_by("weapon", "section"))


class RatingsTable(DetailView):
    model = RatingSet
    template_name = "ratings/table.html"
    context_object_name = "rating_set"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        from django.db.models import F, FloatField
        from django.db.models.functions import Cast
        rows = (Rating.objects.filter(rating_set=self.object)
                .select_related("fighter", "fighter__club")
                .annotate(weighted_val=(Cast("score", FloatField())
                                        - 2 * Cast("rd", FloatField())))
                .order_by("-weighted_val"))
        for i, r in enumerate(rows, start=1):
            r.rank = i
        ctx["rows"] = rows
        return ctx


class FighterDetail(DetailView):
    model = Fighter
    template_name = "ratings/fighter.html"

    def get(self, request, *args, **kw):
        obj = self.get_object()
        if obj.merged_into_id:
            from django.shortcuts import redirect
            return redirect("fighter", pk=obj.merged_into_id)
        return super().get(request, *args, **kw)

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        f = self.object
        ratings = sorted(
            [r for r in f.ratings.select_related("rating_set")],
            key=lambda r: r.weighted, reverse=True)
        fights = list(f.fights_as_a.select_related("fighter_b", "winner")
                      | f.fights_as_b.select_related("fighter_a", "winner"))
        for r in ratings:
            beaten = set()
            for fight in fights:
                if fight.rating_set_id != r.rating_set_id:
                    continue
                opp = (fight.fighter_b if fight.fighter_a_id == f.pk
                       else fight.fighter_a)
                beaten.add(opp.pk)
            top = (Rating.objects
                   .filter(fighter_id__in=beaten, rating_set_id=r.rating_set_id)
                   .select_related("fighter")
                   .order_by("-score")[:10])
            r.opponents = list(top)
            r.win_chance = [expected(r.score, o.score, o.rd)
                            for o in r.opponents]
        fight_ids = [fight.pk for fight in fights]
        ctx["corrections"] = AuditLog.objects.filter(
            kind__in=[AuditLog.Kind.EDIT, AuditLog.Kind.VOID],
            object_type="fight", object_id__in=fight_ids,
        ).select_related("actor")[:5]
        ctx["ratings"] = ratings
        ctx["history"] = list(f.history.select_related("event", "rating_set")
                              .order_by("event__start_date"))
        ctx["fights"] = fights = list(
            f.fights_as_a.select_related("winner", "fighter_b", "event",
                                         "rating_set")
            | f.fights_as_b.select_related("winner", "fighter_a", "event",
                                           "rating_set"))
        for fight in fights:
            if fight.fighter_a_id == f.pk:
                fight.opponent = fight.fighter_b
                fight.wc = fight.win_chance_a
            else:
                fight.opponent = fight.fighter_a
                fight.wc = None if fight.win_chance_a is None else 1 - fight.win_chance_a
        fights.sort(key=lambda x: x.event.start_date)
        return ctx


class EventDetail(DetailView):
    model = Event
    template_name = "ratings/event.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        by_set = {}
        for fight in (self.object.fights.filter(voided=False)
                      .select_related("fighter_a", "fighter_b", "winner",
                                      "rating_set")):
            by_set.setdefault(fight.rating_set, []).append(fight)
        ctx["by_set"] = by_set
        return ctx


class FighterList(ListView):
    model = Fighter
    template_name = "ratings/fighter_list.html"

    def get_queryset(self):
        return (Fighter.objects.filter(merged_into__isnull=True)
                .select_related("club"))


class ClubList(ListView):
    model = Club
    template_name = "ratings/club_list.html"

    def get_queryset(self):
        from django.db.models import Count
        return Club.objects.annotate(n_fighters=Count("fighters"))


class EventList(ListView):
    model = Event
    template_name = "ratings/event_list.html"

    def get_queryset(self):
        from django.db.models import Count
        return Event.objects.annotate(n_fights=Count("fights"))


class About(ListView):
    template_name = "ratings/about.html"
    queryset = RatingSet.objects.none()


class SubmitView(LoginRequiredMixin, CreateView):
    model = Submission
    fields = ["event_name", "event_date", "location", "file"]
    template_name = "ratings/submit.html"
    success_url = reverse_lazy("submission_list")

    def form_valid(self, form):
        self.object = form.save()
        text = self.object.file.read().decode("utf-8", "replace")
        validate_submission(self.object, text)
        return super(CreateView, self).form_valid(form)


class StaffRequiredMixin(UserPassesTestMixin):
    def test_func(self):
        return self.request.user.is_staff


class SubmissionList(StaffRequiredMixin, ListView):
    model = Submission
    template_name = "ratings/submission_list.html"


class SubmissionDetail(StaffRequiredMixin, DetailView):
    model = Submission
    template_name = "ratings/submission_detail.html"

    def post(self, request, *args, **kw):
        submission = self.get_object()
        from django.contrib.messages import add_message, SUCCESS, WARNING
        try:
            event, created, skipped = accept_submission(
                submission, actor=request.user)
        except ValueError as e:
            add_message(request, WARNING, f"Cannot accept: {e}")
        else:
            add_message(request, SUCCESS,
                        f"Accepted: {event}, {created} fights created, "
                        f"{skipped} skipped")
        from django.shortcuts import redirect
        return redirect("submission_detail", pk=submission.pk)


class FightEdit(StaffRequiredMixin, DetailView):
    model = Fight
    template_name = "ratings/staff_fight_edit.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["results"] = Fight.Result.choices
        return ctx

    def post(self, request, *args, **kw):
        from django.contrib import messages
        from django.shortcuts import redirect
        fight = self.get_object()
        reason = request.POST.get("reason", "").strip()
        if request.POST.get("void"):
            if fight.voided:
                messages.warning(request, "Fight is already voided.")
            else:
                void_fight(fight, actor=request.user, reason=reason)
                messages.success(request, f"Voided {fight}.")
        else:
            result = request.POST.get("result", "")
            if fight.voided:
                messages.warning(request, "Cannot correct a voided fight.")
            elif result == fight.result:
                messages.info(request, "No change.")
            elif result not in Fight.Result.values:
                messages.error(request, "Invalid result.")
            else:
                new = correct_fight_result(fight, result,
                                           actor=request.user, reason=reason)
                messages.success(request, f"Corrected; new bout #{new.pk}.")
        return redirect("event", pk=fight.event_id)


class FighterMerge(StaffRequiredMixin, TemplateView):
    template_name = "ratings/staff_fighter_merge.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        q = self.request.GET.get("q", "").strip()
        if q:
            exact = list(Fighter.objects.filter(
                name__iexact=q, merged_into__isnull=True))
            seen = {f.pk for f in exact}
            sugg = [f for f, _ in name_candidates(q) if f.pk not in seen]
            ctx["exact"], ctx["suggested"] = exact, sugg
        ctx["merges"] = AuditLog.objects.filter(kind=AuditLog.Kind.MERGE) \
            .select_related("actor")[:10]
        return ctx

    def post(self, request, *args, **kw):
        from django.contrib import messages
        from django.shortcuts import redirect
        primary = Fighter.objects.filter(
            pk=request.POST.get("primary"), merged_into__isnull=True).first()
        dup = Fighter.objects.filter(
            pk=request.POST.get("duplicate"),
            merged_into__isnull=True).first()
        if not (primary and dup) or primary.pk == dup.pk:
            messages.error(request, "Pick two different active fighters.")
            return redirect("fighter_merge")
        if request.POST.get("confirm"):
            try:
                merge_fighters(primary, dup, actor=request.user,
                               reason=request.POST.get("reason", ""))
            except ValueError as e:
                messages.error(request, str(e))
            else:
                messages.success(request,
                                 f"Merged {dup.name} into {primary.name}.")
        else:
            try:
                entry = merge_fighters(primary, dup, actor=request.user,
                                       reason=request.POST.get("reason", ""))
            except ValueError as e:
                messages.error(request, str(e))
                return redirect("fighter_merge")
            undo_merge(entry)
            msg = (f"Preview (nothing kept): {dup.name} -> {primary.name}, "
                   "confirm below to apply.")
            messages.info(request, msg)
        return redirect("fighter_merge")


class MergeUndo(StaffRequiredMixin, View):
    def post(self, request, pk):
        from django.contrib import messages
        from django.shortcuts import redirect
        entry = AuditLog.objects.filter(kind=AuditLog.Kind.MERGE,
                                        pk=pk).first()
        if not entry:
            messages.error(request, "No such merge entry.")
        else:
            try:
                dup = undo_merge(entry)
            except ValueError as e:
                messages.error(request, str(e))
            else:
                messages.success(request, f"Undid merge; {dup.name} restored.")
        return redirect("fighter_merge")
