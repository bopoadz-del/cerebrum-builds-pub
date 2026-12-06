/*
 * command_center -- the operator's control plane view.
 *
 * It loads /health, /v1/capabilities, /v1/audit and /v1/config from the real
 * product, shows the runtime checks and the capability catalogue, keeps the
 * audit trail and the tenant policy records visible, and runs a cited-answer
 * turn through /v1/product_core with Stop. Every number on the screen is a
 * value the product answered; the daemon row states plainly that the laptop
 * daemon is out of scope for the pilot rather than inventing a status.
 */
import { useCallback, useEffect, useRef, useState } from "react";

type Capability = { id: string; entity?: string; fields?: Array<{ name: string; required?: boolean }> };
type Check = { name: string; ok: boolean; detail?: string };
type Health = { ok?: boolean; status?: string; checks?: Check[]; revision?: string; mark?: string };
type Row = Record<string, any>;

async function get(token: string, path: string) {
  const response = await fetch(path, { headers: { Authorization: `Bearer ${token}` } });
  const text = await response.text();
  let body: any = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  return { status: response.status, body };
}

async function post(token: string, path: string, payload: unknown, signal?: AbortSignal) {
  const response = await fetch(path, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(payload),
  });
  const text = await response.text();
  let body: any = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  return { status: response.status, body };
}

