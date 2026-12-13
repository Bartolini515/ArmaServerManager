from io import StringIO
import json
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone
from celery.exceptions import Ignore

from main.models import Instances, InstanceTask, InstanceLifecycleRepair, Ports, Profile
from main.instance_attention import inspect_instance, fingerprint
from main.serverhandling.process_identity import ProcessIdentity, UnverifiedProcessError
from main import tasks


class InstanceAttentionTests(TestCase):
    def setUp(self):
        self.instance = Instances.objects.create(
            name="synthetic", user=Profile.objects.create_user(username="synthetic", password="synthetic"),
            port=Ports.objects.create(port_number=24200), preset="synthetic.html",
            lifecycle_state="unknown", is_running=True, is_admin_instance=True,
            run_id=uuid4(), pid=101, process_created_at=1.0,
            process_executable="/synthetic/arma3server_x64",
        )

    def test_reconciliation_recovers_unique_verified_shell_child(self):
        with (
            patch.object(tasks, "get_verified_process", return_value=MagicMock()),
            patch.object(tasks, "_process_marker", return_value=True),
            patch.object(tasks, "_process_executable_matches", return_value=False),
            patch.object(tasks, "_resolve_launched_identity", return_value=ProcessIdentity(102, 2.0)),
        ):
            tasks._reconcile_instance_locked(self.instance)
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.pid, 102)
        self.assertEqual(self.instance.lifecycle_state, "running")

    @contextmanager
    def fake_tree(self, *, count=1, marker=None, executable=None, denied=False, reused=False, gone=False):
        root = MagicMock(pid=101)
        root.exe.return_value = "/synthetic/bash"
        root.environ.return_value = {"ASM_INSTANCE_RUN_ID": str(self.instance.run_id)}
        children = []
        identities = {101: ProcessIdentity(101, 1.0)}
        processes = {101: root}
        for index in range(count):
            pid = 102 + index
            child = MagicMock(pid=pid)
            child.exe.return_value = executable or self.instance.process_executable
            child.environ.return_value = {"ASM_INSTANCE_RUN_ID": str(self.instance.run_id) if marker is None else marker}
            if marker is False:
                child.environ.return_value = {}
            child.parent.return_value = root
            children.append(child)
            identities[pid] = ProcessIdentity(pid, 2.0 + index)
            processes[pid] = child
        root.children.return_value = children
        if denied:
            root.environ.side_effect = PermissionError("private diagnostic")

        def verify(identity):
            if reused:
                raise UnverifiedProcessError("birth mismatch")
            if gone:
                return None
            return processes.get(identity.pid)

        with (
            patch.object(tasks, "get_verified_process", side_effect=verify),
            patch.object(tasks, "capture_process_identity", side_effect=lambda pid: identities[pid]),
            patch.object(tasks, "find_udp_processes", return_value=[]),
            patch.object(tasks.time, "sleep"),
        ):
            yield

    def command(self, name="resolve_instance_attention", **kwargs):
        output = StringIO()
        call_command(name, self.instance.pk, stdout=output, **kwargs)
        return json.loads(output.getvalue())

    def test_real_resolver_recovers_unique_child_and_audits(self):
        with self.fake_tree():
            proposal = self.command()
            self.command(apply=True, confirm_quiescent=True, expect=proposal["fingerprint"])
            self.assertEqual(self.command(apply=True, confirm_quiescent=True,
                                         expect=proposal["fingerprint"])["action"], "already_applied")
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.pid, 102)
        self.assertEqual(self.instance.lifecycle_state, "running")
        self.assertEqual(InstanceLifecycleRepair.objects.count(), 1)

    def test_dry_run_and_inspection_do_not_write(self):
        before = fingerprint(self.instance)
        with self.fake_tree():
            for name in ("resolve_instance_attention", "instance_attention"):
                self.assertEqual(self.command(name)["action"], "correct_identity")
        self.instance.refresh_from_db()
        self.assertEqual(fingerprint(self.instance), before)
        self.assertFalse(InstanceLifecycleRepair.objects.exists())

    def test_uncertain_trees_retain_attention(self):
        for options in ({"marker": False}, {"marker": ""}, {"marker": "other"}, {"count": 2},
                        {"executable": "/synthetic/other"}, {"denied": True}, {"reused": True}):
            with self.subTest(options=options), self.fake_tree(**options):
                proposal = self.command()
                self.assertEqual(proposal["action"], "none")
                self.assertNotIn("private diagnostic", json.dumps(proposal))
                self.assertNotIn("/synthetic", json.dumps(proposal))

    def test_apply_requires_both_explicit_attestation_and_fingerprint(self):
        for options in ({}, {"confirm_quiescent": True}, {"expect": "invented"}):
            with self.subTest(options=options), self.assertRaises(CommandError):
                self.command(apply=True, **options)

    def test_changed_run_or_task_fences_apply(self):
        for field in ("run_id", "lifecycle_task_id"):
            with self.subTest(field=field), self.fake_tree():
                proposal = self.command()
                setattr(self.instance, field, uuid4() if field == "run_id" else "new-attempt")
                self.instance.save()
                with self.assertRaises(CommandError):
                    self.command(apply=True, confirm_quiescent=True, expect=proposal["fingerprint"])

    def test_apply_reinspects_instead_of_trusting_dry_run_pid(self):
        with self.fake_tree():
            proposal = self.command()
        with self.fake_tree(count=2), self.assertRaises(CommandError):
            self.command(apply=True, confirm_quiescent=True, expect=proposal["fingerprint"])
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.pid, 101)

    def test_unfinished_claimed_or_unclaimed_work_is_never_retired(self):
        for kind in ("start", "stop"):
            binding = InstanceTask.objects.create(task_id=kind, instance=self.instance, kind=kind)
            for claimed in (None, timezone.now()):
                binding.claimed_at = claimed
                binding.save()
                with self.fake_tree():
                    self.assertEqual(self.command()["reason"], "pending_lifecycle_work")
            binding.finished_at = timezone.now()
            binding.save()
        self.assertFalse(InstanceTask.objects.filter(superseded_at__isnull=False).exists())

    def test_missing_timeout_corrects_identity_but_retains_unknown_and_claim(self):
        self.instance.is_admin_instance = False
        self.instance.start_claimed_at = timezone.now()
        self.instance.save()
        with self.fake_tree():
            proposal = self.command()
            self.assertEqual(proposal["reason"], "missing_timeout")
            self.command(apply=True, confirm_quiescent=True, expect=proposal["fingerprint"])
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.pid, 102)
        self.assertEqual(self.instance.lifecycle_state, "unknown")
        self.assertIsNotNone(self.instance.start_claimed_at)
        self.assertIsNone(self.instance.shutdown_at)

    def test_existing_deadline_is_preserved_including_elapsed_deadline(self):
        self.instance.is_admin_instance = False
        self.instance.shutdown_at = timezone.now() - timedelta(minutes=1)
        self.instance.timeout_task_id = "synthetic-timeout"
        self.instance.save()
        deadline = self.instance.shutdown_at
        with self.fake_tree():
            tasks._reconcile_instance_locked(self.instance)
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.shutdown_at, deadline)
        self.assertEqual(self.instance.timeout_task_id, "synthetic-timeout")
        self.assertEqual(self.instance.lifecycle_state, "running")

    def test_confirmed_exit_cleanup_and_stale_deliveries(self):
        old_run = str(self.instance.run_id)
        binding = InstanceTask.objects.create(task_id="finished", instance=self.instance,
                                             kind="start", finished_at=timezone.now())
        with self.fake_tree(gone=True):
            proposal = self.command()
            self.assertEqual(proposal["action"], "clear_exited_run")
            self.command(apply=True, confirm_quiescent=True, expect=proposal["fingerprint"])
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.lifecycle_state, "stopped")
        with patch.object(tasks, "start_server") as start:
            with patch.object(tasks.start_server_task.request, "id", binding.pk):
                with self.assertRaises(Ignore):
                    tasks.start_server_task.run(self.instance.pk, old_run)
            start.assert_not_called()
        with patch.object(tasks, "reserve_stop") as stop:
            tasks.instance_timeout_task.run(self.instance.pk, old_run, timezone.now().isoformat())
            stop.assert_not_called()

    def test_missing_identity_cannot_be_cleared_by_socket_absence(self):
        self.instance.process_created_at = None
        self.instance.save()
        with self.fake_tree(gone=True):
            self.assertEqual(self.command()["reason"], "missing_identity")

    def test_live_correction_approval_cannot_authorize_exit_cleanup(self):
        with self.fake_tree():
            proposal = self.command()
        with self.fake_tree(gone=True), self.assertRaises(CommandError):
            self.command(apply=True, confirm_quiescent=True, expect=proposal["fingerprint"])

    def test_migration_matches_models(self):
        from django.db import connection
        from django.db.migrations.loader import MigrationLoader
        from django.db.migrations.state import ProjectState
        from django.db.migrations.autodetector import MigrationAutodetector
        from django.apps import apps

        loader = MigrationLoader(connection)
        changes = MigrationAutodetector(loader.project_state(), ProjectState.from_apps(apps)).changes(graph=loader.graph)
        operations = [operation for migration in changes.get("main", []) for operation in migration.operations]
        self.assertFalse([operation for operation in operations
                          if getattr(operation, "model_name", "") == "instancelifecyclerepair"])

    def test_udp_candidate_requires_complete_live_verification(self):
        candidate = ProcessIdentity(102, 2.0)
        with (
            self.fake_tree(),
            patch.object(tasks, "get_verified_process", side_effect=lambda identity: None if identity.pid == 101 else MagicMock()),
            patch.object(tasks, "find_udp_processes", return_value=[candidate]),
            patch.object(tasks, "_resolve_launched_identity", return_value=candidate) as resolve,
        ):
            proposal = self.command()
        self.assertEqual(proposal["reason"], "verified_udp_candidate")
        resolve.assert_called_once_with(None, candidate, str(self.instance.run_id),
                                        self.instance.process_executable, wait_seconds=0)

    def test_disappearing_candidate_never_adopted(self):
        root = MagicMock(pid=101)
        root.environ.return_value = {"ASM_INSTANCE_RUN_ID": str(self.instance.run_id)}
        root.exe.return_value = "/synthetic/bash"
        root.children.return_value = [MagicMock(pid=102)]
        with (
            patch.object(tasks, "get_verified_process", side_effect=lambda identity: root if identity.pid == 101 else None),
            patch.object(tasks, "capture_process_identity", return_value=ProcessIdentity(102, 2.0)),
        ):
            self.assertEqual(inspect_instance(self.instance)["action"], "none")

    def test_root_reuse_during_exit_confirmation_does_not_clear_run(self):
        with (
            patch.object(tasks, "get_verified_process", side_effect=[None, UnverifiedProcessError("reused")]),
            patch.object(tasks, "find_udp_processes", return_value=[]),
            patch.object(tasks.time, "sleep"),
        ):
            self.assertEqual(self.command()["action"], "none")
        self.instance.refresh_from_db()
        self.assertIsNotNone(self.instance.run_id)
