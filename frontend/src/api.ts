/* Shared API client for the operator surfaces.
 * The bearer token is entered once and kept in this tab's storage; every
 * call goes to a real capability route this product ships. */

export type Json = Record<string, any>;

export const CAPABILITIES = [
  "customer_records",
  "booking_management",
  "contractor_roster",
  "office_dispatch_view",
  "quotes_and_invoices",
  "contractor_field_view",
  "claim_pool_mode_optional",
  "document_upload_and_price_list",
  "audit",
  "capture",
  "code",
  "config",
  "email",
  "team",
  "voice",
  "notification",
] as const;

export function getToken(): string {
  try {
    return window.localStorage.getItem("platform_token") || "";
  } catch {
    return "";
  }
}

export function setToken(value: string): void {
  try {
    window.localStorage.setItem("platform_token", value.trim());
  } catch {
    /* storage unavailable: the token stays in component state */
  }
}

export async function call(
  path: string,
  init?: RequestInit,
): Promise<{ status: number; body: Json }> {
  const token = getToken();
  const res = await fetch(path, {
    ...(init || {}),
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...((init && init.headers) || {}),
    },
  });
  const text = await res.text();
  let body: Json = {};
  try {
    body = text ? JSON.parse(text) : {};
  } catch {
    body = { raw: text };
  }
  return { status: res.status, body };
}

export function list(capability: string): Promise<{ status: number; body: Json }> {
  return call("/v1/" + capability);
}

export function create(capability: string, payload: Json) {
  return call("/v1/" + capability, { method: "POST", body: JSON.stringify(payload) });
}
