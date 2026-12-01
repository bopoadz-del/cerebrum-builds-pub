/* UI module: command_center — the operator's view of the live capabilities. */
import { useCallback, useEffect, useState } from "react";

const MODULE_ID = "command_center";
const PRODUCT_ID = "education";

type Capability = {
  id: string;
  entity: string;
  fields: string[];
  constraints: Record<string, { required?: boolean; allowed_values?: unknown[] }>;
  route: string;
};

const token = () => window.localStorage.getItem("platform-token") || "";
const auth = () => ({ Authorization: "Bearer " + token(), "Content-Type": "application/json" });

function sampleFor(cap: Capability): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  for (const field of cap.fields) {
    const rule = cap.constraints[field] || {};
    if (Array.isArray(rule.allowed_values) && rule.allowed_values.length) {
      payload[field] = rule.allowed_values[0];
    } else if (rule.required) {
      payload[field] = "sample";
    }
  }
  return payload;
}

export default function CommandCenterModule() {
  const [health, setHealth] = useState<string>("pending");
  const [caps, setCaps] = useState<Capability[]>([]);
  const [last, setLast] = useState<string>("");

  useEffect(() => {
    fetch("/health")
      .then((r) => (r.ok ? "ok" : "degraded"))
      .catch(() => "unreachable")
      .then(setHealth);
    fetch("/v1/capabilities", { headers: auth() })
      .then((r) => r.json())
      .then((body) => setCaps(Array.isArray(body.items) ? body.items : []))
      .catch(() => setCaps([]));
  }, []);

  const run = useCallback(async (cap: Capability) => {
    const res = await fetch(cap.route, {
      method: "POST",
      headers: auth(),
      body: JSON.stringify(sampleFor(cap)),
    });
    const body = await res.json().catch(() => ({}));
    setLast(cap.id + " → HTTP " + res.status + " · ok:" + String(body.ok));
  }, []);

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Command center</h2>
        <p>Runtime health: {health}</p>
        <p className="dim">{caps.length} capabilities declared by the live product.</p>
      </header>
      <ul>
        {caps.map((cap) => (
          <li key={cap.id} data-capability={cap.id}>
            <strong>{cap.id}</strong>{" "}
            <span className="dim">
              {cap.fields.length} fields · {cap.entity}
            </span>{" "}
            <button type="button" id={"ping-" + cap.id} onClick={() => run(cap)}>
              POST schema sample
            </button>
          </li>
        ))}
      </ul>
      {last ? <p data-last-run>{last}</p> : null}
    </section>
  );
}
