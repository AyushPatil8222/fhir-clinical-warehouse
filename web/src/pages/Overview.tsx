import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiClient, type OverviewResponse } from "../api/client";
import { EmptyState, ErrorState, KpiCard, LoadingState } from "../components/StateViews";

export function Overview() {
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiClient.getOverview());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) return <LoadingState />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return <EmptyState message="No overview metrics available." />;

  const chronicData = [
    { condition: "Hypertension", patients: data.chronic_prevalence.hypertension },
    { condition: "Diabetes", patients: data.chronic_prevalence.diabetes },
    { condition: "CKD", patients: data.chronic_prevalence.ckd },
    { condition: "COPD", patients: data.chronic_prevalence.copd },
  ];

  return (
    <div>
      <div className="page-header">
        <div>
          <h2>Clinical Warehouse Overview</h2>
          <p className="page-subtitle">
            Synthetic Synthea FHIR R4 cohort summary across Bronze, Silver, and Gold layers
          </p>
        </div>
      </div>

      <div className="kpi-grid">
        <KpiCard
          label="Total Patients"
          value={data.total_patients.toLocaleString()}
          sub={`${data.deceased_patients.toLocaleString()} deceased`}
        />
        <KpiCard
          label="Total Encounters"
          value={data.total_encounters.toLocaleString()}
          sub={`${data.inpatient_encounters.toLocaleString()} inpatient`}
        />
        <KpiCard
          label="30-Day Readmission Rate"
          value={`${data.readmit_rate_pct.toFixed(2)}%`}
          sub={`${data.readmissions_30d} / ${data.eligible_discharges} eligible (${data.transfers} transfers excl.)`}
        />
        <KpiCard
          label="Observations"
          value={data.total_observations.toLocaleString()}
          sub="Flattened including BP components"
        />
      </div>

      <div className="card">
        <h3>Chronic Disease Prevalence (Patients)</h3>
        <div style={{ width: "100%", height: 300 }}>
          <ResponsiveContainer>
            <BarChart data={chronicData} margin={{ top: 10, right: 20, left: 0, bottom: 10 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="condition" />
              <YAxis allowDecimals={false} />
              <Tooltip />
              <Bar dataKey="patients" name="Patients" fill="#0f62fe" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
