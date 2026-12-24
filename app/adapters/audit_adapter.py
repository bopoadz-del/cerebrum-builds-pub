"""audit adapter: log, query and verify_chain over Handy's persistent chain."""

from __future__ import annotations

from .. import audit as audit_mod


def log(conn, actor, action, entity_type, entity_id, before=None, after=None):
    return audit_mod.append(conn, actor, action, entity_type, entity_id, before, after)


def query(conn, action=None, date_from=None, date_to=None):
    return audit_mod.query(conn, action=action, date_from=date_from, date_to=date_to)


def verify_chain(conn):
    return audit_mod.verify_chain(conn)
