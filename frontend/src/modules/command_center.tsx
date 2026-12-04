/**
 * Command centre: the operator's working surface for the Stock List.
 *
 * Every control here drives a real capability route of this product:
 *   POST /v1/add_stock_item        add an item (name, quantity, reorder level)
 *   POST /v1/update_item_quantity  set an existing item's quantity
 *   POST /v1/low_stock_list        list the items below their reorder level
 *   POST /v1/local_stock_store     write the item's snapshot to this machine
 *   POST /v1/audit                 record the operator's action
 * plus GET /v1/add_stock_item (the shelf) and GET /health.
 */
import React, { useCallback, useEffect, useState } from "react";

const MODULE_ID = "command_center";
const PRODUCT_ID = "retail";
const CAPABILITIES = ["add_stock_item", "update_item_quantity", "low_stock_list", "local_stock_store", "audit"];

type Field = { name: string; type: string; required?: boolean };
type Capability = { id: string; name: string; fields: Field[] };
type Item = { id: number | null; name: string; quantity: number; reorder_level: number; shortfall?: number };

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

export default function CommandCenterModule() {
  const [token, setToken] = useState<string>(readToken());
  const [health, setHealth] = useState<string>("pending");
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [short, setShort] = useState<Item[]>([]);
  const [authority, setAuthority] = useState<string>("");
  const [asOf, setAsOf] = useState<string>("");
  const [message, setMessage] = useState<string>("");
  const [form, setForm] = useState({ name: "", quantity: "1", reorder_level: "2" });
  const [quantities, setQuantities] = useState<Record<string, string>>({});

  const refresh = useCallback(async () => {
    if (!token) return;
    const listed = await call("/v1/capabilities", "GET", token);
    if (listed.status === 200) setCapabilities(listed.body.items || []);
    const shelf = await call("/v1/add_stock_item", "GET", token);
    if (shelf.status === 200) setItems(shelf.body.items || []);
  }, [token]);

  useEffect(() => {
    fetch("/health")
      .then((r) => (r.ok ? "ok" : "degraded"))
      .catch(() => "unreachable")
      .then(setHealth);
  }, []);

  useEffect(() => {
    if (token) {
      try {
        window.localStorage.setItem("platform_token", token);
      } catch {
        /* storage may be unavailable; the token still lives in memory */
      }
      refresh();
    }
  }, [token, refresh]);

  async function addItem(event: React.FormEvent) {
    event.preventDefault();
    const res = await call("/v1/add_stock_item", "POST", token, {
      name: form.name,
      quantity: Number(form.quantity),
      reorder_level: Number(form.reorder_level),
    });
    if (res.status === 200) {
      setMessage(
        `Added ${res.body.record.name} (${res.body.stock_status}, shortfall ${res.body.shortfall}).`,
      );
      setForm({ ...form, name: "" });
    } else {
      setMessage(`Add refused: ${JSON.stringify(res.body)}`);
    }
    refresh();
  }

  async function setQuantity(event: React.FormEvent, item: Item) {
    event.preventDefault();
    const raw = quantities[item.name];
    const res = await call("/v1/update_item_quantity", "POST", token, {
      name: item.name,
      quantity: Number(raw),
    });
    if (res.status === 200) {
      setMessage(
        `${res.body.record.name}: quantity ${res.body.previous_quantity} -> ${res.body.quantity} (${res.body.stock_status}).`,
      );
      setQuantities({ ...quantities, [item.name]: "" });
    } else {
      setMessage(`Update refused: ${JSON.stringify(res.body)}`);
    }
    refresh();
  }

  async function evaluateLowStock() {
    const res = await call("/v1/low_stock_list", "POST", token, {});
    if (res.status === 200) {
      setShort(res.body.items || []);
      setAsOf(res.body.as_of_date || res.body.as_of || "");
      setAuthority((res.body.authority && res.body.authority.authority) || "");
      setMessage(`${res.body.count} item(s) below their own reorder level.`);
    } else {
      setMessage(`Low-stock evaluation refused: ${JSON.stringify(res.body)}`);
    }
  }

  async function keepOnMachine(item: Item) {
    const res = await call("/v1/local_stock_store", "POST", token, {
      name: item.name,
      quantity: item.quantity,
      reorder_level: item.reorder_level,
    });
    setMessage(
      res.status === 200
        ? `Snapshot written to ${res.body.file_path}`
        : `Snapshot refused: ${JSON.stringify(res.body)}`,
    );
  }

  async function audit(item: Item) {
    const res = await call("/v1/audit", "POST", token, {
      action: "log",
      event: "stock_list.command_center",
      resource_type: "stock_item",
      details: `${item.name} quantity ${item.quantity} reorder ${item.reorder_level}`,
    });
    setMessage(
      res.status === 200 ? `Audit event recorded for ${item.name}` : `Audit refused: ${JSON.stringify(res.body)}`,
    );
  }

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Command centre</h2>
        <p>Runtime health: {health}. {capabilities.length} capability(ies) declared.</p>
      </header>

      <label>
        Platform token{" "}
        <input type="password" value={token} onChange={(e) => setToken(e.target.value)} />
      </label>

      <form onSubmit={addItem} data-capability="add_stock_item">
        <fieldset>
          <legend>Add an item</legend>
          <input
            placeholder="Item name"
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            required
          />
          <input
            placeholder="Quantity"
            type="number"
            min="0"
            value={form.quantity}
            onChange={(e) => setForm({ ...form, quantity: e.target.value })}
          />
          <input
            placeholder="Reorder level"
            type="number"
            min="0"
            value={form.reorder_level}
            onChange={(e) => setForm({ ...form, reorder_level: e.target.value })}
          />
          <button type="submit">Add item</button>
        </fieldset>
      </form>

      <table data-capability="update_item_quantity" width="100%" cellPadding={6}>
        <thead>
          <tr>
            <th align="left">Item</th>
            <th align="left">Quantity</th>
            <th align="left">Reorder level</th>
            <th align="left">Set quantity</th>
            <th align="left">Keep on this machine</th>
            <th align="left">Audit</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.name}>
              <td>{item.name}</td>
              <td>{item.quantity}</td>
              <td>{item.reorder_level}</td>
              <td>
                <form onSubmit={(event) => setQuantity(event, item)}>
                  <input
                    placeholder="New quantity"
                    type="number"
                    min="0"
                    value={quantities[item.name] || ""}
                    onChange={(e) => setQuantities({ ...quantities, [item.name]: e.target.value })}
                  />
                  <button type="submit">Set</button>
                </form>
              </td>
              <td>
                <button onClick={() => keepOnMachine(item)}>Write snapshot</button>
              </td>
              <td>
                <button onClick={() => audit(item)}>Audit</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <div data-capability="low_stock_list">
        <button onClick={evaluateLowStock}>Evaluate low stock</button>
        {asOf && <p>As of {asOf}</p>}
        {authority && <p><small>Authority: {authority}</small></p>}
        <ul>
          {short.map((item) => (
            <li key={item.name}>
              {item.name}: {item.quantity} of {item.reorder_level} (short {item.shortfall ?? 0})
            </li>
          ))}
        </ul>
      </div>

      <ul>
        {CAPABILITIES.map((id) => (
          <li key={id} data-capability={id}>
            {id}
          </li>
        ))}
      </ul>

      {message && <p role="status">{message}</p>}
    </section>
  );
}
