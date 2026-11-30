"""Authority layers: certified > documents > formulas > procedures."""

LAYERS = [
    {"layer": 1, "name": "certified", "source": "store-certified blocks"},
    {"layer": 2, "name": "documents", "source": "ingested documents"},
    {"layer": 3, "name": "formulas", "source": "kernel formulas"},
    {"layer": 4, "name": "procedures", "source": "operator procedures"},
]


def winner(layers):
    return sorted(layers or LAYERS, key=lambda item: item.get("layer", 99))[0]


def label(layer: int, detail: str = "") -> dict:
    for item in LAYERS:
        if item["layer"] == layer:
            return {"layer": layer, "authority": item["name"], "detail": detail}
    return {"layer": layer, "authority": "procedures", "detail": detail}
