/*
 * Product Platform -- one console with three operator screens.
 *
 * #/command_center   runtime, capabilities, policy, audit, cited ask
 * #/operational_chat cited-answer chat with steps, Stop and typed spans
 * #/resident_engineer tenant policy, stored config, answer-path test
 *
 * Below the screens is the capability console: it discovers capabilities from
 * GET /v1/capabilities and drives each real POST/GET route.
 */
import { useEffect, useMemo, useState } from "react";

import CommandCenterModule from "./modules/command_center";
import OperationalChatModule from "./modules/operational_chat";
import ResidentEngineerModule from "./modules/resident_engineer";

type Field = { name: string; required?: boolean; allowed_values?: string[] | null };
type Capability = { id: string; fields?: Field[] };
type RecordRow = Record<string, unknown> & { id?: number };

const SCREENS: Record<string, string> = {
  command_center: "Command center",
  operational_chat: "Operational chat",
  resident_engineer: "Resident engineer",
};

function currentScreen(): string {
  const raw = (window.location.hash || "").replace(/^#\/?/, "");
  return raw in SCREENS ? raw : "command_center";
}

async function call(path: string, token: string, init?: RequestInit) {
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

export default function App() {
  const [screen, setScreen] = useState<string>(currentScreen());
  const [token, setToken] = useState("");
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [selected, setSelected] = useState<string>("product_core");
  const [form, setForm] = useState<Record<string, string>>({});
  const [rows, setRows] = useState<RecordRow[]>([]);
  const [message, setMessage] = useState("");

  const current = useMemo(
    () => capabilities.find((capability) => capability.id === selected),
    [capabilities, selected],
  );

  useEffect(() => {
    const onHash = () => setScreen(currentScreen());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  async function connect() {
    const result = await call("/v1/capabilities", token);
    if (result.status !== 200) {
      setMessage(`connect failed: HTTP ${result.status}`);
      return;
    }
    const items = (result.body?.items || []) as Capability[];
    setCapabilities(items);
    if (items.length) setSelected(items[0].id);
    setMessage(`${items.length} capability(ies)`);
  }

  async function load(capability: string) {
    const result = await call(`/v1/${capability}`, token);
    setRows(result.status === 200 ? result.body.items || [] : []);
    if (result.status !== 200) setMessage(result.body?.error || `HTTP ${result.status}`);
  }

  async function submit() {
    const payload: Record<string, unknown> = {};
    (current?.fields || []).forEach((field) => {
      const value = form[field.name];
      if (value !== undefined && value !== "") payload[field.name] = value;
    });
    const result = await call(`/v1/${selected}`, token, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    setMessage(
      result.status === 200
        ? `stored #${result.body.id}`
        : result.body?.error || `HTTP ${result.status}`,
    );
    await load(selected);
  }

  useEffect(() => {
    if (token && selected) void load(selected);
  }, [selected]);

  return (
    <main>
      <h1>Product Platform</h1>
      <p>Cited-answer control plane. One tenant per bearer token; every figure is grounded.</p>

      <nav aria-label="screens">
        {Object.entries(SCREENS).map(([id, label]) => (
          <button
            key={id}
            data-screen={id}
            aria-pressed={screen === id}
            onClick={() => {
              window.location.hash = `#/${id}`;
              setScreen(id);
            }}
          >
            {label}
          </button>
        ))}
      </nav>

      {screen === "command_center" && <CommandCenterModule token={token} />}
      {screen === "operational_chat" && <OperationalChatModule token={token} />}
      {screen === "resident_engineer" && <ResidentEngineerModule token={token} />}

      <hr />
      <section aria-label="capability console">
        <h2>Capability console</h2>
        <label>
          Bearer token
          <input type="password" value={token} onChange={(event) => setToken(event.target.value)} />
        </label>
        <button onClick={connect}>Connect</button>
        <span>{message}</span>
        <nav>
          {capabilities.map((capability) => (
            <button key={capability.id} onClick={() => setSelected(capability.id)}>
              {capability.id}
            </button>
          ))}
        </nav>
        <section>
          <h3>{selected}</h3>
          {(current?.fields || []).map((field) => (
            <label key={field.name}>
              {field.name}
              {field.allowed_values ? (
                <select
                  value={form[field.name] || ""}
                  onChange={(event) => setForm({ ...form, [field.name]: event.target.value })}
                >
                  <option value="">choose…</option>
                  {field.allowed_values.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={form[field.name] || ""}
                  onChange={(event) => setForm({ ...form, [field.name]: event.target.value })}
                />
              )}
            </label>
          ))}
          <button onClick={submit}>Store record</button>
          <button onClick={() => load(selected)}>Reload</button>
        </section>
        <table>
          <thead>
            <tr>
              <th>id</th>
              <th>record</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={String(row.id)}>
                <td>{String(row.id)}</td>
                <td>
                  <pre>{JSON.stringify(row, null, 2)}</pre>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </main>
  );
}
