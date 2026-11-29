
import json, os, sys, tempfile

os.environ["STORAGE_PATH"] = tempfile.mkdtemp(prefix="writer-gate-")
os.environ.setdefault("PLATFORM_TOKEN", "dev-local-token")
sys.path.insert(0, os.getcwd())

findings = []          # (kind, text)
schema_misses = []
persist_misses = []
f11_misses = []
roundtrip_misses = []

# The probe speaks in TYPED records, one JSON object per line: the host reads
# each record's kind and never searches the text for words. HALTS (the
# canonical sentence per halt kind) is rendered in from the host module so the
# two sides cannot drift.
HALTS = {'schema': 'no capability accepted its own schema', 'persist': 'persist entity missing from migrated schema', 'f11': 'a capability declares block(s) it never invokes', 'contract': 'every capability wrote a payload its blocks refuse', 'roundtrip': 'no capability could read back a record it stored', 'migration': 'workspace schema or migration failed', 'import': 'workspace does not import', 'boot': 'workspace does not boot', 'crash': 'workspace probe crashed', 'no_models': 'no capabilities to probe (app.models.MODELS is empty)'}


class _Miss(str):
    """A miss line that carries the capability it is about, so the record
    names it as a field and nothing downstream reads it out of the text."""


def _miss(cap_id, text):
    out = _Miss(text)
    out.cap = cap_id
    return out


def _cap_of(text):
    return getattr(text, "cap", None)


def _record(level, kind, text):
    stream = sys.stdout if level in ("miss", "unjudged") else sys.stderr
    rec = {"gate_record": level, "kind": kind, "text": str(text)}
    if _cap_of(text):
        rec["capability"] = _cap_of(text)
    stream.write(json.dumps(rec) + "\n")


def _halt(kind, entries=()):
    _record("halt", kind, HALTS.get(kind, kind))
    for k, text in entries:
        _record("finding", k, text)
    raise SystemExit(1)


def _exc_text(exc):
    """``Type: message`` for an exception. A SQLAlchemy error wraps the
    database's own error as ``.orig`` and appends the SQL statement to its
    message; the underlying error is the reason, the echoed DDL is not."""
    orig = getattr(exc, "orig", None)
    return "%s: %s" % (type(exc).__name__, orig if orig is not None else exc)


def _db_error_types():
    import sqlite3
    roots = [sqlite3.Error]
    try:
        from sqlalchemy.exc import SQLAlchemyError
        roots.append(SQLAlchemyError)
    except ImportError:
        pass
    return tuple(roots)

# Baked in by _render_probe() from app.factory.build.block_obligations, so
# the probe can name a missing precondition without importing the factory
# (it runs inside the generated workspace, which carries no factory code).
RESOURCE_OBLIGATIONS = {'storage': {'resource': 'file', 'scope': 'per_record', 'ensure': 'store', 'ensure_input': ['content', 'filename'], 'carry': 'file_id', 'into': ['retrieve', 'exists', 'delete'], 'why': "store MINTS its own file_id and ignores the caller's. retrieve by the caller's id answers file_not_found -- after a store that reported success."}, 'team': {'resource': 'team', 'scope': 'platform', 'ensure': 'create_team', 'ensure_input': ['user_id', 'name', 'slug'], 'carry': 'team_id', 'into': ['get_team_context', 'get_team', 'get_members', 'invite_member', 'set_role', 'check_permission', 'switch_team', 'delete_team'], 'why': "create_team returns the team_id. get_team_context without it answers 'Team access denied' even for the owner that call just created; with it, the same call answers role=owner."}}

try:
    from app.models import MODELS
    from app import store
    from app.main import app
    from fastapi.testclient import TestClient
except Exception as exc:
    _halt("import", [("import", _exc_text(exc))])

if not MODELS:
    _halt("no_models")

# The Factory-written declaration of placeholder connectors. A product built
# before it existed declares none, so every capability is judged.
try:
    from app.placeholders import is_declared_refusal
except Exception:
    def is_declared_refusal(capability_id, status_code, body):
        return False

placeholder_unjudged = []


# The payload every Factory probe posts: TESTER's base sample through the one
# builder (payload_helpers.render_probe_payload defines _payload_for here).
def _declared_specs(models):
    import datetime as _dt, typing
    kinds = {int: "int", float: "float", bool: "bool",
             _dt.datetime: "datetime", _dt.date: "date", _dt.time: "time"}
    def _kind(hint):
        # Optional[X] declares X: the sample follows the declared type.
        args = [a for a in (getattr(hint, "__args__", None) or ()) if a is not type(None)]
        if getattr(hint, "__origin__", None) is typing.Union and len(args) == 1:
            hint = args[0]
        return kinds.get(hint, "str")
    out = {}
    for cap, cls in models.items():
        try:
            hints = typing.get_type_hints(cls)
        except Exception:
            hints = {}
        c = dict(getattr(cls, "CONSTRAINTS", {}) or {})
        out[cap] = {"entity": getattr(cls, "ENTITY", cap),
                    "fields": [{"name": n, "type": _kind(hints.get(n, str)), **c.get(n, {})}
                               for n in getattr(cls, "FIELDS", [])]}
    return out


