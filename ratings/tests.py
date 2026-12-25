import datetime

from django.contrib.auth.models import User
from django.test import TestCase

from .glicko2 import rate
from .identity import normalize, similarity
from .models import (AuditLog, Event, Fight, Fighter, FighterAlias,
                     Rating, RatingSet, Submission)
from .services import parse_submission_csv, recompute, validate_submission


class Glicko2GoldenTests(TestCase):
    """Glickman 2001, Example #2 worked example."""

    def test_paper_example(self):
        from .glicko2 import Player
        opps = [(Player(1400, 30), 1.0),
                (Player(1550, 100), 0.0),
                (Player(1700, 300), 0.0)]
        r, rd = rate(Player(1500, 200), opps, vol=0.06)
        self.assertAlmostEqual(r, 1464.06, delta=0.5)
        self.assertAlmostEqual(rd, 151.52, delta=0.5)

    def test_beating_stronger_moves_more(self):
        from .glicko2 import Player
        base = Player(1500, 200)
        weak = Player(1300, 50)
        strong = Player(1700, 50)
        r_weak, _ = rate(base, [(weak, 1.0)])
        r_strong, _ = rate(base, [(strong, 1.0)])
        self.assertGreater(r_strong - 1500, r_weak - 1500)

    def test_no_results_unchanged(self):
        from .glicko2 import Player
        p = Player(1500, 200)
        self.assertEqual(rate(p, []), (1500.0, 200.0))

    def test_rd_never_explodes_on_lopsided_field(self):
        """Illinois bracketing edge case: many saturated fights must not
        blow up RD (regression: seed data used to reach rd=466)."""
        from .glicko2 import Player
        r, rd = 1500.0, 350.0
        opps = [(Player(1500 + 200 * (i - 2), 60),
                 1.0 if i in (1, 3) else 0.0)
                for i in range(6)]
        for _ in range(12):
            r, rd = rate(Player(r, rd), opps)
        self.assertLess(rd, 350.1)
        self.assertTrue(500 < r < 2500)


class ValidatorTests(TestCase):
    def setUp(self):
        RatingSet.objects.create(name="Longsword / Mixed",
                                 weapon="Longsword", section="Mixed")

    def test_good_csv(self):
        rows, errors = parse_submission_csv(
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "Longsword / Mixed,Ann,X,Bea,Y,a\n"
            "Longsword / Mixed,Bea,Y,Ann,X,b\n")
        self.assertEqual(len(rows), 1)  # dup bout flagged and dropped
        self.assertIn("duplicate bout", errors[0])

    def test_bad_winner_and_self_fight(self):
        rows, errors = parse_submission_csv(
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "Longsword / Mixed,Ann,X,Ann,X,a\n"
            "Longsword / Mixed,Ann,X,Cid,Z,maybe\n")
        self.assertEqual(len(rows), 0)
        self.assertEqual(len(errors), 2)

    def test_missing_columns(self):
        rows, errors = parse_submission_csv("a,b\n1,2\n")
        self.assertIsNone(rows)
        self.assertIn("missing required columns", errors[0])


class RecomputeTests(TestCase):
    def setUp(self):
        self.rs = RatingSet.objects.create(name="LS", weapon="L", section="M")
        self.f1 = Fighter.objects.create(name="One")
        self.f2 = Fighter.objects.create(name="Two")
        self.ev = Event.objects.create(name="E1", start_date="2026-01-01")
        Fight.objects.create(event=self.ev, rating_set=self.rs,
                             fighter_a=self.f1, fighter_b=self.f2,
                             result="a")

    def test_winner_gains_loser_drops(self):
        recompute()
        r1 = Rating.objects.get(fighter=self.f1, rating_set=self.rs)
        r2 = Rating.objects.get(fighter=self.f2, rating_set=self.rs)
        self.assertGreater(r1.weighted, r2.weighted)
        self.assertLess(r1.rd, 350)
        fight = Fight.objects.get()
        self.assertTrue(0 < fight.win_chance_a < 1)

    def test_recompute_is_idempotent(self):
        recompute()
        a = [(r.fighter_id, round(r.score, 6), round(r.rd, 6))
             for r in Rating.objects.order_by("fighter_id")]
        recompute()
        b = [(r.fighter_id, round(r.score, 6), round(r.rd, 6))
             for r in Rating.objects.order_by("fighter_id")]
        self.assertEqual(a, b)


