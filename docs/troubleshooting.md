# Troubleshooting

## Incremental instance logs

If automatic refresh reports a connection error, check access to the instance and retry while the log dialog is open. The viewer retries while enabled and resets its cursor after detected file replacement or truncation. It limits the visible tail; download the full log when older entries are needed. Same-file truncation and regrowth past the previous cursor between polls may not be detectable.

This is an operator-safe diagnostic guide. It does not authorize process termination, cache edits, workspace deletion, database repair, or production cleanup.

## Start with the source of truth

Use the [code map](code-map.md), [API contract](api.md), [data model](data-model.md), [configuration guide](configuration.md), and [instance lifecycle](domain/instance-lifecycle.md). For an active operation, inspect only approved API/status evidence and authorized logs. Do not inspect ignored credentials or production records to speed diagnosis.

## Repository checks

`pipenv run check` runs dependency, documentation, backend syntax, frontend lint/build, and whitespace checks. It explicitly skips Django behavior tests by default.

The isolated backend runner must be used with `PIPENV_DONT_LOAD_ENV=1`; do not use a bare/default `manage.py test` invocation as isolation evidence. The download API checks same-instance reuse and lifecycle/global conflicts before new-admission config/preset/disk preflight. A reused active download returns its task ID; a conflicting operation returns a static 409. Persisted attention is returned as static, nonterminal `REQUIRES_ATTENTION` before backend access. An unfinished DOWNLOAD paired with terminal Celery state becomes durable attention rather than inferred completion. The default `pipenv run check` explicitly skips Django behavior tests; run the guarded backend suite separately.

The tracked standalone frontend Node suites passed: from `frontend`, run `node --experimental-strip-types --no-warnings src/contexts/authSession.test.ts`, `node --experimental-strip-types --no-warnings src/components/moderatorPanel/configPayload.test.ts`, and `node --experimental-strip-types --no-warnings src/components/instances/taskState.test.ts`. A synthetic browser smoke with mocked responses observed staff main/own/other sections, per-card shutdown displays and controls, active-task transitions, and recovery after injected task-poll and instance-list errors. It was not a live-service test.

## Instance is not ready

Check serialized readiness/lifecycle values, current task state, and authorized operation/download logs. A successful enqueue does not prove installation completed. Preset, start-script and log paths are checked against the current snapshot and owner-specific trusted root; unsafe saved references fail closed for operator review. For download status, inspect whether the bound task is active or returns static `REQUIRES_ATTENTION`; attention is not a terminal failure or proof the process ended.

## Download is pending, duplicated, or requires attention

The preliminary SteamCMD connection check allows 60 seconds. An attention state shortly after that interval can be consistent with a connection-check timeout, but elapsed time and cleanup uncertainty alone do not prove the triggering cause. Preserve diagnostic evidence and do not infer process exit from timing.

The worker uses a durable task binding, current claim, and renewable owner-token lease. A pending/null backend result can remain nonterminal. Persisted attention returns static `REQUIRES_ATTENTION`; it is nonterminal and does not prove the worker or process ended. Same-instance unfinished work reuses the existing task ID without preflight or redispatch; lifecycle/global conflicts return static HTTP 409; only new admissions run config/preset/disk preflight under the lifecycle mutex before binding creation. Any terminal backend state on an unfinished download is persisted as `worker_state_unverified` attention under the same coordinator used for worker claims. A later delivery is rejected before claim or readiness mutation. Do not clear Redis keys, reset claims, remove a workspace, or start another worker based on age, lease expiry, backend state, or a missing cache key.

Administrators with host and database access can inspect current attention records without modifying them using `python manage.py download_attention` from the backend directory, or add `--history` to include resolved records. Output contains task/instance IDs, reason and creation time, but no workspace paths. `process_cleanup_unconfirmed` means process or output-reader cleanup could not be verified; `worker_state_unverified` means worker state was not verified. Neither identifies the triggering error by itself.

To retire one specific reservation, first independently verify that every download worker and associated SteamCMD process is stopped, cannot resume, and no other host or external writer uses the shared files. Keep workers stopped throughout the repair, preserve evidence, and ensure a current database backup. Run `python manage.py resolve_download_attention TASK_ID` for a dry run, then `python manage.py resolve_download_attention TASK_ID --apply --confirm-quiescent`. The confirmation is an operator attestation, not an automatic process check. The command takes the lifecycle lock, rejects non-download, finished, superseded or non-attention tasks, and sets only `superseded_at`; it retains the reason and workspace evidence and fences late delivery. It does not touch Redis, files, process state, or instance readiness. Restart the download worker only after successful repair. Existing reserved messages may still be delivered, but their retired binding cannot be claimed. A different unfinished download may still block admission.

## Shared mod update requires attention

An item marked `infrastructure_failure` means the worker caught an ordinary download exception and restored the previous mod. The Celery worker logger `main.mod_updates` emits a best-effort `Shared mod update infrastructure failure` record containing a fixed stage and a sanitized exception category or errno. This diagnostic excludes exception messages and paths; logging failure can leave it absent. Share only that diagnostic record, not full logs or configuration. The record identifies the failing phase, not necessarily the underlying cause.

From the backend directory, `python manage.py mod_update_attention` lists unfinished jobs and their item states without host paths. An unfinished job fences starts, instance downloads, and further updates. Secure backups currently require Linux; on other platforms the worker fails closed before moving mod data and leaves attention.

History and detail reads also mark an unfinished job as attention when the Celery state is terminal, the queued job is older than 15 minutes, or the claimed job is older than 24 hours. This keeps the fence in place; it does not establish that a worker or process has stopped.

