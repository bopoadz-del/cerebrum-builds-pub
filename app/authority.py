"""Authority precedence: certified > documents > formulas > procedures.

The layer is versioned data (precedence.v1) and the winning layer is told to
the caller; it never chooses. Every answer carries divergence records and a
per-claim label.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

PRECEDENCE = {
    "version": "precedence.v1",
    "layers": [
        {"rank": 1, "name": "certified", "label": "1 certified"},
        {"rank": 2, "name": "documents", "label": "2 documents"},
        {"rank": 3, "name": "formulas", "label": "3 formulas"},
        {"rank": 4, "name": "procedures", "label": "4 procedures"},
    ],
}


@dataclass
class Claim:
    text: str
    layer: str
    source: str = ""


@dataclass
class Resolution:
    winner: str
    label: str
    divergences: List[Dict[str, Any]] = field(default_factory=list)
    claims: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "precedence": PRECEDENCE["version"],
            "winner": self.winner,
            "label": self.label,
            "divergences": list(self.divergences),
            "claims": list(self.claims),
        }


def label_for(layer: str) -> str:
    for item in PRECEDENCE["layers"]:
        if item["name"] == str(layer):
            return item["label"]
    return "unlabelled"


#: Producer kinds an answer can come from, mapped to the precedence layer
#: whose label the answer carries. The producer is recorded as-is in
#: ``authority.layer``; the precedence name is recorded beside it.
PRODUCER_LAYERS = {
    "certified": "certified",
    "documents": "documents",
    "formula": "formulas",
    "formulas": "formulas",
    "kernel": "procedures",
    "llm": "procedures",
    "block": "procedures",
    "handler": "procedures",
    "route": "procedures",
}


def describe(
    layer: str,
    *,
    source: str = "",
    capability_id: str = "",
    block_ids: List[str] = None,
    formula: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """The authority sub-object carried by every dispatch result envelope.

    ``layer`` names what actually produced the answer; ``precedence_layer``
    and ``label`` place it on the precedence.v1 ladder, and the claims let a
    reader see every layer that contributed.
    """
    producer = str(layer or "handler")
    precedence_name = PRODUCER_LAYERS.get(producer, "procedures")
    blocks = [str(item) for item in (block_ids or [])]
    formula_id = formula.get("formula_id") if isinstance(formula, dict) else None
    if isinstance(formula, dict) and precedence_name == "formulas":
        # The formula *is* the producer here; do not file its own result as a
        # competing claim at the same layer (that would report the formula as
        # overriding itself).
        claims = [
            Claim(
                text=str(formula.get("address") or formula.get("formula_id") or "formula"),
                layer="formulas",
                source=str(formula.get("source") or source or "app.formulas"),
            )
        ]
        formula = None
    else:
        claims = [Claim(text=source or producer, layer=precedence_name, source=source or producer)]
    if isinstance(formula, dict):
        claims.append(
            Claim(
                text=str(formula.get("address") or formula.get("formula_id") or "formula"),
                layer="formulas",
                source=str(formula.get("source") or "app.formulas"),
            )
        )
    # Blocks contribute to the answer but are not competing claims about it;
    # they are listed, never reported as a divergence from the producer.
    provenance_claims = [
        {
            "text": "block:" + block_id,
            "layer": "procedures",
            "label": label_for("procedures"),
            "source": "vendor/blocks/%s/block.py" % block_id,
        }
        for block_id in blocks
    ]
    resolution = resolve(claims)
    return {
        "layer": producer,
        "precedence_layer": precedence_name,
        "label": label_for(precedence_name),
        "source": source or producer,
        "capability_id": capability_id,
        "block_ids": blocks,
        "precedence": PRECEDENCE["version"],
        "claims": resolution.claims + provenance_claims,
        "divergences": resolution.divergences,
        "formula_id": formula_id,
    }


def resolve(claims: List[Claim]) -> Resolution:
    ranked = sorted(
        (claim for claim in claims if claim.layer),
        key=lambda claim: next(
            (item["rank"] for item in PRECEDENCE["layers"] if item["name"] == claim.layer),
            99,
        ),
    )
    if not ranked:
        return Resolution(winner="", label="unlabelled")
    winner = ranked[0]
    divergences = [
        {
            "losing_layer": claim.layer,
            "winning_layer": winner.layer,
            "text": claim.text,
            "source": claim.source,
        }
        for claim in ranked[1:]
        if claim.text != winner.text and claim.layer != winner.layer
    ]
    return Resolution(
        winner=winner.text,
        label=label_for(winner.layer),
        divergences=divergences,
        claims=[
            {"text": claim.text, "layer": claim.layer, "label": label_for(claim.layer), "source": claim.source}
            for claim in ranked
        ],
    )
