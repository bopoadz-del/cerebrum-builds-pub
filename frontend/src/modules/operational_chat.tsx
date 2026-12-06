/*
 * operational_chat -- the cited-answer turn.
 *
 * An analyst types a question and the passage it must be answered from; the
 * screen POSTs /v1/product_core (the real capability route), streams the
 * turn's client-side steps, offers Stop, and renders the validated claims:
 * each claim's authority label, the typed spans it cites (with span IDs), the
 * citation file/location, and the formula result when one was evaluated.
 * Nothing is rendered from a constant: every panel comes from the response.
 */
import { useEffect, useRef, useState } from "react";

type Span = {
  id: string;
  kind: string;
  value: unknown;
  unit?: string;
  text: string;
};

type FigureCheck = {
  token: string;
  supported_by: "span" | "formula";
  span_id?: string;
  formula_id?: string;
};

type Claim = {
  text: string;
  layer: number;
  label: string;
  object_id: string;
  cited_span_ids?: string[];
};

type Grounding = {
  ok: boolean;
  authority?: string;
  cited_span_ids?: string[];
  figure_checks?: FigureCheck[];
  violations?: Array<Record<string, unknown>>;
};

type TurnResult = {
  answer?: { claims?: Claim[]; citations?: Array<Record<string, unknown>>; spans?: Span[] };
  formula?: Record<string, unknown> | null;
  grounding?: Grounding;
  authority_label?: string;
  cited_span_ids?: string[];
};

const FORMULAS = [
  "",
  "universal:gross_profit_v1",
  "universal:gross_margin_ratio_v1",
  "universal:tax_amount_v1",
  "universal:net_price_after_discount_v1",
  "universal:simple_interest_v1",
  "universal:compound_interest_amount_v1",
  "universal:working_capital_v1",
  "universal:discount_amount_v1",
];

const LABELS = ["Your documents", "Certified", "Your formula", "Your procedure"];

async function post(token: string, path: string, body: unknown, signal?: AbortSignal) {
  const response = await fetch(path, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  });
  const text = await response.text();
  let parsed: any = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }
  return { status: response.status, body: parsed };
}

