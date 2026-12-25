import csv
import io

from django.db import transaction

from .glicko2 import DEFAULT_VOL, Player, expected, rate
from .identity import similarity
from .models import (AuditLog, Event, Fight, Fighter, FighterAlias, Club,
                     Rating, RatingHistory, RatingSet, Submission)

INITIAL_R, INITIAL_RD = 1500.0, 350.0
RD_DAILY_DECAY = 0.0  # variance added per inactive day; 0 = Glicko-2 only

CSV_COLUMNS = {"division", "fighter_a", "club_a", "fighter_b", "club_b",
               "winner", "stage"}
REQUIRED_COLUMNS = {"division", "fighter_a", "fighter_b", "winner"}


def parse_submission_csv(text):
    reader = csv.DictReader(io.StringIO(text))
    header = set(reader.fieldnames or [])
    if not REQUIRED_COLUMNS <= header:
        missing = ", ".join(sorted(REQUIRED_COLUMNS - header))
        return None, [f"missing required columns: {missing}"]
    rows, errors = [], []
    seen = set()
    for i, row in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in row.items() if k}
        err = f"row {i}"
        if not row["fighter_a"] or not row["fighter_b"]:
            errors.append(f"{err}: missing fighter name")
            continue
        if row["fighter_a"] == row["fighter_b"]:
            errors.append(f"{err}: fighter cannot fight themselves")
            continue
        if row["winner"] not in ("a", "b", "d"):
            errors.append(f"{err}: winner must be 'a', 'b' or 'd' (draw/double)")
            continue
        key = tuple(sorted([row["fighter_a"], row["fighter_b"]])
                    ) + (row["division"],)
        if key in seen:
            errors.append(f"{err}: duplicate bout {row['fighter_a']} vs "
                          f"{row['fighter_b']} in {row['division']}")
            continue
        seen.add(key)
        rows.append(row)
    return rows, errors


def validate_submission(submission, text):
    rows, errors = parse_submission_csv(text)
    if rows is None:
        submission.rows, submission.errors = [], errors
        submission.status = Submission.Status.INVALID
        submission.save()
        return submission
    known_sets = {rs.name: rs.pk for rs in RatingSet.objects.all()}
    event = Event.objects.filter(name=submission.event_name,
                                 start_date=submission.event_date).first()
    recorded = set()
    if event:
        recorded = {(frozenset([f.fighter_a_id, f.fighter_b_id]),
                     f.rating_set_id)
                    for f in event.fights.filter(voided=False).only(
                        "fighter_a_id", "fighter_b_id", "rating_set_id")}
    for i, row in enumerate(rows, start=2):
        if row["division"] not in known_sets:
            errors.append(f"row {i}: unknown division '{row['division']}'")
        if recorded:
            a = Fighter.objects.filter(name__iexact=row["fighter_a"]).first()
            b = Fighter.objects.filter(name__iexact=row["fighter_b"]).first()
            if (a and b
                    and (frozenset([a.pk, b.pk]),
                         known_sets.get(row["division"])) in recorded):
                errors.append(f"row {i}: bout already recorded for this event")
    submission.rows = rows
    submission.errors = errors
    submission.status = (Submission.Status.INVALID if errors
                         else Submission.Status.VALID)
    submission.save()
    return submission


def audit(kind, obj, actor=None, reason="", before=None, after=None):
    return AuditLog.objects.create(
        kind=kind, object_type=obj.__class__.__name__.lower(),
        object_id=obj.pk, reason=reason, before=before, after=after,
        actor=actor if getattr(actor, "pk", None) else None)


@transaction.atomic
def accept_submission(submission, actor=None):
    if submission.status != Submission.Status.VALID:
        raise ValueError("submission is not valid")
    divisions = {row["division"] for row in submission.rows}
    known = RatingSet.objects.filter(name__in=divisions)
    missing = divisions - {rs.name for rs in known}
    if missing:
        raise ValueError("unknown division(s): " + ", ".join(sorted(missing)))
    sets = {rs.name: rs for rs in known}
    event, _ = Event.objects.update_or_create(
        name=submission.event_name, start_date=submission.event_date,
        defaults={"location": submission.location},
    )
    created = skipped = 0
    for row in submission.rows:
        rating_set = sets[row["division"]]
        fa = _get_or_create_fighter(row["fighter_a"], row.get("club_a", ""))
        fb = _get_or_create_fighter(row["fighter_b"], row.get("club_b", ""))
        winner = fa if row["winner"] == "a" else (
            fb if row["winner"] == "b" else None)
        fa, fb = sorted((fa, fb), key=lambda f: f.pk)
        result = ("d" if winner is None
                  else "a" if winner.pk == fa.pk else "b")
        stage = row.get("stage") or Fight.Stage.POOL
        if stage not in Fight.Stage.values:
            stage = Fight.Stage.OTHER
        _, made = Fight.objects.get_or_create(
            event=event, rating_set=rating_set, fighter_a=fa, fighter_b=fb,
            defaults={"winner": winner, "result": result, "stage": stage,
                      "played_at": None},
        )
        if made:
            created += 1
        else:
            skipped += 1
    submission.status = Submission.Status.ACCEPTED
    submission.event = event
    submission.save()
    recompute()
    audit(AuditLog.Kind.ACCEPT, submission, actor,
          after={"event": event.pk, "created": created, "skipped": skipped})
    return event, created, skipped


