"""Apply one freshly verified proposal with explicit operator attestation."""
import json

from django.core.management.base import CommandError
from main.instance_attention import inspect_instance, apply_proposal, fingerprint
from main.instance_lifecycle import lifecycle_transaction
from main.models import Instances, InstanceLifecycleRepair
from .instance_attention import Command as InspectCommand


class Command(InspectCommand):
    help = "Dry-run or apply a fenced instance repair without starting/stopping processes."

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--expect", help="Fingerprint from inspection/dry run.")
        parser.add_argument("--confirm-quiescent", action="store_true",
                            help="Attest conflicting lifecycle workers and admission cannot resume; Arma may remain live.")

    def handle(self, *args, **options):
        if not options["apply"]:
            return super().handle(*args, **options)
        if not options["confirm_quiescent"] or not options["expect"]:
            raise CommandError("Apply requires --confirm-quiescent and --expect from a dry run.")
        with lifecycle_transaction():
            instance = Instances.objects.select_for_update().filter(pk=options["instance_id"]).first()
            if instance is None:
                raise CommandError("Instance not found.")
            current = fingerprint(instance)
            if InstanceLifecycleRepair.objects.filter(
                instance=instance, before_fingerprint=options["expect"], after_fingerprint=current,
            ).exists():
                self.stdout.write(json.dumps({"action": "already_applied", "dry_run": False}))
                return
            proposal = inspect_instance(instance)
            if proposal["fingerprint"] != options["expect"]:
                raise CommandError("Instance, task or process proposal changed; inspect again.")
            if proposal["action"] == "none":
                raise CommandError("No safe repair: " + proposal["reason"])
            apply_proposal(instance, proposal, source="operator")
        proposal["dry_run"] = False
        self.stdout.write(json.dumps(proposal, sort_keys=True))
