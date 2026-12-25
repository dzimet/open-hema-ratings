from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ratings", "0003_add_fight_result"),
    ]

    operations = [
        migrations.AddField(
            model_name="fight",
            name="voided",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="fight",
            name="void_reason",
            field=models.CharField(blank=True, max_length=300),
        ),
        migrations.RemoveConstraint(
            model_name="fight",
            name="uniq_bout_per_event_division",
        ),
        migrations.AddConstraint(
            model_name="fight",
            constraint=models.UniqueConstraint(
                condition=models.Q(("voided", False)),
                fields=("event", "rating_set", "fighter_a", "fighter_b"),
                name="uniq_active_bout_per_event_division"),
        ),
        migrations.CreateModel(
            name="AuditLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True,
                                           primary_key=True, serialize=False,
                                           verbose_name="ID")),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("kind", models.CharField(choices=[
                    ("submit", "Submission created"),
                    ("accept", "Submission accepted"),
                    ("edit", "Fight corrected"),
                    ("void", "Fight voided"),
                    ("merge", "Fighter merged")], max_length=10)),
                ("object_type", models.CharField(max_length=30)),
                ("object_id", models.PositiveIntegerField()),
                ("reason", models.TextField(blank=True)),
                ("before", models.JSONField(blank=True, null=True)),
                ("after", models.JSONField(blank=True, null=True)),
                ("actor", models.ForeignKey(
                    blank=True, null=True, on_delete=models.SET_NULL,
                    to="auth.user")),
            ],
            options={
                "verbose_name_plural": "audit log",
                "ordering": ["-created"],
            },
        ),
    ]
