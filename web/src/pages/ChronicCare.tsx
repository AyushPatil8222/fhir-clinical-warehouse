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
import { apiClient, type ChronicCareResponse } from "../api/client";
import { EmptyState, ErrorState, KpiCard, LoadingState } from "../components/StateViews";

export function ChronicCare() {
  const [data, setData] = useState<ChronicCareResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiClient.getChronicCare());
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
  if (!data) return <EmptyState message="No chronic-care metrics available." />;

  return (
    <div>
      <div className="page-header">
        <div>
          <h2>Chronic Care Management</h2>
          <p className="page-subtitle">
            Latest HbA1c within 12 months (LOINC 4548-4) and paired BP readings (8480-6 / 8462-4)
          </p>
        </div>
      </div>

      <div className="kpi-grid">
        <KpiCard
          label="Diabetics with HbA1c > 8%"
          value={
            data.diabetes_with_hba1c_12m > 0 ? `${data.pct_hba1c_gt_8.toFixed(2)}%` : "N/A"
          }
          sub={`${data.diabetes_hba1c_gt_8} / ${data.diabetes_with_hba1c_12m} tested (${data.diabetes_total} total)`}
        />
        <KpiCard
          label="BP Control (< 140/90)"
          value={data.bp_cohort_total > 0 ? `${data.pct_bp_controlled.toFixed(2)}%` : "N/A"}
          sub={`${data.bp_controlled_count} / ${data.bp_cohort_total} diabetes/HTN patients`}
        />
        <KpiCard
          label="Avg Diabetes HbA1c"
          value={data.avg_hba1c_diabetes !== null ? `${data.avg_hba1c_diabetes}%` : "N/A"}
          sub="Last 12 months"
        />
        <KpiCard
          label="Avg BMI / Avg eGFR"
          value={`${data.avg_bmi ?? "N/A"} / ${data.avg_egfr ?? "N/A"}`}
          sub="kg/m2 and mL/min/1.73m2"
        />
      </div>

      <div className="grid-2">
        <div className="card">
          <h3>Diabetes HbA1c Distribution (Last 12 Months)</h3>
          {data.hba1c_distribution.length === 0 ? (
            <EmptyState message="No recent HbA1c observations found." />
          ) : (
            <div style={{ width: "100%", height: 280 }}>
              <ResponsiveContainer>
                <BarChart
                  data={data.hba1c_distribution}
                  margin={{ top: 10, right: 20, left: 0, bottom: 10 }}
                >
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="bucket" />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="patient_count" name="Patients" fill="#198754" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="card">
          <h3>BP Control (&lt; 140/90) by Cohort</h3>
          {data.bp_by_cohort.length === 0 ? (
            <EmptyState message="No paired blood pressure readings found." />
          ) : (
            <div style={{ width: "100%", height: 280 }}>
              <ResponsiveContainer>
                <BarChart
                  data={data.bp_by_cohort}
                  margin={{ top: 10, right: 20, left: 0, bottom: 10 }}
                >
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="cohort" />
                  <YAxis unit="%" domain={[0, 100]} />
                  <Tooltip
                    formatter={(value: number) => [`${value.toFixed(2)}%`, "BP Controlled"]}
                  />
                  <Bar
                    dataKey="pct_controlled"
                    name="BP Controlled (%)"
                    fill="#0f62fe"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
