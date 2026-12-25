from django.db import migrations


def normalize_order(apps, schema_editor):
    Fight = apps.get_model("ratings", "Fight")
    for f in list(Fight.objects.all()):
        if f.fighter_a_id > f.fighter_b_id:
            Fight.objects.filter(pk=f.pk).update(
                fighter_a_id=f.fighter_b_id, fighter_b_id=f.fighter_a_id)


class Migration(migrations.Migration):
    dependencies = [("ratings", "0001_initial")]
    operations = [migrations.RunPython(normalize_order, migrations.RunPython.noop)]