export default function OperationalChatModule({ token: externalToken }: { token?: string }) {
  const [token, setToken] = useState(externalToken || "");
  const [question, setQuestion] = useState("What does the contract state about payment terms?");
  const [answerText, setAnswerText] = useState("");
  const [sourceText, setSourceText] = useState("");
  const [citationFile, setCitationFile] = useState("");
  const [citationLocation, setCitationLocation] = useState("");
  const [authorityLabel, setAuthorityLabel] = useState("Your documents");
  const [formulaId, setFormulaId] = useState("");
  const [formulaInputs, setFormulaInputs] = useState("");

  const [steps, setSteps] = useState<Array<{ name: string; state: string }>>([]);
  const [result, setResult] = useState<TurnResult | null>(null);
  const [error, setError] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  function step(name: string, state: string) {
    setSteps((rows) => [...rows, { name, state }]);
  }

  async function run() {
    if (busy) return;
    setBusy(true);
    setError("");
    setResult(null);
    setSteps([]);
    const controller = new AbortController();
    abort.current = controller;
    step("turn accepted", "running");
    const payload: Record<string, unknown> = {
      question,
      answer_text: answerText,
      citation_file: citationFile,
      citation_location: citationLocation,
      authority_label: authorityLabel,
      source_text: sourceText,
    };
    if (formulaId) {
      payload.formula_id = formulaId;
      // An empty box sends no inputs at all: the caller supplies every value,
      // and nothing is prefilled here.
      try {
        payload.formula_inputs = formulaInputs.trim() ? JSON.parse(formulaInputs) : {};
      } catch {
        setError("formula inputs must be JSON");
        setBusy(false);
        step("turn accepted", "stopped");
        return;
      }
    }
    try {
      step("grounding figures against typed spans", "running");
      const response = await post(token.trim(), "/v1/product_core", payload, controller.signal);
      if (response.status !== 200) {
        const body: any = response.body || {};
        const violations = body.violations || body.detail?.violations || [];
        const reason = body.error || body.detail || "turn refused";
        const field = body.rejected_field ? ` (field: ${body.rejected_field})` : "";
        setError(
          `${reason}${field} (HTTP ${response.status})` +
            (violations.length ? `: ${JSON.stringify(violations)}` : ""),
        );
        step("grounding figures against typed spans", "refused");
        setBusy(false);
        return;
      }
      const body: any = response.body || {};
      const turn: TurnResult = body.result || body;
      setResult(turn);
      step("grounding figures against typed spans", turn.grounding?.ok ? "ok" : "failed");
      step("labeling claims", "ok");
      step("validated claims ready", "ok");
    } catch (exc: any) {
      if (exc?.name === "AbortError") {
        step("turn", "stopped by operator");
      } else {
        setError(String(exc?.message || exc));
        step("turn", "error");
      }
    } finally {
      setBusy(false);
      abort.current = null;
    }
  }

  function stop() {
    abort.current?.abort();
  }

  const claims = result?.answer?.claims || [];
  const spans = result?.answer?.spans || [];
  const citations = result?.answer?.citations || [];
  const grounding = result?.grounding;

  return (
    <section data-module="operational_chat" aria-label="Cited-answer chat">
      <header>
        <h2>Operational chat</h2>
        <p>
          Ask a question about a document. Every figure must match a typed span the source
          issued, or a certified formula result; the claim carries its authority label.
        </p>
      </header>

      <label>
        Bearer token
        <input type="password" value={token} onChange={(event) => setToken(event.target.value)} />
      </label>

      <label>
        Question
        <input value={question} onChange={(event) => setQuestion(event.target.value)} size={64} />
      </label>

      <label>
        Cited passage
        <textarea
          value={sourceText}
          onChange={(event) => setSourceText(event.target.value)}
          rows={3}
          cols={70}
          placeholder="paste the passage the answer must be grounded in"
        />
      </label>

      <label>
        Answer prose
        <textarea
          value={answerText}
          onChange={(event) => setAnswerText(event.target.value)}
          rows={3}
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
            placeholder="required: the file this answer is cited to"
          />
        </label>
        <label>
          Location (JSON)
          <input
            value={citationLocation}
            onChange={(event) => setCitationLocation(event.target.value)}
            placeholder="paste the location the source issued, e.g. a page, clause or row"
            size={28}
          />
        </label>
        <label>
          Authority
          <select value={authorityLabel} onChange={(event) => setAuthorityLabel(event.target.value)}>
            {LABELS.map((label) => (
              <option key={label} value={label}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="row">
        <label>
          Formula (optional)
          <select value={formulaId} onChange={(event) => setFormulaId(event.target.value)}>
            {FORMULAS.map((id) => (
              <option key={id || "none"} value={id}>
                {id || "none"}
              </option>
            ))}
          </select>
        </label>
        <label>
          Formula inputs (JSON)
          <input
            value={formulaInputs}
            onChange={(event) => setFormulaInputs(event.target.value)}
            placeholder="paste one value per input the formula declares; empty sends none"
            size={34}
          />
        </label>
      </div>

      <div className="row">
        <button onClick={run} disabled={busy || !token.trim()}>
          {busy ? "Running…" : "Ask"}
        </button>
        <button onClick={stop} disabled={!busy}>
          Stop
        </button>
      </div>

      {error && <p className="err" role="alert">{error}</p>}

      <ol aria-label="turn steps">
        {steps.map((row, index) => (
          <li key={index} data-step={row.name} data-state={row.state}>
            {row.name}: {row.state}
          </li>
        ))}
      </ol>

      {claims.length > 0 && (
        <div className="card">
          <h3>
            Answer <span className="label">{result?.authority_label}</span>
          </h3>
          {claims.map((claim, index) => (
            <article key={index} className="card" data-claim-index={index}>
              <p>{claim.text}</p>
              <p className="dim">
                authority: <strong>{claim.label}</strong> (layer {claim.layer})
              </p>
              <p className="dim">
                cited spans:{" "}
                {(claim.cited_span_ids || []).map((id) => (
                  <code key={id} className="span-id">
                    {id}{" "}
                  </code>
                ))}
                {(!claim.cited_span_ids || claim.cited_span_ids.length === 0) && "none (no figure)"}
              </p>
            </article>
          ))}
        </div>
      )}

      {spans.length > 0 && (
        <div className="card">
          <h3>Typed spans</h3>
          <table>
            <thead>
              <tr>
                <th>span ID</th>
                <th>type</th>
                <th>value</th>
                <th>unit</th>
                <th>source text</th>
              </tr>
            </thead>
            <tbody>
              {spans.map((span) => (
                <tr key={span.id}>
                  <td><code>{span.id}</code></td>
                  <td>{span.kind}</td>
                  <td>{String(span.value)}</td>
                  <td>{span.unit || "—"}</td>
                  <td>{span.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {grounding && (
        <div className="card">
          <h3>Grounding</h3>
          <p>
            figures checked: {grounding.figure_checks?.length || 0}; result:{" "}
            <strong>{grounding.ok ? "all supported" : "refused"}</strong>
          </p>
          <ul>
            {(grounding.figure_checks || []).map((check, index) => (
              <li key={index}>
                {check.token} → {check.supported_by}
                {check.span_id ? ` ${check.span_id}` : ""}
                {check.formula_id ? ` ${check.formula_id}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}

      {result?.formula && (
        <div className="card">
          <h3>Formula</h3>
          <pre>{JSON.stringify(result.formula, null, 2)}</pre>
        </div>
      )}

      {citations.length > 0 && (
        <div className="card">
          <h3>Citations</h3>
          <ul>
            {citations.map((citation, index) => (
              <li key={index}>
                <a
                  href={`#citation-${index}`}
                  onClick={(event) => event.preventDefault()}
                  title={JSON.stringify(citation.location || {})}
                >
                  {String(citation.file || "source")}
                </a>{" "}
                <span className="dim">{JSON.stringify(citation.location || {})}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