class FightOrderTests(TestCase):
    def setUp(self):
        self.rs = RatingSet.objects.create(name="LS", weapon="L", section="M")
        self.f1 = Fighter.objects.create(name="One")   # pk lower
        self.f2 = Fighter.objects.create(name="Two")
        self.ev = Event.objects.create(name="E1", start_date="2026-01-01")

    def test_save_normalizes_order(self):
        f = Fight.objects.create(event=self.ev, rating_set=self.rs,
                                 fighter_a=self.f2, fighter_b=self.f1,
                                 result="b")
        f.refresh_from_db()
        self.assertLess(f.fighter_a_id, f.fighter_b_id)
        self.assertEqual(f.winner_id, self.f2.pk)

    def test_reverse_submission_is_skipped_not_duplicated(self):
        Fight.objects.create(event=self.ev, rating_set=self.rs,
                             fighter_a=self.f1, fighter_b=self.f2,
                             result="a")
        sub = Submission.objects.create(
            event_name="E1", event_date=datetime.date(2026, 1, 1))
        text = ("division,fighter_a,club_a,fighter_b,club_b,winner\n"
                "LS,Two,,One,,b\n")
        validate_submission(sub, text)
        self.assertEqual(sub.status, "invalid")
        self.assertIn("already recorded", sub.errors[0])

    def test_accept_after_new_fight_is_skipped(self):
        from .services import accept_submission
        sub = Submission.objects.create(
            event_name="E2", event_date=datetime.date(2026, 2, 1))
        validate_submission(sub,
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "LS,One,,Two,,a\n")
        self.assertEqual(sub.status, "valid")
        accept_submission(sub)
        self.assertEqual(Fight.objects.filter(
            event__name="E2", rating_set=self.rs).count(), 1)

    def test_accept_raises_on_unknown_division_after_validation(self):
        from .services import accept_submission
        sub = Submission.objects.create(
            event_name="E3", event_date=datetime.date(2026, 3, 1))
        validate_submission(sub,
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "LS,Axx,,Byx,,a\n")
        self.assertEqual(sub.status, "valid")
        self.rs.delete()
        with self.assertRaises(ValueError):
            accept_submission(sub)


class PermissionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("norm", password="pw")

    def test_staff_pages_redirect_anon_and_plain_users(self):
        r = self.client.get("/submissions/")
        self.assertIn(r.status_code, (302, 403), "/submissions/ anon")
        self.client.login(username="norm", password="pw")
        r = self.client.get("/submissions/")
        self.assertIn(r.status_code, (302, 403), "/submissions/ plain user")

    def test_submit_requires_login(self):
        self.assertEqual(self.client.get("/submit/").status_code, 302)


class SubmissionFlowTests(TestCase):
    def setUp(self):
        self.rs = RatingSet.objects.create(name="LS", weapon="L", section="M")
        self.staff = User.objects.create_user("boss", password="pw",
                                              is_staff=True)
        self.client.login(username="boss", password="pw")

    def _submission(self, csv_text):
        from django.core.files.uploadedfile import SimpleUploadedFile
        sub = Submission.objects.create(
            event_name="Cup", event_date=datetime.date(2026, 3, 1),
            file=SimpleUploadedFile("r.csv", csv_text.encode()))
        return validate_submission(sub, csv_text)

    def test_accept_creates_event_and_ratings(self):
        sub = self._submission(
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "LS,Ann,A,Bea,B,a\n")
        self.assertEqual(sub.status, "valid")
        from .services import accept_submission
        event, created, skipped = accept_submission(sub)
        self.assertEqual(created, 1)
        self.assertEqual(Fight.objects.filter(event=event).count(), 1)
        self.assertEqual(Rating.objects.count(), 2)

    def test_invalid_rejected(self):
        sub = self._submission(
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "Nope,Ann,A,Bea,B,a\n")
        self.assertEqual(sub.status, "invalid")


