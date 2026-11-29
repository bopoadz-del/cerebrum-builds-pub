/**
 * Delivery Service Platform operator console.
 *
 * Built on the shipped capability API: it discovers /v1/capabilities and
 * drives the real POST/GET routes (no second API, no placeholder routes).
 */
import { useEffect, useMemo, useState } from "react";

type Capability = {
  id: string;
  name: string;
  entity: string;
  fields: string[];
  constraints: Record<string, { allowed_values?: string[]; required?: boolean }>;
};

type RecordRow = Record<string, unknown> & { id?: string };

const SCREENS = [
  { key: "command_center", label: "Command centre" },
  { key: "contractors", label: "Contractors & menus" },
  { key: "coverage", label: "Suburbs & availability" },
  { key: "bookings", label: "Bookings" },
  { key: "escrow", label: "Escrow ledger (AUD)" },
  { key: "compliance", label: "Certification" },
  { key: "disputes", label: "Cases & blocking" },
  { key: "operational_chat", label: "Operational chat" },
  { key: "resident_engineer", label: "Resident engineer" },
] as const;

const CAPABILITIES: Record<string, string> = {
  contractors: "subcontractor_profiles_and_service_menu",
  coverage: "suburb_coverage_and_availability",
  bookings: "booking_search_and_lifecycle",
  escrow: "escrow_payments_and_commission_split",
  compliance: "compliance_certification_and_audit",
  disputes: "disputes_cases_and_customer_blocking",
};

