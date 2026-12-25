from django.db import migrations, models
from django.db.models import F


def backfill_result(apps, schema_editor):
    Fight = apps.get_model("ratings", "Fight")
    Fight.objects.filter(winner=F("fighter_a")).update(result="a")
    Fight.objects.filter(winner=F("fighter_b")).update(result="b")


class Migration(migrations.Migration):

    dependencies = [
        ("ratings", "0002_normalize_fight_order"),
    ]

    operations = [
        migrations.AddField(
            model_name="fight",
            name="result",
            field=models.CharField(choices=[("a", "Fighter A wins"),
                                            ("b", "Fighter B wins"),
                                            ("d", "Draw / double")],
                                   default="d", max_length=1),
        ),
        migrations.RunPython(backfill_result, migrations.RunPython.noop),
    ]
