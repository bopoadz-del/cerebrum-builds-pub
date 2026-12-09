# GRADE -- product

**Certified:** NO (Layer 1 decides; Layer 2 can only block)

## Layer 1 (deterministic): GREEN
- Functions graded: 16 (min 4)
  - `customer_records`: PASS; mutants killed field_dependence; survived none
  - `booking_management`: PASS; mutants killed field_dependence; survived none
  - `contractor_roster`: PASS; mutants killed field_dependence; survived none
  - `office_dispatch_view`: PASS; mutants killed field_dependence; survived none
  - `quotes_and_invoices`: PASS; mutants killed field_dependence; survived none
  - `contractor_field_view`: PASS; mutants killed field_dependence; survived none
  - `claim_pool_mode_optional`: PASS; mutants killed field_dependence; survived none
  - `document_upload_and_price_list`: PASS; mutants killed field_dependence; survived none
  - `audit`: PASS; mutants killed field_dependence; survived none
  - `capture`: PASS; mutants killed field_dependence; survived none
  - `code`: PASS; mutants killed field_dependence; survived none
  - `config`: PASS; mutants killed field_dependence; survived none
  - `email`: PASS; mutants killed field_dependence; survived none
  - `team`: PASS; mutants killed field_dependence; survived none
  - `voice`: PASS; mutants killed field_dependence; survived none
  - `notification`: PASS; mutants killed field_dependence; survived none
- UI steps passed: 22/22
- UI steps not applicable: attach:pdf (the brief's documents field does not turn it on), attach:xlsx (the brief's documents field does not turn it on), parsed:status (the brief's documents field does not turn it on), answer:cited (the brief's documents field does not turn it on)

## Layer 2 (separate grader context): ran
- PASS: Does the product deliver capability 'config' as the brief asked: Config capability (reused from the block store)? -- evidence: "The rendered source excerpt contains no config module, so this rests on the Layer-1 results. Layer-1 lists the config capability as `{"capability_id": "config", "depends_on": ["key", "value", "namespace"], "mutants_killed": ["field_dependence"], "ok": true, "two_input_passed": true}`. The UI step `route:/v1/config` passed, and `failing` is empty. A key/value/namespace store is what the brief needs for configurable currency, GST and deposit. The pass is weak because the vault marks it `not gradab"
- PASS: Does screen 'command_center' render the capability it is declared for? -- evidence: "The command_center module renders the office dispatch board: it lists jobs via list("office_dispatch_view") in a table (Booking, Requested, Suburb, Status, Contractor, Assign), loads the contractor roster via list("contractor_roster") into a per-row <select>, and the Assign button POSTs create("office_dispatch_view", {booking_id, contractor_id, ..., status: "assigned"}) then reloads. The header says "Incoming and upcoming jobs. Office assignment is the primary path; the claim pool stays an optio"
- PASS: Does screen 'operational_chat' render the capability it is declared for? -- evidence: "The screen is declared for operational chat over the price list and renders that capability: it has an upload panel (`create("document_upload_and_price_list", {filename, content_type: "text/plain", content})`), a compose panel with an `ask()` that calls `create("document_upload_and_price_list", { question: text })`, and a transcript showing cited answers (`{String(source.filename || source.document_id)} lines {String(source.line_start)}–{String(source.line_end)}`) plus authority labels. It also "
- PASS: Does screen 'resident_engineer' render the capability it is declared for? -- evidence: "The resident_engineer module renders an inventory table of CAPABILITIES with live counts (`<tr key={capability} data-capability={capability}><td>{capability}</td><td>{counts[capability] ?? 0}</td>`), a customer intake form calling `create("customer_records", customer)` with repeat-customer recognition (`answer.body.repeat_customer ? "recognised (repeat)" : "captured"`), a booking form calling `create("booking_management", payload)` with the status select enquiry→paid, and an 'Issue quote' button"
- PASS: Is every number the product shows grounded in a kernel computation or a cited source? -- evidence: "The money figures in quotes_and_invoices carry a named source each. Subtotal is `{"figure": "subtotal", "source": "booking:price"}`. Tax comes from `formulas.evaluate(TAX_KEY, ...)` and total from `formulas.evaluate(GROSS_KEY, ...)`, with sources `kernel:universal:tax_amount_v1` and `kernel:universal:gross_from_net_v1`. Deposit is cited as `setting:PLATFORM_RATE_DEPOSIT`. Missing inputs are withheld rather than invented: `total_status = "withheld: no quoted price"`, and the test asserts `documen"
