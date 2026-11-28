import { isValidWorkshopId, partitionUpdateItems, reasonLabel } from "./modUpdateState.ts";

function assert(condition: boolean, message: string): void {
	if (!condition) throw new Error(message);
}
assert(isValidWorkshopId("123456"), "ASCII digits must be accepted");
for (const invalid of ["", "12 3", "１２３", "-1", "1.0", "123\n", "1".repeat(256)]) {
	assert(!isValidWorkshopId(invalid), `Invalid Workshop ID accepted: ${JSON.stringify(invalid)}`);
}
const groups = partitionUpdateItems([
	{ mod_id: "1", status: "succeeded", reason: "" },
	{ mod_id: "2", status: "skipped", reason: "Pomijany" },
	{ mod_id: "3", status: "failed", reason: "Błąd" },
	{ mod_id: "4", status: "running", reason: "" },
]);
assert(groups.failed[0]?.mod_id === "3", "failed IDs must appear in the failed group");
assert(groups.succeeded[0]?.mod_id === "1", "successful IDs must appear in the successful group");
assert(groups.skipped[0]?.mod_id === "2", "skipped entries must be retained");
assert(groups.pending[0]?.mod_id === "4", "in-progress entries must be retained");
console.log("Mod update state tests passed.");

assert(reasonLabel("unsupported_entry") === "Nieobsługiwany wpis", "known skip reason should be translated");
assert(reasonLabel("unexpected sensitive value") === "Szczegóły niedostępne", "unknown reason must not be displayed");
assert(reasonLabel("infrastructure_failure") === "Błąd infrastruktury pobierania", "infrastructure failures should be explained");
