# GRADE -- retail

**Certified:** NO (Layer 1 decides; Layer 2 can only block)

## Layer 1 (deterministic): GREEN
- Functions graded: 5 (min 4)
  - `add_stock_item`: PASS; mutants killed field_dependence; survived none
  - `update_item_quantity`: PASS; mutants killed field_dependence; survived none
  - `low_stock_list`: PASS; mutants killed field_dependence; survived none
  - `local_stock_store`: PASS; mutants killed field_dependence; survived none
  - `audit`: PASS; mutants killed field_dependence; survived none
- UI steps passed: 11/11
- UI steps not applicable: attach:pdf (the brief's documents field does not turn it on), attach:xlsx (the brief's documents field does not turn it on), parsed:status (the brief's documents field does not turn it on), answer:cited (the brief's documents field does not turn it on)

## Layer 2 (separate grader context): ran
- PASS: Does the product deliver capability 'audit' as the brief asked: Audit capability (reused from the block store)? -- evidence: "The audit capability is wired end to end. `app/models.py` declares `class Audit` with `ENTITY = "audit"` and an `action` field limited to "log", "query", "export", "verify_chain", "get_stats" and "tamper_check". `app/routers/api.py` maps `"audit": audit` in `HANDLERS` and exposes POST, GET list and GET read routes at `/v1/audit`. The create route's generic branch calls `handler.handle(values, {"tenant_id": tenant})`, refuses with `_refusal` if the handler fails, and saves the record. It returns "
- PASS: Does screen 'command_center' render the capability it is declared for? -- evidence: "The command_center screen is declared for the stock-list capabilities and renders them: an add form (`<form onSubmit={addItem} data-capability="add_stock_item">` with name, quantity and reorder level inputs), a per-item table (`<table data-capability="update_item_quantity">` with a "Set quantity" form), and a low-stock section (`<div data-capability="low_stock_list"><button onClick={evaluateLowStock}>Evaluate low stock</button>` listing `{item.name}: {item.quantity} of {item.reorder_level} (shor"
- PASS: Does screen 'operational_chat' render the capability it is declared for? -- evidence: "The chat posts each parsed command to the real capability route and shows the route's answer. `add` goes to "/v1/add_stock_item" with `{name, quantity, reorder_level}` and renders `${res.body.record.name}: quantity ${res.body.record.quantity}, reorder ${res.body.record.reorder_level} (${res.body.stock_status}, shortfall ${res.body.shortfall})`. `set` goes to "/v1/update_item_quantity" and renders `${res.body.previous_quantity} -> ${res.body.quantity}`. `low` goes to "/v1/low_stock_list" and rend"
- PASS: Does screen 'resident_engineer' render the capability it is declared for? -- evidence: "The resident_engineer screen renders the declared stock-list capabilities, each bound to a real route. It shows an add form (`<div data-capability="add_stock_item">` posting to `/v1/add_stock_item`). It shows a table with a per-item set-quantity form (`<table data-capability="update_item_quantity">` posting to `/v1/update_item_quantity`). It has an "Evaluate low stock" button (`<div data-capability="low_stock_list">`) that lists `{item.name}: {item.quantity} of {item.reorder_level} (short ...)`."
- PASS: Is every number the product shows grounded in a kernel computation or a cited source? -- evidence: "Every figure the UI shows is computed by kernel code or echoed from the user's own input. Reorder evaluation is in app/formulas.py: `below_reorder` returns `int(quantity or 0) < int(reorder_level or 0)`, and `shortfall` returns `max(0, int(reorder_level or 0) - int(quantity or 0))`. `low_stock_list` returns `"items_checked": len(items)`, `"count": len(short)`, and `as_of_date` derived from the `as_of` timestamp via `_as_of_date`. `update_item_quantity` returns `previous_quantity = int(match.get("
