"""Capability handler modules.

The factory owns this package: it stays import-light on purpose. Handlers are
resolved by module name, never eagerly re-exported (an eager re-export here
would make ``app.dispatch`` import before the workspace is ready).
"""
