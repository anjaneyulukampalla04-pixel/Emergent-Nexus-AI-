"""
Calculator Tool — safe mathematical expression evaluator.

Provides agents with the ability to perform arithmetic without relying
on the LLM's arithmetic (which is unreliable). Uses Python's AST to
evaluate only whitelisted operations, preventing code injection.
"""

import ast
import logging
import operator
from typing import Union

logger = logging.getLogger(__name__)

# Whitelist of safe AST node types and their operator implementations
_SAFE_OPERATORS = {
    ast.Add:  operator.add,
    ast.Sub:  operator.sub,
    ast.Mult: operator.mul,
    ast.Div:  operator.truediv,
    ast.Pow:  operator.pow,
    ast.Mod:  operator.mod,
    ast.FloorDiv: operator.floordiv,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_SAFE_FUNCTIONS = {
    "abs":   abs,
    "round": round,
    "min":   min,
    "max":   max,
    "sum":   sum,
    "int":   int,
    "float": float,
}

Number = Union[int, float]


def _eval_node(node: ast.AST) -> Number:
    """
    Recursively evaluate an AST node using only whitelisted operations.

    Raises:
        ValueError: If the expression contains unsupported or unsafe operations.
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError(f"Unsupported constant type: {type(node.value).__name__}")

    if isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _SAFE_OPERATORS:
            raise ValueError(f"Unsupported operator: {op_type.__name__}")
        left  = _eval_node(node.left)
        right = _eval_node(node.right)
        if op_type is ast.Div and right == 0:
            raise ValueError("Division by zero")
        if op_type is ast.Pow and abs(right) > 1000:
            raise ValueError("Exponent too large (max 1000)")
        return _SAFE_OPERATORS[op_type](left, right)

    if isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _SAFE_OPERATORS:
            raise ValueError(f"Unsupported unary operator: {op_type.__name__}")
        operand = _eval_node(node.operand)
        return _SAFE_OPERATORS[op_type](operand)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("Only simple function calls are allowed")
        func_name = node.func.id
        if func_name not in _SAFE_FUNCTIONS:
            raise ValueError(f"Function '{func_name}' is not allowed")
        args = [_eval_node(arg) for arg in node.args]
        return _SAFE_FUNCTIONS[func_name](*args)

    raise ValueError(f"Unsupported expression type: {type(node).__name__}")


def calculate(expression: str) -> str:
    """
    Safely evaluate a mathematical expression string.

    Supports: +, -, *, /, //, **, %, abs(), round(), min(), max(), int(), float().
    Does NOT support: variable assignment, function definitions, imports, or any
    Python constructs that could cause side effects.

    Args:
        expression: A mathematical expression string, e.g. "2 ** 10 + round(3.14159, 2)".

    Returns:
        A string representation of the result, or an error message prefixed with "Error:".

    Examples:
        >>> calculate("2 + 3 * 4")
        '14'
        >>> calculate("round(22 / 7, 4)")
        '3.1429'
        >>> calculate("2 / 0")
        'Error: Division by zero'
    """
    expression = expression.strip()
    if not expression:
        return "Error: Empty expression"
    if len(expression) > 500:
        return "Error: Expression too long (max 500 characters)"

    logger.debug("CalculatorTool evaluating: %r", expression)
    try:
        tree = ast.parse(expression, mode="eval")
        result = _eval_node(tree.body)

        # Format result cleanly
        if isinstance(result, float) and result.is_integer():
            formatted = str(int(result))
        elif isinstance(result, float):
            formatted = f"{result:.10g}"   # Up to 10 significant figures
        else:
            formatted = str(result)

        logger.info("CalculatorTool result: %r → %s", expression, formatted)
        return formatted

    except (SyntaxError, ValueError) as exc:
        logger.warning("CalculatorTool error for %r: %s", expression, exc)
        return f"Error: {exc}"
    except Exception as exc:
        logger.error("CalculatorTool unexpected error for %r: %s", expression, exc)
        return f"Error: {exc}"


# Tool metadata — used by agents to know what tools are available
TOOL_METADATA = {
    "name": "calculator",
    "description": (
        "Evaluates mathematical expressions safely. "
        "Supports: +, -, *, /, //, **, %, abs(), round(), min(), max(). "
        "Usage: calculator(<expression>). Example: calculator(2**10 + round(3.14, 2))"
    ),
    "usage": "calculator(<math_expression>)",
}
