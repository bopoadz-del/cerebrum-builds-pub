/* command_center — the commercial control room.
   Reads the live capability routes and raises certificates / settings. */
import { useEffect, useState, type FormEvent } from "react";
import {
  authority,
  call,
  create,
  list,
  money,
  platformToken,
  rememberToken,
} from "./api";

const MODULE_ID = "command_center";
const PRODUCT_ID = "construction";

type Rows = {
  certificates: any[];
  settings: any[];
  retention: any[];
  damages: any[];
  signoffs: any[];
};

export default function CommandCenterModule() {
  const [token, setToken] = useState<string>(platformToken());
  const [rows, setRows] = useState<Rows>({
    certificates: [],
    settings: [],
    retention: [],
    damages: [],
    signoffs: [],
  });
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");
  const [settings, setSettings] = useState({
    contract_reference: "",
    retention_percentage: "",
    retention_cap: "",
    retention_release_trigger: "on_issue",
    delay_damages_rate: "",
    delay_damages_cap: "",
    delay_damages_grace_days: "",
    vat_enabled: "false",
    vat_rate: "",
    actor_role: "contracts_manager",
  });
  const [certificate, setCertificate] = useState({
    certificate_number: "",
    contract_reference: "",
    measured_amount: "",
    valuation_date: "",
    completion_date: "",
    certificate_action: "raise",
  });

  async function refresh() {
    const [caps, certificates, settingsRows, retention, damages, signoffs] =
      await Promise.all([
        call("/v1/capabilities"),
        list("interim_payment_certificates"),
        list("commercial_settings_control"),
        list("retention_ledger"),
        list("delay_damages_deduction"),
        list("client_reviewer_signoff"),
      ]);
    if (caps.status === 401) {
      setError("The platform refused the token (401). Paste the platform token.");
      return;
    }
    setError("");
    setRows({ certificates, settings: settingsRows, retention, damages, signoffs });
  }

  useEffect(() => {
    refresh();
  }, []);

  async function saveToken() {
    rememberToken(token.trim());
    await refresh();
  }

  async function submitSettings(event: FormEvent) {
    event.preventDefault();
    const optional = (value: string) => (value.trim() === "" ? undefined : Number(value));
    const fields: Record<string, any> = {
      contract_reference: settings.contract_reference,
      retention_release_trigger: settings.retention_release_trigger,
      vat_enabled: settings.vat_enabled === "true",
      actor_role: settings.actor_role,
    };
    const numbers: Record<string, string> = {
      retention_percentage: settings.retention_percentage,
      retention_cap: settings.retention_cap,
      delay_damages_rate: settings.delay_damages_rate,
      delay_damages_cap: settings.delay_damages_cap,
      delay_damages_grace_days: settings.delay_damages_grace_days,
      vat_rate: settings.vat_rate,
    };
    for (const [key, value] of Object.entries(numbers)) {
      const parsed = optional(value);
      if (parsed !== undefined) fields[key] = parsed;
    }
    const answer = await create("commercial_settings_control", fields);
    setNotice(
      answer.ok
        ? "Settings stored for " +
            settings.contract_reference +
            " — " +
            authority(answer.record) +
            (answer.record && answer.record.settings_fingerprint
              ? " — version " + answer.record.settings_fingerprint
              : "")
        : "Settings refused: " + answer.error
    );
    await refresh();
  }

  async function submitCertificate(event: FormEvent) {
    event.preventDefault();
    const answer = await create("interim_payment_certificates", {
      certificate_number: certificate.certificate_number,
      contract_reference: certificate.contract_reference,
      measured_amount: Number(certificate.measured_amount),
      valuation_date: certificate.valuation_date,
      completion_date: certificate.completion_date,
      certificate_action: certificate.certificate_action,
    });
    setNotice(
      answer.ok
        ? "Certificate " +
            answer.record.status +
            " — net " +
            money(answer.record.net_amount) +
            " — " +
            authority(answer.record)
        : "Certificate refused: " + answer.error
    );
    await refresh();
  }

  const netCertified = rows.certificates.reduce(
    (sum, row) => sum + Number(row.net_amount || 0),
    0
  );
  const retentionHeld = rows.retention.reduce(
    (sum, row) => sum + Number(row.retention_balance || 0),
    0
  );
  const damagesApplied = rows.damages.reduce(
    (sum, row) => sum + Number(row.deduction_amount || 0),
    0
  );
  const pendingSignoff = rows.signoffs.filter(
    (row) => row.signoff_decision === "pending"
  ).length;

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Command centre</h2>
        <p>
          Live commercial position for the civil-works contract: certificates,
          retention, delay damages and client sign-off, all read from the
          platform routes.
        </p>
      </header>

      <div className="row">
        <input
          type="password"
          value={token}
          placeholder="platform token"
          onChange={(event) => setToken(event.target.value)}
        />
        <button type="button" onClick={saveToken}>
          Connect
        </button>
        <button type="button" onClick={refresh}>
          Refresh
        </button>
      </div>
      {error ? <p className="err">{error}</p> : null}
      {notice ? <p className="dim">{notice}</p> : null}

      <div className="cards">
        <article className="card">
          <h3>Certificates</h3>
          <strong>{rows.certificates.length}</strong>
          <p className="dim">Net certified {money(netCertified)}</p>
        </article>
        <article className="card">
          <h3>Retention held</h3>
          <strong>{money(retentionHeld)}</strong>
          <p className="dim">{rows.retention.length} ledger entries</p>
          <p className="label">kernel universal:tax_amount_v1</p>
        </article>
        <article className="card">
          <h3>Delay damages</h3>
          <strong>{money(damagesApplied)}</strong>
          <p className="dim">{rows.damages.length} deductions</p>
          <p className="label">kernel universal:late_fee_simple_v1</p>
        </article>
        <article className="card">
          <h3>Awaiting client</h3>
          <strong>{pendingSignoff}</strong>
          <p className="dim">{rows.signoffs.length} routed sign-offs</p>
        </article>
      </div>

      <form className="card" onSubmit={submitSettings}>
        <h3>Commercial settings</h3>
        <p className="dim">
          Every figure is entered here; nothing is pre-filled or assumed.
          Reads come back from the stored version for this contract.
          Retention and VAT use the kernel formula universal:tax_amount_v1;
          delay damages use universal:late_fee_simple_v1.
        </p>
        <div className="row">
          <label>
            Contract
            <input
              value={settings.contract_reference}
              placeholder="contract reference"
              onChange={(event) =>
                setSettings({ ...settings, contract_reference: event.target.value })
              }
            />
          </label>
          <label>
            Acting role
            <select
              value={settings.actor_role}
              onChange={(event) =>
                setSettings({ ...settings, actor_role: event.target.value })
              }
            >
              <option value="contracts_manager">Contracts manager</option>
              <option value="quantity_surveyor">Quantity surveyor</option>
              <option value="site_engineer">Site engineer</option>
              <option value="finance">Finance</option>
              <option value="client_reviewer">Client reviewer</option>
            </select>
          </label>
          <label>
            Retention %
            <input
              value={settings.retention_percentage}
              placeholder="required — no default"
              onChange={(event) =>
                setSettings({ ...settings, retention_percentage: event.target.value })
              }
            />
          </label>
          <label>
            Retention cap
            <input
              value={settings.retention_cap}
              placeholder="no assumed cap"
              onChange={(event) =>
                setSettings({ ...settings, retention_cap: event.target.value })
              }
            />
          </label>
          <label>
            Release
            <select
              value={settings.retention_release_trigger}
              onChange={(event) =>
                setSettings({ ...settings, retention_release_trigger: event.target.value })
              }
            >
              <option value="on_issue">on issue</option>
              <option value="half_release">half release</option>
              <option value="final_release">final release</option>
            </select>
          </label>
        </div>
        <div className="row">
          <label>
            Delay rate/day
            <input
              value={settings.delay_damages_rate}
              placeholder="from the contract"
              onChange={(event) =>
                setSettings({ ...settings, delay_damages_rate: event.target.value })
              }
            />
          </label>
          <label>
            Delay cap
            <input
              value={settings.delay_damages_cap}
              placeholder="from the contract"
              onChange={(event) =>
                setSettings({ ...settings, delay_damages_cap: event.target.value })
              }
            />
          </label>
          <label>
            Grace days
            <input
              value={settings.delay_damages_grace_days}
              placeholder="from the contract"
              onChange={(event) =>
                setSettings({ ...settings, delay_damages_grace_days: event.target.value })
              }
            />
          </label>
          <label>
            VAT
            <select
              value={settings.vat_enabled}
              onChange={(event) =>
                setSettings({ ...settings, vat_enabled: event.target.value })
              }
            >
              <option value="true">enabled</option>
              <option value="false">disabled</option>
            </select>
          </label>
          <label>
            VAT rate
            <input
              value={settings.vat_rate}
              placeholder="from the contract"
              onChange={(event) => setSettings({ ...settings, vat_rate: event.target.value })}
            />
          </label>
        </div>
        <button type="submit">Store settings</button>
      </form>

      <form className="card" onSubmit={submitCertificate}>
        <h3>Raise an interim payment certificate</h3>
        <div className="row">
          <label>
            Certificate
            <input
              value={certificate.certificate_number}
              placeholder="IPC-001"
              onChange={(event) =>
                setCertificate({ ...certificate, certificate_number: event.target.value })
              }
            />
          </label>
          <label>
            Contract
            <input
              value={certificate.contract_reference}
              placeholder="contract reference"
              onChange={(event) =>
                setCertificate({ ...certificate, contract_reference: event.target.value })
              }
            />
          </label>
          <label>
            Measured amount
            <input
              value={certificate.measured_amount}
              placeholder="measured work"
              onChange={(event) =>
                setCertificate({ ...certificate, measured_amount: event.target.value })
              }
            />
          </label>
          <label>
            Valuation date
            <input
              value={certificate.valuation_date}
              onChange={(event) =>
                setCertificate({ ...certificate, valuation_date: event.target.value })
              }
            />
          </label>
          <label>
            Action
            <select
              value={certificate.certificate_action}
              onChange={(event) =>
                setCertificate({ ...certificate, certificate_action: event.target.value })
              }
            >
              <option value="raise">raise</option>
              <option value="review">review</option>
              <option value="approve">approve</option>
              <option value="issue">issue</option>
            </select>
          </label>
        </div>
        <button type="submit">Submit to the platform</button>
      </form>

      <div className="card">
        <h3>Certificate status trail</h3>
        {rows.certificates.length === 0 ? (
          <p className="dim">No certificates recorded yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Certificate</th>
                <th>Status</th>
                <th>Net</th>
                <th>Retention</th>
                <th>Delay damages</th>
                <th>Sign-off</th>
                <th>Authority</th>
              </tr>
            </thead>
            <tbody>
              {rows.certificates.map((row) => (
                <tr key={row.id}>
                  <td>{row.certificate_number}</td>
                  <td>{row.status}</td>
                  <td>{money(row.net_amount)}</td>
                  <td>{money(row.retention_amount)}</td>
                  <td>{money(row.delay_damages_amount)}</td>
                  <td>{row.signoff_status}</td>
                  <td className="label">{authority(row)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
