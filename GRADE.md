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
- PASS: Does the product deliver capability 'auth' as the brief asked: Auth capability (reused from the block store)? -- evidence: "The auth capability is present and wired in. `app/security.py` authenticates bearer tokens from the environment only: "There is no baked literal and no environment fallback token; an unset environment refuses every request", and it compares tokens with `hmac.compare_digest`. `app/tenancy.py` resolves the tenant from the principal: "Never from a payload or a client-supplied tenant name". `app/models.py` declares `AuthRecord` with `FIELDS = ["api_key", "principal", "owner"]`, `SENSITIVE_FIELDS = ("
- FAIL: Does the product deliver capability 'config' as the brief asked: Config capability (reused from the block store)? -- evidence: "The rendered product has no config code. It shows only answer.py, formula_intake.py, retrieval_index.py, router.py, retrieval_engine.py and tenancy.py, and none of them reads or writes settings. The brief says "Currency and number format are settings either way" and the model provider is "configured by environment variables", but no settings store or env-var loader appears in the product. Layer 1 lists `config` with `"one_input_passed": false`, and its vault entry reads `"not gradable -- kernel "
- PASS: Does screen 'command_center' render the capability it is declared for? -- evidence: "The command_center module is declared as the operator's control plane view and renders it from real endpoints: it fetches "/health", "/v1/capabilities", "/v1/audit" and "/v1/config", then shows a Runtime card ("checks" with ok/failed), a Capabilities table ("{capabilities.length} declared routes"), a "Policy (tenant signed)" card, an "Audit trail" card, and an "Ask the documents" form that posts to "/v1/product_core" with a Stop button ("abort.current?.abort()"). It renders claims ("{claim.text}"
- PASS: Does screen 'operational_chat' render the capability it is declared for? -- evidence: "The screen POSTs the real capability route (`post(token.trim(), "/v1/product_core", payload, controller.signal)`) with question, answer_text, citation_file, citation_location, authority_label and source_text. It offers a Stop button (`abort.current?.abort()`) and streams steps such as "grounding figures against typed spans". It renders claims with authority labels and cited span IDs (`authority: <strong>{claim.label}</strong> (layer {claim.layer})`), a typed spans table, grounding figure checks,"
- PASS: Does screen 'resident_engineer' render the capability it is declared for? -- evidence: "The screen renders tenant administration for the cited-answer product. It has a 'Laptop policy' card with a 'Store tenant policy' button that posts to /v1/config with scope "tenant", and a 'Load stored policy' button. It lists stored config in a 'Stored config' table (id, block, key, scope, value). It also has a 'Test the cited-answer path' card that posts to /v1/product_core and renders claims with `{claim.label} · cited spans ...` and a span table (span, type, value, unit). The Layer-1 UI run "
- FAIL: Is every number the product shows grounded in a kernel computation or a cited source? -- evidence: "The figure check ties numbers to material the caller supplies, not to an independently held source. In `app/actions/product_core.py`, `source = _source_text(payload)` reads `payload.get("source_text")`, and `extract_spans(source, citation_file, location)` builds the 'cited' spans from that pasted text. The UI placeholders confirm it: "paste the passage the answer must be grounded in" and "paste the answer prose; every figure must appear in the passage above". A user can paste a fabricated passag"
- OPEN: Does the product deliver capability 'config' as the brief asked: Config capability (reused from the block store)?
- OPEN: Is every number the product shows grounded in a kernel computation or a cited source?

## Next tasks
- re-run writer on: Does the product deliver capability 'config' as the brief asked: Config capability (reused from the block store)? -- grader FAIL: "The rendered product has no config code. It shows only answer.py, formula_intake.py, retrieval_index.py, router.py, retrieval_engine.py and tenancy.py, and none of them reads or writes settings. The brief says "Currency and number format are settings either way" and the model provider is "configured by environment variables", but no settings store or env-var loader appears in the product. Layer 1 lists `config` with `"one_input_passed": false`, and its vault entry reads `"not gradable -- kernel "
- re-run writer on: Is every number the product shows grounded in a kernel computation or a cited source? -- grader FAIL: "The figure check ties numbers to material the caller supplies, not to an independently held source. In `app/actions/product_core.py`, `source = _source_text(payload)` reads `payload.get("source_text")`, and `extract_spans(source, citation_file, location)` builds the 'cited' spans from that pasted text. The UI placeholders confirm it: "paste the passage the answer must be grounded in" and "paste the answer prose; every figure must appear in the passage above". A user can paste a fabricated passag"
