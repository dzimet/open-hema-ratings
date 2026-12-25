from django.db import models


class Club(models.Model):
    name = models.CharField(max_length=200, unique=True)
    country = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return self.name


class Fighter(models.Model):
    name = models.CharField(max_length=200)
    club = models.ForeignKey(Club, null=True, blank=True,
                             on_delete=models.SET_NULL, related_name="fighters")
    country = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    merged_into = models.ForeignKey("self", null=True, blank=True,
                                    on_delete=models.SET_NULL,
                                    related_name="merge_sources")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def active(self):
        return self.merged_into_id is None


class FighterAlias(models.Model):
    fighter = models.ForeignKey(Fighter, on_delete=models.CASCADE,
                                related_name="aliases")
    value = models.CharField(max_length=200)
    source = models.CharField(max_length=50, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["fighter", "value"],
                                    name="uniq_alias_per_fighter"),
        ]
        verbose_name_plural = "fighter aliases"

    def __str__(self):
        return f"{self.value} -> {self.fighter}"


class RatingSet(models.Model):
    name = models.CharField(max_length=200, unique=True)
    weapon = models.CharField(max_length=100)
    section = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["weapon", "section"]

    def __str__(self):
        return self.name


class Event(models.Model):
    name = models.CharField(max_length=300)
    org = models.CharField(max_length=300, blank=True)
    location = models.CharField(max_length=300, blank=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-start_date"]

    def __str__(self):
        return f"{self.name} ({self.start_date})"


class Fight(models.Model):
    class Stage(models.TextChoices):
        POOL = "pool", "Pool"
        BRACKET = "bracket", "Bracket"
        OTHER = "other", "Other"

    class Result(models.TextChoices):
        A = "a", "Fighter A wins"
        B = "b", "Fighter B wins"
        DRAW = "d", "Draw / double"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="fights")
    rating_set = models.ForeignKey(RatingSet, on_delete=models.PROTECT,
                                   related_name="fights")
    fighter_a = models.ForeignKey(Fighter, on_delete=models.PROTECT,
                                  related_name="fights_as_a")
    fighter_b = models.ForeignKey(Fighter, on_delete=models.PROTECT,
                                  related_name="fights_as_b")
    winner = models.ForeignKey(Fighter, null=True, blank=True,
                               on_delete=models.PROTECT, related_name="wins")
    result = models.CharField(max_length=1, choices=Result.choices,
                              default=Result.DRAW)
    stage = models.CharField(max_length=10, choices=Stage.choices,
                             default=Stage.POOL)
    played_at = models.DateTimeField(null=True, blank=True)
    win_chance_a = models.FloatField(null=True, blank=True)
    voided = models.BooleanField(default=False)
    void_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "rating_set", "fighter_a", "fighter_b"],
                condition=models.Q(voided=False),
                name="uniq_active_bout_per_event_division",
            ),
            models.CheckConstraint(
                condition=~models.Q(fighter_a=models.F("fighter_b")),
                name="no_self_fight",
            ),
        ]

    def save(self, *args, **kwargs):
        if (self.fighter_a_id and self.fighter_b_id
                and self.fighter_a_id > self.fighter_b_id):
            self.fighter_a, self.fighter_b = self.fighter_b, self.fighter_a
        if self.result == self.Result.A:
            self.winner_id = self.fighter_a_id
        elif self.result == self.Result.B:
            self.winner_id = self.fighter_b_id
        else:
            self.winner_id = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.fighter_a} vs {self.fighter_b} @ {self.event}"

    @property
    def loser(self):
        if self.winner_id == self.fighter_a_id:
            return self.fighter_b
        if self.winner_id == self.fighter_b_id:
            return self.fighter_a
        return None


class Rating(models.Model):
    fighter = models.ForeignKey(Fighter, on_delete=models.CASCADE,
                                related_name="ratings")
    rating_set = models.ForeignKey(RatingSet, on_delete=models.CASCADE,
                                   related_name="ratings")
    score = models.FloatField()
    rd = models.FloatField()
    volatility = models.FloatField(default=0.06)
    last_event = models.ForeignKey(Event, null=True, blank=True,
                                   on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["fighter", "rating_set"],
                                    name="uniq_rating_per_set"),
        ]
        ordering = ["-score"]

    @property
    def weighted(self):
        return self.score - 2 * self.rd

    @property
    def confidence(self):
        if self.rd < 100:
            return "high"
        if self.rd < 200:
            return "medium"
        return "low"


class RatingHistory(models.Model):
    fighter = models.ForeignKey(Fighter, on_delete=models.CASCADE,
                                related_name="history")
    rating_set = models.ForeignKey(RatingSet, on_delete=models.CASCADE,
                                   related_name="history")
    event = models.ForeignKey(Event, on_delete=models.CASCADE,
                              related_name="history")
    score = models.FloatField()
    rd = models.FloatField()
    win_chance = models.FloatField(null=True, blank=True)
    ts = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["event__start_date", "id"]
        verbose_name_plural = "rating histories"


class Submission(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        VALID = "valid", "Valid"
        INVALID = "invalid", "Invalid"
        ACCEPTED = "accepted", "Accepted"

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey("auth.User", null=True, blank=True,
                                   on_delete=models.SET_NULL)
    event_name = models.CharField(max_length=300)
    event_date = models.DateField()
    location = models.CharField(max_length=300, blank=True)
    file = models.FileField(upload_to="submissions/")
    status = models.CharField(max_length=10, choices=Status.choices,
                              default=Status.PENDING)
    errors = models.JSONField(default=list, blank=True)
    rows = models.JSONField(default=list, blank=True)
    event = models.OneToOneField(Event, null=True, blank=True,
                                 on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.event_name} submission {self.pk} [{self.status}]"


class AuditLog(models.Model):
    class Kind(models.TextChoices):
        SUBMIT = "submit", "Submission created"
        ACCEPT = "accept", "Submission accepted"
        EDIT = "edit", "Fight corrected"
        VOID = "void", "Fight voided"
        MERGE = "merge", "Fighter merged"

    created = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey("auth.User", null=True, blank=True,
                              on_delete=models.SET_NULL)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    object_type = models.CharField(max_length=30)
    object_id = models.PositiveIntegerField()
    reason = models.TextField(blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]
        verbose_name_plural = "audit log"

    def __str__(self):
        return f"{self.kind} {self.object_type}#{self.object_id}"
