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
import {
  apiClient,
  type ReadmissionGroupBy,
  type ReadmissionsResponse,
} from "../api/client";
import { EmptyState, ErrorState, LoadingState } from "../components/StateViews";

const LOW_N_THRESHOLD = 30;

export function Readmissions() {
  const [groupBy, setGroupBy] = useState<ReadmissionGroupBy>("condition");
  const [minN, setMinN] = useState<number>(0);
  const [data, setData] = useState<ReadmissionsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiClient.getReadmissions(groupBy));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  }, [groupBy]);

  useEffect(() => {
    void load();
  }, [load]);

  const filteredItems = (data?.items ?? []).filter((item) => item.eligible_discharges >= minN);

  return (
    <div>
      <div className="page-header">
        <div>
          <h2>30-Day Inpatient Readmissions</h2>
          <p className="page-subtitle">
            Excludes in-hospital deaths, &le;24h inter-facility transfers, and 30-day right-censored discharges
          </p>
        </div>
        <div className="controls">
          <label htmlFor="group-by-select">Group by:</label>
          <select
            id="group-by-select"
            value={groupBy}
            onChange={(e) => setGroupBy(e.target.value as ReadmissionGroupBy)}
          >
            <option value="condition">Chronic Condition</option>
            <option value="age_band">Age Band</option>
            <option value="year">Encounter Year</option>
          </select>

          <label htmlFor="min-n-select">Denominator:</label>
          <select
            id="min-n-select"
            value={minN}
            onChange={(e) => setMinN(Number(e.target.value))}
          >
            <option value={0}>All groups</option>
            <option value={30}>n &ge; 30 only</option>
          </select>
        </div>
      </div>

      {loading && <LoadingState />}
      {!loading && error && <ErrorState message={error} onRetry={load} />}
      {!loading && !error && filteredItems.length === 0 && (
        <EmptyState message="No readmission groups match the selected filter." />
      )}

      {!loading && !error && filteredItems.length > 0 && (
        <>
          <div className="card">
            <h3>30-Day Readmission Rate (%)</h3>
            <div style={{ width: "100%", height: 320 }}>
              <ResponsiveContainer>
                <BarChart data={filteredItems} margin={{ top: 10, right: 20, left: 0, bottom: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="group" />
                  <YAxis unit="%" />
                  <Tooltip
                    formatter={(value: number) => [`${value.toFixed(2)}%`, "Readmit Rate"]}
                  />
                  <Bar
                    dataKey="readmit_rate_pct"
                    name="Readmission Rate (%)"
                    fill="#0f62fe"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card">
            <h3>Breakdown Table</h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Group</th>
                    <th className="num">Readmissions</th>
                    <th className="num">Eligible Discharges (n)</th>
                    <th className="num">Rate (%)</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredItems.map((row) => (
                    <tr key={row.group}>
                      <td>
                        {row.group}
                        {row.eligible_discharges < LOW_N_THRESHOLD && (
                          <span className="badge-low-n" title="Small denominator (n < 30)">
                            Low n
                          </span>
                        )}
                      </td>
                      <td className="num">{row.readmissions_30d.toLocaleString()}</td>
                      <td className="num">{row.eligible_discharges.toLocaleString()}</td>
                      <td className="num">{row.readmit_rate_pct.toFixed(2)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
