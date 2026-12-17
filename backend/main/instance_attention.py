"""Read-only proposals and fenced, non-signalling lifecycle repairs."""

import hashlib
import json
import time

from .models import Instances, InstanceTask, InstanceLifecycleRepair
from .serverhandling.process_identity import ProcessIdentity, UnverifiedProcessError


def snapshot(instance):
    # Hash private paths rather than retaining them in operator output/audit.
    fields = ("lifecycle_state", "is_running", "run_id", "pid", "process_created_at",
              "lifecycle_task_id", "start_claimed_at", "timeout_task_id", "shutdown_at",
              "is_admin_instance", "port_id")
    data = {field: getattr(instance, field) for field in fields}
    data["port_number"] = instance.port.port_number
    data["executable_digest"] = hashlib.sha256(
        (instance.process_executable or "").encode()).hexdigest()
    data["tasks"] = list(instance.tasks.order_by("pk").values(
        "task_id", "kind", "claimed_at", "finished_at", "superseded_at", "requires_attention"))
    return json.loads(json.dumps(data, default=str))


def fingerprint(instance):
    return hashlib.sha256(json.dumps(snapshot(instance), sort_keys=True).encode()).hexdigest()


def inspect_instance(instance):
    result = _inspect_instance(instance)
    # Bind approval to the concrete transition as well as database state. A
    # newly exited process must not turn approval of live correction into exit
    # cleanup, nor may a different candidate inherit the previous proposal.
    result["fingerprint"] = hashlib.sha256(
        json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def _inspect_instance(instance):
    from . import tasks

    result = {"instance_id": instance.pk, "fingerprint": fingerprint(instance),
              "reason": "not_unknown", "action": "none", "target_state": instance.lifecycle_state,
              "current_state": instance.lifecycle_state,
              "current_identity": {"pid": instance.pid, "created_at": instance.process_created_at}}
    if instance.lifecycle_state != Instances.LifecycleState.UNKNOWN:
        return result
    if instance.tasks.filter(kind__in=(InstanceTask.Kind.START, InstanceTask.Kind.STOP), finished_at__isnull=True,
                             superseded_at__isnull=True).exists():
        return dict(result, reason="pending_lifecycle_work")
    if (not instance.run_id or not instance.process_executable or instance.pid is None
            or instance.process_created_at is None):
        return dict(result, reason="missing_identity")
    identity = ProcessIdentity(instance.pid, instance.process_created_at)
    try:
        root = tasks.get_verified_process(identity)
        if root is not None:
            candidate = tasks._resolve_launched_identity(
                None, identity, str(instance.run_id), instance.process_executable, wait_seconds=0)
            missing_timeout = not instance.is_admin_instance and (
                not instance.shutdown_at or not instance.timeout_task_id)
            state = "unknown" if missing_timeout else "running"
            action = "correct_identity" if candidate != identity else "recover_live"
            if missing_timeout and candidate == identity:
                action = "none"
            return dict(result, reason=("missing_timeout" if missing_timeout else
                        "verified_shell_child" if candidate != identity else "verified_live"),
                        action=action, target_state=state,
                        identity={"pid": candidate.pid, "created_at": candidate.created_at})
        # A missing saved root alone cannot establish exit. Socket absence is
        # independently repeated and the saved birth identity is checked again.
        for _ in range(3):
            udp = tasks.find_udp_processes(instance.port.port_number, str(instance.run_id),
                                         instance.process_executable)
            if len(udp) > 1:
                return dict(result, reason="ambiguous_candidate")
            if udp:
                candidate = tasks._resolve_launched_identity(
                    None, udp[0], str(instance.run_id), instance.process_executable, wait_seconds=0)
                missing_timeout = not instance.is_admin_instance and (
                    not instance.shutdown_at or not instance.timeout_task_id)
                return dict(result, reason="missing_timeout" if missing_timeout else "verified_udp_candidate",
                            action="correct_identity", target_state="unknown" if missing_timeout else "running",
                            identity={"pid": candidate.pid, "created_at": candidate.created_at})
            time.sleep(0.1)
        if tasks.get_verified_process(identity) is not None:
            return dict(result, reason="identity_changed")
        return dict(result, reason="confirmed_exit", action="clear_exited_run", target_state="stopped")
    except (UnverifiedProcessError, ValueError, TypeError) as error:
        return dict(result, reason=getattr(error, "reason", "inaccessible_or_mismatched_identity"))


def apply_proposal(instance, proposal, *, source):
    """Caller holds the lifecycle mutex and row lock; proposal was just rechecked."""
    from .tasks import _clear_run_fields

    before = snapshot(instance)
    if proposal["action"] == "clear_exited_run":
        _clear_run_fields(instance)
        fields = ["lifecycle_state", "is_running", "pid", "run_id", "process_created_at",
                  "process_executable", "lifecycle_task_id", "start_claimed_at",
                  "timeout_task_id", "shutdown_at"]
    elif proposal["action"] in ("correct_identity", "recover_live"):
        instance.pid = proposal["identity"]["pid"]
        instance.process_created_at = proposal["identity"]["created_at"]
        instance.lifecycle_state = proposal["target_state"]
        instance.is_running = True
        fields = ["pid", "process_created_at", "lifecycle_state", "is_running"]
    else:
        return
    instance.save(update_fields=fields)
    InstanceLifecycleRepair.objects.create(
        instance=instance, source=source, action=proposal["action"],
        before=before, after=snapshot(instance),
        before_fingerprint=proposal["fingerprint"], after_fingerprint=fingerprint(instance))
