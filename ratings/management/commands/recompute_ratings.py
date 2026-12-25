from django.core.management.base import BaseCommand

from ratings.services import recompute


class Command(BaseCommand):
    help = "Full Glicko-2 recomputation from fight history"

    def handle(self, *args, **opts):
        n = recompute()
        self.stdout.write(f"recomputed {n} fighter/rating-set pairs")
