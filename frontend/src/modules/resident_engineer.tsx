/* Resident engineer: the platform's own inspection and intake surface.
 *
 * Left: what this build ships (capabilities and their live record counts).
 * Right: the two writes the business runs on — capture the customer once
 * (customer_records, deduplicated) and record the job against them
 * (booking_management) — then issue the quote from that booking
 * (quotes_and_invoices). Every figure comes back from the handler, with the
 * currency/tax status the operator's settings produced. */
import { useCallback, useEffect, useState } from "react";
import { Json, CAPABILITIES, call, create, list } from "../api";

const MODULE_ID = "resident_engineer";
const PRODUCT_ID = "product";

export default function ResidentEngineerModule() {
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [customer, setCustomer] = useState<Json>({
    full_name: "",
    phone: "",
    email: "",
    service_address: "",
    notes: "",
  });
  const [booking, setBooking] = useState<Json>({
    customer_id: "",
    service: "carpet steam clean",
    property_type: "house",
    rooms: 3,
    requested_at: "",
    price: "",
    status: "enquiry",
    notes: "",
  });
  const [customerId, setCustomerId] = useState<string>("");
  const [bookingId, setBookingId] = useState<string>("");
  const [quote, setQuote] = useState<Json | null>(null);
  const [log, setLog] = useState<string[]>([]);

  const refresh = useCallback(async () => {
    const next: Record<string, number> = {};
    for (const capability of CAPABILITIES) {
      const answer = await list(capability);
      next[capability] = Array.isArray(answer.body.items) ? answer.body.items.length : 0;
    }
    setCounts(next);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  function note(line: string) {
    setLog((previous) => [line, ...previous].slice(0, 8));
  }

  async function saveCustomer() {
    const answer = await create("customer_records", customer);
    if (answer.status !== 200 || answer.body.ok === false) {
      note("customer refused: " + JSON.stringify(answer.body).slice(0, 220));
      return;
    }
    const id = String(answer.body.id ?? answer.body.record?.id ?? "");
    setCustomerId(id);
    setBooking({ ...booking, customer_id: id });
    note(
      "customer " +
        (answer.body.repeat_customer ? "recognised (repeat)" : "captured") +
        " as " +
        id,
    );
    await refresh();
  }

  async function saveBooking() {
    if (!booking.customer_id) {
      note("capture the customer first so the booking has a customer_id");
      return;
    }
    const payload: Json = { ...booking, rooms: Number(booking.rooms) };
    if (payload.price === "") delete payload.price;
    const answer = await create("booking_management", payload);
    if (answer.status !== 200 || answer.body.ok === false) {
      note("booking refused: " + JSON.stringify(answer.body).slice(0, 220));
      return;
    }
    const id = String(answer.body.id ?? answer.body.record?.id ?? "");
    setBookingId(id);
    note("booking recorded as " + id + " with status " + String(payload.status));
    await refresh();
  }

  async function issueQuote() {
    if (!bookingId) {
      note("record the booking first — the quote is generated from it");
      return;
    }
    const answer = await create("quotes_and_invoices", {
      booking_id: bookingId,
      customer_id: booking.customer_id,
      service: booking.service,
      rooms: Number(booking.rooms),
      price: booking.price === "" ? undefined : Number(booking.price),
      document_type: "quote",
      tax_treatment: "exclusive",
    });
    if (answer.status !== 200 || answer.body.ok === false) {
      note("quote refused: " + JSON.stringify(answer.body).slice(0, 240));
      return;
    }
    setQuote(answer.body.document || answer.body.record || null);
    note("quote issued for booking " + bookingId);
    await refresh();
  }

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Resident engineer</h2>
        <p>
          Capture a customer once, record the job against them, and issue the
          quote. The table shows what each capability currently holds.
        </p>
      </header>

      <div data-panel="inventory">
        <table>
          <thead>
            <tr>
              <th>Capability</th>
              <th>Records</th>
              <th>Route</th>
            </tr>
          </thead>
          <tbody>
            {CAPABILITIES.map((capability) => (
              <tr key={capability} data-capability={capability}>
                <td>{capability}</td>
                <td>{counts[capability] ?? 0}</td>
                <td>
                  <button
                    type="button"
                    onClick={async () => {
                      const answer = await call("/v1/" + capability);
                      note(capability + " answered " + answer.status);
                    }}
                  >
                    Probe
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div data-panel="intake">
        <h3>Customer</h3>
        <input
          aria-label="full name"
          placeholder="full name"
          value={customer.full_name}
          onChange={(event) => setCustomer({ ...customer, full_name: event.target.value })}
        />
        <input
          aria-label="phone"
          placeholder="phone"
          value={customer.phone}
          onChange={(event) => setCustomer({ ...customer, phone: event.target.value })}
        />
        <input
          aria-label="email"
          placeholder="email"
          value={customer.email}
          onChange={(event) => setCustomer({ ...customer, email: event.target.value })}
        />
        <input
          aria-label="service address"
          placeholder="service address"
          value={customer.service_address}
          onChange={(event) =>
            setCustomer({ ...customer, service_address: event.target.value })
          }
        />
        <input
          aria-label="notes"
          placeholder="notes"
          value={customer.notes}
          onChange={(event) => setCustomer({ ...customer, notes: event.target.value })}
        />
        <button type="button" onClick={() => void saveCustomer()}>
          Save customer
        </button>
        <span className="dim">customer_id: {customerId || "—"}</span>

        <h3>Booking</h3>
        <input
          aria-label="service"
          placeholder="service"
          value={booking.service}
          onChange={(event) => setBooking({ ...booking, service: event.target.value })}
        />
        <input
          aria-label="rooms"
          type="number"
          min={1}
          value={booking.rooms}
          onChange={(event) => setBooking({ ...booking, rooms: event.target.value })}
        />
        <input
          aria-label="requested at"
          type="datetime-local"
          value={booking.requested_at}
          onChange={(event) => setBooking({ ...booking, requested_at: event.target.value })}
        />
        <input
          aria-label="price"
          type="number"
          step="0.01"
          placeholder="quoted price"
          value={booking.price}
          onChange={(event) => setBooking({ ...booking, price: event.target.value })}
        />
        <select
          aria-label="status"
          value={booking.status}
          onChange={(event) => setBooking({ ...booking, status: event.target.value })}
        >
          <option value="enquiry">enquiry</option>
          <option value="quoted">quoted</option>
          <option value="booked">booked</option>
          <option value="in_progress">in progress</option>
          <option value="completed">completed</option>
          <option value="paid">paid</option>
        </select>
        <button type="button" onClick={() => void saveBooking()}>
          Save booking
        </button>
        <button type="button" onClick={() => void issueQuote()}>
          Issue quote
        </button>
        <span className="dim">booking id: {bookingId || "—"}</span>
      </div>

      {quote && (
        <div data-panel="quote">
          <h3>Quote</h3>
          <pre>{JSON.stringify(quote, null, 2)}</pre>
        </div>
      )}

      <ol data-panel="log">
        {log.map((line, index) => (
          <li key={index}>{line}</li>
        ))}
      </ol>
    </section>
  );
}
