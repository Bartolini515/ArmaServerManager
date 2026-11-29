export type ModUpdateItemStatus = "pending" | "running" | "succeeded" | "failed" | "skipped";
export interface ModUpdateItem {
	mod_id: string;
	status: ModUpdateItemStatus;
	reason: string;
}
export interface ModUpdateJob {
	id: string;
	scope: "single" | "all";
	status: "queued" | "running" | "succeeded" | "failed" | "attention";
	actor: string | null;
	created_at: string;
	finished_at: string | null;
	total_count: number;
	succeeded_count: number;
	failed_count: number;
	skipped_count: number;
	items: ModUpdateItem[];
}
export function isValidWorkshopId(value: string): boolean {
	return value.length <= 255 && /^[0-9]+$/.test(value) && !/[\r\n]/.test(value);
}
export function partitionUpdateItems(items: ModUpdateItem[]) {
	return {
		failed: items.filter(item => item.status === "failed"),
		succeeded: items.filter(item => item.status === "succeeded"),
		skipped: items.filter(item => item.status === "skipped"),
		pending: items.filter(item => item.status === "pending" || item.status === "running"),
	};
}

export function reasonLabel(reason: string): string {
	const labels: Record<string, string> = {
		unsupported_entry: "Nieobsługiwany wpis",
		download_failed: "Pobieranie nie powiodło się",
		infrastructure_failure: "Błąd infrastruktury pobierania",
		not_attempted: "Nie podjęto próby aktualizacji",
		recovery_required: "Wymagana interwencja administratora",
	};
	return reason ? (labels[reason] ?? "Szczegóły niedostępne") : "";
}
