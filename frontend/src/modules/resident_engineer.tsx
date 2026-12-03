/* resident_engineer — the site engineer's measured-work surface.
   Measures BOQ lines, raises the certificate, and follows its status. */
import { useEffect, useState, type FormEvent } from "react";
import { authority, create, list, money } from "./api";

const MODULE_ID = "resident_engineer";
const PRODUCT_ID = "construction";

type Line = { description: string; quantity: string; rate: string };

export default function ResidentEngineerModule() {
  const [certificateNumber, setCertificateNumber] = useState<string>("");
  const [contract, setContract] = useState<string>("");
  const [valuationDate, setValuationDate] = useState<string>("");
  const [completionDate, setCompletionDate] = useState<string>("");
  const [lines, setLines] = useState<Line[]>([
    { description: "", quantity: "", rate: "" },
  ]);
  const [certificates, setCertificates] = useState<any[]>([]);
  const [signoffs, setSignoffs] = useState<any[]>([]);
  const [permission, setPermission] = useState<any>(null);
  const [notice, setNotice] = useState<string>("");
  const [error, setError] = useState<string>("");

  async function refresh() {
    const [certificateRows, signoffRows] = await Promise.all([
      list("interim_payment_certificates"),
      list("client_reviewer_signoff"),
    ]);
    setCertificates(certificateRows);
    setSignoffs(signoffRows);
  }

  async function checkPermission() {
    const answer = await create("role_based_permissions", {
      member_name: "site-engineer-1",
      member_role: "site_engineer",
      requested_permission: "raise",
      resource: "interim_payment_certificates",
      permission_action: "check",
    });
    if (answer.ok) {
      setPermission(answer.record);
    } else {
      setError("Permission check refused: " + answer.error);
    }
  }

  useEffect(() => {
    refresh();
    checkPermission();
  }, []);

  function updateLine(index: number, patch: Partial<Line>) {
    setLines((current) =>
      current.map((line, position) =>
        position === index ? { ...line, ...patch } : line
      )
    );
  }

  async function raise(event: FormEvent) {
    event.preventDefault();
    const answer = await create("interim_payment_certificates", {
      certificate_number: certificateNumber,
      contract_reference: contract,
      valuation_date: valuationDate,
      completion_date: completionDate,
      boq_lines: lines.map((line) => ({
        description: line.description,
        quantity: Number(line.quantity || 0),
        rate: Number(line.rate || 0),
      })),
      certificate_action: "raise",
    });
    if (!answer.ok) {
      setError("Certificate refused: " + answer.error);
      return;
    }
    setError("");
    setNotice(
      "Certificate " +
        answer.record.certificate_number +
        " is " +
        answer.record.status +
        " — measured " +
        money(answer.record.measured_amount) +
        ", retention " +
        money(answer.record.retention_amount) +
        " — " +
        authority(answer.record)
    );
    await refresh();
  }

  async function advance(certificate: any) {
    const next =
      certificate.status === "submitted"
        ? "review"
        : certificate.status === "reviewed"
        ? "approve"
        : certificate.status === "approved"
        ? "issue"
        : null;
    if (!next) return;
    const answer = await create("interim_payment_certificates", {
      certificate_number: certificate.certificate_number,
      contract_reference: certificate.contract_reference,
      certificate_action: next,
    });
    setNotice(
      answer.ok
        ? "Certificate " + answer.record.status + " — " + authority(answer.record)
        : "Action refused: " + answer.error
    );
    await refresh();
  }

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Resident engineer</h2>
        <p>
          Measure the bill-of-quantities lines on site, raise the interim
          payment certificate, and follow it through review, approval and issue.
        </p>
      </header>

      <div className="card">
        <h3>Site permissions</h3>
        {permission ? (
          <p>
            Site engineer may raise:{" "}
            <strong>{permission.allowed ? "yes" : "no"}</strong>{" "}
            <span className="label">{permission.decision}</span>{" "}
            <span className="dim">
              Grants: {(permission.permissions || []).join(", ")}
            </span>
          </p>
        ) : (
          <p className="dim">Checking the role matrix…</p>
        )}
      </div>

      <form className="card" onSubmit={raise}>
        <h3>Measured work</h3>
        <div className="row">
          <label>
            Certificate
            <input
              value={certificateNumber}
              onChange={(event) => setCertificateNumber(event.target.value)}
            />
          </label>
          <label>
            Contract
            <input value={contract} onChange={(event) => setContract(event.target.value)} />
          </label>
          <label>
            Valuation
            <input
              value={valuationDate}
              onChange={(event) => setValuationDate(event.target.value)}
            />
          </label>
          <label>
            Completion
            <input
              value={completionDate}
              onChange={(event) => setCompletionDate(event.target.value)}
            />
          </label>
        </div>
        <table>
          <thead>
            <tr>
              <th>Description</th>
              <th>Quantity</th>
              <th>Rate</th>
              <th>Value</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line, index) => (
              <tr key={index}>
                <td>
                  <input
                    value={line.description}
                    onChange={(event) =>
                      updateLine(index, { description: event.target.value })
                    }
                  />
                </td>
                <td>
                  <input
                    value={line.quantity}
                    onChange={(event) =>
                      updateLine(index, { quantity: event.target.value })
                    }
                  />
                </td>
                <td>
                  <input
                    value={line.rate}
                    onChange={(event) => updateLine(index, { rate: event.target.value })}
                  />
                </td>
                <td className="dim">quantity x rate</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="row">
          <button
            type="button"
            onClick={() =>
              setLines([...lines, { description: "", quantity: "0", rate: "0" }])
            }
          >
            Add line
          </button>
          <strong>The platform computes the measured total on submit</strong>
          <button type="submit">Raise certificate</button>
        </div>
        {error ? <p className="err">{error}</p> : null}
        {notice ? <p className="dim">{notice}</p> : null}
      </form>

      <div className="card">
        <h3>Certificate chain</h3>
        {certificates.length === 0 ? (
          <p className="dim">No certificates raised yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Certificate</th>
                <th>Status</th>
                <th>Measured</th>
                <th>Net</th>
                <th>Sign-off</th>
                <th>Next</th>
              </tr>
            </thead>
            <tbody>
              {certificates.map((row) => (
                <tr key={row.id}>
                  <td>{row.certificate_number}</td>
                  <td>{row.status}</td>
                  <td>{money(row.measured_amount)}</td>
                  <td>{money(row.net_amount)}</td>
                  <td>{row.signoff_status}</td>
                  <td>
                    <button type="button" onClick={() => advance(row)}>
                      advance
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h3>Client reviewer responses</h3>
        {signoffs.length === 0 ? (
          <p className="dim">No sign-off routed yet.</p>
        ) : (
          <ul>
            {signoffs.map((row) => (
              <li key={row.id}>
                {row.certificate_reference}: {row.signoff_decision} with{" "}
                {row.client_reviewer || "client reviewer"}{" "}
                <span className="label">{row.response_state || row.signoff_action}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
