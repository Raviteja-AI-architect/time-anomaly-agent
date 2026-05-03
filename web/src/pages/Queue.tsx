import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertPage, AlertSummary, listAlerts } from "../api/client";

const STATE_OPTIONS = ["", "detected", "AGENT_PROCESSING", "HITL_PENDING", "CLOSED"];
const SEVERITY_OPTIONS = ["", "LOW", "MEDIUM", "HIGH", "CRITICAL"];

function severityClass(s: string) {
  if (s === "CRITICAL" || s === "HIGH") return "text-red-700 font-semibold";
  if (s === "MEDIUM") return "text-yellow-700";
  return "text-gray-600";
}

function ageClass(hours: number) {
  if (hours > 48) return "bg-red-100 text-red-800";
  if (hours > 24) return "bg-yellow-100 text-yellow-800";
  return "bg-green-100 text-green-800";
}

function formatAge(hours: number) {
  if (hours < 1) return `${Math.round(hours * 60)}m`;
  if (hours < 24) return `${Math.round(hours)}h`;
  return `${Math.round(hours / 24)}d`;
}

export default function Queue() {
  const nav = useNavigate();
  const [page, setPage] = useState<AlertPage | null>(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [stateFilter, setStateFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    setError(null);
    listAlerts({
      state: stateFilter || undefined,
      severity: severityFilter || undefined,
      page: currentPage,
      page_size: 25,
    })
      .then(setPage)
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [currentPage, stateFilter, severityFilter]);

  function logout() {
    localStorage.removeItem("hitl_token");
    localStorage.removeItem("hitl_role");
    nav("/login");
  }

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-white shadow-sm px-6 py-3 flex items-center justify-between">
        <h1 className="text-lg font-semibold text-gray-800">Alert Queue</h1>
        <button onClick={logout} className="text-sm text-gray-500 hover:text-gray-800">
          Sign out
        </button>
      </header>

      <div className="max-w-6xl mx-auto px-4 py-6">
        {/* Filters */}
        <div className="flex gap-3 mb-4">
          <select
            value={stateFilter}
            onChange={(e) => { setStateFilter(e.target.value); setCurrentPage(1); }}
            className="border border-gray-300 rounded px-3 py-1.5 text-sm"
          >
            {STATE_OPTIONS.map((s) => (
              <option key={s} value={s}>{s || "All states"}</option>
            ))}
          </select>
          <select
            value={severityFilter}
            onChange={(e) => { setSeverityFilter(e.target.value); setCurrentPage(1); }}
            className="border border-gray-300 rounded px-3 py-1.5 text-sm"
          >
            {SEVERITY_OPTIONS.map((s) => (
              <option key={s} value={s}>{s || "All severities"}</option>
            ))}
          </select>
          {page && (
            <span className="ml-auto text-sm text-gray-500 self-center">
              {page.total} alert{page.total !== 1 ? "s" : ""}
            </span>
          )}
        </div>

        {error && <p className="text-red-600 text-sm mb-3">{error}</p>}

        <div className="bg-white shadow rounded-lg overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-gray-100 text-gray-600 text-left">
              <tr>
                <th className="px-4 py-3">Employee</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Severity</th>
                <th className="px-4 py-3">Period end</th>
                <th className="px-4 py-3">State</th>
                <th className="px-4 py-3">Age</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {loading && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-gray-400">
                    Loading…
                  </td>
                </tr>
              )}
              {!loading && page?.items.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-gray-400">
                    No alerts match the current filters.
                  </td>
                </tr>
              )}
              {!loading &&
                page?.items.map((a: AlertSummary) => (
                  <tr
                    key={a.id}
                    onClick={() => nav(`/alerts/${a.id}`)}
                    className="cursor-pointer hover:bg-blue-50 transition-colors"
                  >
                    <td className="px-4 py-3 font-medium text-gray-800">{a.candidate_name}</td>
                    <td className="px-4 py-3 text-gray-600">{a.alert_type}</td>
                    <td className={`px-4 py-3 ${severityClass(a.severity)}`}>{a.severity}</td>
                    <td className="px-4 py-3 text-gray-600">{a.pay_period_end}</td>
                    <td className="px-4 py-3">
                      <span className="inline-block bg-gray-100 text-gray-700 text-xs px-2 py-0.5 rounded">
                        {a.state}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`inline-block text-xs px-2 py-0.5 rounded ${ageClass(a.age_hours)}`}>
                        {formatAge(a.age_hours)}
                      </span>
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {page && page.pages > 1 && (
          <div className="flex gap-2 mt-4 justify-center">
            <button
              disabled={currentPage === 1}
              onClick={() => setCurrentPage((p) => p - 1)}
              className="px-3 py-1 text-sm border rounded disabled:opacity-40"
            >
              Prev
            </button>
            <span className="px-3 py-1 text-sm text-gray-600">
              {currentPage} / {page.pages}
            </span>
            <button
              disabled={currentPage === page.pages}
              onClick={() => setCurrentPage((p) => p + 1)}
              className="px-3 py-1 text-sm border rounded disabled:opacity-40"
            >
              Next
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
