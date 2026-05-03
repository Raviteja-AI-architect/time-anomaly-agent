const BASE = "/api/v1";

function token(): string {
  return localStorage.getItem("hitl_token") ?? "";
}

function authHeaders(): Record<string, string> {
  const t = token();
  return t ? { Authorization: `Bearer ${t}` } : {};
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init?.headers ?? {}),
    },
  });
  if (resp.status === 401 || resp.status === 403) {
    localStorage.removeItem("hitl_token");
    window.location.href = "/login";
    throw new Error("Unauthenticated");
  }
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`${resp.status}: ${text}`);
  }
  return resp.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface TokenResponse {
  access_token: string;
  token_type: string;
  role: string;
  tenant_id: string;
}

export interface AlertSummary {
  id: string;
  alert_type: string;
  severity: string;
  state: string;
  candidate_name: string;
  pay_period_start: string | null;
  pay_period_end: string;
  detected_at: string;
  age_hours: number;
}

export interface AlertPage {
  items: AlertSummary[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface SmsTurn {
  role: string;
  body: string;
  sent_at: string;
}

export interface SmsConversation {
  id: string;
  phone_number: string;
  conversation_state: string;
  turns: SmsTurn[];
}

export interface AlertEvent {
  id: string;
  event_type: string;
  actor_type: string;
  actor_id: string;
  metadata: Record<string, unknown> | null;
  created_at: string;
}

export interface AlertDetail {
  id: string;
  alert_type: string;
  severity: string;
  state: string;
  resolution: string | null;
  candidate_name: string;
  job_title: string | null;
  client_name: string | null;
  pay_period_start: string | null;
  pay_period_end: string;
  detected_at: string;
  outreach_sent_at: string | null;
  escalated_at: string | null;
  resolved_at: string | null;
  trigger_context: Record<string, unknown>;
  hitl_recommended_action: string | null;
  hitl_deeplink_url: string | null;
  sms_conversation: SmsConversation | null;
  events: AlertEvent[];
}

export interface BteDeeplink {
  url: string;
  assignment_no: string;
  week_ending: string;
}

// ---------------------------------------------------------------------------
// API functions
// ---------------------------------------------------------------------------

export async function login(
  email: string,
  password: string,
  tenant_slug: string,
): Promise<TokenResponse> {
  return request<TokenResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password, tenant_slug }),
  });
}

export async function listAlerts(params: {
  state?: string;
  severity?: string;
  page?: number;
  page_size?: number;
}): Promise<AlertPage> {
  const qs = new URLSearchParams();
  if (params.state) qs.set("state", params.state);
  if (params.severity) qs.set("severity", params.severity);
  if (params.page) qs.set("page", String(params.page));
  if (params.page_size) qs.set("page_size", String(params.page_size));
  return request<AlertPage>(`/alerts?${qs}`);
}

export async function getAlert(id: string): Promise<AlertDetail> {
  return request<AlertDetail>(`/alerts/${id}`);
}

export async function confirmBteAction(
  alertId: string,
  action: "marked_dnw" | "reversed_dnw",
): Promise<{ alert_id: string; new_state: string; action: string }> {
  return request(`/alerts/${alertId}/confirm-bte-action`, {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}

export async function resolveAlert(
  alertId: string,
  resolution: "MANUALLY_RESOLVED" | "PERMANENT_EXCEPTION" | "CYCLE_EXCEPTION",
  note: string,
): Promise<{ alert_id: string; resolution: string; state: string }> {
  return request(`/alerts/${alertId}/resolve`, {
    method: "POST",
    body: JSON.stringify({ resolution, note }),
  });
}

export async function getBteDeeplink(alertId: string): Promise<BteDeeplink> {
  return request<BteDeeplink>(`/alerts/${alertId}/bte-deeplink`);
}
