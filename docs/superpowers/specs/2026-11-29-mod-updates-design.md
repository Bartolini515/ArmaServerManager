# Shared mod updates design

Staff need to refresh installed Workshop mods independently of an instance preset. The operation must preserve recoverability and prevent servers and other downloads from using shared files while an update is active or needs attention.

## Scope and approach

The approved approach updates one installed ASCII numeric Workshop ID or all direct numeric regular directories in the shared mod directory. The staff interface confirms an all-mods operation. A durable job records per-mod progress, results, actor, timestamps, counts, and reasons. History retains the most recent 100 resolved terminal jobs while protecting active and attention jobs.

For each mod, move the existing directory to a secure backup on the same filesystem, download fresh content, and remove the backup on success. Restore the original on failure. Continue to the next mod only when restoration is verified; abort on infrastructure failure or uncertain restoration and mark remaining IDs failed. All instances must be stopped before admission. Starts, downloads, and other updates remain blocked while an update is active or requires attention.

An offline inspection and operator-attested resolution workflow follows the existing download-attention safety model. It must not infer process quiescence from elapsed time or task state. Staff can inspect history and details with failed entries first.

The implementation uses the existing Django/DRF, Celery, filesystem, and React stack without new production dependencies. Real services, secrets, and production data are outside this work. The decision to use backup-and-restore was approved; alternative approaches were not retained in this record.
