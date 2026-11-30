/**
 * Operator console reference component.
 *
 * The served console is app/static/index.html (factory-rendered): it reads
 * /v1/capabilities and drives the capability routes. This component mirrors
 * the same contract for a React build: every control calls a real route.
 */
import { useEffect, useState } from "react";

type Field = { name: string; type: string; required: boolean; allowed_values?: string[] };
type Capability = { id: string; name: string; fields: Field[] };

const BASE = "";

function OperatorConsole() {
  const [token, setToken] = useState("");
  const [caps, setCaps] = useState<Capability[]>([]);
  const [selected, setSelected] = useState("fleet_asset_register");
  const [payload, setPayload] = useState<Record<string, unknown>>({});
  const [answer, setAnswer] = useState("");

  useEffect(() => {
    if (!token) return;
    fetch(`${BASE}/v1/capabilities`, { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => r.json())
      .then((body) => setCaps(body.items || []));
  }, [token]);

  const cap = caps.find((c) => c.id === selected);

  async function submit() {
    const body = { ...payload };
    for (const field of cap?.fields || []) {
      if (body[field.name] === undefined && field.allowed_values?.length) {
        body[field.name] = field.allowed_values[0];
      }
    }
    const res = await fetch(`${BASE}/v1/${selected}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    setAnswer(await res.text());
  }

  return (
    <main>
      <h1>Construction Machine Hire Fleet Operations Platform</h1>
      <input value={token} onChange={(e) => setToken(e.target.value)} placeholder="Platform token" />
      <select value={selected} onChange={(e) => setSelected(e.target.value)}>
        {caps.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select>
      {(cap?.fields || []).map((field) => (
        <label key={field.name}>
          {field.name}
          <input
            value={String(payload[field.name] ?? "")}
            onChange={(e) => setPayload({ ...payload, [field.name]: e.target.value })}
          />
        </label>
      ))}
      <button onClick={submit}>Create record</button>
      <pre>{answer}</pre>
    </main>
  );
}

export default OperatorConsole;
