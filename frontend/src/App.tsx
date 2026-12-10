/**
 * Operator surfaces on top of the shipped console: project register with the
 * open-items dashboard, the defects/QA log with filters + CSV export, and the
 * document Q&A box. Every call goes to the product's own /v1 routes.
 */
import React, { useEffect, useMemo, useState } from "react";

type Row = Record<string, any>;

const cap = (id: string) => `/v1/${id}`;

function useApi(token: string) {
  return useMemo(() => {
    const headers = { "Content-Type": "application/json", Authorization: `Bearer ${token}` };
    return {
      list: async (id: string, qs = ""): Promise<Row[]> => {
        const res = await fetch(cap(id) + qs, { headers });
        const body = await res.json();
        return body.items ?? [];
      },
      create: async (id: string, payload: Row) => {
        const res = await fetch(cap(id), { method: "POST", headers, body: JSON.stringify(payload) });
        return res.json();
      },
    };
  }, [token]);
}

export default function App({ token }: { token: string }) {
  const api = useApi(token);
  const [projects, setProjects] = useState<Row[]>([]);
  const [defects, setDefects] = useState<Row[]>([]);
  const [openItems, setOpenItems] = useState<Row[]>([]);
  const [status, setStatus] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Row | null>(null);

  useEffect(() => {
    api.list("project_site_register").then(setProjects).catch(() => setProjects([]));
    api.list("defects_site_qa_log").then(setDefects).catch(() => setDefects([]));
  }, [api]);

  async function showOpenItems(project: Row) {
    const res = await fetch(`${cap("project_site_register")}/${project.id}/open-items`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    const body = await res.json();
    setOpenItems(body.items ?? []);
  }

  async function ask() {
    const res = await api.create("document_qa_grounded", { question, documents: [] });
    setAnswer(res.grounded ?? { refused: true, answer: res.error });
  }

  return (
    <main style={{ fontFamily: "system-ui", maxWidth: 960, margin: "24px auto" }}>
      <h1>Melbourne Construction Prototype</h1>

      <section>
        <h2>Projects</h2>
        <ul>
          {projects.map((p) => (
            <li key={p.id}>
              <button onClick={() => showOpenItems(p)}>{p.name}</button> — {p.suburb} ({p.stage})
            </li>
          ))}
        </ul>
        {openItems.length > 0 && (
          <>
            <h3>Open items</h3>
            <ul>{openItems.map((d) => <li key={d.id}>{d.description} — {d.priority} ({d.status})</li>)}</ul>
          </>
        )}
      </section>

      <section>
        <h2>Defects / site QA</h2>
        <label>
          Status filter
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">all</option>
            <option value="open">open</option>
            <option value="in_progress">in progress</option>
            <option value="closed">closed</option>
          </select>
        </label>
        <a href={`${cap("defects_site_qa_log")}/export${status ? `?status=${status}` : ""}`}>Export CSV</a>
        <ul>
          {defects
            .filter((d) => !status || d.status === status)
            .map((d) => <li key={d.id}>{d.description} — {d.trade} ({d.status})</li>)}
        </ul>
      </section>

      <section>
        <h2>Document Q&amp;A</h2>
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about the drawings, specs or ITPs" />
        <button onClick={ask}>Ask</button>
        {answer && (
          <p>
            {answer.answer ?? "Not found in the uploaded documents."}
            {answer.source_document && ` — ${answer.source_document} p.${answer.source_page}`}
          </p>
        )}
      </section>
    </main>
  );
}