An authorized operator must independently stop and prevent resumption of all relevant workers and SteamCMD processes, preserve evidence, and inspect and repair the mod filesystem before retiring a fence. Backup evidence, when present, is under the configured mod root as `.asm-mod-update-<job UUID>-<item id>/payload`. A restore refuses to replace an occupied mod directory; do not remove either copy until the correct recovery is established. The application does not verify external writers or automatically repair files.

Run `python manage.py resolve_mod_update_attention <job UUID>` for a dry run. After verifying quiescence and filesystem safety, use `python manage.py resolve_mod_update_attention <job UUID> --apply --confirm-quiescent --confirm-filesystem-safe`. Both flags are operator attestations. Applying marks pending/running items failed and the job finished; it does not move or delete files or stop processes. Keep workers stopped until repair and retirement are complete.

## Server will not start

Confirm the instance is in `stopped`, has required installed mods, and has valid preset/start/log references. A start reservation may still fail because the configured Arma path, script permission, content, port, or log path is unavailable. If state is `unknown` or process identity is uncertain, do not retry starts or use a PID-only repair.

## Server will not stop

Before signaling the direct/discovered root, the lifecycle checks the run/task reservation, process marker, PID birth time, and persisted expected executable; UDP port discovery is only candidate evidence. Descendant candidates are checked by birth time, marker, and verified ancestry, not by comparing each child's executable with the root's. A root mismatch or unverifiable identity leaves the instance unknown and sends no signal. Legacy rows without verified identity remain unknown. Do not run ad-hoc kill commands; contact an authorized host operator.

Before any manual recovery, the operator must verify worker quiescence and the current run identity through approved operations. Do not reset a claim, remove cache state, or delete files while a matching process may still be alive. There is no reset endpoint.

## Instance deletion, preset replacement, or user deletion fails

After an offline Arma directory relocation, changing the configured root alone leaves instance start and profile configuration references pointing at the old root. The `relocate_arma_paths` command supports a dry run and an explicit transactional reference update under the offline constraints in [files and missions](domain/files-and-missions.md); it does not handle mounts, configuration, scripts, or service quiescence.

The accepted storage service fails closed for active/uncertain work and avoids autostop. A preset replacement restores the previous file/metadata only when precommit compensation succeeds and verifies it. Failed or uncertain restoration/cleanup may leave unresolved public paths or private stage/backup evidence; the journal raises `ManagedFileRollbackError` and retains repair evidence where available. A single model deletion through the service is supported; bulk deletion is not. A cleanup-pending summary and static administrator warning are path-free. Verified successful compensation may leave an empty validated user log parent; regression results do not prove that every rollback succeeds cleanly. Escalate uncertain cleanup evidence to an authorized operator; do not manually remove files until database commit and process quiescence are verified.

## Logs are missing

The instance log is separate from application operation logs. Check the authorized API response, current instance binding, and whether a validated log exists. Unsafe saved references require operator review. First-start log bytes are journal-staged. Regression cases verified removal/restoration only after successful compensation; if compensation is uncertain, unresolved destinations or private stage/backup evidence may remain. An empty validated per-user log parent may remain after successful compensation. Operation logs are written immediately and have no automatic rotation; protect them and follow an authorized retention procedure.

## Mission replacement is unexpected

Uploading a `.pbo` with the same stored filename replaces the existing mission only for staff and when no instance has `is_running=true`. There is no version history or uploader relation.

## Inspect and repair instance lifecycle attention

These commands inspect host process metadata. Obtain operational authorization required by repository rules before using them on real data. Examples use a synthetic instance ID; substitute the authorized target. Do not execute them as automated checks against production settings.

```text
python manage.py instance_attention 123
python manage.py resolve_instance_attention 123
python manage.py resolve_instance_attention 123 --apply --confirm-quiescent --expect <fingerprint-from-dry-run>
```

Inspection and default resolution are read-only JSON proposals. `action` is `none`, `correct_identity`, `recover_live`, or `clear_exited_run`; `target_state` shows the proposed transition. Reasons distinguish missing identity, inaccessible/mismatched identity, executable mismatch, ambiguous candidate, pending lifecycle work, verified shell child, verified UDP candidate, confirmed exit and missing timeout. Output excludes paths, full environments, command lines and raw exception text. The fingerprint covers the current run, identity, deadline, administrative classification, port and task history.

Before apply, independently establish that conflicting lifecycle workers and admission cannot resume; Arma need not be stopped for identity correction. Attestation is an operator assertion, not a process-quiescence test. Apply requires the dry-run fingerprint, acquires the lifecycle coordinator and row lock, checks database/task changes, and freshly verifies processes. A process observation from the dry run is never used as authority. Changed state requires fresh inspection; uncertain processes refuse repair. Reapplying an already recorded transition is a no-op while its resulting state is unchanged.

Unfinished, non-superseded START/STOP bindings block repair, whether claimed or unclaimed. The tool does not delete or supersede them; investigate conflicting work separately. Verified live correction preserves run/task claims. Ordinary instances missing deadline or timeout task ID retain unknown and must be stopped explicitly through the existing guarded stop reservation/dispatch workflow after authorization. Neither inspection nor repair starts or stops Arma or contacts Celery. Confirmed-exit cleanup requires saved-birth disappearance plus repeated independent UDP absence; PID reuse and denied inspection never authorize cleanup. Old timeout messages become stale by run fencing.

Successful changes retain before/after evidence in `InstanceLifecycleRepair`, including task history and an executable digest. Audit evidence is administrative data and is removed when its instance is deleted. Inspection of healthy/non-unknown rows reports `not_unknown` without offering repair.