@transaction.atomic
def void_fight(fight, actor=None, reason=""):
    if fight.voided:
        raise ValueError("fight is already voided")
    before = _fight_dict(fight)
    fight.voided = True
    fight.void_reason = reason
    fight.save()
    recompute()
    audit(AuditLog.Kind.VOID, fight, actor, reason, before=before)
    return fight


@transaction.atomic
def correct_fight_result(fight, result, actor=None, reason=""):
    """Append-only correction: void the old bout, record the corrected one."""
    if fight.voided:
        raise ValueError("cannot correct a voided fight")
    if result not in Fight.Result.values:
        raise ValueError("invalid result")
    before = _fight_dict(fight)
    fight.voided = True
    fight.void_reason = reason or "corrected"
    fight.save()
    new = Fight.objects.create(
        event=fight.event, rating_set=fight.rating_set,
        fighter_a_id=fight.fighter_a_id, fighter_b_id=fight.fighter_b_id,
        stage=fight.stage, result=result)
    recompute()
    audit(AuditLog.Kind.EDIT, new, actor, reason, before=before,
          after=_fight_dict(new))
    return new


def _fight_dict(fight):
    return {"id": fight.pk, "event": fight.event_id,
            "rating_set": fight.rating_set_id,
            "fighter_a": fight.fighter_a_id, "fighter_b": fight.fighter_b_id,
            "result": fight.result, "voided": fight.voided}


def _score_for(fight, fighter_id):
    if fight.winner_id == fighter_id:
        return 1.0
    return 0.5 if fight.result == Fight.Result.DRAW else 0.0


def resolve_fighter(name):
    """Exact name, then alias lookup; returns None if unknown."""
    fighter = Fighter.objects.filter(name__iexact=name,
                                     merged_into__isnull=True).first()
    if fighter:
        return fighter
    alias = (FighterAlias.objects
             .filter(value__iexact=name, fighter__merged_into__isnull=True)
             .select_related("fighter").first())
    return alias.fighter if alias else None


def name_candidates(name, limit=5, min_score=0.45):
    """Fuzzy suggestions of existing fighters for a free-text name."""
    scored = []
    for f in Fighter.objects.filter(merged_into__isnull=True):
        sc = similarity(name, f.name)
        if sc >= min_score:
            scored.append((sc, f))
    scored.sort(key=lambda x: -x[0])
    return [(f, round(sc, 3)) for sc, f in scored[:limit]]


def _get_or_create_fighter(name, club_name):
    fighter = resolve_fighter(name)
    club = None
    if club_name:
        club, _ = Club.objects.get_or_create(name__iexact=club_name,
                                             defaults={"name": club_name})
    if fighter is None:
        fighter = Fighter.objects.create(name=name, club=club)
    elif club and not fighter.club:
        fighter.club = club
        fighter.save()
    return fighter


def recompute():
    """Full recomputation from scratch — idempotent and cheap at this scale.

    Ratings are updated once per event (batch), frozen within an event.
    """
    state = {
        (r.fighter_id, r.rating_set_id): (INITIAL_R, INITIAL_RD, r.volatility)
        for r in Rating.objects.all()
    }
    RatingHistory.objects.all().delete()
    Fight.objects.update(win_chance_a=None)

    from django.db.models import Prefetch
    events = (Event.objects.order_by("start_date", "id")
              .prefetch_related(Prefetch(
                  "fights", queryset=Fight.objects.filter(voided=False))))
    touched = set()
    for event in events:
        by_set = {}
        for f in event.fights.all():
            by_set.setdefault(f.rating_set_id, []).append(f)
        for set_id, fights in by_set.items():
            fighters = set()
            for f in fights:
                fighters.add(f.fighter_a_id)
                fighters.add(f.fighter_b_id)
            pre = {fid: Player(*state.get((fid, set_id),
                                          (INITIAL_R, INITIAL_RD))[:2])
                   for fid in fighters}
            for f in fights:
                f.win_chance_a = expected(pre[f.fighter_a_id].r,
                                          pre[f.fighter_b_id].r,
                                          pre[f.fighter_b_id].rd)
            Fight.objects.bulk_update(fights, ["win_chance_a"])
            post = {}
            for fid, p in pre.items():
                results = []
                for f in fights:
                    if f.fighter_a_id == fid:
                        opp, s = f.fighter_b_id, _score_for(f, fid)
                    elif f.fighter_b_id == fid:
                        opp, s = f.fighter_a_id, _score_for(f, fid)
                    else:
                        continue
                    results.append((pre[opp], s))
                vol = state.get((fid, set_id), (0, 0, DEFAULT_VOL))[2]
                nr, nrd = rate(p, results, vol)
                post[fid] = (nr, nrd)
                state[(fid, set_id)] = (nr, nrd, vol)
                touched.add((fid, set_id))
            for fid, (nr, nrd) in post.items():
                Rating.objects.update_or_create(
                    fighter_id=fid, rating_set_id=set_id,
                    defaults={"score": nr, "rd": nrd, "last_event": event},
                )
                RatingHistory.objects.create(
                    fighter_id=fid, rating_set_id=set_id, event=event,
                    score=nr, rd=nrd,
                )
    stale = Rating.objects.all()
    for fid, set_id in touched:
        stale = stale.exclude(fighter_id=fid, rating_set_id=set_id)
    stale.delete()
    return len(touched)