export default function App() {
  const [token, setToken] = useState("");
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [screen, setScreen] = useState<string>("command_center");
  const [rows, setRows] = useState<RecordRow[]>([]);
  const [status, setStatus] = useState("Paste a platform token to begin.");
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [lastAnswer, setLastAnswer] = useState<AnswerEnvelope | null>(null);

  const auth = useMemo(
    () => ({ Authorization: `Bearer ${token}`, "Content-Type": "application/json" }),
    [token],
  );

  async function call(path: string, init: RequestInit = {}) {
    const response = await fetch(path, { ...init, headers: auth });
    const body = await response.json().catch(() => ({}));
    if (!response.ok || body.ok === false) {
      const detail = [body.error || `HTTP ${response.status}`, body.error_kind, body.settings]
        .filter(Boolean)
        .join(" | ");
      throw new Error(detail);
    }
    return body;
  }

  useEffect(() => {
    if (!token) return;
    call("/v1/capabilities")
      .then((body) => setCapabilities(body.items || []))
      .catch((error) => setStatus(String(error)));
  }, [token]);

  const capabilityId = CAPABILITIES[screen];

  useEffect(() => {
    if (!token || !capabilityId) {
      setRows([]);
      return;
    }
    call(`/v1/${capabilityId}`)
      .then((body) => setRows(body.items || []))
      .catch((error) => {
        setRows([]);
        setStatus(String(error));
      });
  }, [token, capabilityId]);

  async function submit() {
    if (!capabilityId) return;
    try {
      const created = await call(`/v1/${capabilityId}`, {
        method: "POST",
        body: JSON.stringify(draft),
      });
      setStatus(`Stored ${capabilityId} as ${created.id}`);
      setLastAnswer(created as AnswerEnvelope);
      setDraft({});
      const listed = await call(`/v1/${capabilityId}`);
      setRows(listed.items || []);
    } catch (error) {
      setStatus(String(error));
    }
  }

  const fields = capabilities.find((item) => item.id === capabilityId)?.fields || [];

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", margin: "2rem", maxWidth: 1100 }}>
      <h1>Delivery Service Platform</h1>
      <p>
        Contractor marketplace for Queensland: suburbs, availability, priced menus,
        escrow in AUD with a 30% platform commission, owner-granted certification
        and officer-decided disputes.
      </p>
      <label>
        Bearer token{" "}
        <input type="password" value={token} onChange={(event) => setToken(event.target.value)} />
      </label>
      <p role="status">{status}</p>
      {lastAnswer && <ProvenancePanel body={lastAnswer} />}

      <nav style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", margin: "1rem 0" }}>
        {SCREENS.map((item) => (
          <button
            key={item.key}
            onClick={() => setScreen(item.key)}
            style={{ fontWeight: screen === item.key ? 700 : 400 }}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {screen === "command_center" && (
        <section>
          <h2>Command centre</h2>
          <p>{capabilities.length} capabilities discovered from /v1/capabilities.</p>
          <ul>
            {capabilities.map((item) => (
              <li key={item.id}>
                <strong>{item.name}</strong> — stored in <code>{item.entity}</code>
              </li>
            ))}
          </ul>
        </section>
      )}

      {screen === "operational_chat" && (
        <section>
          <h2>Operational chat</h2>
          <p>
            Ask the platform what it knows: every answer is served from the declared
            capability records and carries its authority label.
          </p>
          <ChatPanel auth={auth} />
        </section>
      )}

      {screen === "resident_engineer" && (
        <section>
          <h2>Resident engineer</h2>
          <p>Health, migration revision and block inventory for this deployment.</p>
          <EngineerPanel auth={auth} />
        </section>
      )}

      {capabilityId && (
        <section>
          <h2>{capabilities.find((item) => item.id === capabilityId)?.name || capabilityId}</h2>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
            style={{ display: "grid", gap: "0.4rem", maxWidth: 520 }}
          >
            {fields
              .filter((field) => field !== "id")
              .map((field) => (
                <label key={field}>
                  {field}
                  <input
                    value={draft[field] || ""}
                    onChange={(event) => setDraft({ ...draft, [field]: event.target.value })}
                  />
                </label>
              ))}
            <button type="submit">Create record</button>
          </form>

          <table cellPadding={6} style={{ marginTop: "1rem", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th align="left">id</th>
                <th align="left">reference</th>
                <th align="left">status</th>
                <th align="left">authority</th>
                <th align="left">formula</th>
                <th align="left">expires</th>
                <th align="left">blocked</th>
                <th align="left">detail</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={String(row.id)}>
                  <td>{String(row.id || "")}</td>
                  <td>{String(row.reference || "")}</td>
                  <td>{String(row.status || "")}</td>
                  <td>{labelOf(row.authority)}</td>
                  <td>{formulaOf(row.formula)}</td>
                  <td>{String(row.expires_on || "—")}</td>
                  <td>
                    {row.customer_blocked === true
                      ? `yes — ${String(row.block_reason || "reason recorded")}`
                      : "—"}
                  </td>
                  <td>
                    <code>{JSON.stringify(row).slice(0, 160)}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </main>
  );
}

type AuthorityBlock = {
  layer?: string;
  label?: string;
  source?: string;
  capability_id?: string;
  block_ids?: string[];
};

type FormulaBlock = {
  formula_id?: string;
  version?: number;
  inputs_digest?: string;
  outputs?: Record<string, unknown>;
  address?: string;
  source?: string;
  improvised?: boolean;
  related?: FormulaBlock[];
};

type AnswerEnvelope = Record<string, unknown> & {
  authority?: AuthorityBlock;
  formula?: FormulaBlock | null;
};

function labelOf(authority: unknown): string {
  if (typeof authority === "string") return authority || "unlabelled";
  const block = (authority || {}) as AuthorityBlock;
  return block.label ? `${block.label} (${block.layer || "layer"})` : "unlabelled";
}

function formulaOf(formula: unknown): string {
  const block = (formula || null) as FormulaBlock | null;
  return block?.formula_id ? block.formula_id : "none";
}

function ProvenancePanel({ body }: { body: AnswerEnvelope }) {
  const authority = body.authority;
  const formula = body.formula;
  return (
    <section
      aria-label="Answer provenance"
      data-authority-layer={authority?.layer || ""}
      data-formula-id={formula?.formula_id || ""}
      style={{ border: "1px solid #ccc", padding: "0.6rem", margin: "0.6rem 0" }}
    >
      <h3 style={{ margin: "0 0 0.4rem" }}>Answer provenance</h3>
      <p style={{ margin: "0.2rem 0" }}>
        Authority: <strong>{labelOf(authority)}</strong>
        {authority?.source ? ` from ${authority.source}` : ""}
        {authority?.block_ids?.length ? ` via ${authority.block_ids.join(", ")}` : ""}
      </p>
      {formula?.formula_id ? (
        <p style={{ margin: "0.2rem 0" }}>
          Formula: <code>{formula.formula_id}</code>
          {formula.version != null ? ` v${formula.version}` : ""}
          {formula.improvised ? " — improvised, no Store coverage" : ""}
          {formula.inputs_digest ? ` digest ${formula.inputs_digest.slice(0, 12)}` : ""}
          <br />
          <code>{JSON.stringify(formula.outputs)}</code>
        </p>
      ) : (
        <p style={{ margin: "0.2rem 0" }}>No formula computed this answer.</p>
      )}
    </section>
  );
}

function ChatPanel({ auth }: { auth: Record<string, string> }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  return (
    <div>
      <input value={question} onChange={(event) => setQuestion(event.target.value)} />
      <button
        onClick={async () => {
          const response = await fetch(`/v1/rag/query?q=${encodeURIComponent(question)}`, {
            headers: auth,
          });
          const body = await response.json();
          setAnswer(`${labelOf(body.authority)}: ${JSON.stringify(body.hits || [])}`);
        }}
      >
        Ask
      </button>
      <pre>{answer}</pre>
    </div>
  );
}

function EngineerPanel({ auth }: { auth: Record<string, string> }) {
  const [detail, setDetail] = useState("");
  useEffect(() => {
    Promise.all([
      fetch("/health").then((response) => response.json()),
      fetch("/v1/inventory", { headers: auth }).then((response) => response.json()),
      fetch("/v1/provenance", { headers: auth }).then((response) => response.json()),
    ])
      .then(([health, inventory, provenance]) =>
        setDetail(JSON.stringify({ health, inventory, provenance }, null, 2)),
      )
      .catch((error) => setDetail(String(error)));
  }, [auth]);
  return <pre>{detail}</pre>;
}