class DrawTests(TestCase):
    def setUp(self):
        self.rs = RatingSet.objects.create(name="LS", weapon="L", section="M")
        self.staff = User.objects.create_user("boss", password="pw",
                                              is_staff=True)

    def _accept(self, winner_letter):
        sub = Submission.objects.create(
            event_name="Cup", event_date=datetime.date(2026, 3, 1))
        text = ("division,fighter_a,club_a,fighter_b,club_b,winner\n"
                f"LS,Ann,A,Bea,B,{winner_letter}\n")
        validate_submission(sub, text)
        from .services import accept_submission
        return accept_submission(sub)

    def test_validator_accepts_d_rejects_x(self):
        rows, errors = parse_submission_csv(
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "LS,Ann,A,Bea,B,d\n")
        self.assertEqual(errors, [])
        rows, errors = parse_submission_csv(
            "division,fighter_a,club_a,fighter_b,club_b,winner\n"
            "LS,Ann,A,Bea,B,x\n")
        self.assertIn("draw", errors[0])

    def test_draw_flow(self):
        event, created, _ = self._accept("d")
        fight = Fight.objects.get(event=event)
        self.assertEqual(fight.result, "d")
        self.assertIsNone(fight.winner)
        self.assertAlmostEqual(fight.win_chance_a, 0.5, places=2)
        r_ann = Rating.objects.get(fighter__name="Ann", rating_set=self.rs)
        r_bea = Rating.objects.get(fighter__name="Bea", rating_set=self.rs)
        self.assertAlmostEqual(r_ann.score, r_bea.score, places=6)

    def test_save_syncs_winner_from_result(self):
        ev = Event.objects.create(name="E", start_date="2026-01-01")
        first = Fighter.objects.create(name="Hi")   # lower pk
        second = Fighter.objects.create(name="Lo")  # higher pk
        f = Fight.objects.create(event=ev, rating_set=self.rs,
                                 fighter_a=second, fighter_b=first,
                                 result="a")
        f.refresh_from_db()
        self.assertEqual(f.fighter_a_id, first.pk)
        self.assertEqual(f.winner_id, first.pk)  # "a" = normalized A
        f.result = "d"
        f.save()
        f.refresh_from_db()
        self.assertIsNone(f.winner)


class AuditTests(TestCase):
    def setUp(self):
        self.rs = RatingSet.objects.create(name="LS", weapon="L", section="M")
        self.f1 = Fighter.objects.create(name="One")
        self.f2 = Fighter.objects.create(name="Two")
        self.ev = Event.objects.create(name="E1", start_date="2026-01-01")
        self.fight = Fight.objects.create(
            event=self.ev, rating_set=self.rs, fighter_a=self.f1,
            fighter_b=self.f2, result="a")
        self.staff = User.objects.create_user("boss", password="pw",
                                              is_staff=True)

    def test_void_excludes_fight_from_ratings(self):
        recompute()
        r1 = Rating.objects.get(fighter=self.f1)
        self.assertGreater(r1.score, 1500)
        from .services import void_fight
        void_fight(self.fight, actor=self.staff, reason="not played")
        self.assertFalse(
            Rating.objects.filter(fighter__in=[self.f1, self.f2]).exists())
        entry = AuditLog.objects.get(kind="void")
        self.assertEqual(entry.actor, self.staff)
        self.assertEqual(entry.before["result"], "a")

    def test_correction_appends_and_voids(self):
        from .services import correct_fight_result
        new = correct_fight_result(self.fight, "b", actor=self.staff,
                                   reason="wrong winner")
        self.fight.refresh_from_db()
        self.assertTrue(self.fight.voided)
        self.assertFalse(new.voided)
        self.assertEqual(new.result, "b")
        self.assertEqual(AuditLog.objects.filter(kind="edit").count(), 1)
        # both bouts may coexist: partial unique constraint only on active
        self.assertEqual(Fight.objects.filter(voided=False).count(), 1)

    def test_edit_page_permissions(self):
        url = f"/staff/fights/{self.fight.pk}/edit/"
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.login(username="boss", password="pw")
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_view_edit_via_post(self):
        self.client.login(username="boss", password="pw")
        self.client.post(f"/staff/fights/{self.fight.pk}/edit/",
                         {"void": "1", "reason": "test"})
        self.fight.refresh_from_db()
        self.assertTrue(self.fight.voided)


