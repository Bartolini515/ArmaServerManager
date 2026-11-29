export function modUpdateAdmissionMessage(status: number | undefined, data: unknown): string {
	if (status === 409 && typeof data === "object" && data !== null && !Array.isArray(data) && "code" in data && data.code === "instances_not_stopped") {
		return "Nie można zaktualizować modów, ponieważ co najmniej jedna instancja jest uruchomiona lub nie została zatrzymana. Zatrzymaj wszystkie instancje i spróbuj ponownie.";
	}
	return "Nie udało się rozpocząć aktualizacji modów.";
}
