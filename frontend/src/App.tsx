import { Routes, Route, Outlet, useLocation } from "react-router";
import "./App.css";
import "./index.css";
import CssBaseline from "@mui/material/CssBaseline";
import { AdapterDateFns } from "@mui/x-date-pickers/AdapterDateFnsV3";
import { LocalizationProvider } from "@mui/x-date-pickers";
import { de } from "date-fns/locale";
import { plPL } from "@mui/x-date-pickers/locales";
import Login from "./components/auth/Login";
import ChangePassword from "./components/auth/ChangePassword";
import Navbar from "./components/navbar/Navbar";
import ProtectedRoutes from "./components/ProtectedRoutes";
import Dashboard from "./components/dashboard/Dashboard";
import Account from "./components/account/Account";
import Instances from "./components/instances/Instances";
import ModeratorPanelConfiguration from "./components/moderatorPanel/ModeratorPanelConfiguration";
import ModeratorPanelDataManagement from "./components/moderatorPanel/ModeratorPanelDataManagement";
import Missions from "./components/missions/Missions";
import Settings from "./components/settings/Settings";
import ModUpdates from "./components/moderatorPanel/ModUpdates";

function ProtectedNavigationShell() {
	return <Navbar content={<Outlet />} />;
}

export default function App() {
	const location = useLocation();
	const noNavbar =
		location.pathname === "/" ||
		location.pathname === "/change_password";

	return (
		<LocalizationProvider
			dateAdapter={AdapterDateFns}
			adapterLocale={de}
			localeText={
				plPL.components.MuiLocalizationProvider.defaultProps.localeText
			}
		>
			<CssBaseline />
			{noNavbar ? (
				<Routes>
					<Route path="/" element={<Login />} />
					<Route path="/change_password" element={<ChangePassword />} />
				</Routes>
			) : (
				<Routes>
					<Route element={<ProtectedRoutes />}>
						<Route element={<ProtectedNavigationShell />}>
							<Route path="/dashboard" element={<Dashboard />} />
							<Route path="/account" element={<Account />} />
							<Route path="/settings" element={<Settings />} />
							<Route path="/instances" element={<Instances />} />
							<Route path="/missions" element={<Missions />} />
							<Route path="/moderator_panel_mod_updates" element={<ModUpdates />} />
							<Route
								path="/moderator_panel_data_management"
								element={<ModeratorPanelDataManagement />}
							/>
							<Route
								path="/moderator_panel_config"
								element={<ModeratorPanelConfiguration />}
							/>
						</Route>
					</Route>
				</Routes>
			)}
		</LocalizationProvider>
	);
}
