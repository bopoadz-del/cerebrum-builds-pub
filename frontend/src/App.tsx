/**
 * Stock List operator surface.
 *
 * Built on the platform console's contract: capabilities are discovered from
 * GET /v1/capabilities, and every control posts to the real capability route
 * it names. There are no placeholder routes in this file.
 */
import React, { useEffect, useState } from "react";

const API = "/v1";

type Field = { name: string; type: string; required?: boolean; min?: number; allowed_values?: string[] };
type Capability = { id: string; name: string; fields: Field[] };
type Item = { id: number; name: string; quantity: number; reorder_level: number };

function auth(token: string) {
  return { Authorization: `Bearer ${token}`, "Content-Type": "application/json" };
}

async function call(path: string, method: string, token: string, body?: unknown) {
  const res = await fetch(API + path, {
    method,
    headers: auth(token),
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

export default function App() {
  const [token, setToken] = useState("");
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [short, setShort] = useState<Item[]>([]);
  const [authority, setAuthority] = useState<string>("");
  const [message, setMessage] = useState<string>("");
  const [form, setForm] = useState({ name: "", quantity: "1", reorder_level: "2" });
  const [newQuantity, setNewQuantity] = useState("");

  async function refresh() {
    const listed = await call("/capabilities", "GET", token);
    if (listed.status === 200) setCapabilities(listed.body.items || []);
    const stock = await call("/add_stock_item", "GET", token);
    if (stock.status === 200) setItems(stock.body.items || []);
  }

  useEffect(() => {
    if (token) refresh();
  }, [token]);

  async function addItem(event: React.FormEvent) {
    event.preventDefault();
    const res = await call("/add_stock_item", "POST", token, {
      name: form.name,
      quantity: Number(form.quantity),
      reorder_level: Number(form.reorder_level),
    });
    setMessage(res.status === 200 ? `Stored item ${res.body.record.name}` : JSON.stringify(res.body));
    setForm({ ...form, name: "" });
    refresh();
  }

  async function changeQuantity(event: React.FormEvent, name: string) {
    event.preventDefault();
    const res = await call("/update_item_quantity", "POST", token, {
      name,
      quantity: Number(newQuantity),
    });
    setMessage(res.status === 200 ? `${name} is now ${newQuantity}` : JSON.stringify(res.body));
    setNewQuantity("");
    refresh();
  }

  async function loadLowStock() {
    const res = await call("/low_stock_list", "POST", token, {});
    if (res.status === 200) {
      setShort(res.body.items || []);
      setAuthority((res.body.authority && res.body.authority.authority) || "");
    } else {
      setMessage(JSON.stringify(res.body));
    }
  }

  async function keepLocal(item: Item) {
    const res = await call("/local_stock_store", "POST", token, {
      name: item.name,
      quantity: item.quantity,
      reorder_level: item.reorder_level,
    });
    setMessage(res.status === 200 ? `Wrote ${res.body.file_path}` : JSON.stringify(res.body));
  }

  async function auditItem(item: Item) {
    const res = await call("/audit", "POST", token, {
      action: "log",
      event: "stock_list.quantity_changed",
      resource_type: "stock_item",
      details: `${item.name} quantity ${item.quantity}`,
    });
    setMessage(res.status === 200 ? "Audit event recorded" : JSON.stringify(res.body));
  }

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", maxWidth: 980, margin: "0 auto", padding: 24 }}>
      <h1>Stock List</h1>
      <p>One shop, one user, three operations: add an item, change its quantity, list what is below its reorder level.</p>

      <label>
        Platform token {" "}
        <input type="password" value={token} onChange={(e) => setToken(e.target.value)} />
      </label>
      <p>{capabilities.length} capability(ies)</p>

      <form onSubmit={addItem} style={{ display: "flex", gap: 8, margin: "16px 0" }}>
        <input placeholder="Item name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <input placeholder="Quantity" type="number" min="0" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} />
        <input placeholder="Reorder level" type="number" min="0" value={form.reorder_level} onChange={(e) => setForm({ ...form, reorder_level: e.target.value })} />
        <button type="submit">Add item</button>
      </form>

      <table width="100%" cellPadding={6}>
        <thead>
          <tr><th align="left">Item</th><th align="left">Quantity</th><th align="left">Reorder level</th><th /></tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id}>
              <td>{item.name}</td>
              <td>{item.quantity}</td>
              <td>{item.reorder_level}</td>
              <td>
                <input placeholder="New quantity" type="number" min="0" value={newQuantity} onChange={(e) => setNewQuantity(e.target.value)} />
                <button onClick={(event) => changeQuantity(event, item.name)}>Set quantity</button>
                <button onClick={() => keepLocal(item)}>Keep on this machine</button>
                <button onClick={() => auditItem(item)}>Audit</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>Below reorder level</h2>
      <button onClick={loadLowStock}>Evaluate now</button>
      {authority && <p><small>Authority: {authority}</small></p>}
      <ul>
        {short.map((item) => (
          <li key={item.id}>{item.name}: {item.quantity} of {item.reorder_level}</li>
        ))}
      </ul>

      {message && <p><small>{message}</small></p>}
    </main>
  );
}