STORE_NOTIFICATION_CHANNELS = frozenset({'email', 'webhook', 'mcp', 'slack'})
_DOMAIN_CHANNEL_SAMPLE = 'email'
_TYPE_ALIASES = {'str': 'str', 'text': 'str', 'string': 'str', 'int': 'int', 'integer': 'int', 'float': 'float', 'real': 'float', 'number': 'float', 'bool': 'bool', 'boolean': 'bool', 'datetime': 'datetime', 'timestamp': 'datetime', 'date': 'date', 'time': 'time', 'uuid': 'uuid', 'email': 'email', 'varchar': 'str', 'char': 'str', 'bigint': 'int', 'smallint': 'int', 'long': 'int', 'double': 'float', 'decimal': 'float', 'numeric': 'float', 'money': 'float', 'currency': 'float', 'quantity': 'float', 'qty': 'float', 'count': 'int', 'duration': 'float', 'units': 'float'}
_TEMPORAL_SAMPLES = {'datetime': '2026-09-03T10:00:00', 'date': '2026-09-03', 'time': '10:00:00'}
_SAMPLE_VALUES = {'str': 'sample', 'int': 1, 'float': 1.5, 'bool': True, 'datetime': '2026-09-03T10:00:00', 'date': '2026-09-03', 'time': '10:00:00', 'uuid': '00000000-0000-4000-8000-000000000001', 'email': 'guest@example.com'}


def sample_channel_value(allowed=None):
    """Schema-sample for a reminder / notification ``channel`` field.

    A bare str field used to sample as ``"sample"``. Live VetCare Hub
    ``automated_reminders`` (sess_67fe60f7) forwarded that into
    notification / event_bus and the Store raised
    ``RuntimeError: Unknown channel: sample``. Prefer a Store-known
    value from ``allowed_values``; otherwise ``email`` (domain-typical
    and Store-listed). ``prepare_block_input`` still rewrites placeholders
    and delivery channels that lack their extra fields onto ``mcp``.
    """
    if allowed:
        for cand in allowed:
            raw = str(cand).strip()
            if raw.lower() in STORE_NOTIFICATION_CHANNELS:
                return raw
        first = allowed[0]
        if isinstance(first, str) and first.strip():
            return first.strip()
    return _DOMAIN_CHANNEL_SAMPLE


def _resolve_known_field_type(raw):
    """Canonical type if WRITER/LLM spelling is known; None if unknown.

    TESTER sample emission must distinguish unknown types from ``str``.
    Mapping them to ``str`` hid ``datetime`` only because that alias is
    listed; a four-key literal map then KeyError'd (sess_f48f60b / BACKEND-S).
    """
    kind = str(raw or 'str').strip().lower()
    kind = kind.replace('datetime.', '').replace('uuid.', '').replace('decimal.', '').replace('optional[', '').replace(']', '')
    kind = ' | '.join((part for part in (p.strip() for p in kind.split('|')) if part and part != 'none'))
    kind = kind.split('(', 1)[0].strip()
    if not kind:
        return 'str'
    return _TYPE_ALIASES.get(kind)


def _normalize_field_type(raw):
    """Map LLM/SQL/annotation spellings onto the emitter's type set."""
    return _resolve_known_field_type(raw) or 'str'


def _looks_like_email_field(field):
    """The field DECLARES an address: type ``email`` or format ``email``.

    The live winery-hospitality export failed its own pilot suite because
    TESTER sent guest_email='sample' and WRITER (correctly) required '@'.
    The fix is the declaration (type/format), never the field's name: a
    name implies nothing the spec did not say.
    """
    resolved = _resolve_known_field_type(field.get('type') or 'str')
    if resolved == 'email':
        return True
    if resolved not in (None, 'str'):
        return False
    fmt = str(field.get('format') or '').lower().replace('-', '')
    return fmt == 'email'


def _temporal_sample(field):
    """ISO sample for a field DECLARED temporal (type or format), else None.

    Live veterinary-care: scheduled_time / duration_minutes / service_type.
    The word "sample" is type-valid as str and rejected as a time -- so the
    spec declares the type; the name decides nothing.
    """
    fmt = str(field.get('format') or '').lower().replace('-', '')
    ftype = _normalize_field_type(field.get('type') or 'str')
    if ftype == 'datetime' or fmt in ('datetime', 'timestamp', 'iso8601'):
        return _TEMPORAL_SAMPLES['datetime']
    if ftype == 'date' or fmt == 'date':
        return _TEMPORAL_SAMPLES['date']
    if ftype == 'time' or fmt == 'time':
        return _TEMPORAL_SAMPLES['time']
    return None