export default function CommandCenterModule({ token: externalToken }: { token?: string }) {
  const [token, setToken] = useState(externalToken || "");
  const [health, setHealth] = useState<Health | null>(null);
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [audits, setAudits] = useState<Row[]>([]);
  const [policies, setPolicies] = useState<Row[]>([]);
  const [message, setMessage] = useState("not connected");
  const [busy, setBusy] = useState(false);

  const [question, setQuestion] = useState("Summarise the payment terms with the cited value.");
  const [answerText, setAnswerText] = useState("");
  const [sourceText, setSourceText] = useState("");
  const [citationFile, setCitationFile] = useState("");
  const [citationLocation, setCitationLocation] = useState("");
  const [turn, setTurn] = useState<any>(null);
  const [turnError, setTurnError] = useState("");
  const [steps, setSteps] = useState<string[]>([]);
  const abort = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    if (!token.trim()) {
      setMessage("paste a platform token");
      return;
    }
    setBusy(true);
    try {
      const [healthResponse, capabilityResponse, auditResponse, configResponse] = await Promise.all([
        fetch("/health").then(async (response) => ({ status: response.status, body: await response.json() })),
        get(token.trim(), "/v1/capabilities"),
        get(token.trim(), "/v1/audit"),
        get(token.trim(), "/v1/config"),
      ]);
      setHealth(healthResponse.body || null);
      setCapabilities(capabilityResponse.body?.items || []);
      setAudits(auditResponse.body?.items || []);
      const configRows: Row[] = configResponse.body?.items || [];
      setPolicies(configRows.filter((row) => String(row.scope || "") === "tenant"));
      setMessage(
        `connected: ${capabilityResponse.body?.items?.length || 0} capabilities, ` +
          `${auditResponse.body?.items?.length || 0} audit records`,
      );
    } catch (exc: any) {
      setMessage(`connection failed: ${exc?.message || exc}`);
    } finally {
      setBusy(false);
    }
  }, [token]);

  useEffect(() => {
    if (externalToken) void refresh();
  }, [externalToken, refresh]);

  useEffect(() => () => abort.current?.abort(), []);

  async function ask() {
    if (busy) return;
    setBusy(true);
    setTurn(null);
    setTurnError("");
    setSteps(["turn accepted"]);
    const controller = new AbortController();
    abort.current = controller;
    try {
      setSteps((rows) => [...rows, "grounding figures against typed spans"]);
      const response = await post(
        token.trim(),
        "/v1/product_core",
        {
          question,
          answer_text: answerText,
          citation_file: citationFile,
          citation_location: citationLocation,
          authority_label: "Your documents",
          source_text: sourceText,
        },
        controller.signal,
      );
      if (response.status !== 200) {
        const body: any = response.body || {};
        const reason = body.error || body.detail || "turn refused";
        const field = body.rejected_field ? ` (field: ${body.rejected_field})` : "";
        setTurnError(`${reason}${field} (HTTP ${response.status})`);
        setSteps((rows) => [...rows, "turn refused"]);
        return;
      }
      const body: any = response.body || {};
      setTurn(body.result || body);
      setSteps((rows) => [...rows, "validated claims ready"]);
    } catch (exc: any) {
      setSteps((rows) => [...rows, exc?.name === "AbortError" ? "stopped by operator" : "turn error"]);
      if (exc?.name !== "AbortError") setTurnError(String(exc?.message || exc));
    } finally {
      setBusy(false);
      abort.current = null;
    }
  }

  const healthy = health?.ok === true;
  const claims = turn?.answer?.claims || [];
  const spans = turn?.answer?.spans || [];

  return (
    <section data-module="command_center" aria-label="Command center">
      <header>
        <h2>Command center</h2>
        <p>Cloud control plane for the cited-answer assistant. One tenant per bearer token.</p>
      </header>

      <div className="row">
        <label>
          Bearer token
          <input type="password" value={token} onChange={(event) => setToken(event.target.value)} />
        </label>
        <button onClick={refresh} disabled={busy}>Connect / refresh</button>
        <span className="dim">{message}</span>
      </div>

      <div className="grid">
        <div className="card">
          <h3>Runtime</h3>
          <p>
            status:{" "}
            <strong className={healthy ? "ok" : "err"}>
              {health?.status || (health ? "unknown" : "not checked")}
            </strong>
          </p>
          <ul>
            {(health?.checks || []).map((check) => (
              <li key={check.name} data-check={check.name} data-ok={String(check.ok)}>
                {check.name}: {check.ok ? "ok" : "failed"} <span className="dim">{check.detail}</span>
              </li>
            ))}
          </ul>
          <p className="dim">
            revision {health?.revision || "—"} · mark {health?.mark || "—"}
          </p>
        </div>

        <div className="card">
          <h3>Capabilities</h3>
          <p className="dim">{capabilities.length} declared routes</p>
          <table>
            <thead>
              <tr><th>capability</th><th>entity</th><th>fields</th></tr>
            </thead>
            <tbody>
              {capabilities.map((capability) => (
                <tr key={capability.id} data-capability={capability.id}>
                  <td>{capability.id}</td>
                  <td>{capability.entity || "—"}</td>
                  <td>{capability.fields?.length || 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h3>Policy (tenant signed)</h3>
          <p className="dim">
            The laptop daemon is out of scope for this pilot; the tenant policy the admin signs
            is stored as a versioned config record and shown here.
          </p>
          {policies.length === 0 && <p className="dim">no tenant policy records</p>}
          <ul>
            {policies.map((row) => (
              <li key={String(row.id)}>
                <code>{row.key}</code>: {String(row.value).slice(0, 120)}
              </li>
            ))}
          </ul>
        </div>

        <div className="card">
          <h3>Audit trail</h3>
          <p className="dim">{audits.length} records</p>
          <ul>
            {audits.slice(0, 8).map((row) => (
              <li key={String(row.id)}>
                <code>{String(row.event || "event")}</code>{" "}
                <span className="dim">{String(row.category || "")}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="card">
        <h3>Ask the documents</h3>
        <label>
          Question
          <input value={question} onChange={(event) => setQuestion(event.target.value)} size={64} />
        </label>
        <label>
          Cited passage
          <textarea
            value={sourceText}
            onChange={(event) => setSourceText(event.target.value)}
            rows={2}
            cols={70}
            placeholder="paste the passage the answer must be grounded in"
          />
        </label>
        <label>
          Answer prose
          <textarea
            value={answerText}
            onChange={(event) => setAnswerText(event.target.value)}
            rows={2}
            cols={70}
            placeholder="paste the answer prose; every figure must appear in the passage above"
          />
        </label>
        <div className="row">
          <label>
            Citation file
            <input
              value={citationFile}
              onChange={(event) => setCitationFile(event.target.value)}
              placeholder="the file this answer is cited to"
            />
          </label>
          <label>
            Citation location (JSON)
            <input
              value={citationLocation}
              onChange={(event) => setCitationLocation(event.target.value)}
              placeholder="paste the location the source issued"
              size={40}
            />
          </label>
        </div>
        <div className="row">
          <button onClick={ask} disabled={busy || !token.trim()}>Ask</button>
          <button onClick={() => abort.current?.abort()} disabled={!busy}>Stop</button>
        </div>
        <ol>
          {steps.map((step, index) => (
            <li key={index}>{step}</li>
          ))}
        </ol>
        {turnError && <p className="err" role="alert">{turnError}</p>}
        {claims.map((claim: any, index: number) => (
          <article key={index} className="card" data-claim-index={index}>
            <p>{claim.text}</p>
            <p className="dim">
              {claim.label} · cited spans {(claim.cited_span_ids || []).join(", ") || "none"}
            </p>
          </article>
        ))}
        {spans.length > 0 && (
          <details>
            <summary>{spans.length} typed spans</summary>
            <ul>
              {spans.map((span: any) => (
                <li key={span.id}>
                  <code>{span.id}</code> {span.kind} = {String(span.value)} {span.unit || ""}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </section>
  );
}
