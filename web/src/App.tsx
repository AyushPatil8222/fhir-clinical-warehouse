import { HashRouter, NavLink, Route, Routes } from "react-router-dom";
import { isLiveApiMode } from "./api/client";
import { ChronicCare } from "./pages/ChronicCare";
import { DataQuality } from "./pages/DataQuality";
import { Overview } from "./pages/Overview";
import { Readmissions } from "./pages/Readmissions";

export function App() {
  const liveMode = isLiveApiMode();

  return (
    <HashRouter>
      <div className="layout">
        <header className="topbar">
          <div className="brand">
            <h1>FHIR Clinical Data Warehouse</h1>
            <span className="mode-pill">
              {liveMode ? "Live API (DuckDB)" : "Demo Data (Static JSON)"}
            </span>
          </div>
          <nav className="nav-links" aria-label="Primary">
            <NavLink to="/" end>
              Overview
            </NavLink>
            <NavLink to="/readmissions">Readmissions</NavLink>
            <NavLink to="/chronic-care">Chronic Care</NavLink>
            <NavLink to="/data-quality">Data Quality</NavLink>
          </nav>
        </header>
        <main className="main-content">
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/readmissions" element={<Readmissions />} />
            <Route path="/chronic-care" element={<ChronicCare />} />
            <Route path="/data-quality" element={<DataQuality />} />
          </Routes>
        </main>
      </div>
    </HashRouter>
  );
}

export default App;
