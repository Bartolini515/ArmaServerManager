"""Admission and execution for global workshop updates."""
import os
import logging
import re
import stat
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .instance_lifecycle import lifecycle_transaction, require_lifecycle_autocommit
from .models import InstanceTask, Instances, ModUpdate, ModUpdateItem
from .utils.config import config
from .workaround.ghost_folder import _directory_path_identity
from .utils.steam_errors import SteamCommandError, SteamSecretRedactor, safe_steam_diagnostic

logger = logging.getLogger(__name__)


def _update_diagnostic(exc, redactor):
    if isinstance(exc, SteamCommandError):
        detail = exc.diagnostic
        if isinstance(detail, str) and re.fullmatch(
            r'(?:OSError: (?:errno=-?[0-9]{1,10}|operating system error)|TimeoutExpired: timeout=(?:[0-9]{1,10}(?:\.[0-9]{1,6})?|unknown)|CalledProcessError: returncode=(?:-?[0-9]{1,10}|unknown))',
            detail, flags=re.ASCII,
        ):
            return redactor.redact('SteamCommandError: ' + detail)
    return safe_steam_diagnostic(exc, redactor)


class UpdateError(Exception):
    pass


def valid_id(value):
    return isinstance(value, str) and bool(value) and len(value) <= 255 and value.isascii() and value.isdecimal()


def reserve_update(actor, scope, mod_id=None):
    if scope not in ('single', 'all') or (scope == 'single' and not valid_id(mod_id)):
        raise ValueError('Invalid update request')
    require_lifecycle_autocommit()
    with lifecycle_transaction():
        if ModUpdate.objects.filter(finished_at__isnull=True).exists():
            raise UpdateError('busy')
        if InstanceTask.objects.filter(finished_at__isnull=True, superseded_at__isnull=True).exists():
            raise UpdateError('busy')
        if Instances.objects.filter(~Q(lifecycle_state=Instances.LifecycleState.STOPPED) | Q(is_running=True) | Q(pid__isnull=False)).exists():
            raise UpdateError('instances_not_stopped')
        snapshot = config.snapshot()
        path = snapshot.get('paths', {}).get('mods_directory')
        if not isinstance(path, str) or not os.path.isabs(path):
            raise UpdateError('configuration')
        try:
            root_stat = os.lstat(path)
            if not stat.S_ISDIR(root_stat.st_mode):
                raise OSError()
            root_identity = _directory_path_identity(path)
            if root_identity is None:
                raise OSError()
            entries = list(os.scandir(path))
            selected = []
            for entry in entries:
                if scope == 'single' and entry.name != mod_id:
                    continue
                if valid_id(entry.name) and entry.is_dir(follow_symlinks=False) and not entry.is_symlink():
                    selected.append((entry.name, 'pending', ''))
                elif scope == 'all':
                    selected.append(('(unsupported entry)', 'skipped', 'unsupported_entry'))
            if scope == 'single' and not selected:
                raise ValueError('Mod is not installed')
        except OSError:
            raise UpdateError('filesystem') from None
        job = ModUpdate.objects.create(actor=actor, scope=scope, mods_directory=os.path.abspath(path),
                                       root_device=root_identity[0], root_inode=root_identity[1])
        ModUpdateItem.objects.bulk_create([ModUpdateItem(job=job, mod_id=name, status=status, reason=reason) for name, status, reason in sorted(selected)])
        return job


def serialize_job(job):
    items = list(job.items.order_by('id').values('mod_id', 'status', 'reason'))
    return {
        'id': str(job.pk), 'scope': job.scope, 'status': job.status,
        'actor': job.actor.username if job.actor_id else None,
        'created_at': job.created_at, 'finished_at': job.finished_at,
        'total_count': len(items), 'succeeded_count': sum(x['status'] == 'succeeded' for x in items),
        'failed_count': sum(x['status'] == 'failed' for x in items),
        'skipped_count': sum(x['status'] == 'skipped' for x in items), 'items': items,
    }


def _claim(job_id, task_id):
    from celery.exceptions import Ignore
    if task_id != str(job_id):
        raise Ignore()
    with lifecycle_transaction():
        job = ModUpdate.objects.select_for_update().filter(pk=job_id, status='queued', claimed_at__isnull=True, finished_at__isnull=True).first()
        if job is None:
            raise Ignore()
        job.status = 'running'
        job.claimed_at = timezone.now()
        job.save(update_fields=['status', 'claimed_at'])
        return job


def _assert_owned(job_id, lease):
    from celery.exceptions import Ignore
    lease.assert_owned()
    job = ModUpdate.objects.filter(pk=job_id, status='running', finished_at__isnull=True).first()
    if job is None:
        raise Ignore()
    if _directory_path_identity(job.mods_directory) != (job.root_device, job.root_inode):
        raise Ignore()


def _end(job_id, status, reason=''):
    with lifecycle_transaction():
        job = ModUpdate.objects.select_for_update().get(pk=job_id)
        if job.status != 'running' or job.finished_at is not None:
            return
        job.items.filter(status='pending').update(status='failed', reason='not_attempted')
        if status == 'attention':
            job.items.filter(status='running').update(status='failed', reason='recovery_required')
        job.status = status
        job.attention_reason = reason
        if status != 'attention':
            job.finished_at = timezone.now()
        job.save(update_fields=['status', 'attention_reason', 'finished_at'])
        if job.finished_at:
            prune_history()