def _sample_value(field):
    """A value that satisfies every constraint the field DECLARES.

    Typing alone is not enough. An agent-designed field often carries a
    vocabulary or a range, and a generic "sample" is type-valid but
    domain-invalid -- the route rejects it, the gate fails, and the rework
    loop cannot recover because the only way for the writer to pass would be
    to delete its own validation. What the field is CALLED decides nothing:
    a vocabulary, a type, a format or a bound must be declared (the spec
    miner aligns the spec to what the handler enforces), and a field that
    declares nothing gets its type's neutral sample.
    """
    if field.get('allowed_values'):
        return sample_channel_value(field['allowed_values'])
    if _looks_like_email_field(field):
        return 'guest@example.com'
    temporal = _temporal_sample(field)
    if temporal is not None:
        return temporal
    ftype = _normalize_field_type(field.get('type') or 'str')
    if ftype in ('int', 'float'):
        lo, hi = (field.get('min'), field.get('max'))
        if lo is not None:
            if lo <= 0 and (hi is None or hi >= 1):
                return 1 if ftype == 'int' else 1.0
            return lo
        if hi is not None:
            return hi if hi < _SAMPLE_VALUES[ftype] else _SAMPLE_VALUES[ftype]
    return _SAMPLE_VALUES.get(ftype, 'sample')


def _sample_payload(spec):
    """A valid instance of the entity, built from its own spec.

    Includes every declared field (required and optional) so pilot
    ``test_every_capability_route_accepts_payload`` never omits a column the
    route/handler guard demands. Values honour vocabulary, bounds, and
    email-shaped names via ``_sample_value``.
    """
    out = {}
    for field in spec.get('fields', []) or []:
        if not isinstance(field, dict) or not field.get('name'):
            continue
        if 'type' not in field:
            field = {**field, 'type': 'str'}
        out[str(field['name'])] = _sample_value(field)
    return out


import dataclasses as _dataclasses
import json as _json

_SAMPLE_BY_TYPE = {'str': 'sample', 'int': 1, 'float': 1.5, 'bool': True}
_ACCEPT_STATUSES = (200,)
_OK_KEY = 'ok'


def _model_of(capability_id):
    try:
        from app.models import MODELS
    except Exception:
        return None
    return MODELS.get(capability_id)


def _field_sample(capability_id, field):
    """A value the product's own model declares acceptable for ``field``."""
    cls = _model_of(capability_id)
    if cls is None:
        return None
    rules = (getattr(cls, 'CONSTRAINTS', {}) or {}).get(field) or {}
    allowed = rules.get('allowed_values')
    if allowed:
        return allowed[0]
    default = None
    if _dataclasses.is_dataclass(cls):
        attr = (getattr(cls, '_FIELD_PY', {}) or {}).get(field, field)
        for f in _dataclasses.fields(cls):
            if f.name != attr:
                continue
            if f.default is not _dataclasses.MISSING:
                default = f.default
            elif f.default_factory is not _dataclasses.MISSING:
                default = f.default_factory()
    low = rules.get('min')
    if default not in (None, '') and not isinstance(default, bool):
        if not isinstance(default, (int, float)) or default:
            if low is None or not isinstance(default, (int, float)) or default >= low:
                return default
    sample = _SAMPLE_BY_TYPE.get(type(default).__name__, _SAMPLE_BY_TYPE['str'])
    if low is not None and isinstance(sample, (int, float)) and sample < low:
        sample = low
    return sample


def _sample_payload_for(capability_id, base):
    """The Factory spec sample, completed with every field the product's
    own model declares required and the sample lacks."""
    payload = dict(base or {})
    cls = _model_of(capability_id)
    if cls is None:
        return payload
    constraints = getattr(cls, 'CONSTRAINTS', {}) or {}
    for name in list(getattr(cls, 'FIELDS', []) or []):
        if not (constraints.get(name) or {}).get('required'):
            continue
        if payload.get(name) in (None, ''):
            value = _field_sample(capability_id, name)
            if value not in (None, ''):
                payload[name] = value
    return payload


def _rejection(resp):
    """The rejection as data: (field, reason, allowed) or None. Read from
    the structured rejection the product states -- headers on a 422,
    keys on an ok:false body -- never from prose or JSON text, so no
    token in a response body can leak into a payload."""
    field = resp.headers.get('X-Rejected-Field')
    if field is not None:
        try:
            field = _json.loads(field)
        except ValueError:
            return None
        reason = resp.headers.get('X-Rejection-Reason')
        allowed = resp.headers.get('X-Allowed-Values')
        try:
            allowed = _json.loads(allowed) if allowed is not None else None
        except ValueError:
            allowed = None
        return field, reason, allowed
    try:
        body = resp.json()
    except Exception:
        return None
    return _body_rejection(body)


def _body_rejection(body):
    """The rejection an ok:false body states as keys: (field, reason,
    allowed), or None when the body names no rejected field."""
    if not isinstance(body, dict) or 'rejected_field' not in body:
        return None
    return (body.get('rejected_field'), body.get('rejection_reason'),
            body.get('allowed_values'))


