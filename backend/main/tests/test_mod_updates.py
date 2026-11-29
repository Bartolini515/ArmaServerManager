from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from rest_framework.test import APIClient


class ModUpdateAdmissionTests(TransactionTestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user(username='staff', password='test', is_staff=True)
        self.client = APIClient()
        self.client.force_authenticate(self.staff)

    def test_single_update_rejects_non_ascii_or_path_ids(self):
        for mod_id in ('１２３', '../123', '', '123/456'):
            response = self.client.post('/api/mod-updates/', {'scope': 'single', 'mod_id': mod_id}, format='json')
            self.assertEqual(response.status_code, 400, mod_id)

    def test_nonstaff_cannot_read_history(self):
        user = get_user_model().objects.create_user(username='user', password='test')
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get('/api/mod-updates/').status_code, 403)

    def test_non_stopped_instance_has_specific_admission_response(self):
        from main.models import Instances, Ports
        port = Ports.objects.create(port_number=25209, is_available=False)
        instance = Instances.objects.create(name='test-server', user=self.staff, port=port, preset='preset.html')
        for values in (
            {'lifecycle_state': 'starting'}, {'lifecycle_state': 'running'},
            {'lifecycle_state': 'stopping'}, {'lifecycle_state': 'unknown'},
            {'lifecycle_state': 'stopped', 'is_running': True},
            {'lifecycle_state': 'stopped', 'is_running': False, 'pid': 123},
        ):
            Instances.objects.filter(pk=instance.pk).update(lifecycle_state='stopped', is_running=False, pid=None)
            Instances.objects.filter(pk=instance.pk).update(**values)
            response = self.client.post('/api/mod-updates/', {'scope': 'all'}, format='json')
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.data.get('code'), 'instances_not_stopped', values)

    def test_update_reservation_blocks_download_admission(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from main.download_jobs import DownloadAdmissionError, reserve_download
        from main.models import Instances, Ports
        from main.mod_updates import reserve_update
        port = Ports.objects.create(port_number=25200, is_available=False)
        instance = Instances.objects.create(name='test-server', user=self.staff, port=port, preset='preset.html')
        with TemporaryDirectory() as root:
            with patch('main.mod_updates.config.snapshot', return_value={'paths': {'mods_directory': root}}):
                reserve_update(self.staff, 'all')
            with self.assertRaises(DownloadAdmissionError):
                reserve_download(instance.pk)

    def test_duplicate_worker_delivery_does_not_run_a_claimed_job(self):
        from types import SimpleNamespace
        from celery.exceptions import Ignore
        from main.models import ModUpdate
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test', status='running')
        with self.assertRaises(Ignore):
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'running')

    def test_attention_resolution_requires_quiescence_and_filesystem_attestations(self):
        from io import StringIO
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from main.models import ModUpdate
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test', status='attention')
        call_command('resolve_mod_update_attention', str(job.pk), stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command('resolve_mod_update_attention', str(job.pk), apply=True, stdout=StringIO())
        job.refresh_from_db()
        self.assertIsNone(job.finished_at)
        call_command('resolve_mod_update_attention', str(job.pk), apply=True, confirm_quiescent=True, confirm_filesystem_safe=True, stdout=StringIO())
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertIsNotNone(job.finished_at)

    def test_failed_item_is_restored_and_later_items_continue(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.models import ModUpdate, ModUpdateItem
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test')
        ModUpdateItem.objects.create(job=job, mod_id='123')
        ModUpdateItem.objects.create(job=job, mod_id='456')
        events = []
        class Lease:
            is_lost = False
            def acquire(self): return True
            def start_heartbeat(self): pass
            def assert_owned(self): pass
            def release(self): pass
        class Backup:
            def __init__(self, mod_id): self.mod_id = mod_id
            def restore(self): events.append(('restore', self.mod_id))
            def discard(self): events.append(('discard', self.mod_id))
        def backup(root, mod_id, job_id, item_id, check, *, expected_root_identity):
            check()
            return Backup(mod_id)
        snapshot = {'paths': {'mods_directory': 'C:/test', 'logs_directory': 'C:/logs', 'steamcmd': 'C:/steam', 'download_directory': 'C:/downloads'}}
        with patch('main.mod_updates._directory_path_identity', return_value=(None, None)), patch('main.mod_updates.config.snapshot', return_value=snapshot), patch('main.download_jobs._new_download_lease', return_value=Lease()), patch('main.mod_update_files.prepare_backup', side_effect=backup), patch('main.steamcmd.mods_download.download_mods', side_effect=[['123'], None]):
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertEqual(list(job.items.order_by('id').values_list('status', flat=True)), ['failed', 'succeeded'])
        self.assertEqual(events, [('restore', '123'), ('discard', '456')])

    def test_unverified_restore_fences_unattempted_items(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.models import ModUpdate, ModUpdateItem
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test')
        ModUpdateItem.objects.create(job=job, mod_id='123')
        ModUpdateItem.objects.create(job=job, mod_id='456')
        class Lease:
            is_lost = False
            def acquire(self): return True
            def start_heartbeat(self): pass
            def assert_owned(self): pass
            def release(self): pass
        class Backup:
            def restore(self): raise OSError('private details')
        snapshot = {'paths': {'mods_directory': 'C:/test', 'logs_directory': 'C:/logs', 'steamcmd': 'C:/steam', 'download_directory': 'C:/downloads'}}
        with patch('main.mod_updates._directory_path_identity', return_value=(None, None)), patch('main.mod_updates.config.snapshot', return_value=snapshot), patch('main.download_jobs._new_download_lease', return_value=Lease()), patch('main.mod_update_files.prepare_backup', return_value=Backup()), patch('main.steamcmd.mods_download.download_mods', return_value=['123']):
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'attention')
        self.assertIsNone(job.finished_at)
        self.assertEqual(list(job.items.order_by('id').values_list('status', 'reason')), [('failed', 'recovery_required'), ('failed', 'not_attempted')])

    def test_changed_mod_root_aborts_before_backup(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.models import ModUpdate, ModUpdateItem
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/old')
        ModUpdateItem.objects.create(job=job, mod_id='123')
        snapshot = {'paths': {'mods_directory': 'C:/new', 'logs_directory': 'C:/logs', 'steamcmd': 'C:/steam', 'download_directory': 'C:/downloads'}}
        with patch('main.mod_updates.config.snapshot', return_value=snapshot), patch('main.mod_update_files.prepare_backup', side_effect=AssertionError('must not mutate')):
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertEqual(job.items.get().reason, 'not_attempted')

    def test_crash_during_download_keeps_durable_fence(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.models import ModUpdate, ModUpdateItem
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test')
        ModUpdateItem.objects.create(job=job, mod_id='123')
        class Lease:
            is_lost = False
            def acquire(self): return True
            def start_heartbeat(self): pass
            def assert_owned(self): pass
            def release(self): pass
        snapshot = {'paths': {'mods_directory': 'C:/test', 'logs_directory': 'C:/logs', 'steamcmd': 'C:/steam', 'download_directory': 'C:/downloads'}}
        with patch('main.mod_updates._directory_path_identity', return_value=(None, None)), patch('main.mod_updates.config.snapshot', return_value=snapshot), patch('main.download_jobs._new_download_lease', return_value=Lease()), patch('main.mod_update_files.prepare_backup', return_value=object()), patch('main.steamcmd.mods_download.download_mods', side_effect=SystemExit):
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'attention')
        self.assertIsNone(job.finished_at)
        self.assertEqual(job.items.get().status, 'failed')
        self.assertEqual(job.items.get().reason, 'recovery_required')

    def test_single_requires_an_installed_direct_directory(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from main.mod_updates import reserve_update
        with TemporaryDirectory() as root:
            with patch('main.mod_updates.config.snapshot', return_value={'paths': {'mods_directory': root}}):
                with self.assertRaises(ValueError):
                    reserve_update(self.staff, 'single', '123')

    def test_history_keeps_only_latest_hundred_finished_and_unfinished(self):
        from main.models import ModUpdate
        from main.mod_updates import prune_history
        from django.utils import timezone
        for _ in range(102):
            ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test', status='failed', finished_at=timezone.now())
        active = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test', status='attention')
        prune_history()
        self.assertEqual(ModUpdate.objects.filter(finished_at__isnull=False).count(), 100)
        self.assertTrue(ModUpdate.objects.filter(pk=active.pk).exists())

    def test_dispatch_exception_leaves_a_durable_attention_fence(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from main.models import ModUpdate
        with TemporaryDirectory() as root:
            with patch('main.mod_updates.config.snapshot', return_value={'paths': {'mods_directory': root}}), patch('main.tasks.mod_update_task.apply_async', side_effect=RuntimeError('private')):
                response = self.client.post('/api/mod-updates/', {'scope': 'all'}, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['status'], 'attention')
        self.assertIsNone(ModUpdate.objects.get().finished_at)

    def test_lease_loss_stops_later_items_and_preserves_attention(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.download_leases import LeaseLostError
        from main.models import ModUpdate, ModUpdateItem
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test')
        ModUpdateItem.objects.create(job=job, mod_id='123')
        ModUpdateItem.objects.create(job=job, mod_id='456')
        class Lease:
            is_lost = False
            def acquire(self): return True
            def start_heartbeat(self): pass
            def assert_owned(self): pass
            def release(self): pass
        snapshot = {'paths': {'mods_directory': 'C:/test', 'logs_directory': 'C:/logs', 'steamcmd': 'C:/steam', 'download_directory': 'C:/downloads'}}
        with patch('main.mod_updates._directory_path_identity', return_value=(None, None)), patch('main.mod_updates.config.snapshot', return_value=snapshot), patch('main.download_jobs._new_download_lease', return_value=Lease()), patch('main.mod_update_files.prepare_backup', return_value=object()), patch('main.steamcmd.mods_download.download_mods', side_effect=LeaseLostError):
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'attention')
        self.assertEqual(list(job.items.order_by('id').values_list('reason', flat=True)), ['recovery_required', 'not_attempted'])

    def test_running_update_blocks_start_admission(self):
        from main.models import Instances, ModUpdate, Ports
        port = Ports.objects.create(port_number=25201, is_available=False)
        instance = Instances.objects.create(name='test-server', user=self.staff, port=port, preset='preset.html')
        ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test', status='running')
        response = self.client.post(f'/api/instances/{instance.pk}/start/')
        self.assertEqual(response.status_code, 409)
        instance.refresh_from_db()
        self.assertEqual(instance.lifecycle_state, 'stopped')

    def test_all_reports_unsupported_entries_without_revealing_names(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from main.mod_updates import reserve_update, serialize_job
        with TemporaryDirectory() as root:
            (Path(root) / 'private-name.txt').write_text('fixture')
            (Path(root) / '123').mkdir()
            with patch('main.mod_updates.config.snapshot', return_value={'paths': {'mods_directory': root}}):
                job = reserve_update(self.staff, 'all')
            result = serialize_job(job)
        self.assertEqual(result['skipped_count'], 1)
        self.assertEqual(sorted((item['mod_id'], item['status']) for item in result['items']), [('(unsupported entry)', 'skipped'), ('123', 'pending')])

    def test_infrastructure_failure_restores_then_stops_remaining_items(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.models import ModUpdate, ModUpdateItem
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test')
        ModUpdateItem.objects.create(job=job, mod_id='123')
        ModUpdateItem.objects.create(job=job, mod_id='456')
        class Lease:
            is_lost = False
            def acquire(self): return True
            def start_heartbeat(self): pass
            def assert_owned(self): pass
            def release(self): pass
        class Backup:
            def restore(self): pass
        snapshot = {'paths': {'mods_directory': 'C:/test', 'logs_directory': 'C:/logs', 'steamcmd': 'C:/steam', 'download_directory': 'C:/downloads'}}
        with patch('main.mod_updates._directory_path_identity', return_value=(None, None)), patch('main.mod_updates.config.snapshot', return_value=snapshot), patch('main.download_jobs._new_download_lease', return_value=Lease()), patch('main.mod_update_files.prepare_backup', return_value=Backup()), patch('main.steamcmd.mods_download.download_mods', side_effect=OSError('private')):
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertEqual(list(job.items.order_by('id').values_list('reason', flat=True)), ['infrastructure_failure', 'not_attempted'])

    def test_infrastructure_diagnostic_is_safe_and_identifies_download_stage(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.models import ModUpdate, ModUpdateItem
        from main.mod_updates import run_update
        job = ModUpdate.objects.create(actor=self.staff, scope='single', mods_directory='C:/test')
        ModUpdateItem.objects.create(job=job, mod_id='123')
        class Lease:
            is_lost = False
            def acquire(self): return True
            def start_heartbeat(self): pass
            def assert_owned(self): pass
            def release(self): pass
        class Backup:
            def restore(self): pass
        def fail_download(**kwargs):
            kwargs['diagnostic_stage_callback']('connection')
            raise OSError(13, 'private-password C:/private/path')
        snapshot = {'paths': {'mods_directory': 'C:/test', 'logs_directory': 'C:/logs', 'steamcmd': 'C:/steam', 'download_directory': 'C:/downloads'}, 'steam_auth': {'password': 'private-password'}}
        with patch('main.mod_updates._directory_path_identity', return_value=(None, None)), patch('main.mod_updates.config.snapshot', return_value=snapshot), patch('main.download_jobs._new_download_lease', return_value=Lease()), patch('main.mod_update_files.prepare_backup', return_value=Backup()), patch('main.steamcmd.mods_download.download_mods', side_effect=fail_download), self.assertLogs('main.mod_updates', level='ERROR') as captured:
            run_update(SimpleNamespace(request=SimpleNamespace(id=str(job.pk))), str(job.pk))
        output = ' '.join(captured.output)
        self.assertIn('connection', output)
        self.assertIn('errno=13', output)
        self.assertNotIn('private-password', output)
        self.assertNotIn('C:/private/path', output)

    def test_steam_diagnostic_accepts_only_safe_nested_details(self):
        from main import mod_updates
        from main.utils.steam_errors import SteamCommandError, SteamSecretRedactor
        self.assertTrue(callable(getattr(mod_updates, '_update_diagnostic', None)))
        _update_diagnostic = mod_updates._update_diagnostic
        redactor = SteamSecretRedactor(('private-password',))
        self.assertEqual(_update_diagnostic(SteamCommandError('error', diagnostic='OSError: errno=2'), redactor), 'SteamCommandError: OSError: errno=2')
        self.assertEqual(_update_diagnostic(SteamCommandError('error', diagnostic='private-password C:/private/path'), redactor), 'SteamCommandError: details omitted')

    def test_terminal_celery_state_reconciles_unfinished_job_to_attention(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from main.models import ModUpdate
        job = ModUpdate.objects.create(actor=self.staff, scope='all', mods_directory='C:/test', status='running')
        with patch('main.views.AsyncResult', return_value=SimpleNamespace(status='FAILURE')):
            response = self.client.get(f'/api/mod-updates/{job.pk}/')
        self.assertEqual(response.data['status'], 'attention')
        job.refresh_from_db()
        self.assertIsNone(job.finished_at)
