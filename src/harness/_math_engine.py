"""Construct SymPy objects from a bounded arithmetic grammar, never from source strings."""

from __future__ import annotations

import ast
import math
import operator
import re
from fractions import Fraction

import sympy as sp


class MathError(ValueError):
    pass


_FUNCTIONS = {"sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "sqrt": sp.sqrt, "exp": sp.exp, "log": sp.log}
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_TOO_COMPLEX = "表达式或结果过于复杂，请分步计算。"


class _Expression:
    def __init__(self):
        self.conditions = []
        self.variables = set()

    def require(self, condition):
        # Record restrictions before SymPy cancels factors such as x/x.
        if condition is sp.false:
            raise MathError("原式在实数范围内无定义，请检查分母、根号或对数。")
        if condition is not sp.true and condition not in self.conditions:
            self.conditions.append(condition)

    def parse(self, source: str):
        self.source = source.strip().replace("^", "**")
        try:
            root = ast.parse(self.source, mode="eval").body
        except SyntaxError:
            raise MathError("表达式语法错误，乘法请显式写 *。") from None
        if sum(1 for _ in ast.walk(root)) > 80:
            raise MathError(_TOO_COMPLEX)
        return self._read(root, 128)

    def _read(self, node, power_budget):
        if isinstance(node, ast.Constant):
            literal = ast.get_source_segment(self.source, node)
            if len(literal) > 30 or not re.fullmatch(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+", literal):
                raise MathError("仅支持不超过 30 字符的十进制整数和小数。")
            number = Fraction(literal)
            return sp.Rational(number.numerator, number.denominator)
        if isinstance(node, ast.Name):
            if node.id in ("pi", "e"):
                return sp.pi if node.id == "pi" else sp.E
            if re.fullmatch("[a-z]", node.id):
                symbol = sp.Symbol(node.id, real=True)
                self.variables.add(symbol)
                return symbol
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = self._read(node.operand, power_budget)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            exponent = ast.get_source_segment(self.source, node.right)
            if not re.fullmatch(r"[+-]?[0-9]{1,3}", exponent) or abs(int(exponent)) > power_budget:
                raise MathError("只支持整数次幂，嵌套指数的绝对值乘积不超过 128；平方根请写 sqrt。")
            power = int(exponent)
            # Cap the number of terms a powered sum could produce during expansion.
            additions = sum(isinstance(part, (ast.Add, ast.Sub)) for part in ast.walk(node.left))
            if math.comb(additions + abs(power), abs(power)) > 1000:
                raise MathError(_TOO_COMPLEX)
            base = self._read(node.left, power_budget // max(1, abs(power)))
            if power <= 0:
                self.require(sp.Ne(base, 0))
            return base ** power
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            left = self._read(node.left, power_budget)
            right = self._read(node.right, power_budget)
            if isinstance(node.op, ast.Div):
                self.require(sp.Ne(right, 0))
            return _BINARY[type(node.op)](left, right)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in _FUNCTIONS and len(node.args) == 1 and not node.keywords):
            argument = self._read(node.args[0], power_budget)
            name = node.func.id
            if name == "sqrt":
                self.require(argument >= 0)
            elif name == "log":
                self.require(argument > 0)
            elif name == "tan":
                self.require(sp.Ne(sp.cos(argument), 0))
            return _FUNCTIONS[name](argument)
        raise MathError("只允许单字母变量、pi、e、四则运算、整数幂和 sqrt/exp/log/sin/cos/tan。")


def _solve(expr, symbol, parsed, steps):
    if parsed.variables - {symbol}:
        raise MathError(f"解方程只支持一个实变量 {symbol}。")
    domain = sp.S.Reals
    for condition in parsed.conditions:
        domain = domain.intersect(condition.as_set())
    steps.append(f"移项并整理：{sp.factor(expr)} = 0。")
    roots = sp.solveset(expr, symbol, domain=domain)
    if roots.has(sp.ConditionSet):
        raise MathError("无法求出完整的实数解集。")
    if roots is sp.S.EmptySet:
        steps.append("在原式的实数定义域内无解。")
    elif isinstance(roots, sp.FiniteSet):
        if len(roots) > 12:
            raise MathError(_TOO_COMPLEX)
        for root in roots:
            if sp.simplify(expr.subs(symbol, root)) != 0:
                raise MathError("未能通过代入校验。")
            steps.append(f"代入 {symbol} = {root}，左侧减右侧为 0。")
    return roots


def _differentiate(expr, symbol, steps):
    for term in expr.as_ordered_terms():
        if term.is_Mul:
            left, right = term.as_two_terms()
            steps.append(f"乘积法则：({sp.diff(left, symbol)})·({right}) + ({left})·({sp.diff(right, symbol)})。")
        elif term.is_Function and len(term.args) == 1 and term.args[0] != symbol:
            inner = term.args[0]
            steps.append(f"链式法则：内层 {inner} 的导数为 {sp.diff(inner, symbol)}，再乘外层导数。")
        steps.append(f"d/d{symbol} ({term}) = {sp.diff(term, symbol)}")
    return sp.diff(expr, symbol)


def compute(operation: str, expression: str, variable: str) -> dict:
    parsed = _Expression()
    symbol = sp.Symbol(variable, real=True)
    left, equals, right = expression.partition("=")
    if equals and (operation != "solve" or "=" in right):
        raise MathError("仅 solve 接受等式，且只能有一个等号。")
    expr = parsed.parse(left)
    if equals:
        expr -= parsed.parse(right)
    steps = []
    constraints = ["在原式有定义的实数范围内计算。"]
    constraints.extend(f"{c.lhs} {c.rel_op} {c.rhs}" for c in parsed.conditions)
    if operation == "solve":
        result = _solve(expr, symbol, parsed, steps)
    elif operation == "calculate":
        if parsed.variables:
            raise MathError("数值计算不接受未赋值的变量；符号化简请用 simplify。")
        result = sp.simplify(expr)
        steps.append(f"按精确分数运算，数值约为 {result.evalf(12)}。")
    elif operation == "differentiate":
        result = _differentiate(expr, symbol, steps)
        constraints.append("只在原式可导处成立。")
    elif operation == "integrate":
        result = sp.integrate(expr, symbol)
        if result.has(sp.Integral) or sp.simplify(sp.diff(result, symbol) - expr) != 0:
            raise MathError("未找到能通过求导校验的原函数。")
        steps.append(f"求导校验：d/d{symbol} ({result}) = {expr}。")
        constraints.append("在原式和原函数共同有定义的实区间内成立，C 为任意常数。")
        result += sp.Symbol("C")
    else:
        transform = {"simplify": sp.simplify, "expand": sp.expand, "factor": sp.factor}[operation]
        result = transform(expr)
        if sp.simplify(expr - result) != 0:
            raise MathError("未能核验变形前后等价。")
        steps.append(f"等价校验：({expr}) - ({result}) = 0。")
    if result.has(sp.zoo, sp.nan, sp.I) or (operation != "solve" and result.is_finite is False):
        raise MathError("未获得有限的实数结果。")
    answer = {
        "ok": True, "result": str(result), "latex": sp.latex(result),
        "steps": steps, "constraints": constraints,
    }
    if len(str(answer)) > 3500:
        raise MathError(_TOO_COMPLEX)
    return answer
