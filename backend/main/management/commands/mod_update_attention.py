"""Inspect unfinished global updates without exposing host paths."""
import json
from django.core.management.base import BaseCommand
from main.models import ModUpdate


class Command(BaseCommand):
    help = 'List unfinished mod updates and item states for offline review.'

    def handle(self, *args, **options):
        for job in ModUpdate.objects.filter(finished_at__isnull=True).order_by('created_at'):
            self.stdout.write(json.dumps({'id': str(job.pk), 'status': job.status, 'reason': job.attention_reason,
                'items': list(job.items.order_by('id').values('id', 'mod_id', 'status', 'reason'))}))
