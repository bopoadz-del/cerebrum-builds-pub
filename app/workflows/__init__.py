WORKFLOWS = [
  {
    "description": "Default linear workflow over planned capabilities.",
    "name": "Capability sequence",
    "steps": [
      {
        "capability_id": "payment_certificate_lifecycle",
        "role": "execute"
      },
      {
        "capability_id": "retention_auto_calculation",
        "role": "execute"
      },
      {
        "capability_id": "delay_damages_accrual",
        "role": "execute"
      },
      {
        "capability_id": "client_reviewer_signoff_routing",
        "role": "execute"
      },
      {
        "capability_id": "contract_commercial_settings",
        "role": "execute"
      },
      {
        "capability_id": "role_based_permissions",
        "role": "execute"
      },
      {
        "capability_id": "certificate_audit_history",
        "role": "execute"
      },
      {
        "capability_id": "code",
        "role": "execute"
      },
      {
        "capability_id": "config",
        "role": "execute"
      },
      {
        "capability_id": "review",
        "role": "execute"
      },
      {
        "capability_id": "team",
        "role": "execute"
      },
      {
        "capability_id": "workflow",
        "role": "execute"
      },
      {
        "capability_id": "notification",
        "role": "execute"
      }
    ],
    "workflow_id": "product.capability_sequence"
  }
]
