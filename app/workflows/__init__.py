WORKFLOWS = [
  {
    "description": "Default linear workflow over planned capabilities.",
    "name": "Capability sequence",
    "steps": [
      {
        "capability_id": "interim_payment_certificates",
        "role": "execute"
      },
      {
        "capability_id": "commercial_settings_control",
        "role": "execute"
      },
      {
        "capability_id": "retention_ledger",
        "role": "execute"
      },
      {
        "capability_id": "delay_damages_deduction",
        "role": "execute"
      },
      {
        "capability_id": "client_reviewer_signoff",
        "role": "execute"
      },
      {
        "capability_id": "role_based_permissions",
        "role": "execute"
      },
      {
        "capability_id": "contract_document_grounding",
        "role": "execute"
      },
      {
        "capability_id": "certificate_view_and_export",
        "role": "execute"
      },
      {
        "capability_id": "audit",
        "role": "execute"
      },
      {
        "capability_id": "billing",
        "role": "execute"
      },
      {
        "capability_id": "code",
        "role": "execute"
      },
      {
        "capability_id": "construction",
        "role": "execute"
      },
      {
        "capability_id": "review",
        "role": "execute"
      },
      {
        "capability_id": "team",
        "role": "execute"
      }
    ],
    "workflow_id": "construction.capability_sequence"
  }
]