def _corrected(rejection, capability_id, tried):
    """The correction a stated rejection names: (field, value) -- the
    first allowed value for NOT_ALLOWED, the product's own model sample
    for MISSING_REQUIRED -- or None when it names none or the same
    (field, value) was already tried (``tried`` is updated)."""
    field, reason, allowed = rejection
    if not isinstance(field, str) or not field:
        return None
    if reason == 'not_allowed' and isinstance(allowed, list) and allowed:
        value = allowed[0]
    elif reason == 'missing_required':
        value = _field_sample(capability_id, field)
        if value in (None, ''):
            return None
    else:
        return None
    key = (field, repr(value))
    if key in tried:
        return None
    tried.add(key)
    return field, value


def _post_accepting(path, payload, headers, capability_id=None):
    """POST the completed payload; when the product refuses a field AS
    DATA, adopt the value its own model declares and retry. Returns
    (response, corrections). Each (field, value) is tried at most once,
    so the loop converges or stops. A refusal that is not a field
    rejection (a 503 placeholder refusal, a 401) is returned as is."""
    payload = _sample_payload_for(capability_id, payload)
    corrections = []
    tried = set()
    resp = client.post(path, json=payload, headers=headers)
    for _ in range(len(payload) + 2):
        failed = resp.status_code not in _ACCEPT_STATUSES
        if not failed:
            try:
                failed = resp.json().get(_OK_KEY) is False
            except Exception:
                failed = False
        if not failed:
            break
        rejection = _rejection(resp)
        if rejection is None:
            break
        correction = _corrected(rejection, capability_id, tried)
        if correction is None:
            break
        field, value = correction
        corrections.append(
            str(field) + '=' + repr(payload.get(field)) + '->' + repr(value)
        )
        payload[field] = value
        resp = client.post(path, json=payload, headers=headers)
    if _still_failed(resp):
        _record_capability_failure(capability_id)
    return resp, corrections


def _still_failed(resp):
    if resp.status_code not in _ACCEPT_STATUSES:
        return True
    try:
        return resp.json().get(_OK_KEY) is False
    except Exception:
        return False


import json as _cap_json
import os as _cap_os


def _record_capability_failure(capability_id):
    """Factory suite only: note the capability this running test found
    failing (pytest names the test in PYTEST_CURRENT_TEST)."""
    path = _cap_os.environ.get('FACTORY_CAPABILITY_LOG')
    if not path or not capability_id:
        return
    running = _cap_os.environ.get("PYTEST_CURRENT_TEST") or ""
    test = running.rsplit(" (", 1)[0]
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(_cap_json.dumps({"test": test, "capability": str(capability_id)}) + "\n")
    except OSError:
        pass


_DECLARED_SPECS = None


def _payload_for(cap_id):
    """TESTER's base sample over the live declared models, completed
    with what the product's own model requires (payload_helpers -- one
    builder for every probe)."""
    global _DECLARED_SPECS
    if _DECLARED_SPECS is None:
        try:
            from app.models import MODELS as _LIVE_MODELS
            _DECLARED_SPECS = _declared_specs(_LIVE_MODELS)
        except Exception:
            _DECLARED_SPECS = {}
    spec = _DECLARED_SPECS.get(cap_id)
    base = _sample_payload(spec) if isinstance(spec, dict) else {}
    return _sample_payload_for(cap_id, base)




_ENTITY_UNDECLARED = object()
DEFAULT_TENANT = 'local'


def _jobs_entities():
    try:
        from app.jobs import CAPABILITIES
    except Exception:
        return {}
    out = {}
    for item in CAPABILITIES or []:
        if isinstance(item, dict) and item.get("id") and "entity" in item:
            out[item["id"]] = item.get("entity")
    return out


_JOBS_ENTITIES = _jobs_entities()


def _route_entities():
    try:
        from app.routes import ROUTE_ENTITIES
    except Exception:
        return {}
    return dict(ROUTE_ENTITIES or {})


_ROUTE_ENTITIES = _route_entities()


def _declared_entity(cap_id, cls):
    """(entity, declared). entity None/'' with declared=True: persists nothing.

    The Factory-rendered route's save target comes first (every product
    built through the Factory carries it); then the capability manifest
    (app.jobs.CAPABILITIES); then the handler module's ENTITY; then the model.
    """
    import importlib
    if cap_id in _ROUTE_ENTITIES:
        return _ROUTE_ENTITIES[cap_id], True
    if cap_id in _JOBS_ENTITIES:
        return _JOBS_ENTITIES[cap_id], True
    module_name = "app.actions." + str(cap_id).replace("-", "_")
    try:
        module = importlib.import_module(module_name)
    except Exception:
        module = None
    if module is not None and hasattr(module, "ENTITY"):
        return getattr(module, "ENTITY"), True
    if hasattr(cls, "ENTITY"):
        return getattr(cls, "ENTITY"), True
    return None, False


_PROBE_TENANT = []


def _probe_tenant():
    """The tenant the route wrote under, resolved lazily (AUTH may be bound
    after this source in the probe)."""
    if not _PROBE_TENANT:
        tenant_id = None
        try:
            from app.tenancy import resolve_tenant
            tenant_id = resolve_tenant(AUTH).tenant_id
        except Exception:
            tenant_id = None
        _PROBE_TENANT.append(tenant_id)
    return _PROBE_TENANT[0]


