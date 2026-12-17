"""Inspect one instance without changing database or process state."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from main.instance_attention import inspect_instance
from main.models import Instances


class Command(BaseCommand):
    help = "Inspect one instance lifecycle; output contains no paths or environments."

    def add_arguments(self, parser):
        parser.add_argument("instance_id", type=int)

    def handle(self, *args, **options):
        with transaction.atomic():
            instance = Instances.objects.select_for_update().filter(pk=options["instance_id"]).first()
            if instance is None:
                raise CommandError("Instance not found.")
            result = inspect_instance(instance)
        result["dry_run"] = True
        self.stdout.write(json.dumps(result, sort_keys=True))
