# GRADE -- product

**Certified:** NO (Layer 1 decides; Layer 2 can only block)

## Layer 1 (deterministic): GREEN
- Functions graded: 10 (min 4)
  - `product_core`: PASS; mutants killed field_dependence; survived none
  - `audit`: PASS; mutants killed field_dependence; survived none
  - `auth`: PASS; mutants killed field_dependence; survived none
  - `code`: PASS; mutants killed field_dependence; survived none
  - `config`: PASS; mutants killed field_dependence; survived none
  - `database`: PASS; mutants killed field_dependence; survived none
  - `email`: PASS; mutants killed field_dependence; survived none
  - `image`: PASS; mutants killed field_dependence; survived none
  - `notification`: PASS; mutants killed field_dependence; survived none
  - `webhook`: PASS; mutants killed field_dependence; survived none
- UI steps passed: 16/16
- UI steps not applicable: attach:pdf (the brief's documents field does not turn it on), attach:xlsx (the brief's documents field does not turn it on), parsed:status (the brief's documents field does not turn it on), answer:cited (the brief's documents field does not turn it on)

## Layer 2 (separate grader context): ran
- PASS: Does the product deliver capability 'auth' as the brief asked: Auth capability (reused from the block store)? -- evidence: "The auth capability is present and works as a generic block. `app/models.py` defines `AuthRecord` with `FIELDS = ["api_key", "principal", "owner"]`, `SENSITIVE_FIELDS = ("api_key",)` and `CONSTRAINTS = {"principal": {"required": True}}`. `app/routes.py` skips sensitive fields when saving: `if name in payload and name not in sensitive`. `app/security.py` does bearer-token authentication with `hmac.compare_digest`, tokens only from the `PLATFORM_TOKEN` and `TENANT_TOKENS` environment variables, an"
- FAIL: Does the product deliver capability 'config' as the brief asked: Config capability (reused from the block store)? -- evidence: "The brief asks for a config capability (reused from the block store), but the rendered source contains no config code. It shows only answer.py ("Kernel-first answering with labelled out-of-kernel improvisation"), formula_intake.py (overlay submission), retrieval_index.py, router.py ("/v1/product/ingestion" upload/answer/overlays routes), retrieval_engine.py and tenancy.py. None reads, writes or scopes config by block, key, value or scope. Layer-1 marks the config function as passing with a probe"
- PASS: Does screen 'command_center' render the capability it is declared for? -- evidence: "The module header says "command_center -- the operator's control plane view". It loads /health, /v1/capabilities, /v1/audit and /v1/config. It renders cards titled "Runtime", "Capabilities", "Policy (tenant signed)" and "Audit trail". It also renders an "Ask the documents" card that posts to /v1/product_core and has a Stop button (`abort.current?.abort()`). Claims show `claim.text`, `claim.label` and cited span IDs, and the typed spans are listed. The daemon is stated plainly as out of scope: "T"
- PASS: Does screen 'operational_chat' render the capability it is declared for? -- evidence: "The screen POSTs the real capability route (`post(token.trim(), "/v1/product_core", payload, controller.signal)`) with question, answer_text, citation_file, citation_location, authority_label, source_text and optional formula_id. It renders everything from the response: claims with `authority: <strong>{claim.label}</strong>` and `cited spans`, a typed spans table (`span.id`, `span.kind`, `span.value`, `span.unit`), a Grounding panel (`grounding.figure_checks`), a Formula card (`result.formula`) "
- PASS: Does screen 'resident_engineer' render the capability it is declared for? -- evidence: "The resident_engineer screen is declared as tenant administration (policy, block config, cited-answer test). It renders: a policy editor with "Store tenant policy" (POST /v1/config scope tenant, mounts/sensitivity/relay/allowed_tools/max_age_days), a "Stored config" table from GET /v1/config, a "Live block configuration answer", and a "Test the cited-answer path" posting to /v1/product_core and rendering claims ("claim.label · cited spans") and a spans table (id, type, value, unit)."
- FAIL: Is every number the product shows grounded in a kernel computation or a cited source? -- evidence: "Not every shown number traces to a kernel computation or a real cited source. (1) The policy editor pre-fills unsourced figures: `DEFAULT_POLICY = { version: 1, ... max_age_days: 7, budgets: { tool_calls: 200, tokens: 400000, minutes: 60 }, consent_prompts_per_10m: 5 }`. (2) The 'cited' source is whatever the caller types. `product_core.handle` grounds `answer_text` against the caller's own `source_text` (default "Clause 7 Payment: the contract value is SAR 1,250,000.00..."), and there is no ind"
- OPEN: Does the product deliver capability 'config' as the brief asked: Config capability (reused from the block store)?
- OPEN: Is every number the product shows grounded in a kernel computation or a cited source?

## Next tasks
- re-run writer on: Does the product deliver capability 'config' as the brief asked: Config capability (reused from the block store)? -- grader FAIL: "The brief asks for a config capability (reused from the block store), but the rendered source contains no config code. It shows only answer.py ("Kernel-first answering with labelled out-of-kernel improvisation"), formula_intake.py (overlay submission), retrieval_index.py, router.py ("/v1/product/ingestion" upload/answer/overlays routes), retrieval_engine.py and tenancy.py. None reads, writes or scopes config by block, key, value or scope. Layer-1 marks the config function as passing with a probe"
- re-run writer on: Is every number the product shows grounded in a kernel computation or a cited source? -- grader FAIL: "Not every shown number traces to a kernel computation or a real cited source. (1) The policy editor pre-fills unsourced figures: `DEFAULT_POLICY = { version: 1, ... max_age_days: 7, budgets: { tool_calls: 200, tokens: 400000, minutes: 60 }, consent_prompts_per_10m: 5 }`. (2) The 'cited' source is whatever the caller types. `product_core.handle` grounds `answer_text` against the caller's own `source_text` (default "Clause 7 Payment: the contract value is SAR 1,250,000.00..."), and there is no ind"
