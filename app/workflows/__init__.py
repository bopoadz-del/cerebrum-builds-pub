WORKFLOWS = [
  {
    "description": "Default linear workflow over planned capabilities.",
    "name": "Capability sequence",
    "steps": [
      {
        "capability_id": "product_core",
        "role": "execute"
      },
      {
        "capability_id": "audit",
        "role": "execute"
      },
      {
        "capability_id": "auth",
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
        "capability_id": "database",
        "role": "execute"
      },
      {
        "capability_id": "email",
        "role": "execute"
      },
      {
        "capability_id": "image",
        "role": "execute"
      },
      {
        "capability_id": "notification",
        "role": "execute"
      },
      {
        "capability_id": "webhook",
        "role": "execute"
      }
    ],
    "workflow_id": "product.capability_sequence"
  }
]