def prune_history():
    keep = list(ModUpdate.objects.filter(finished_at__isnull=False).order_by('-finished_at', '-created_at').values_list('pk', flat=True)[:100])
    ModUpdate.objects.filter(finished_at__isnull=False).exclude(pk__in=keep).delete()


def reconcile_update(job, backend_state):
    """Fence terminal or overdue deliveries without assuming they are quiescent."""
    if job.status not in ('queued', 'running') or job.finished_at is not None:
        return job
    now = timezone.now()
    overdue = (job.status == 'queued' and job.created_at < now - timedelta(minutes=15)) or (
        job.status == 'running' and job.claimed_at is not None and job.claimed_at < now - timedelta(hours=24)
    )
    if backend_state not in ('SUCCESS', 'FAILURE', 'REVOKED') and not overdue:
        return job
    with lifecycle_transaction():
        current = ModUpdate.objects.select_for_update().get(pk=job.pk)
        if current.status in ('queued', 'running') and current.finished_at is None:
            current.status = 'attention'
            current.attention_reason = 'worker_unverified'
            current.items.filter(status='pending').update(status='failed', reason='not_attempted')
            current.items.filter(status='running').update(status='failed', reason='recovery_required')
            current.save(update_fields=['status', 'attention_reason'])
        return current


def run_update(task, job_id):
    from celery.exceptions import Ignore
    from .download_jobs import _new_download_lease, _required_paths
    from .download_leases import LeaseLostError
    from .steamcmd.mods_download import DownloadCleanupUncertainError, download_mods
    from .steamcmd.processes import CleanupUncertainError
    job = _claim(job_id, getattr(getattr(task, 'request', None), 'id', None))
    from .mod_update_files import BackupUncertainError, prepare_backup
    lease = None
    acquired = False
    try:
        snapshot = config.snapshot()
        paths = _required_paths(snapshot)
        if os.path.normcase(os.path.abspath(paths['mods_directory'])) != os.path.normcase(job.mods_directory):
            _end(job_id, 'failed', 'configuration_changed')
            return
        lease = _new_download_lease()
        if not lease.acquire():
            _end(job_id, 'failed', 'lease_unavailable')
            return
        acquired = True
        lease.start_heartbeat()
        check = lambda: _assert_owned(job_id, lease)
        for item in job.items.filter(status='pending').order_by('id'):
            check()
            item.status = 'running'
            item.save(update_fields=['status'])
            try:
                backup = prepare_backup(job.mods_directory, item.mod_id, str(job.pk), item.pk, check,
                                        expected_root_identity=(job.root_device, job.root_inode))
            except BaseException:
                item.status, item.reason = 'failed', 'recovery_required'
                item.save(update_fields=['status', 'reason'])
                _end(job_id, 'attention', 'backup_unverified')
                return
            try:
                stage = 'initialization'
                def set_stage(value):
                    nonlocal stage
                    if value in ('credentials', 'steam_guard', 'appcache', 'workspace', 'connection', 'download', 'publication'):
                        stage = value
                result = download_mods(mods_to_download=[item.mod_id], name='mod-update', config_snapshot=snapshot,
                    cancel_check=lambda: lease.is_lost, before_shared_write=check, strict_cleanup=True,
                    expected_root_identity=(job.root_device, job.root_inode), diagnostic_stage_callback=set_stage)
                check()
                if getattr(result, 'cleanup_pending', False):
                    raise DownloadCleanupUncertainError()
            except (BackupUncertainError, CleanupUncertainError, DownloadCleanupUncertainError, LeaseLostError, Ignore):
                item.status, item.reason = 'failed', 'recovery_required'
                item.save(update_fields=['status', 'reason'])
                _end(job_id, 'attention', 'worker_unverified')
                return
            except Exception as exc:
                try:
                    auth = snapshot.get('steam_auth', {})
                    redactor = SteamSecretRedactor((auth.get('username', ''), auth.get('password', ''), auth.get('shared_secret', '')))
                    logger.error('Shared mod update infrastructure failure: job=%s stage=%s diagnostic=%s', job.pk, stage, _update_diagnostic(exc, redactor))
                except Exception:
                    pass
                try:
                    check()
                    backup.restore()
                    item.status, item.reason = 'failed', 'infrastructure_failure'
                except BaseException:
                    item.status, item.reason = 'failed', 'recovery_required'
                    item.save(update_fields=['status', 'reason'])
                    _end(job_id, 'attention', 'restore_unverified')
                    return
                item.save(update_fields=['status', 'reason'])
                _end(job_id, 'failed', 'infrastructure_failure')
                return
            else:
                try:
                    check()
                    if result:
                        backup.restore()
                        item.status, item.reason = 'failed', 'download_failed'
                    else:
                        backup.discard()
                        item.status, item.reason = 'succeeded', ''
                except BaseException:
                    item.status, item.reason = 'failed', 'recovery_required'
                    item.save(update_fields=['status', 'reason'])
                    _end(job_id, 'attention', 'cleanup_unverified')
                    return
            item.save(update_fields=['status', 'reason'])
        _end(job_id, 'failed' if job.items.filter(status='failed').exists() else 'succeeded')
    except BaseException:
        _end(job_id, 'attention', 'worker_unverified')
    finally:
        if acquired:
            try:
                lease.release()
            except Exception:
                pass
