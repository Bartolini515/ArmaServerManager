import { modUpdateAdmissionMessage } from "./modUpdateAdmission.ts";

function equal(actual: string, expected: string, message: string): void {
	if (actual !== expected) throw new Error(`${message}: expected ${expected}, got ${actual}`);
}
const blocked = "Nie można zaktualizować modów, ponieważ co najmniej jedna instancja jest uruchomiona lub nie została zatrzymana. Zatrzymaj wszystkie instancje i spróbuj ponownie.";
const fallback = "Nie udało się rozpocząć aktualizacji modów.";
equal(modUpdateAdmissionMessage(409, { code: "instances_not_stopped" }), blocked, "non-stopped instances explain the block");
equal(modUpdateAdmissionMessage(409, { code: "busy", message: "unsafe detail" }), fallback, "other conflicts must not be attributed to running instances");
equal(modUpdateAdmissionMessage(400, { code: "instances_not_stopped" }), fallback, "unexpected statuses must not impersonate admission conflicts");
equal(modUpdateAdmissionMessage(409, { code: "unknown", message: "unsafe detail" }), fallback, "unknown server content must not be exposed");
equal(modUpdateAdmissionMessage(undefined, undefined), fallback, "network failures use a safe fallback");
console.log("Mod update admission tests passed.");
