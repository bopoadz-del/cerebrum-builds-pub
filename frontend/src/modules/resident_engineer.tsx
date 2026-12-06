/*
 * resident_engineer -- tenant administration for the cited-answer product.
 *
 * The tenant admin writes the laptop policy and can test the answer path:
 *   - load the tenant's stored config records (GET /v1/config) and the live
 *     block configuration through a config capability turn (POST /v1/config);
 *   - write the tenant policy record the admin signed (POST /v1/config with
 *     scope=tenant); the editor starts empty and only ever holds text the
 *     admin pasted or the product itself returned;
 *   - load the newest tenant-scoped record the product stored back into the
 *     editor (GET /v1/config) -- never a prefilled figure;
 *   - ask a cited question (POST /v1/product_core) and inspect the claim's
 *     authority label, typed spans and citations.
 * All three are real capability routes of this product, and every number on
 * the screen is one the product answered.
 */
import { useEffect, useRef, useState } from "react";

type Row = Record<string, any>;

async function call(token: string, path: string, init?: RequestInit) {
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(init?.headers || {}),
    },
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

export default function ResidentEngineerModule({ token: externalToken }: { token?: string }) {
  const [token, setToken] = useState(externalToken || "");
  const [rows, setRows] = useState<Row[]>([]);
  const [policyText, setPolicyText] = useState("");
  const [mountKey, setMountKey] = useState("");
  const [message, setMessage] = useState("not loaded");
  const [blockAnswer, setBlockAnswer] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  const [question, setQuestion] = useState("What is the contract value?");
  const [answerText, setAnswerText] = useState("");
  const [sourceText, setSourceText] = useState("");
  const [citationFile, setCitationFile] = useState("");
  const [citationLocation, setCitationLocation] = useState("");
  const [turn, setTurn] = useState<any>(null);
  const [turnError, setTurnError] = useState("");
  const abort = useRef<AbortController | null>(null);

  async function load() {
    if (!token.trim()) {
      setMessage("paste a platform token");
      return;
    }
    setBusy(true);
    try {
      const configRows = await call(token.trim(), "/v1/config");
      setRows(configRows.body?.items || []);
      setMessage(`loaded ${(configRows.body?.items || []).length} config records`);
    } catch (exc: any) {
      setMessage(`load failed: ${exc?.message || exc}`);
    } finally {
      setBusy(false);
    }
  }

  async function loadStoredPolicy() {
    if (!token.trim()) {
      setMessage("paste a platform token");
      return;
    }
    setBusy(true);
    try {
      const configRows = await call(token.trim(), "/v1/config");
      const items: Row[] = configRows.body?.items || [];
      setRows(items);
      const tenantRows = items.filter((row) => String(row.scope ?? "") === "tenant");
      if (tenantRows.length === 0) {
        setMessage(`no tenant policy stored (${items.length} config records)`);
        return;
      }
      // list_all orders by id, so the highest id is the newest stored record.
      const newest = tenantRows.reduce((best, row) =>
        Number(row.id) >= Number(best.id) ? row : best,
      );
      setPolicyText(String(newest.value ?? ""));
      setMountKey(String(newest.key ?? ""));
      setMessage(`loaded tenant policy record #${newest.id} (${newest.key})`);
    } catch (exc: any) {
      setMessage(`load failed: ${exc?.message || exc}`);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (externalToken) void load();
  }, [externalToken]);

  useEffect(() => () => abort.current?.abort(), []);

  async function readBlockConfig() {
    if (!token.trim()) return;
    setBusy(true);
    try {
      const response = await call(token.trim(), "/v1/config", {
        method: "POST",
        body: JSON.stringify({ block: "chat", key: "max_tokens", value: "", scope: "platform" }),
      });
      setBlockAnswer(response.body || null);
      setMessage(`block config answered HTTP ${response.status}`);
    } finally {
      setBusy(false);
    }
  }

  async function savePolicy() {
    if (!token.trim()) return;
    if (!mountKey.trim()) {
      setMessage("name the config key this policy is stored under");
      return;
    }
    if (!policyText.trim()) {
      setMessage("paste the tenant policy JSON first");
      return;
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(policyText);
    } catch (exc: any) {
      setMessage(`policy JSON invalid: ${exc?.message || exc}`);
      return;
    }
    setBusy(true);
    try {
      const response = await call(token.trim(), "/v1/config", {
        method: "POST",
        body: JSON.stringify({
          block: "platform",
          key: mountKey,
          value: JSON.stringify(parsed),
          scope: "tenant",
        }),
      });
      if (response.status !== 200) {
        setMessage(`policy refused: ${response.body?.error || response.body?.detail || response.status}`);
      } else {
        setMessage(`policy stored as record #${response.body?.id} (${mountKey})`);
      }
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function ask() {
    if (busy || !token.trim()) return;
    setBusy(true);
    setTurn(null);
    setTurnError("");
    const controller = new AbortController();
    abort.current = controller;
    try {
      const response = await call(token.trim(), "/v1/product_core", {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          question,
          answer_text: answerText,
          citation_file: citationFile,
          citation_location: citationLocation,
          authority_label: "Your documents",
          source_text: sourceText,
        }),
      });
      if (response.status !== 200) {
        const body: any = response.body || {};
        const reason = body.error || body.detail || "turn refused";
        const field = body.rejected_field ? ` (field: ${body.rejected_field})` : "";
        setTurnError(`${reason}${field} (HTTP ${response.status})`);
      } else {
        setTurn(response.body?.result || response.body);
      }
    } catch (exc: any) {
      if (exc?.name !== "AbortError") setTurnError(String(exc?.message || exc));
    } finally {
      setBusy(false);
      abort.current = null;
    }
  }

  const claims = turn?.answer?.claims || [];
  const spans = turn?.answer?.spans || [];

  return (
    <section data-module="resident_engineer" aria-label="Resident engineer">
      <header>
        <h2>Resident engineer</h2>
        <p>Tenant policy, block configuration and the cited-answer path in one place.</p>
      </header>

      <div className="row">
        <label>
          Bearer token
          <input type="password" value={token} onChange={(event) => setToken(event.target.value)} />
        </label>
        <button onClick={load} disabled={busy}>Load config</button>
        <span className="dim">{message}</span>
      </div>

      <div className="grid">
        <div className="card">
          <h3>Laptop policy</h3>
          <p className="dim">
            Written by the tenant admin. The cloud stores it as a tenant-scoped config record;
            a daemon refuses any lower version than one already accepted.
          </p>
          <label>
            Policy key
            <input
              value={mountKey}
              onChange={(event) => setMountKey(event.target.value)}
              placeholder="the config key this policy is stored under"
              size={40}
            />
          </label>
          <label>
            Policy JSON
            <textarea
              value={policyText}
              onChange={(event) => setPolicyText(event.target.value)}
              rows={12}
              cols={64}
              placeholder="paste the tenant policy JSON from the signed document — the product shows no figure the source did not state"
            />
          </label>
          <div className="row">
            <button onClick={savePolicy} disabled={busy}>Store tenant policy</button>
            <button onClick={loadStoredPolicy} disabled={busy}>Load stored policy</button>
          </div>
        </div>

        <div className="card">
          <h3>Stored config</h3>
          <table>
            <thead>
              <tr><th>id</th><th>block</th><th>key</th><th>scope</th><th>value</th></tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={String(row.id)} data-config-id={row.id}>
                  <td>{row.id}</td>
                  <td>{row.block}</td>
                  <td>{row.key}</td>
                  <td>{row.scope}</td>
                  <td><code>{String(row.value).slice(0, 80)}</code></td>
                </tr>
              ))}
            </tbody>
          </table>
          {blockAnswer && (
            <details>
              <summary>Live block configuration answer</summary>
              <pre>{JSON.stringify(blockAnswer, null, 2)}</pre>
            </details>
          )}
        </div>
      </div>

      <div className="card">
        <h3>Test the cited-answer path</h3>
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
              placeholder='paste the location the source issued, e.g. from the document itself'
              size={40}
            />
          </label>
        </div>
        <div className="row">
          <button onClick={ask} disabled={busy}>Ask</button>
          <button onClick={() => abort.current?.abort()} disabled={!busy}>Stop</button>
        </div>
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
          <table>
            <thead>
              <tr><th>span</th><th>type</th><th>value</th><th>unit</th></tr>
            </thead>
            <tbody>
              {spans.map((span: any) => (
                <tr key={span.id}>
                  <td><code>{span.id}</code></td>
                  <td>{span.kind}</td>
                  <td>{String(span.value)}</td>
                  <td>{span.unit || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
