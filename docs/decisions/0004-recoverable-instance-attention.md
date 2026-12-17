# ADR-0004: Fenced, audited instance attention recovery

- Status: accepted
- Date: 2026-12-13
- Owners: application maintainers

## Context

A launch script can retain a live shell as the saved process while Arma runs as
its descendant. A run marker and birth identity do not establish that the saved
process is the expected executable. Permanently retaining that identity prevents
verified stop and leaves the instance unknown. Ordinary failed starts can also
lack the shutdown metadata required to safely publish running state.

## Decision

Reuse bounded startup verification for unknown-run reconciliation and operator
inspection, with a zero wait for existing runs. Require unique executable,
marker, birth identity and ancestry verification for descendant correction.
Unfinished START/STOP bindings block correction and exit cleanup. Live recovery
preserves claims, run ownership and deadlines; an ordinary instance missing
deadline or timeout task identity retains unknown and needs an explicit stop.

Operator repair defaults to a read-only proposal. Apply requires attested worker
and admission quiescence plus a fingerprint binding the database/task state and
concrete process transition. Recheck under the lifecycle coordinator. Separate
live correction from confirmed-exit cleanup; neither action signals processes,
dispatches tasks or erases task history. Record transactional before/after audit
evidence with executable digests rather than host paths. Audit rows belong to
the instance and cascade with its deletion.

## Alternatives considered

Changing only newly generated shell scripts would leave existing and queued runs
unresolved. Blind PID adoption, assigning stopped from socket absence alone, and
discarding task claims would weaken ownership fences. Giving a recovered run a
fresh timeout would silently extend its lifetime. These approaches were rejected.

## Consequences

Migration 0014 creates the repair audit table. Operators can review and repeat
one-run repairs without starting or stopping Arma. Unfinished work and missing
timeouts can still require explicit operational intervention. Attestation cannot
prove quiescence, and process snapshots do not establish absolute containment.

## Verification and follow-up

Synthetic isolated backend tests cover unique shell children, identity failures,
ambiguity, denied reads, stale proposals, task conflicts, idempotency, deadlines
and old deliveries. Safe repository checks cover syntax, documentation and the
frontend. No live-host or MySQL concurrency guarantee follows from these tests.
