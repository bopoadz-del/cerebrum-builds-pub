/* operational_chat — ask the contract documents, and the live commercial
   records, from one thread. Each answer is a real capability call. */
import { useEffect, useState, type FormEvent } from "react";
import { authority, call, create, list } from "./api";

const MODULE_ID = "operational_chat";
const PRODUCT_ID = "construction";

type Message = {
  role: "operator" | "platform";
  text: string;
  citations?: any[];
  label?: string;
};

export default function OperationalChatModule() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState<string>("");
  const [source, setSource] = useState<string>("");
  const [documentType, setDocumentType] = useState<string>("conditions_of_contract");
  const [clauses, setClauses] = useState<any[]>([]);
  const [error, setError] = useState<string>("");

  async function loadClauses() {
    const rows = await list("contract_document_grounding");
    const latest = rows[rows.length - 1];
    if (latest && latest.extracted_clauses) {
      try {
        const parsed =
          typeof latest.extracted_clauses === "string"
            ? JSON.parse(latest.extracted_clauses)
            : latest.extracted_clauses;
        setClauses(Array.isArray(parsed) ? parsed : []);
      } catch (err) {
        setClauses([]);
      }
    }
  }

  useEffect(() => {
    loadClauses();
  }, []);

  async function ingest(event: FormEvent) {
    event.preventDefault();
    const answer = await create("contract_document_grounding", {
      document_type: documentType,
      filename: documentType + ".txt",
      source_text: source,
      grounding_action: "ingest",
    });
    if (!answer.ok) {
      setError("Ingest refused: " + answer.error);
      return;
    }
    setError("");
    setMessages((current) => [
      ...current,
      {
        role: "platform",
        text:
          "Ingested " +
          (answer.record.document_id || "").slice(0, 12) +
          " — " +
          (answer.record.extracted_clauses
            ? "clauses extracted"
            : "no clause reference found"),
        label: authority(answer.record),
      },
    ]);
    await loadClauses();
  }

  async function ask(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (!text) return;
    const rows = await list("contract_document_grounding");
    const latest = rows[rows.length - 1];
    const context = latest ? latest.extracted_clauses : JSON.stringify(clauses);
    const answer = await create("contract_document_grounding", {
      document_type: documentType,
      extracted_clauses: context || "[]",
      answer: text,
      grounding_action: "query",
    });
    if (!answer.ok) {
      setError("Query refused: " + answer.error);
      return;
    }
    let citations: any[] = [];
    try {
      citations =
        typeof answer.record.extracted_clauses === "string"
          ? JSON.parse(answer.record.extracted_clauses)
          : answer.record.extracted_clauses || [];
    } catch (err) {
      citations = [];
    }
    setMessages((current) => [
      ...current,
      { role: "operator", text },
      {
        role: "platform",
        text: answer.record.answer,
        citations,
        label: authority(answer.record),
      },
    ]);
    setQuestion("");
  }

  async function askPosition() {
    const [certificates, retention, damages] = await Promise.all([
      list("interim_payment_certificates"),
      list("retention_ledger"),
      list("delay_damages_deduction"),
    ]);
    const latest = certificates[certificates.length - 1];
    const held = retention.reduce(
      (sum, row) => sum + Number(row.retention_balance || 0),
      0
    );
    const deducted = damages.reduce(
      (sum, row) => sum + Number(row.deduction_amount || 0),
      0
    );
    setMessages((current) => [
      ...current,
      { role: "operator", text: "Where does the contract stand?" },
      {
        role: "platform",
        text: latest
          ? "Latest certificate " +
            latest.certificate_number +
            " is " +
            latest.status +
            "; retention held " +
            held.toFixed(2) +
            " and delay damages applied " +
            deducted.toFixed(2) +
            "."
          : "No certificate has been raised yet; retention held " +
            held.toFixed(2) +
            " and delay damages applied " +
            deducted.toFixed(2) +
            ".",
        label: authority(latest),
      },
    ]);
  }

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Operational chat</h2>
        <p>
          Ingest the conditions of contract or a bill of quantities, then ask
          about it. Answers cite the clause they came from and carry the
          authority layer.
        </p>
      </header>

      <div className="card">
        <form onSubmit={ingest}>
          <label>
            Document type
            <select
              value={documentType}
              onChange={(event) => setDocumentType(event.target.value)}
            >
              <option value="conditions_of_contract">conditions of contract</option>
              <option value="bill_of_quantities">bill of quantities</option>
              <option value="commercial_terms">commercial terms</option>
            </select>
          </label>
          <textarea
            rows={5}
            value={source}
            onChange={(event) => setSource(event.target.value)}
          />
          <button type="submit">Ingest document</button>
        </form>
        {error ? <p className="err">{error}</p> : null}
      </div>

      <div className="card">
        <div className="row">
          <button type="button" onClick={askPosition}>
            Where does the contract stand?
          </button>
          <span className="dim">{clauses.length} extracted clauses in context</span>
        </div>
        <div className="messages">
          {messages.length === 0 ? (
            <p className="dim">No messages yet.</p>
          ) : (
            messages.map((message, index) => (
              <article key={index} className={"message " + message.role}>
                <strong>{message.role === "operator" ? "You" : "Platform"}</strong>
                <p>{message.text}</p>
                {message.citations && message.citations.length > 0 ? (
                  <ul>
                    {message.citations.map((citation, position) => (
                      <li key={position}>
                        {citation.clause_reference}: {citation.clause_text}{" "}
                        <span className="label">
                          {citation.authority_label || message.label}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : null}
                {message.label ? <span className="label">{message.label}</span> : null}
              </article>
            ))
          )}
        </div>
        <form className="row" onSubmit={ask}>
          <input
            size={56}
            value={question}
            placeholder="Ask about retention, delay damages, or a clause"
            onChange={(event) => setQuestion(event.target.value)}
          />
          <button type="submit">Ask</button>
        </form>
      </div>
    </section>
  );
}
