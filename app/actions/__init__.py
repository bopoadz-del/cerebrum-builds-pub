"""Capability handlers.

Each module is loaded by its capability id; nothing is eagerly re-exported
here, so importing one handler never imports the whole family (and never
creates a circular import through app.routes or app.main).
"""
