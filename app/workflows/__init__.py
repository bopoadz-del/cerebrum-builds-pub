WORKFLOWS = [
  {
    "description": "Default linear workflow over planned capabilities.",
    "name": "Capability sequence",
    "steps": [
      {
        "capability_id": "customer_records",
        "role": "execute"
      },
      {
        "capability_id": "booking_management",
        "role": "execute"
      },
      {
        "capability_id": "contractor_roster",
        "role": "execute"
      },
      {
        "capability_id": "office_dispatch_view",
        "role": "execute"
      },
      {
        "capability_id": "quotes_and_invoices",
        "role": "execute"
      },
      {
        "capability_id": "contractor_field_view",
        "role": "execute"
      },
      {
        "capability_id": "claim_pool_mode_optional",
        "role": "execute"
      },
      {
        "capability_id": "document_upload_and_price_list",
        "role": "execute"
      },
      {
        "capability_id": "audit",
        "role": "execute"
      },
      {
        "capability_id": "capture",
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
        "capability_id": "email",
        "role": "execute"
      },
      {
        "capability_id": "team",
        "role": "execute"
      },
      {
        "capability_id": "voice",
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
