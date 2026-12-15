"""Facade over the upstream symbolic engine (sympy).

This module is the ONLY file in the `ravencalc` package allowed to `import sympy`. 
Every other file imports from here. This satisfies the architectural requirement 
to keep third-party vendor names out of the application's domain vocabulary.
"""
import math
import cmath
import sympy
from typing import Any

# Types
Expr = sympy.Expr
Symbol = sympy.Symbol
Integral = sympy.Integral
Sum = sympy.Sum
Product = sympy.Product
nan = sympy.nan
zoo = sympy.zoo
Rational = sympy.Rational
Integer = sympy.Integer
Eq = sympy.Eq
Tuple = sympy.Tuple
SympifyError = sympy.SympifyError
PolynomialError = sympy.PolynomialError

# Expose Boolean types correctly
try:
    Boolean = sympy.logic.boolalg.Boolean
except AttributeError:
    Boolean = Any

# Expression node types. `steps.py` asks what KIND of node it is looking at in order to
# name the rule that applies to it, and that question cannot be answered without the
# classes. Bound, not wrapped: they are used with isinstance and .args, which no wrapper
# could improve on.
Add = sympy.Add
Mul = sympy.Mul
Pow = sympy.Pow
Function = sympy.Function
AppliedUndef = sympy.core.function.AppliedUndef
Number = sympy.Number
S = sympy.S


def is_constant(expression, variable) -> bool:
    """True when `variable` does not occur in `expression`."""
    return variable not in expression.free_symbols


# Engine metadata
def version() -> str:
    return sympy.__version__

# Core symbolic functions
def diff(expression, variable, order=1):
    return sympy.diff(expression, variable, order)

def integrate(expression, *args):
    return sympy.integrate(expression, *args)

def limit(expression, variable, point, dir="+"):
    return sympy.limit(expression, variable, point, dir=dir)

def series(expression, variable, point, order):
    return sympy.series(expression, variable, point, n=order)

def simplify(expression):
    return sympy.simplify(expression)

def expand(expression):
    return sympy.expand(expression)

def factor(expression):
    return sympy.factor(expression)

def solve(equation, variable, dict=False):
    return sympy.solve(equation, variable, dict=dict)

def evalf(expression, digits):
    return sympy.N(expression, digits)

def compile_numeric_fn(expression, variable):
    """Compile a validated symbolic expression into a fast numerical function f(x)."""
    try:
        fn = sympy.lambdify(variable, expression, modules=["math", "cmath"])
        return fn, None
    except Exception:
        def _fallback(x_val):
            return complex(sympy.N(expression.subs(variable, x_val)))
        return _fallback, None

def numeric_real_roots(expression, variable, lower, upper, samples=4000):
    """Real roots of expression = 0 on [lower, upper], found by sign changes and refined by bisection.

    For equations with no exact method (e.g. 20*t*exp(-t/3) = 4 + sin(t)). Roots that touch zero without
    crossing it can be missed; callers say so.
    """
    f = sympy.lambdify(variable, expression, modules=["math"])

    def val(x):
        try:
            y = f(x)
            y = float(y.real) if isinstance(y, complex) and abs(y.imag) < 1e-12 else float(y)
            return y if math.isfinite(y) else None
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            return None

    a, b = float(lower), float(upper)
    step = (b - a) / samples
    roots = []
    x0, y0 = a, val(a)
    for i in range(1, samples + 1):
        x1 = a + i * step
        y1 = val(x1)
        if y0 is not None and y1 is not None:
            if y0 == 0.0:
                roots.append(x0)
            elif y0 * y1 < 0:
                lo, hi, ylo = x0, x1, y0
                for _ in range(80):
                    mid = 0.5 * (lo + hi)
                    ym = val(mid)
                    if ym is None:
                        break
                    if ylo * ym <= 0:
                        hi = mid
                    else:
                        lo, ylo = mid, ym
                roots.append(0.5 * (lo + hi))
        x0, y0 = x1, y1
    if y0 == 0.0:
        roots.append(x0)
    deduped = []
    for r in roots:
        if not deduped or abs(r - deduped[-1]) > 1e-9 * max(1.0, abs(r)):
            deduped.append(r)
    return [sympy.Float(r, 15) for r in deduped]


# Formatting
def sstr(expression):
    return sympy.sstr(expression)

def latex(expression):
    return sympy.latex(expression)

def srepr(expression):
    return sympy.srepr(expression)

def factorial(n):
    return sympy.factorial(n)

def globals_dict():
    return {name: obj for name, obj in vars(sympy).items() if not name.startswith('_')}
