import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertDetail as AlertDetailType,
  BteDeeplink,
  confirmBteAction,
  getAlert,
  getBteDeeplink,
  resolveAlert,
} from "../api/client";
import ConfirmModal from "../components/ConfirmModal";

type Modal =
  | { kind: "marked_dnw" }
  | { kind: "reversed_dnw" }
  | { kind: "resolve"; resolution: "MANUALLY_RESOLVED" | "PERMANENT_EXCEPTION" | "CYCLE_EXCEPTION" }
  | null;

function severityBadge(s: string) {
  if (s === "CRITICAL" || s === "HIGH") return "bg-red-100 text-red-700";
  if (s === "MEDIUM") return "bg-yellow-100 text-yellow-700";
  return "bg-gray-100 text-gray-700";
}

function stateBadge(s: string) {
  if (s === "HITL_PENDING") return "bg-orange-100 text-orange-700";
  if (s === "CLOSED") return "bg-green-100 text-green-700";
  if (s === "AGENT_PROCESSING") return "bg-blue-100 text-blue-700";
  return "bg-gray-100 text-gray-600";
}

export default function AlertDetail() {
  const { id } = useParams<{ id: string }>();
  const nav = useNavigate();
  const [detail, setDetail] = useState<AlertDetailType | null>(null);
  const [deeplink, setDeeplink] = useState<BteDeeplink | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modal, setModal] = useState<Modal>(null);
  const [eventsOpen, setEventsOpen] = useState(false);
  const role = localStorage.getItem("hitl_role") ?? "viewer";
  const canAct = role === "manager" || role === "admin";

  useEffect(() => {
    if (!id) return;
    getAlert(id)
      .then((d) => {
        setDetail(d);
        if (d.state === "HITL_PENDING") {
          getBteDeeplink(id).then(setDeeplink).catch(() => null);
        }
      })
      .catch((e: Error) => setError(e.message));
  }, [id]);

  async function handleConfirmBte(action: "marked_dnw" | "reversed_dnw") {
    if (!id) return;
    await confirmBteAction(id, action);
    setModal(null);
    const updated = await getAlert(id);
    setDetail(updated);
  }

  async function handleResolve(
    resolution: "MANUALLY_RESOLVED" | "PERMANENT_EXCEPTION" | "CYCLE_EXCEPTION",
    note: string,
  ) {
    if (!id) return;
    await resolveAlert(id, resolution, note);
    setModal(null);
    const updated = await getAlert(id);
    setDetail(updated);
  }

  if (error) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center">
        <p className="text-red-600">{error}</p>
      </div>
    );
  }

  if (!detail) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center">
        <p className="text-gray-400">Loading…</p>
      </div>
    );
  }

  const isHitlPending = detail.state === "HITL_PENDING";

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-white shadow-sm px-6 py-3 flex items-center gap-4">
        <button
          onClick={() => nav("/queue")}
          className="text-sm text-gray-500 hover:text-gray-800"
        >
          ← Queue
        </button>
        <h1 className="text-lg font-semibold text-gray-800">Alert Detail</h1>
      </header>

      <div className="max-w-4xl mx-auto px-4 py-6 space-y-6">
        {/* Metadata card */}
        <section className="bg-white shadow rounded-lg p-5">
          <h2 className="text-sm font-semibold text-gray-500 uppercase tracking-wide mb-3">
            Alert
          </h2>
          <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
            <div>
              <span className="text-gray-500">Employee</span>
              <p className="font-medium text-gray-800">{detail.candidate_name}</p>
            </div>
            <div>
              <span className="text-gray-500">Client</span>
              <p className="text-gray-700">{detail.client_name ?? "—"}</p>
            </div>
            <div>
              <span className="text-gray-500">Job title</span>
              <p className="text-gray-700">{detail.job_title ?? "—"}</p>
            </div>
            <div>
              <span className="text-gray-500">Period end</span>
              <p className="text-gray-700">{detail.pay_period_end}</p>
            </div>
            <div>
              <span className="text-gray-500">Type</span>
              <p className="text-gray-700">{detail.alert_type}</p>
            </div>
            <div className="flex gap-2 items-center">
              <span
                className={`text-xs px-2 py-0.5 rounded ${severityBadge(detail.severity)}`}
              >
                {detail.severity}
              </span>
              <span className={`text-xs px-2 py-0.5 rounded ${stateBadge(detail.state)}`}>
                {detail.state}
              </span>
              {detail.resolution && (
                <span className="text-xs px-2 py-0.5 rounded bg-green-100 text-green-700">
                  {detail.resolution}
                </span>
              )}
            </div>
          </div>
        </section>

        {/* Recommended action card */}
        {detail.hitl_recommended_action && (
          <section className="bg-orange-50 border border-orange-200 rounded-lg p-5">
            <h2 className="text-sm font-semibold text-orange-700 uppercase tracking-wide mb-2">
              Recommended action
            </h2>
            <p className="text-sm text-orange-800 font-medium mb-3">
              {detail.hitl_recommended_action}
            </p>
            {deeplink && (
              <a
                href={deeplink.url}
                target="_blank"
                rel="noreferrer"
                className="inline-block text-sm bg-orange-600 text-white px-4 py-2 rounded hover:bg-orange-700"
              >
                Open in BTE ↗
              </a>
            )}
          </section>
        )}

        {/* SMS conversation */}
        {detail.sms_conversation ? (
          <section className="bg-white shadow rounded-lg p-5">
            <h2 className="text-sm font-semibold text-gray-500 uppercase tracking-wide mb-3">
              SMS Conversation
            </h2>
            <div className="space-y-3 max-h-72 overflow-y-auto">
              {detail.sms_conversation.turns.map((turn, i) => (
                <div
                  key={i}
                  className={`flex ${turn.role === "agent" ? "justify-start" : "justify-end"}`}
                >
                  <div
                    className={`max-w-xs px-3 py-2 rounded-lg text-sm ${
                      turn.role === "agent"
                        ? "bg-gray-100 text-gray-800"
                        : "bg-blue-600 text-white"
                    }`}
                  >
                    <p>{turn.body}</p>
                    <p className={`text-xs mt-1 ${turn.role === "agent" ? "text-gray-400" : "text-blue-200"}`}>
                      {turn.sent_at}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </section>
        ) : (
          <section className="bg-white shadow rounded-lg p-5">
            <h2 className="text-sm font-semibold text-gray-500 uppercase tracking-wide mb-2">
              SMS Conversation
            </h2>
            <p className="text-sm text-gray-400">No SMS conversation recorded.</p>
          </section>
        )}

        {/* Audit timeline */}
        <section className="bg-white shadow rounded-lg p-5">
          <button
            className="flex items-center justify-between w-full text-left"
            onClick={() => setEventsOpen((o) => !o)}
          >
            <h2 className="text-sm font-semibold text-gray-500 uppercase tracking-wide">
              Audit timeline ({detail.events.length})
            </h2>
            <span className="text-gray-400 text-sm">{eventsOpen ? "▲" : "▼"}</span>
          </button>
          {eventsOpen && (
            <ol className="mt-3 border-l-2 border-gray-200 pl-4 space-y-3">
              {detail.events.map((ev) => (
                <li key={ev.id} className="text-sm">
                  <p className="font-medium text-gray-700">{ev.event_type}</p>
                  <p className="text-xs text-gray-400">
                    {ev.actor_type}/{ev.actor_id} · {ev.created_at}
                  </p>
                </li>
              ))}
            </ol>
          )}
        </section>

        {/* Resolution buttons */}
        {isHitlPending && canAct && (
          <section className="bg-white shadow rounded-lg p-5">
            <h2 className="text-sm font-semibold text-gray-500 uppercase tracking-wide mb-3">
              Actions
            </h2>
            <div className="flex flex-wrap gap-3">
              <button
                onClick={() => setModal({ kind: "marked_dnw" })}
                className="px-4 py-2 text-sm bg-orange-600 text-white rounded hover:bg-orange-700"
              >
                I marked it DNW
              </button>
              <button
                onClick={() => setModal({ kind: "reversed_dnw" })}
                className="px-4 py-2 text-sm bg-yellow-600 text-white rounded hover:bg-yellow-700"
              >
                I reversed the DNW
              </button>
              <button
                onClick={() => setModal({ kind: "resolve", resolution: "MANUALLY_RESOLVED" })}
                className="px-4 py-2 text-sm bg-green-600 text-white rounded hover:bg-green-700"
              >
                Manually resolved
              </button>
              <button
                onClick={() =>
                  setModal({ kind: "resolve", resolution: "PERMANENT_EXCEPTION" })
                }
                className="px-4 py-2 text-sm bg-gray-600 text-white rounded hover:bg-gray-700"
              >
                Permanent exception
              </button>
              <button
                onClick={() =>
                  setModal({ kind: "resolve", resolution: "CYCLE_EXCEPTION" })
                }
                className="px-4 py-2 text-sm border border-gray-400 text-gray-700 rounded hover:bg-gray-50"
              >
                Cycle exception
              </button>
            </div>
          </section>
        )}
      </div>

      {/* Modals */}
      {modal?.kind === "marked_dnw" && (
        <ConfirmModal
          title="Confirm: Marked DNW"
          description="Confirm you have marked this timesheet as Do Not Work (DNW) in BTE. The agent will resume."
          confirmLabel="Yes, I marked it DNW"
          onConfirm={async () => handleConfirmBte("marked_dnw")}
          onCancel={() => setModal(null)}
        />
      )}
      {modal?.kind === "reversed_dnw" && (
        <ConfirmModal
          title="Confirm: Reversed DNW"
          description="Confirm you have reversed the DNW in BTE. The agent will resume."
          confirmLabel="Yes, I reversed the DNW"
          onConfirm={async () => handleConfirmBte("reversed_dnw")}
          onCancel={() => setModal(null)}
        />
      )}
      {modal?.kind === "resolve" && (
        <ConfirmModal
          title={`Resolve: ${modal.resolution.replace(/_/g, " ")}`}
          description="Closing this alert with the chosen resolution. If this is an exception, it will be recorded in the exception registry."
          noteLabel="Note (optional)"
          confirmLabel="Confirm resolution"
          onConfirm={(note) => handleResolve(modal.resolution, note)}
          onCancel={() => setModal(null)}
        />
      )}
    </div>
  );
}