class ViewSmokeTests(TestCase):
    def setUp(self):
        rs = RatingSet.objects.create(name="LS", weapon="L", section="M")
        f1 = Fighter.objects.create(name="One")
        f2 = Fighter.objects.create(name="Two")
        ev = Event.objects.create(name="E1", start_date="2026-01-01")
        Fight.objects.create(event=ev, rating_set=rs, fighter_a=f1,
                             fighter_b=f2, result="a")
        recompute()
        self.f1, self.ev, self.rs = f1, ev, rs

    def test_pages_ok(self):
        for url in ["/", f"/ratings/{self.rs.pk}/", f"/fighter/{self.f1.pk}/",
                    f"/event/{self.ev.pk}/", "/events/", "/fighters/",
                    "/clubs/", "/about/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


class IdentityTests(TestCase):
    def test_normalize(self):
        self.assertEqual(normalize("von der Heyden, Jan-Luc"), "heyden jan luc")
        self.assertEqual(normalize("José García"), "jose garcia")

    def test_similarity_ranking(self):
        close = similarity("Jan Kowalski", "Jan Kowalsky")
        far = similarity("Jan Kowalski", "Maria Silva")
        rev = similarity("Kowalski Jan", "Jan Kowalski")
        self.assertGreater(close, 0.5)
        self.assertGreater(rev, close)
        self.assertLess(far, 0.2)


class MergeTests(TestCase):
    def setUp(self):
        self.rs = RatingSet.objects.create(name="LS", weapon="L", section="M")
        self.a = Fighter.objects.create(name="Ann Smith")
        self.b = Fighter.objects.create(name="Beatrice")
        self.dup = Fighter.objects.create(name="Anne Smith")
        self.ev = Event.objects.create(name="E1", start_date="2026-01-01")
        Fight.objects.create(event=self.ev, rating_set=self.rs,
                             fighter_a=self.a, fighter_b=self.b, result="a")
        Fight.objects.create(event=self.ev, rating_set=self.rs,
                             fighter_a=self.dup, fighter_b=self.b,
                             result="b")

    def _merge(self):
        from .services import merge_fighters
        return merge_fighters(self.a, self.dup, reason="same person")

    def test_accept_resolves_alias(self):
        FighterAlias.objects.create(fighter=self.a, value="Ann J. Smith")
        sub = Submission.objects.create(
            event_name="E2", event_date=datetime.date(2026, 2, 1))
        text = ("division,fighter_a,club_a,fighter_b,club_b,winner\n"
                "LS,Ann J. Smith,,Beatrice,,a\n")
        validate_submission(sub, text)
        from .services import accept_submission
        event, created, _ = accept_submission(sub)
        self.assertEqual(Fight.objects.filter(event=event).count(), 1)
        fight = Fight.objects.get(event=event)
        self.assertEqual({fight.fighter_a_id, fight.fighter_b_id},
                         {self.a.pk, self.b.pk})

    def test_merge_rewires_and_undoes(self):
        before = self.ev.fights.count()
        self._merge()
        self.dup.refresh_from_db()
        self.assertIsNotNone(self.dup.merged_into)
        self.assertEqual(Fight.objects.filter(event=self.ev,
                                              voided=False).count(), 1)
        self.assertTrue(
            Fight.objects.filter(winner__isnull=False).count() >= 1)
        self.assertTrue(
            self.a.history.exists() or Rating.objects.filter(
                fighter=self.a).exists())
        self.assertTrue(FighterAlias.objects.filter(
            fighter=self.a, value="Anne Smith").exists())
        entry = AuditLog.objects.get(kind="merge")
        from .services import undo_merge
        undo_merge(entry)
        self.dup.refresh_from_db()
        self.assertIsNone(self.dup.merged_into)
        self.assertEqual(self.ev.fights.count(), before)
        self.assertEqual(self.ev.fights.filter(voided=False).count(), before)

    def test_collision_voided(self):
        # dup also fought b in a DIFFERENT event vs b? same bout collides:
        ev2 = Event.objects.create(name="E2", start_date="2026-02-01")
        Fight.objects.create(event=ev2, rating_set=self.rs,
                             fighter_a=self.a, fighter_b=self.b, result="a")
        Fight.objects.create(event=ev2, rating_set=self.rs,
                             fighter_a=self.dup, fighter_b=self.b,
                             result="b")
        self._merge()
        self.assertEqual(Fight.objects.filter(event=ev2,
                                              voided=False).count(), 1)
        self.assertEqual(Fight.objects.filter(event=ev2,
                                              voided=True).count(), 1)

    def test_merged_hidden_and_redirects(self):
        self._merge()
        resp = self.client.get(f"/fighter/{self.dup.pk}/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"/fighter/{self.a.pk}/", resp.url)
        page = self.client.get("/fighters/")
        self.assertNotContains(page, "Anne Smith")
