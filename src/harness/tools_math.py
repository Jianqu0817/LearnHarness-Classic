"""Offline teacher calculations, isolated so a slow symbolic operation can be stopped."""

from __future__ import annotations

import asyncio
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ._math_process import run_calculation
from .providers.base import ToolDefinition


class MathArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["calculate", "simplify", "expand", "factor", "solve", "differentiate", "integrate"]
    expression: str = Field(
        min_length=1, max_length=180, pattern=r"^[a-zA-Z0-9+*/.() =^-]+$",
        description="Use explicit * and integer powers (^ or **), pi, e, sqrt, exp, log, sin, cos, tan. "
                    "For solve use one real variable, e.g. x^2-5*x+6=0. Omit =0 if desired.",
    )
    variable: str = Field(default="x", pattern=r"^[a-df-z]$", description="One lowercase letter except e.")


MATH_TOOL = ToolDefinition(
    name="math_check",
    description="Check exact arithmetic, symbolic transformations, real equations, derivatives or indefinite "
                "integrals locally. Use the returned steps, constraints and LaTeX only when ok is true.",
    parameters=MathArgs.model_json_schema(),
)


async def math_check(args: dict) -> str:
    try:
        request = MathArgs.model_validate(args)
        result = await asyncio.to_thread(run_calculation, request.model_dump())
    except ValidationError:
        result = {"ok": False, "error": "请检查操作、表达式或变量名。表达式限 180 字符，变量为除 e 外的小写字母。"}
    except (OSError, EOFError, RuntimeError):
        result = {"ok": False, "error": "本地计算进程不可用，未获得核验结果。"}
    return json.dumps(result, ensure_ascii=False)
