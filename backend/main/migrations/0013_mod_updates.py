from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [('main', '0012_preparedpreset')]
    operations = [
        migrations.CreateModel(name='ModUpdate', fields=[
            ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
            ('scope', models.CharField(max_length=8)),
            ('status', models.CharField(max_length=16, default='queued')),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('finished_at', models.DateTimeField(null=True, blank=True)),
            ('claimed_at', models.DateTimeField(null=True, blank=True)),
            ('mods_directory', models.CharField(max_length=2048)),
            ('root_device', models.BigIntegerField(null=True)),
            ('root_inode', models.BigIntegerField(null=True)),
            ('attention_reason', models.CharField(max_length=64, blank=True, default='')),
            ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to='main.profile')),
        ]),
        migrations.CreateModel(name='ModUpdateItem', fields=[
            ('id', models.BigAutoField(primary_key=True, serialize=False)),
            ('mod_id', models.CharField(max_length=255)),
            ('status', models.CharField(max_length=16, default='pending')),
            ('reason', models.CharField(max_length=128, blank=True, default='')),
            ('job', models.ForeignKey(related_name='items', on_delete=django.db.models.deletion.CASCADE, to='main.modupdate')),
        ]),
    ]
