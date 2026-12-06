# NOT_BUILT — Product Platform (pilot)

Everything below is either out of scope for this pilot build or a stand-in
behind a named interface. Nothing else in the product is stubbed: a capability
either does its work and is tested, or it is listed here.

## Laptop daemon (out of scope for this build)

- No daemon process, no device pairing, no daemon gateway over mutually
  authenticated TLS. Nothing dials out to a laptop and nothing connects into
  one.
- No OS-keystore device key and no policy-signing-key pinning. The tenant
  admin's laptop policy is stored as a tenant-scoped `config` record
  (`block: "platform"`, `scope: "tenant"`); it is not signed, versioned or
  enforced by a local process.
- No local DuckDB views, query lockdown, mount relay modes, 24-hour taint
  window, keyed parameter hashes or hash-chained local audit log.
- The brief's Gate 3 and Gate 4 (daemon, taint and sending) are therefore not
  claimed by this build.

## Cloud-side stand-ins

- **Citation support pass.** `product_core` checks structure, equality,
  provenance, units and quotations in code, and refuses an unsupported figure
  or quotation. The passage must be present, the citation location must name a
  reference, and a named clause/section reference must occur in the passage;
  the passage is content-addressed (`source_sha256`) so the checked bytes can
  be verified. It does not make the second, separate model call that judges
  whether a claim's meaning is supported by its spans; that judgement is not
  made and the README says so. Document ingestion is off in this build, so a
  citation is checked against the passage the caller supplies, not against an
  ingested, immutable document store.
- **Model loop.** The cited-answer turn checks prose the caller supplies; it
  does not run a multi-round model/tool loop, tool runner or per-session
  token/cost caps. `app/llm.py` carries the configured-provider client and
  fails closed when `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL` are absent.
- **Sessions and streaming.** There is no session service, ordered event log or
  resumable browser stream. The chat screens show the request's live client
  steps, a Stop control and the validated answer, but a reconnect does not
  replay events.
- **Document ingestion / RAG.** The brief's documents field is off, so no
  ingest/query HTTP surface is shipped and no corpus is seeded. The kernel's
  ingestion modules are present but no capability binds them.
- **Code execution isolation.** `code` runs static analysis by default and
  refuses execution unless `PLATFORM_CODE_EXECUTION=1`. When enabled it runs
  through the vendored block, not a micro-VM or no-network container sandbox.
- **Update signing.** Not built; there is no release-signing ceremony or
  signed release metadata check.
- **Local model mode, formal privacy noise, remote approval.** Out of scope;
  no policy keys for them are claimed.
- **Group-size and budget limits.** A summary-only relay and its group-size
  floor/drop rules are part of the daemon work and are not present here.

## Country, currency, tax

The customer declared no country and no currency. Nothing is guessed:
`app/money_settings` raises `MoneySettingMissing` when a value is required and
unset, and no money default is written into the tree. An operator declares
them at deploy time before any money-dependent request is served.