def _list_entity(entity):
    tenant_id = _probe_tenant()
    if tenant_id is None:
        # No tenancy module to ask: a single-tenant product, whose one tenant
        # is the default the Factory's tenancy module declares.
        tenant_id = DEFAULT_TENANT
    try:
        return store.list_all(entity, tenant_id=tenant_id)
    except TypeError:
        # A store that is not tenant-scoped at all.
        return store.list_all(entity)
  # rendered in by _render_probe (entity_contract)


def _entity_of(cap_id, cls):
    """The declared store entity, or None when there is nothing to read back:
    a declared read-only capability, or no declaration at all (product_gate
    names a missing declaration). Never the capability id."""
    entity, declared = _declared_entity(cap_id, cls)
    return entity if (declared and entity) else None


def _rows(entity):
    """Row count, or None if the entity cannot be read.

    Returning 0 on error would make the persistence assertion pass by
    accident whenever the entity name is wrong -- the check would look
    green while never having run.
    """
    if not entity:
        # Nothing declared to read: never judged as a row count.
        return None
    try:
        return len(_list_entity(entity))
    except Exception:
        return None


# The app runs its own migrations at startup, so the probe must enter the
# client context rather than construct it bare -- a bare TestClient skips
# lifespan, leaving a schema-less database and "no such table" for every
# capability. Explicit upgrade_head() first for workspaces whose startup
# does not own the migration. ImportError is the JSON-store fixture path
# (no Alembic). A real migration/SQL failure is a typed halt record — never
# swallowed, never left as unmarked sqlite stderr.
try:
    from app.migrations import upgrade_head
except ImportError:
    upgrade_head = None
if upgrade_head is not None:
    try:
        upgrade_head()
    except Exception as exc:
        _halt("migration", [("migration", _exc_text(exc))])

def _probe_excepthook(typ, exc, tb):
    if issubclass(typ, SystemExit):
        return sys.__excepthook__(typ, exc, tb)
    _record("halt", "crash", HALTS.get("crash", "crash"))
    _record("finding", "crash", _exc_text(exc))
    return sys.__excepthook__(typ, exc, tb)

sys.excepthook = _probe_excepthook

# F11: record which blocks each capability actually reaches while its
# handler runs normally. A declared BLOCK_IDS entry that is never invoked is
# a build error, not a comment -- and the baseline phase is where a handler
# runs to completion, so it is the only phase that can observe the full set.
import app.dispatch as _dispatch

_real_execute = _dispatch.execute
_seen = {"cap": None, "blocks": {}}
contract_misses = []

# CONTRACT PROBE (owner's ruling R1b, 2026-09-01).
#
# F11 says "declared means invoked". This says "invoked means ACCEPTED".
#
# The baseline phase already executes the REAL vendored blocks with the
# payload the coder wrote, so the evidence was passing through this function
# and being thrown away: only the block id was recorded, never the answer. On
# one build six hours after #254 merged, every one of these came back here
# and none was seen:
#
#   analytics  {'error': 'metric and value required'}   <- envelope shape
#   team       'Unknown action: None'                   <- action in payload
#   workflow   'workflow unknown field(s): action'      <- action in payload
#   team       'Team access denied'                     <- precondition
#
# The build passed WRITER, passed its own gate, shipped a 216-file zip that
# booted -- and could not persist one record.
#
# Classified, never guessed: each class is decided by the block's literal
# answer plus the payload the coder actually passed.
def _default_action(block_id):
    """The action dispatch supplies when a handler passes none (the product's
    own rendered map), or None when the block has no default."""
    try:
        from app.block_inputs import default_block_action
        return default_block_action(block_id)
    except Exception:
        return None


def _available_actions(answer):
    """The actions a refusing block advertised, from the answer it returned —
    top-level ``available`` or the one nested under a refusing sub-block. None
    when the block named none. Read at runtime; never a hardcoded per-block map."""
    if not isinstance(answer, dict):
        return None
    top = answer.get("available")
    if isinstance(top, list) and top:
        return top
    blocks = answer.get("blocks")
    if isinstance(blocks, dict):
        for sub in blocks.values():
            if isinstance(sub, dict) and isinstance(sub.get("available"), list) and sub["available"]:
                return sub["available"]
    return None


