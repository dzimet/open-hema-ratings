from django.contrib import admin

from .models import (AuditLog, Club, Event, Fight, Fighter,
                     FighterAlias, Rating, RatingHistory,
                     RatingSet, Submission)


@admin.register(RatingSet)
class RatingSetAdmin(admin.ModelAdmin):
    list_display = ["name", "weapon", "section"]


class AliasInline(admin.TabularInline):
    model = FighterAlias
    extra = 0


@admin.register(Fighter)
class FighterAdmin(admin.ModelAdmin):
    search_fields = ["name", "aliases__value"]
    list_select_related = ["club"]
    list_filter = ["merged_into"]
    inlines = [AliasInline]


@admin.register(Club)
class ClubAdmin(admin.ModelAdmin):
    search_fields = ["name"]


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["name", "start_date", "location"]
    search_fields = ["name"]


@admin.register(Fight)
class FightAdmin(admin.ModelAdmin):
    list_display = ["event", "rating_set", "fighter_a", "fighter_b", "winner",
                    "result", "voided"]
    list_filter = ["rating_set", "stage", "voided"]
    search_fields = ["fighter_a__name", "fighter_b__name",
                     "event__name"]


@admin.register(Rating)
class RatingAdmin(admin.ModelAdmin):
    list_display = ["fighter", "rating_set", "score", "rd"]
    list_filter = ["rating_set"]


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ["event_name", "event_date", "status", "created_at"]


admin.site.register(RatingHistory)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ["created", "kind", "object_type", "object_id", "actor",
                    "reason"]
    list_filter = ["kind"]
    readonly_fields = ["created", "actor", "kind", "object_type",
                       "object_id", "reason", "before", "after"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
