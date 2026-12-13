import json

import pytest

from src.harness._math_engine import MathError, compute
from src.harness.tools_math import math_check


async def test_math_tool_solves_and_checks_real_roots():
    reply = await math_check({"operation": "solve", "expression": "x^2-5*x+6=0"})
    answer = json.loads(reply)
    assert answer["ok"] and answer["result"] == "{2, 3}"
    assert answer["latex"] and "代入 x = 3" in answer["steps"][-1]
    assert compute("solve", "(x^2-1)/(x-1)=2", "x")["result"] == "EmptySet"


def test_exact_values_and_symbolic_checks():
    assert compute("calculate", "0.1 + 1/3", "x")["result"] == "13/30"
    simplified = compute("simplify", "(x^2-1)/(x-1)", "x")
    assert simplified["result"] == "x + 1" and "x - 1 != 0" in simplified["constraints"]
    assert compute("differentiate", "sin(t^2)", "t")["result"] == "2*t*cos(t**2)"
    assert compute("integrate", "2*x*cos(x^2)", "x")["result"] == "C + sin(x**2)"


async def test_rejects_unsupported_calls_and_unbounded_powers():
    answer = json.loads(await math_check({"operation": "calculate", "expression": "open(1)"}))
    assert not answer["ok"] and "error" in answer
    for expression in ("2^(2^20)", "(2^100)^100", "1/0", "sqrt(-1)"):
        with pytest.raises(MathError):
            compute("calculate", expression, "x")
