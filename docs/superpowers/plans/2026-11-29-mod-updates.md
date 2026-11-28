# Shared Mod Updates Implementation Plan

> **For agentic workers:** Use the approved execution arrangement and verify each deliverable independently. Steps use checkbox syntax for tracking.

**Goal:** Let staff safely refresh one or all installed Workshop mods and inspect durable results.

**Architecture:** A persistent shared update job coordinates with instance lifecycle and download admission, runs a recoverable per-mod backup/download/restore sequence, and exposes staff-only history and detail. The moderator interface submits and monitors jobs; an offline command supports attention repair.

**Tech Stack:** Django, DRF, Celery, React, TypeScript, isolated backend runner.

**Spec:** `docs/superpowers/specs/2026-11-29-mod-updates-design.md`

## Global Constraints

- No production dependencies, external services, real secrets, or production data.
- Follow repository safety rules and use the isolated backend test runner.
- Preserve active and attention-fenced jobs while retaining the latest 100 resolved terminal jobs.

## Review Focus

- Reject non-ASCII, unsafe, missing, or non-directory single IDs and unsafe entries in the all-mod scan.
- Block admission when any instance or conflicting download/update is active or uncertain.
- Verify restoration before continuing after a per-mod failure; fence uncertain restoration and infrastructure failure.
- Fence late workers and admission while attention remains unresolved; require explicit quiescence attestation for repair.
- Ensure history, counts, failure ordering, and polling reflect persisted results after refresh.

## Deliverables and delegation

### Backend: persistence, admission, worker, and repair

- [ ] Add focused isolated regression tests for input validation, all-stopped admission, conflicts, worker claims, backup/restore, failed and skipped items, retention, and attention repair.
- [ ] Implement durable job and item records, staff API, shared lifecycle fencing, per-mod update worker, and offline repair command. Keep paths and sensitive diagnostics out of API responses.
- [ ] Run the isolated backend behavior suite and resolve failures.

### Frontend: staff workflow

- [ ] Add the staff tab for a single ID or confirmed all-mod update, persistent progress, history, and detail with failures first.
- [ ] Verify loading, error, active, attention, and terminal states with frontend checks and focused tests where appropriate.

### Documentation and verification

- [ ] Update API, data model, architecture, lifecycle, risk, troubleshooting, and code map documentation against the implemented contract.
- [ ] Run `pipenv run check` and the isolated backend runner from the repository root after integration; report omissions and environment limits.
- [ ] Obtain an independent final review and address actionable findings.
