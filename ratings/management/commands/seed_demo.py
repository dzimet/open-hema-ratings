import random

from django.core.management.base import BaseCommand

from ratings.models import Club, Event, Fight, Fighter, RatingSet
from ratings.services import recompute

SETS = [
    ("Longsword / Mixed", "Longsword", "Mixed"),
    ("Longsword / Women's", "Longsword", "Women's"),
    ("Rapier & Dagger / Mixed", "Rapier & Dagger", "Mixed"),
    ("Sabre / Mixed", "Sabre", "Mixed"),
]
CLUBS = ["Amsterdam Fencing Guild", "Bruges Schola", "Nordic Longsword",
         "Rhein Fechtschule", "Thames HEMA", "Vienna Fechtkunst",
         "Iberia Acero", "Krakow Stal"]
NAMES = ["Ada L.", "Bram V.", "Cato D.", "Dagna H.", "Ed S.", "Fenna B.",
         "Gert P.", "Hilde M.", "Ivo K.", "Joris T.", "Klara W.", "Lies A.",
         "Marek N.", "Nina F.", "Otto R.", "Pia G.", "Quint C.", "Rosa E.",
         "Sven O.", "Tessa J.", "Ulrich Z.", "Vera I.", "Wout Q.", "Xena Y.",
         "Yann U.", "Zofia X.", "Boris A.", "Carmen B.", "Dirk C.", "Elif D.",
         "Fausto E.", "Greta F.", "Hugo G.", "Ines H.", "Johan I.", "Katja J.",
         "Levi K.", "Marta L.", "Nils M.", "Olga N."]


class Command(BaseCommand):
    help = "Seed a synthetic demo season (idempotent-ish: wipe DB first)"

    def handle(self, *args, **opts):
        random.seed(42)
        for name, weapon, section in SETS:
            RatingSet.objects.get_or_create(name=name,
                                            defaults={"weapon": weapon,
                                                      "section": section})
        clubs = [Club.objects.get_or_create(name=c)[0] for c in CLUBS]
        fighters = []
        for i, nm in enumerate(NAMES):
            f, _ = Fighter.objects.get_or_create(
                name=nm, defaults={"club": clubs[i % len(clubs)],
                                   "country": "NL"})
            fighters.append((f, random.gauss(0, 120)))  # hidden true skill
        if Event.objects.filter(name__startswith="Demo Cup").exists():
            self.stdout.write("demo events already seeded; skipping")
        else:
            pool = [
                ("Demo Cup", 1), ("Northern Open", 2), ("Iron Gauntlet", 3),
                ("Spring Clash", 4), ("Bridge City Gala", 5),
                ("Autumn League", 6), ("Winter Masters", 7),
            ]
            for ename, month in pool:
                ev, _ = Event.objects.get_or_create(
                    name=f"{ename} {month}",
                    start_date=f"2026-{month:02d}-15",
                    defaults={"org": "Demo Org", "location": "Demo City"})
                for rs in RatingSet.objects.all():
                    contested = random.sample(
                        fighters, k=random.randint(8, 16))
                    for i in range(len(contested)):
                        for j in range(i + 1, len(contested)):
                            if random.random() > 0.35:
                                continue
                            (fa, sa), (fb, sb) = contested[i], contested[j]
                            p_a = 1 / (1 + 10 ** (-(sa - sb) / 200))
                            winner = fa if random.random() < p_a else fb
                            result = ("a" if winner.pk == min(fa.pk, fb.pk)
                                      else "b")
                            Fight.objects.get_or_create(
                                event=ev, rating_set=rs,
                                fighter_a=fa, fighter_b=fb,
                                defaults={"result": result})
        n = recompute()
        self.stdout.write(f"seeded; recomputed {n} pairs")
