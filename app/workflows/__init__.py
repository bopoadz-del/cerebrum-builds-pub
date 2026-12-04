WORKFLOWS = [
  {
    "description": "Default linear workflow over planned capabilities.",
    "name": "Capability sequence",
    "steps": [
      {
        "capability_id": "add_stock_item",
        "role": "execute"
      },
      {
        "capability_id": "update_item_quantity",
        "role": "execute"
      },
      {
        "capability_id": "low_stock_list",
        "role": "execute"
      },
      {
        "capability_id": "local_stock_store",
        "role": "execute"
      },
      {
        "capability_id": "audit",
        "role": "execute"
      }
    ],
    "workflow_id": "retail.capability_sequence"
  }
]