@transaction.atomic
def merge_fighters(primary, duplicate, actor=None, reason=""):
    """Rewire all bouts/history from `duplicate` into `primary`, tombstone
    the duplicate, alias its name, and record an undoable audit entry."""
    from django.forms.models import model_to_dict
    if primary.pk == duplicate.pk:
        raise ValueError("cannot merge a fighter into themselves")
    if primary.merged_into_id:
        raise ValueError("target is itself a merged duplicate")
    if duplicate.merged_into_id:
        raise ValueError("duplicate is already merged into "
                         f"{duplicate.merged_into}")
    moved, collided = [], []
    for f in Fight.objects.filter(fighter_a=duplicate):
        if _collides(f, fighter_a=primary):
            collided.append(_fight_dict(f))
            f.voided = True
            f.void_reason = f"merge: duplicate of bout by {primary}"
            f.fighter_a = primary
            f.save()
        else:
            moved.append(_fight_dict(f))
            f.fighter_a = primary
            f.save()
    for f in Fight.objects.filter(fighter_b=duplicate):
        if _collides(f, fighter_b=primary):
            collided.append(_fight_dict(f))
            f.voided = True
            f.void_reason = f"merge: duplicate of bout by {primary}"
            f.fighter_b = primary
            f.save()
        else:
            moved.append(_fight_dict(f))
            f.fighter_b = primary
            f.save()
    Fight.objects.filter(winner=duplicate).update(winner=primary)
    hist_ids = list(RatingHistory.objects.filter(fighter=duplicate)
                    .values_list("pk", flat=True))
    RatingHistory.objects.filter(fighter=duplicate).update(fighter=primary)
    rating_ids = list(Rating.objects.filter(fighter=duplicate)
                      .values_list("pk", flat=True))
    Rating.objects.filter(fighter=duplicate).delete()
    alias = None
    if duplicate.name.lower() != primary.name.lower():
        alias = FighterAlias.objects.create(
            fighter=primary, value=duplicate.name, source="merge")
        FighterAlias.objects.filter(fighter=duplicate).update(fighter=primary)
    duplicate.merged_into = primary
    duplicate.save()
    recompute()
    entry = audit(
        AuditLog.Kind.MERGE, primary, actor, reason,
        after={"merged": duplicate.pk,
               "snapshot": {"moved": moved, "collided": collided,
                            "hist_ids": hist_ids, "rating_ids": rating_ids,
                            "alias_id": alias.pk if alias else None,
                            "primary_dict": model_to_dict(primary, fields=[
                                "name", "club", "country"]),
                            "dup_dict": model_to_dict(duplicate, fields=[
                                "name", "club", "country"])}})
    return entry


def _collides(fight, fighter_a=None, fighter_b=None):
    """True if moving this fight would violate the active-bout constraint."""
    a = fighter_a or fight.fighter_a
    b = fighter_b or fight.fighter_b
    lo, hi = sorted([a.pk, b.pk])
    return (Fight.objects
            .filter(event_id=fight.event_id, rating_set_id=fight.rating_set_id,
                    fighter_a_id=lo, fighter_b_id=hi, voided=False)
            .exclude(pk=fight.pk).exists())


@transaction.atomic
def undo_merge(entry):
    """Revert a merge audit entry (kind='merge')."""
    snap = entry.after.get("snapshot") if entry.after else None
    if not snap or entry.kind != AuditLog.Kind.MERGE:
        raise ValueError("not a merge entry")
    dup_id = entry.after["merged"]
    primary_id = entry.object_id
    dup = Fighter.objects.get(pk=dup_id)
    for d in reversed(snap["collided"]):
        f = Fight.objects.get(pk=d["id"])
        f.voided = d["voided"]
        f.void_reason = ""
        f.fighter_a_id, f.fighter_b_id = d["fighter_a"], d["fighter_b"]
        f.save()
    for d in snap["moved"]:
        f = Fight.objects.get(pk=d["id"])
        if f.fighter_a_id == primary_id:
            f.fighter_a_id = d["fighter_a"]
        if f.fighter_b_id == primary_id:
            f.fighter_b_id = d["fighter_b"]
        f.save()
    RatingHistory.objects.filter(
        pk__in=snap["hist_ids"]).update(fighter_id=dup_id)
    if snap["alias_id"]:
        FighterAlias.objects.filter(pk=snap["alias_id"]).delete()
    dup.merged_into = None
    dup.save()
    entry.delete()
    recompute()
    return dup