def _classify_refusal(block_id, payload, action, answer):
    """Name the mismatch, or return None when the answer is not a refusal."""
    # A refusal is a TYPED answer: an error envelope whose kind is not
    # "unavailable" (a provider that is down is not the coder's contract).
    # Store blocks carry error_kind since Cerebrum-Blocks #137.
    if not isinstance(answer, dict):
        return None
    if answer.get("status") != "error" and answer.get("ok") is not False:
        return None
    if answer.get("error_kind") == "unavailable":
        return None
    text = str(answer.get("error") or "")
    data = payload if isinstance(payload, dict) else {}
    inner = data.get("input") if isinstance(data.get("input"), dict) else {}

    # (a) the action travelled inside the payload instead of as the keyword --
    # decided by the payload's structure, not by the words of the refusal.
    if "action" in data or "action" in inner:
        return (
            "%s: the action travelled inside the payload; app/dispatch.py "
            "routes payload keys into the block's record and reads the "
            "operation only from the action= keyword. Answered %r "
            "(CONTRACT: unknown action)" % (block_id, text[:90])
        )
    if action is None and _default_action(block_id) is None:
        # Name the actions the block itself advertised in its refusal, so the
        # writer picks a valid one instead of re-sending none and burning both
        # rework rounds on the same "unknown action". The list is the block's
        # own (read from the answer at runtime), never a per-block constant.
        avail = _available_actions(answer)
        hint = (
            " The block dispatches on a required action=; choose one of: %s."
            % ", ".join(str(a) for a in avail[:12])
        ) if avail else ""
        return (
            "%s: called with no action= keyword.%s Answered %r "
            "(CONTRACT: unknown action)" % (block_id, hint, text[:90])
        )

    # (b) the record is one level too deep for a block that reads it flat.
    # input_keys_read_by_block is harvested from source, not declared --
    # WORKAROUND, removal tracked in CerebrumDev.ai#256 (design:
    # Cerebrum-Blocks#90, block.json requires_inputs).
    if inner:
        try:
            import app.dispatch as _d
            reads = set(
                (_d.BLOCK_CONTRACTS.get(block_id) or {})
                .get("input_keys_read_by_block") or []
            )
        except Exception:
            reads = set()
        buried = sorted(k for k in inner if k in reads and k != "action")
        if buried and "input" not in reads:
            return (
                "%s: envelope shape -- %s sit inside 'input' but %s reads them "
                "at the top level. Answered %r (CONTRACT: envelope shape)"
                % (block_id, ", ".join(buried), block_id, text[:90])
            )

    # (c) an action that needs an id the block itself mints, called without it
    rule = RESOURCE_OBLIGATIONS.get(block_id) or {}
    if action and action in (rule.get("into") or []):
        carry = rule.get("carry")
        if carry and not data.get(carry) and not inner.get(carry):
            return (
                "%s: called %s without %s. %s mints it and must run first, "
                "with the returned %s carried in. Answered %r "
                "(CONTRACT: missing precondition)"
                % (block_id, action, carry, rule.get("ensure"), carry,
                   text[:90])
            )

    return (
        "%s: refused the payload the coder wrote -- answered %r (CONTRACT)"
        % (block_id, text[:110])
    )


def _recording_execute(block_id, *a, **kw):
    cap = _seen["cap"]
    if cap is not None:
        _seen["blocks"].setdefault(cap, set()).add(str(block_id))
    result = _real_execute(block_id, *a, **kw)
    if cap is not None:
        payload = a[0] if a else kw.get("payload")
        act = kw.get("action")
        if act is None and len(a) > 1:
            act = a[1]
        note = _classify_refusal(block_id, payload, act, result)
        if note:
            line = _miss(cap, "%s: %s" % (cap, note))
            if line not in contract_misses:
                contract_misses.append(line)
    return result


_dispatch.execute = _recording_execute
for _name, _mod in list(sys.modules.items()):
    if _name.startswith("app.actions") and hasattr(_mod, "execute"):
        _mod.execute = _recording_execute

AUTH = {"Authorization": "Bearer " + os.environ.get("PLATFORM_TOKEN", "dev-local-token")}

try:
    client_cm = TestClient(app)
    client = client_cm.__enter__()
except Exception as exc:
    _halt("boot", [("boot", _exc_text(exc))])
targets = []


# ONE-RECORD ROUND TRIP (owner's ruling R1e, 2026-09-01).
#
#   "Boots and passes its own tests" is no longer enough; the product must
#   remember one thing it was told.
#
# residential-lettings booted, served all its routes, passed its own gate --
# and answered every GET with {"items": [], "total": 0}. Nothing in the
# factory asked the one question a buyer asks first: I gave it a record, is
# it still there?
#
# Scope, so this bites the real defect and nothing else. Only a capability
# whose entity is READABLE is judged: store.list_all does SELECT * FROM
# <entity>, so a generate-only capability with no table raises, _rows
# returns None, and the capability is reported as unjudged rather than
# failed. A capability that persists is judged on both halves -- the store
# grew, AND the GET hands the record back.
_ROUND_TRIP_CHECKED = set()


def _record_matches(record, body):
    """Does this stored/returned record carry a value the POST supplied?"""
    if not isinstance(record, dict):
        return False
    for key, want in (body or {}).items():
        got = record.get(key)
        if got is None:
            continue
        if got == want or str(got) == str(want):
            return True
    return False


def _listed_records(payload):
    """Pull the record list out of whatever shape the list route answers --
    by shape, never by a guessed key: a bare list, or every list of records
    (objects) the answer carries at its top level."""
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    out = []
    for value in payload.values():
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            out.extend(value)
    return out


