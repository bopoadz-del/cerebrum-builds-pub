/* Command centre: the office dispatch board.
 *
 * One list of incoming and upcoming jobs (office_dispatch_view), the ten
 * contractors (contractor_roster), and the action that assigns a job to one
 * of them with a POST to the same capability route. Assigning is scored by
 * the handler (service fit, locality, load) and answers with the dispatch
 * result; the board then reloads so the row shows its new contractor. */
import { useCallback, useEffect, useState } from "react";
import { Json, list, create } from "../api";

const MODULE_ID = "command_center";
const PRODUCT_ID = "product";

export default function CommandCenterModule() {
  const [jobs, setJobs] = useState<Json[]>([]);
  const [contractors, setContractors] = useState<Json[]>([]);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string>("");
  const [error, setError] = useState<string>("");

  const load = useCallback(async () => {
    const [dispatch, roster] = await Promise.all([
      list("office_dispatch_view"),
      list("contractor_roster"),
    ]);
    if (dispatch.status !== 200) {
      setError("dispatch view unavailable (" + dispatch.status + ")");
      return;
    }
    // The board the route joins from bookings, customers and dispatch rows;
    // older answers carry only the dispatch rows.
    setJobs(Array.isArray(dispatch.body.board) ? dispatch.body.board
      : Array.isArray(dispatch.body.items) ? dispatch.body.items : []);
    setContractors(Array.isArray(roster.body.items) ? roster.body.items : []);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function assign(job: Json) {
    const rowKey = String(job.id ?? job.booking_id ?? "");
    const contractorId = choice[rowKey] || String(job.contractor_id || "");
    if (!contractorId) {
      setNotice("choose a contractor for booking " + String(job.booking_id || job.id));
      return;
    }
    const answer = await create("office_dispatch_view", {
      booking_id: job.booking_id,
      contractor_id: contractorId,
      requested_at: job.requested_at,
      suburb: job.suburb,
      status: "assigned",
      job_id: job.job_id,
    });
    if (answer.status !== 200 || answer.body.ok === false) {
      setNotice("assignment refused: " + JSON.stringify(answer.body).slice(0, 240));
      return;
    }
    setNotice(
      "booking " +
        String(job.booking_id) +
        " assigned to " +
        contractorId +
        " (score " +
        String(answer.body.dispatch?.score ?? "n/a") +
        ")",
    );
    await load();
  }

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Office dispatch</h2>
        <p>
          Incoming and upcoming jobs. Office assignment is the primary path; the
          claim pool stays an option, not the default.
        </p>
      </header>

      <table>
        <thead>
          <tr>
            <th>Booking</th>
            <th>Customer</th>
            <th>Service</th>
            <th>Requested</th>
            <th>Price</th>
            <th>Status</th>
            <th>Contractor</th>
            <th>Assign</th>
          </tr>
        </thead>
        <tbody>
          {jobs.length === 0 && (
            <tr>
              <td colSpan={8}>No jobs on the board yet — record a booking first.</td>
            </tr>
          )}
          {jobs.map((job) => (
            <tr key={String(job.id ?? job.booking_id)} data-job={String(job.id ?? job.booking_id)}>
              <td>{String(job.booking_id || job.id)}</td>
              <td>{String(job.customer_name || job.customer_id || "")}</td>
              <td>{String(job.service || "")}</td>
              <td>{String(job.requested_at || "")}</td>
              <td>{String(job.price ?? "")}</td>
              <td>{String(job.status || "")}</td>
              <td>{String(job.contractor_name || job.contractor_id || "unassigned")}</td>
              <td>
                <select
                  aria-label={"contractor for " + String(job.booking_id || job.id)}
                  value={choice[String(job.id ?? job.booking_id)] || String(job.contractor_id || "")}
                  onChange={(event) =>
                    setChoice({ ...choice, [String(job.id ?? job.booking_id)]: event.target.value })
                  }
                >
                  <option value="">choose…</option>
                  {contractors.map((person) => (
                    <option key={String(person.id)} value={String(person.id)}>
                      {String(person.full_name || person.id)}
                    </option>
                  ))}
                </select>
                <button type="button" onClick={() => void assign(job)}>
                  Assign
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {notice && <p data-notice="dispatch">{notice}</p>}
      {error && <p data-error="dispatch">{error}</p>}
    </section>
  );
}
