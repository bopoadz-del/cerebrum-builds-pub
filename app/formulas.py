"""Formula evaluation (no invented domain formulas).

Formulas are named, versioned definitions from the kernel definition store;
an expression is evaluated with a restricted AST (no names beyond the
declared parameters, no attribute access, no calls).
"""

from __future__ import annotations

import ast
import operator
from typing import Any, Dict, Mapping

_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg,
    ast.UAdd: operator.pos, ast.Mod: operator.mod,
}


def _eval(node: ast.AST, env: Mapping[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise ValueError("unknown parameter: %s" % node.id)
        return float(env[node.id])
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left, env), _eval(node.right, env))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand, env))
    raise ValueError("unsupported expression")


def evaluate(expression: str, parameters: Mapping[str, Any]) -> float:
    env = {str(k): float(v) for k, v in (parameters or {}).items()}
    return _eval(ast.parse(str(expression), mode="eval"), env)


def evaluate_definition(definition: Dict[str, Any]) -> Dict[str, Any]:
    expression = str(definition.get("expression") or "")
    parameters = definition.get("parameters") or {}
    value = evaluate(expression, parameters)
    return {"formula": definition.get("id"), "value": value,
            "authority": definition.get("authority") or "formulas"}