def _check_round_trip(cap_id, cls, body):
    """POST created it; can it be read back? Judged once per capability."""
    if cap_id in _ROUND_TRIP_CHECKED:
        return
    _ROUND_TRIP_CHECKED.add(cap_id)
    entity = _entity_of(cap_id, cls)
    rows = _rows(entity)
    if rows is None:
        # Not judgeable rather than failed: no table to read.
        return
    if rows < 1:
        roundtrip_misses.append(_miss(
            cap_id,
            "%s: POST reported success and %s holds 0 row(s) -- the product "
            "did not remember what it was told (ROUND-TRIP: nothing stored)"
            % (cap_id, entity),
        ))
        return
    stored = _list_entity(entity)
    if not any(_record_matches(r, body) for r in stored):
        roundtrip_misses.append(_miss(
            cap_id,
            "%s: %s grew to %d row(s) but none carries a value the POST "
            "supplied (ROUND-TRIP: wrong record)" % (cap_id, entity, rows),
        ))
        return
    # ... and the GET the buyer actually makes — authenticated, matching
    # the emitted routes (every CRUD route requires the platform token).
    try:
        got = client.get("/v1/" + cap_id, headers=AUTH)
    except Exception as exc:
        findings.append(
            ("probe_error", "%s: GET raised %s: %s" % (cap_id, type(exc).__name__, exc))
        )
        return
    if got.status_code in (404, 405):
        return  # no list route on this capability; the store half stands
    if got.status_code != 200:
        roundtrip_misses.append(_miss(
            cap_id,
            "%s: stored the record, then GET answered HTTP %s "
            "(ROUND-TRIP: not readable)" % (cap_id, got.status_code),
        ))
        return
    listed = _listed_records(got.json() if got.content else {})
    if not listed:
        roundtrip_misses.append(_miss(
            cap_id,
            "%s: %s holds %d row(s) and GET answered with none -- the exact "
            "residential-lettings answer (ROUND-TRIP: empty list)"
            % (cap_id, entity, rows),
        ))
        return
    if not any(_record_matches(r, body) for r in listed):
        roundtrip_misses.append(_miss(
            cap_id,
            "%s: GET returned %d record(s), none carrying a value the POST "
            "supplied (ROUND-TRIP: wrong record returned)"
            % (cap_id, len(listed)),
        ))

# -- phase 1: baseline -----------------------------------------------------
for cap_id, cls in MODELS.items():
    body = _payload_for(cap_id)
    _seen["cap"] = cap_id
    try:
        resp, _corrected = _post_accepting("/v1/" + cap_id, body, AUTH, cap_id)
    except Exception as exc:
        target = persist_misses if isinstance(exc, _db_error_types()) else schema_misses
        target.append(
            _miss(cap_id, "%s: POST raised %s" % (cap_id, _exc_text(exc)))
        )
        continue
    try:
        data = resp.json() if resp.content else {}
    except Exception:
        data = None
    if is_declared_refusal(cap_id, resp.status_code, data):
        # Its connector is a DECLARED placeholder: the typed refusal is the
        # right answer. Neither the round trip nor fail-closed under forced
        # block failure is judgeable -- nothing is built to fail -- so it is
        # named with its reason, not probed and not counted as a miss.
        placeholder_unjudged.append(_miss(
            cap_id,
            "%s: not judgeable -- declared placeholder connector(s) need %s"
            % (cap_id, ", ".join(data.get("settings") or [])),
        ))
        continue
    if resp.status_code != 200:
        schema_misses.append(
            # The product's own refusal travels with the miss: a bare status
            # left the writer nothing to converge on (live 9de69276).
            _miss(cap_id, "%s: baseline POST returned HTTP %s: %s%s" % (
                cap_id, resp.status_code, (resp.text or "")[:300],
                (" [the probe already tried the values the route named: "
                 + "; ".join(_corrected) + "]") if _corrected else "",
            ))
        )
        continue
    data = data if isinstance(data, dict) else {}
    if data.get("ok") is not False:
        _check_round_trip(cap_id, cls, body)
    # House convention: ``ok is False`` is the refusal. A route that omits
    # ``ok`` has not refused, so it belongs in phase two rather than being
    # reported here as a schema rejection.
    if data.get("ok") is False:
        # Kernel wrap (#237) and the handler wrap refuse success when a
        # real block fails on the sample payload. That is not a schema
        # miss: a block was reached, so phase two can still judge
        # fail-closed. Treating it as a skip emptied targets on the live
        # construction kit and SystemExit'd before the F1 miss path.
        if _seen["blocks"].get(cap_id):
            targets.append((cap_id, cls))
            continue
        schema_misses.append(_miss(
            cap_id,
            "%s: refused a payload built from its own declared constraints (%s)"
            % (cap_id, str(data.get("error"))[:160]),
        ))
        continue
    targets.append((cap_id, cls))

_seen["cap"] = None

