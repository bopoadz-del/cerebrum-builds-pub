/* Shared client for the operator surfaces: one auth header, one route call. */
export const CAPABILITIES = [
  "interim_payment_certificates",
  "commercial_settings_control",
  "retention_ledger",
  "delay_damages_deduction",
  "client_reviewer_signoff",
  "role_based_permissions",
  "contract_document_grounding",
  "certificate_view_and_export",
  "audit",
  "billing",
  "code",
  "construction",
  "review",
  "team",
] as const;

export const TOKEN_KEY = "construction.platform.token";

export function platformToken(): string {
  try {
    return window.localStorage.getItem(TOKEN_KEY) || "";
  } catch (err) {
    return "";
  }
}

export function rememberToken(value: string): void {
  try {
    window.localStorage.setItem(TOKEN_KEY, value);
  } catch (err) {
    /* a blocked storage does not stop the session */
  }
}

export function headers(): Record<string, string> {
  return {
    Authorization: "Bearer " + platformToken(),
    "Content-Type": "application/json",
  };
}

export type Answer = {
  status: number;
  body: any;
  text: string;
};

export async function call(path: string, init?: RequestInit): Promise<Answer> {
  const response = await fetch(path, { ...(init || {}), headers: headers() });
  const text = await response.text();
  let body: any = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch (err) {
    body = text;
  }
  return { status: response.status, body, text };
}

export async function list(capability: string): Promise<any[]> {
  const answer = await call("/v1/" + capability);
  const body = answer.body;
  if (Array.isArray(body)) return body;
  if (body && Array.isArray(body.items)) return body.items;
  if (body && Array.isArray(body.records)) return body.records;
  return [];
}

export async function create(capability: string, payload: Record<string, any>): Promise<any> {
  const answer = await call("/v1/" + capability, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return answer.body || { ok: false, error: "no answer (HTTP " + answer.status + ")" };
}

export function money(value: any, currency = "AED"): string {
  const number = Number(value || 0);
  return currency + " " + number.toFixed(2);
}

export function authority(record: any): string {
  if (!record) return "";
  return String(
    record.authority_label ||
      record.delay_damages_authority_label ||
      record.retention_authority_label ||
      ""
  );
}
