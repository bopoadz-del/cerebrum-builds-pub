import { useEffect, useState } from "react";

type Capability = { id: string; fields?: { name: string }[] };

const token = () => window.localStorage.getItem("platform_token") || "";

async function call(path: string, init?: RequestInit) {
  const res = await fetch(path, {
    ...init,
    headers: { ...(init?.headers || {}), Authorization: "Bearer " + token() },
  });
  return { status: res.status, body: await res.json().catch(() => ({})) };
}

export default function App() {
  const [capabilities, setCapabilities] = useState<Capability[]>([]);
  const [reference, setReference] = useState("ipc-1");
  const [amount, setAmount] = useState("100000");
  const [out, setOut] = useState("");

  useEffect(() => {
    call("/v1/capabilities").then((r) => setCapabilities(r.body.items || []));
  }, []);

  const createCertificate = async () => {
    const r = await call("/v1/payment_certificate_lifecycle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reference, measured_value: Number(amount), certificate_status: "draft" }),
    });
    setOut(JSON.stringify(r.body, null, 2));
  };

  const listCertificates = async () => {
    const r = await call("/v1/payment_certificate_lifecycle");
    setOut(JSON.stringify(r.body, null, 2));
  };

  const calculateRetention = async () => {
    const r = await call("/v1/retention_auto_calculation", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reference, certified_amount: Number(amount), retention_rate: 0.05 }),
    });
    setOut(JSON.stringify(r.body, null, 2));
  };

  return (
    <main>
      <h1>Civil-Works Contracts Administration</h1>
      <p>{capabilities.length} capability(ies) served by the platform.</p>
      <label>Token <input onChange={(e) => window.localStorage.setItem("platform_token", e.target.value)} /></label>
      <label>Reference <input value={reference} onChange={(e) => setReference(e.target.value)} /></label>
      <label>Amount <input value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
      <button onClick={createCertificate}>Create certificate</button>
      <button onClick={listCertificates}>List certificates</button>
      <button onClick={calculateRetention}>Calculate retention</button>
      <pre>{out}</pre>
    </main>
  );
}
