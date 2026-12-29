"""Route modules exported to app.main."""

from . import (
    assistant,
    audit,
    auth,
    cylinders,
    dashboard,
    evidence,
    exports,
    formwork,
    inspections,
    non_conformances,
    notifications,
    pours,
    site_teams,
    temperatures,
    users,
)

ROUTERS = [
    auth.router,
    users.router,
    site_teams.router,
    pours.router,
    inspections.router,
    temperatures.router,
    cylinders.router,
    non_conformances.router,
    formwork.router,
    evidence.router,
    notifications.router,
    exports.router,
    assistant.router,
    dashboard.router,
    audit.router,
]

__all__ = ["ROUTERS"]
