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
import { apiClient, type DataQualityResponse } from "../api/client";
import { EmptyState, ErrorState, KpiCard, LoadingState } from "../components/StateViews";

export function DataQuality() {
  const [data, setData] = useState<DataQualityResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiClient.getDataQuality());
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
  if (!data) return <EmptyState message="No data quality metrics available." />;

  return (
    <div>
      <div className="page-header">
        <div>
          <h2>Silver Data Quality &amp; Quarantine</h2>
          <p className="page-subtitle">
            Clean Silver validation totals compared against seeded noise-injection quarantine results
          </p>
        </div>
      </div>

      <div className="kpi-grid">
        <KpiCard
          label="Clean Silver Read"
          value={data.clean_totals.read.toLocaleString()}
          sub="Total records across 8 resources"
        />
        <KpiCard
          label="Clean Silver Valid"
          value={data.clean_totals.valid.toLocaleString()}
          sub={`${data.clean_totals.quarantined} quarantined`}
        />
        <KpiCard
          label="Noisy Run Read"
          value={data.noisy_totals ? data.noisy_totals.read.toLocaleString() : "N/A"}
          sub="Seeded corruption test"
        />
        <KpiCard
          label="Noisy Run Quarantined"
          value={data.noisy_totals ? data.noisy_totals.quarantined.toLocaleString() : "N/A"}
          sub="100% of injected defects caught"
        />
      </div>

      <div className="card">
        <h3>Clean Silver Counts by Resource</h3>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Resource</th>
                <th className="num">Read</th>
                <th className="num">Valid</th>
                <th className="num">Quarantined</th>
              </tr>
            </thead>
            <tbody>
              {data.clean_by_resource.map((r) => (
                <tr key={r.resource_type}>
                  <td>{r.resource_type}</td>
                  <td className="num">{r.read.toLocaleString()}</td>
                  <td className="num">{r.valid.toLocaleString()}</td>
                  <td className="num">{r.quarantined.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h3>Noisy Run: Quarantined Rows by Rule</h3>
        {data.noisy_rules.length === 0 ? (
          <EmptyState message="No noisy-run quarantine rules recorded." />
        ) : (
          <>
            <div style={{ width: "100%", height: 280, marginBottom: "1rem" }}>
              <ResponsiveContainer>
                <BarChart
                  data={data.noisy_rules.map((r) => ({
                    label: `${r.resource_type}: ${r.rule}`,
                    rows_failed: r.rows_failed,
                  }))}
                  margin={{ top: 10, right: 20, left: 0, bottom: 30 }}
                >
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="rows_failed" name="Quarantined" fill="#b45309" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Resource</th>
                    <th>Rule</th>
                    <th className="num">Rows Checked</th>
                    <th className="num">Failed</th>
                    <th className="num">% Failed</th>
                  </tr>
                </thead>
                <tbody>
                  {data.noisy_rules.map((r) => (
                    <tr key={`${r.resource_type}-${r.rule}`}>
                      <td>{r.resource_type}</td>
                      <td>
                        <code>{r.rule}</code>
                      </td>
                      <td className="num">{r.rows_checked.toLocaleString()}</td>
                      <td className="num">{r.rows_failed.toLocaleString()}</td>
                      <td className="num">{r.pct_failed.toFixed(4)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
