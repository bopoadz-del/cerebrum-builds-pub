"""Queensland service-area catalogue shared by schema and handler."""

from __future__ import annotations

from typing import Dict, Tuple

QUEENSLAND_SUBURBS: Tuple[str, ...] = (
    # Gold Coast
    "Southport",
    "Surfers Paradise",
    "Broadbeach",
    "Main Beach",
    "Labrador",
    "Runaway Bay",
    "Hope Island",
    "Helensvale",
    "Oxenford",
    "Coomera",
    "Ormeau",
    "Nerang",
    "Robina",
    "Varsity Lakes",
    "Mermaid Waters",
    "Burleigh Heads",
    "Palm Beach",
    "Currumbin",
    "Tugun",
    "Coolangatta",
    # Brisbane
    "Brisbane CBD",
    "Spring Hill",
    "Fortitude Valley",
    "South Brisbane",
    "West End",
    "Woolloongabba",
    "Toowong",
    "Indooroopilly",
    "Chermside",
    "Aspley",
    "Nundah",
    "Carindale",
    "Mount Gravatt",
    "Sunnybank",
    # Logan
    "Loganholme",
    "Shailer Park",
    "Springwood",
    "Beenleigh",
)

SUBURB_ALIASES: Dict[str, str] = {
    "brisbane": "Brisbane CBD",
    "brisbane city": "Brisbane CBD",
    "cbd": "Brisbane CBD",
    "the valley": "Fortitude Valley",
    "valley": "Fortitude Valley",
    "surfers": "Surfers Paradise",
    "burleigh": "Burleigh Heads",
    "mt gravatt": "Mount Gravatt",
    "runaway": "Runaway Bay",
    "hope island resort": "Hope Island",
}

