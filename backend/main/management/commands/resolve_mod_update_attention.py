"""Retire one update fence after explicit offline operator verification."""
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.utils import timezone
from main.instance_lifecycle import lifecycle_transaction
from main.models import ModUpdate
from main.mod_updates import prune_history


class Command(BaseCommand):
    help = 'Inspect or retire an unfinished mod update after offline verification.'

    def add_arguments(self, parser):
        parser.add_argument('job_id')
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--confirm-quiescent', action='store_true')
        parser.add_argument('--confirm-filesystem-safe', action='store_true')

    def handle(self, *args, **options):
        if options['apply'] and not (options['confirm_quiescent'] and options['confirm_filesystem_safe']):
            raise CommandError('Verify workers and SteamCMD are stopped and the mod filesystem is safe; provide both confirmations.')
        with lifecycle_transaction():
            try:
                job = ModUpdate.objects.select_for_update().filter(pk=options['job_id'], finished_at__isnull=True).first()
            except (ValidationError, ValueError, TypeError):
                job = None
            if job is None:
                raise CommandError('No matching unfinished mod update.')
            if options['apply']:
                job.items.filter(status__in=['pending', 'running']).update(status='failed', reason='recovery_required')
                job.status = 'failed'
                job.finished_at = timezone.now()
                job.save(update_fields=['status', 'finished_at'])
                prune_history()
        self.stdout.write('Update fence retired.' if options['apply'] else 'Dry run: verify quiescence and filesystem recovery before applying.')
