/**
 * Operational chat: the shop's single user talks to the stock list.
 *
 * The chat is a thin, honest front end over the product's own routes — a
 * message is parsed into one of the operations the brief defines and posted
 * to the real capability route, and the operator's answer is the route's
 * answer, never a canned string:
 *   add <name> <quantity> <reorder>   -> POST /v1/add_stock_item
 *   set <name> <quantity>             -> POST /v1/update_item_quantity
 *   low                               -> POST /v1/low_stock_list
 *   snapshot <name> <quantity> <reorder> -> POST /v1/local_stock_store
 *   audit <event>                     -> POST /v1/audit
 */
import React, { useEffect, useRef, useState } from "react";

const MODULE_ID = "operational_chat";
const PRODUCT_ID = "retail";
const CAPABILITIES = ["add_stock_item", "update_item_quantity", "low_stock_list", "local_stock_store", "audit"];

type Turn = { role: "user" | "operator" | "system"; text: string };

function readToken(): string {
  try {
    return window.localStorage.getItem("platform_token") || "";
  } catch {
    return "";
  }
}

async function call(path: string, method: string, token: string, body?: unknown) {
  const res = await fetch(path, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  let parsed: any = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }
  return { status: res.status, body: parsed };
}

function parseCommand(line: string): { op: string; args: string[] } {
  const words = line.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return { op: "", args: [] };
  const first = words[0].toLowerCase().replace(/^\//, "");
  const rest = words.slice(1);
  if (first === "add" || first === "snapshot" || first === "set" || first === "audit") {
    return { op: first, args: rest };
  }
  const joined = line.toLowerCase();
  if (joined.includes("low stock") || joined.includes("below reorder") || joined.includes("short")) {
    return { op: "low", args: [] };
  }
  return { op: first, args: rest };
}

export default function OperationalChatModule() {
  const [token, setToken] = useState<string>(readToken());
  const [health, setHealth] = useState<string>("pending");
  const [line, setLine] = useState<string>("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const logEnd = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    fetch("/health")
      .then((r) => (r.ok ? "ok" : "degraded"))
      .catch(() => "unreachable")
      .then(setHealth);
  }, []);

  useEffect(() => {
    if (logEnd.current) logEnd.current.scrollIntoView({ block: "end" });
  }, [turns]);

  function say(role: Turn["role"], text: string) {
    setTurns((current) => [...current, { role, text }]);
  }

  async function run(line: string) {
    const { op, args } = parseCommand(line);
    if (!op) return;
    if (!token) {
      say("system", "Set the platform token first — every capability route authenticates.");
      return;
    }
    if (op === "add" || op === "snapshot") {
      const [name, quantity, reorder] = args;
      if (!name || quantity === undefined) {
        say("system", `Usage: ${op} <name> <quantity> <reorder level>`);
        return;
      }
      const route = op === "add" ? "/v1/add_stock_item" : "/v1/local_stock_store";
      const res = await call(route, "POST", token, {
        name,
        quantity: Number(quantity),
        reorder_level: Number(reorder || 0),
      });
      if (res.status === 200) {
        const detail =
          op === "add"
            ? `${res.body.record.name}: quantity ${res.body.record.quantity}, reorder ${res.body.record.reorder_level} (${res.body.stock_status}, shortfall ${res.body.shortfall})`
            : `Snapshot written to ${res.body.file_path}`;
        say("operator", detail);
      } else {
        say("operator", `Refused (${res.status}): ${JSON.stringify(res.body)}`);
      }
      return;
    }
    if (op === "set") {
      const [name, quantity] = args;
      if (!name || quantity === undefined) {
        say("system", "Usage: set <name> <quantity>");
        return;
      }
      const res = await call("/v1/update_item_quantity", "POST", token, {
        name,
        quantity: Number(quantity),
      });
      say(
        "operator",
        res.status === 200
          ? `${res.body.record.name}: ${res.body.previous_quantity} -> ${res.body.quantity} (${res.body.stock_status})`
          : `Refused (${res.status}): ${JSON.stringify(res.body)}`,
      );
      return;
    }
    if (op === "low") {
      const res = await call("/v1/low_stock_list", "POST", token, {});
      if (res.status === 200) {
        const names = (res.body.items || [])
          .map((item: any) => `${item.name} (${item.quantity} of ${item.reorder_level})`)
          .join(", ");
        say(
          "operator",
          `${res.body.count} item(s) below their reorder level${names ? ": " + names : "."} Authority: ${
            (res.body.authority && res.body.authority.authority) || "layer 4: procedures"
          }`,
        );
      } else {
        say("operator", `Refused (${res.status}): ${JSON.stringify(res.body)}`);
      }
      return;
    }
    if (op === "audit") {
      const res = await call("/v1/audit", "POST", token, {
        action: "log",
        event: args.join(" ") || "stock_list.chat",
        resource_type: "stock_item",
      });
      say(
        "operator",
        res.status === 200 ? "Audit event recorded." : `Refused (${res.status}): ${JSON.stringify(res.body)}`,
      );
      return;
    }
    say("system", "I know: add <name> <quantity> <reorder>, set <name> <quantity>, low, snapshot <name> <quantity> <reorder>, audit <event>.");
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const text = line.trim();
    if (!text) return;
    say("user", text);
    setLine("");
    await run(text);
  }

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Operational chat</h2>
        <p>Runtime health: {health}.</p>
      </header>

      <label>
        Platform token{" "}
        <input type="password" value={token} onChange={(e) => setToken(e.target.value)} />
      </label>

      <div role="log" aria-live="polite" style={{ minHeight: 160, maxHeight: 320, overflowY: "auto" }}>
        {turns.map((turn, index) => (
          <p key={index} data-role={turn.role}>
            <strong>{turn.role === "user" ? "You" : turn.role === "operator" ? "Stock List" : "System"}:</strong>{" "}
            {turn.text}
          </p>
        ))}
        <div ref={logEnd} />
      </div>

      <form onSubmit={submit}>
        <input
          placeholder="add widget 5 2  |  set widget 7  |  low"
          value={line}
          onChange={(e) => setLine(e.target.value)}
        />
        <button type="submit">Send</button>
      </form>

      <div className="row">
        {CAPABILITIES.map((id) => (
          <button
            key={id}
            data-capability={id}
            onClick={() =>
              setLine(
                id === "low_stock_list"
                  ? "low"
                  : id === "add_stock_item"
                  ? "add "
                  : id === "update_item_quantity"
                  ? "set "
                  : id === "local_stock_store"
                  ? "snapshot "
                  : "audit ",
              )
            }
          >
            {id}
          </button>
        ))}
      </div>
    </section>
  );
}