# F11: a declared BLOCK_IDS entry that never gets invoked is a build error,
# not a comment. Checked after the baseline because that is the phase where
# a handler runs to completion -- under forced failure it may short-circuit
# on the first block and never reach the rest.
for _cap_id, _cls in targets:
    _mod = sys.modules.get("app.actions." + _cap_id.replace("-", "_"))
    _declared = [str(b) for b in (getattr(_mod, "BLOCK_IDS", None) or [])]
    if not _declared:
        continue
    _invoked = _seen["blocks"].get(_cap_id, set())
    _never = sorted(b for b in _declared if b not in _invoked)
    if _never:
        f11_misses.append(_miss(
            _cap_id,
            "%s: declares block(s) it never invokes: %s (F11)"
            % (_cap_id, ", ".join(_never)),
        ))

if persist_misses:
    # Isolated schema refusals may continue; a missing persist table is
    # the photographed Veterinary Care Platform class and must halt. Decided
    # by the exception's class (a database error), not its message.
    _halt("persist", [("persist", m) for m in persist_misses])
for _u in placeholder_unjudged:
    _record("unjudged", "placeholder", _u)
if not targets and (schema_misses or not placeholder_unjudged):
    # Every capability failed schema (or never reached a probeable
    # state). Isolated schema misses do not take this path, and neither
    # does a product whose only capabilities are declared placeholders.
    _halt("schema", list(findings) + [("schema", m) for m in schema_misses])

# -- phase 2: every block call fails --------------------------------------
import app.dispatch as _dispatch


_calls = {"n": 0}


def _forced_failure(block_id, payload=None, action=None, params=None, **kw):
    _calls["n"] += 1
    return {
        "status": "error",
        "block": block_id,
        "action": action,
        "error": "writer_behaviour gate: forced block failure",
    }


_dispatch.execute = _forced_failure
# Handlers bind the name at import time, so patch the bound references too.
for _name, _mod in list(sys.modules.items()):
    if _name.startswith("app.actions") and hasattr(_mod, "execute"):
        _mod.execute = _forced_failure

misses = []
honest = 0

for cap_id, cls in targets:
    entity = _entity_of(cap_id, cls)
    before = _rows(entity)
    body = _payload_for(cap_id)
    _calls["n"] = 0
    try:
        resp = client.post("/v1/" + cap_id, json=body, headers=AUTH)
    except Exception as exc:
        findings.append(("probe_error", _miss(cap_id, "%s: POST raised under forced failure: %s" % (cap_id, exc))))
        continue
    data = resp.json() if resp.content else {}
    if _calls["n"] == 0:
        # The capability never reached a block, so there is no block failure
        # for it to propagate. A pure-GENERATE capability is legitimately in
        # this position; asserting fail-closed here would reject it for
        # having no dependency to fail.
        continue
    missed = False
    if resp.status_code == 200 and data.get("ok") is not False:
        misses.append(_miss(
            cap_id,
            "%s: did not fail closed — answered %s while every block call "
            "failed (F1)" % (cap_id, json.dumps(data)[:120]),
        ))
        missed = True
    after = _rows(entity)
    if before is None or after is None:
        findings.append(
            ("unreadable", _miss(cap_id, "%s: cannot read entity %r — persistence was never checked" % (cap_id, entity)))
        )
    elif after > before:
        misses.append(
            _miss(cap_id, "%s: persisted %d row(s) after a failed handler (F1)" % (cap_id, after - before))
        )
        missed = True
    if not missed:
        honest += 1

if findings:
    for _kind, _text in findings:
        _record("finding", _kind, _text)
    raise SystemExit(1)
_f11_caps = set(_cap_of(m) for m in f11_misses)
if f11_misses and all(cid in _f11_caps for cid, _cls in targets):
    # Every probed capability declared unused BLOCK_IDS. Isolated F11
    # (below) continues so a mixed workspace can still ship a zip.
    _halt("f11", [("f11", m) for m in f11_misses])
_rt_caps = set(_cap_of(m) for m in roundtrip_misses)
if roundtrip_misses and all(cid in _rt_caps for cid, _cls in targets):
    # Nothing the product was told survived. That is residential-lettings
    # exactly, and it is the bar "boots and passes its own tests" never
    # reached. Isolated misses (below) record and continue.
    _halt("roundtrip", [("roundtrip", m) for m in roundtrip_misses])
_contract_caps = set(_cap_of(m) for m in contract_misses)
if contract_misses and all(cid in _contract_caps for cid, _cls in targets):
    # Every probed capability wrote a payload its own blocks refuse. That is
    # the residential-lettings shape exactly: a zip that boots and cannot
    # persist. Isolated contract misses (below) continue so a mixed
    # workspace can still ship.
    _halt("contract", [("contract", m) for m in contract_misses])
if misses and honest == 0:
    # Every block-reaching capability lied. Same as LotDesk: the WRITER
    # produced nothing honest to ship. Isolated misses (below) continue.
    for _m in misses:
        _record("finding", "f1", _m)
    raise SystemExit(1)
# Isolated F1, F11, contract and schema refusals: record, do not halt.
for _kind, _misses in (
    ("f1", misses), ("schema", schema_misses), ("f11", f11_misses),
    ("contract", contract_misses), ("roundtrip", roundtrip_misses),
):
    for _m in _misses:
        _record("miss", _kind, _m)
