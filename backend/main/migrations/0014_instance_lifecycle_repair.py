from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("main", "0013_mod_updates")]
    operations = [migrations.CreateModel(
        name="InstanceLifecycleRepair",
        fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("source", models.CharField(max_length=32)),
            ("action", models.CharField(max_length=32)),
            ("before", models.JSONField()),
            ("after", models.JSONField()),
            ("before_fingerprint", models.CharField(max_length=64)),
            ("after_fingerprint", models.CharField(max_length=64)),
            ("instance", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to="main.instances")),
        ],
    )]
