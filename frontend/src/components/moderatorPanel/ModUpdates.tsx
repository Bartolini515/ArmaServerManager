import { useEffect, useState } from "react";
import { Alert, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, Divider, IconButton, LinearProgress, List, ListItem, ListItemButton, ListItemText, TextField, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import AxiosInstance from "../AxiosInstance";
import { useAuth } from "../../contexts/AuthContext";
import { getApiErrorData, getApiErrorStatus } from "../../util/api-error";
import { modUpdateAdmissionMessage } from "./modUpdateAdmission";
import { isValidWorkshopId, partitionUpdateItems, reasonLabel } from "./modUpdateState";
import type { ModUpdateItem, ModUpdateJob } from "./modUpdateState";

const statusLabels: Record<ModUpdateJob["status"], string> = {
	queued: "W kolejce", running: "W trakcie", succeeded: "Zakończono", failed: "Błąd", attention: "Wymaga uwagi",
};
const dateLabel = (value: string | null) => value ? new Date(value).toLocaleString("pl-PL") : "—";
const countLabel = (job: ModUpdateJob) => `${job.succeeded_count}/${job.total_count}`;

function ItemGroup({ title, items }: { title: string; items: ModUpdateItem[] }) {
	return <Box sx={{ mt: 2 }}>
		<Typography variant="subtitle1" sx={{ fontWeight: "bold" }}>{title} ({items.length})</Typography>
		{items.length === 0 ? <Typography color="text.secondary">Brak</Typography> :
			<List dense>{items.map((item, index) => <ListItem key={`${item.mod_id}-${index}`}><ListItemText primary={item.mod_id} secondary={reasonLabel(item.reason) || undefined} /></ListItem>)}</List>}
	</Box>;
}

export default function ModUpdates() {
	const { isAdmin } = useAuth();
	const [jobs, setJobs] = useState<ModUpdateJob[]>([]);
	const [loaded, setLoaded] = useState(false);
	const [loadError, setLoadError] = useState("");
	const [revision, setRevision] = useState(0);
	const [dialog, setDialog] = useState<"single" | "all" | null>(null);
	const [modId, setModId] = useState("");
	const [busy, setBusy] = useState(false);
	const [submitError, setSubmitError] = useState("");
	const [selectedId, setSelectedId] = useState<string | null>(null);
	const [detail, setDetail] = useState<ModUpdateJob | null>(null);
	const [detailError, setDetailError] = useState("");

	useEffect(() => {
		if (!isAdmin) return;
		let cancelled = false;
		let timer: ReturnType<typeof setTimeout>;
		const poll = async () => {
			try {
				const response = await AxiosInstance.get<ModUpdateJob[]>("mod-updates/");
				if (!cancelled) { setJobs(response.data); setLoaded(true); setLoadError(""); }
			} catch {
				if (!cancelled) setLoadError("Nie udało się pobrać historii aktualizacji. Ponawiamy próbę.");
			} finally {
				if (!cancelled) timer = setTimeout(() => { void poll(); }, 3000);
			}
		};
		void poll();
		return () => { cancelled = true; clearTimeout(timer); };
	}, [isAdmin, revision]);

	useEffect(() => {
		if (!isAdmin || selectedId === null) return;
		let cancelled = false;
		let timer: ReturnType<typeof setTimeout>;
		setDetail(null); setDetailError("");
		const poll = async () => {
			try {
				const response = await AxiosInstance.get<ModUpdateJob>(`mod-updates/${selectedId}/`);
				if (!cancelled) { setDetail(response.data); setDetailError(""); }
			} catch {
				if (!cancelled) setDetailError("Nie udało się pobrać szczegółów. Ponawiamy próbę.");
			} finally {
				if (!cancelled) timer = setTimeout(() => { void poll(); }, 3000);
			}
		};
		void poll();
		return () => { cancelled = true; clearTimeout(timer); };
	}, [isAdmin, selectedId]);

	const submit = async () => {
		if (!dialog || busy || (dialog === "single" && !isValidWorkshopId(modId))) return;
		setBusy(true); setSubmitError("");
		try {
			await AxiosInstance.post("mod-updates/", dialog === "single" ? { scope: "single", mod_id: modId } : { scope: "all" });
			setDialog(null); setModId(""); setLoaded(false); setRevision(value => value + 1);
		} catch (error: unknown) {
			setSubmitError(modUpdateAdmissionMessage(getApiErrorStatus(error), getApiErrorData(error)));
			setRevision(value => value + 1);
		} finally { setBusy(false); }
	};
	if (!isAdmin) return <Alert severity="error">Brak dostępu do aktualizacji modów.</Alert>;
	const active = jobs.some(job => job.status === "queued" || job.status === "running");
	const attention = jobs.some(job => job.status === "attention" && !job.finished_at);
	const groups = detail ? partitionUpdateItems(detail.items) : null;
	return <Box sx={{ boxShadow: 3, p: "20px" }}>
		<Typography variant="h5" align="center" sx={{ mb: 2 }}>Aktualizacja modów</Typography>
		<Box sx={{ display: "flex", justifyContent: "space-evenly", flexDirection: { xs: "column", sm: "row" }, gap: 2, mb: 3, "& > *": { sm: { flex: "1 1 50%", maxWidth: "calc(50% - 20px)" } } }}>
			<Button variant="outlined" disabled={!loaded || !!loadError || active || attention} onClick={() => { setSubmitError(""); setDialog("single"); }}>Aktualizuj jeden mod</Button>
			<Button variant="outlined" disabled={!loaded || !!loadError || active || attention} onClick={() => { setSubmitError(""); setDialog("all"); }}>Aktualizuj wszystkie mody</Button>
		</Box>
		{loadError && <Alert severity="warning">{loadError}</Alert>}
		{attention && <Alert severity="error">Aktualizacja wymaga uwagi administratora. Kolejne operacje są wstrzymane do czasu rozwiązania problemu.</Alert>}
		{active && <Box role="status" sx={{ my: 2 }}><Typography>Aktualizacja w toku</Typography><LinearProgress /></Box>}
		<Typography variant="h6">Historia aktualizacji (ostatnie 100)</Typography>
		{loaded && jobs.length === 0 && <Typography color="text.secondary">Brak aktualizacji.</Typography>}
		<List>{jobs.map(job => <ListItemButton key={job.id} onClick={() => setSelectedId(job.id)}><ListItemText primary={`${dateLabel(job.created_at)} — ${countLabel(job)}`} secondary={`${job.scope === "single" ? "Jeden mod" : "Wszystkie mody"} · ${statusLabels[job.status]}`} /></ListItemButton>)}</List>
		<Dialog open={dialog !== null} onClose={() => { if (!busy) setDialog(null); }} fullWidth maxWidth="sm">
			<DialogTitle sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 2 }}>
				{dialog === "single" ? "Aktualizuj jeden mod" : "Aktualizuj wszystkie mody"}
				<IconButton aria-label="Zamknij" disabled={busy} onClick={() => setDialog(null)}><CloseIcon sx={{ color: "red" }} /></IconButton>
			</DialogTitle>
			<DialogContent>
				{dialog === "single" ? <TextField autoFocus fullWidth margin="normal" label="ID moda Workshop" value={modId} onChange={event => setModId(event.target.value)} error={modId.length > 0 && !isValidWorkshopId(modId)} helperText="Wpisz wyłącznie cyfry 0–9." inputProps={{ inputMode: "numeric" }} /> : <Typography>Czy na pewno rozpocząć aktualizację wszystkich modów?</Typography>}
				{submitError && <Alert severity="error" sx={{ mt: 2 }}>{submitError}</Alert>}
			</DialogContent>
			<DialogActions><Button disabled={busy || (dialog === "single" && !isValidWorkshopId(modId))} onClick={() => { void submit(); }}>Rozpocznij</Button></DialogActions>
		</Dialog>
		<Dialog open={selectedId !== null} onClose={() => setSelectedId(null)} fullWidth maxWidth="sm">
			<DialogTitle sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 2 }}>
				Szczegóły aktualizacji
				<IconButton aria-label="Zamknij" onClick={() => setSelectedId(null)}><CloseIcon sx={{ color: "red" }} /></IconButton>
			</DialogTitle>
			<DialogContent>
				{detailError && <Alert severity="warning">{detailError}</Alert>}
				{detail && groups ? <>
					<Box sx={{ mb: 4 }}>
						{[
							["Rozpoczęto", dateLabel(detail.created_at)],
							["Zakończono", dateLabel(detail.finished_at)],
							["Tryb", detail.scope === "single" ? "Jeden mod" : "Wszystkie mody"],
							["Status", statusLabels[detail.status]],
							["Użytkownik", detail.actor ?? "—"],
							["Aktualizacja", countLabel(detail)],
							["Błędy", detail.failed_count],
							["Pominięte", detail.skipped_count],
						].map(([label, value], index) => <Box key={label}>
							{index > 0 && <Divider />}
							<Typography sx={{ py: 1 }}><Box component="span" sx={{ fontWeight: "bold" }}>{label}:</Box> {value}</Typography>
						</Box>)}
					</Box>
					<ItemGroup title="Nieudane" items={groups.failed} /><ItemGroup title="Zaktualizowane" items={groups.succeeded} /><ItemGroup title="Pominięte" items={groups.skipped} /><ItemGroup title="Oczekujące lub w trakcie" items={groups.pending} />
				</> : !detailError && <Typography>Ładowanie...</Typography>}
			</DialogContent>
		</Dialog>
	</Box>;
}
