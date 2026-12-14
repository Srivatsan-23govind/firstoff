"""Evaluates the arithmetic people type into limits and parameters. Nothing else can run."""
import ast
import difflib
import math
import operator as op

BINARY = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.Mod: op.mod}
COMPARE = {ast.Lt: op.lt, ast.LtE: op.le, ast.Gt: op.gt, ast.GtE: op.ge}
FUNCTIONS = {"min": min, "max": max, "abs": abs, "sqrt": math.sqrt, "round": round, "ceil": math.ceil, "floor": math.floor,
             "sin": lambda a: math.sin(math.radians(a)), "cos": lambda a: math.cos(math.radians(a)), "tan": lambda a: math.tan(math.radians(a))}
SAME = 1e-6         # two sizes closer than this are the same size


class BadExpression(Exception):
    """The text itself is wrong."""


class NotMeasured(Exception):
    """The text is fine but the part does not have that value."""


def value(text, names):
    """names maps a name to a number, text, true/false, a function, or a dict for things like H1.diameter.
    A name whose value is None exists but could not be measured."""
    text = str(text).strip()
    if not text:
        raise BadExpression("Nothing is entered here.")
    if len(text) > 400:
        raise BadExpression("This is too long. Split it into named parameters.")
    try:
        tree = ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError):
        raise BadExpression(f"“{text}” cannot be read. Use numbers, names, + - * / and brackets.") from None

    def look(name, where, kind="name"):
        if name not in where:
            close = difflib.get_close_matches(name, [str(n) for n in where], 1, .6)
            raise BadExpression(f"“{name}” is not a {kind} this part has" + (f". Did you mean “{close[0]}”?" if close else "."))
        v = where[name]
        if v is None:
            raise NotMeasured("Choose a material first" if name in ("material", "material_group", "mass") else f"{name.replace('_', ' ')} could not be measured on this part")
        return v

    def go(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str, bool)):
            return n.value
        if isinstance(n, ast.Name):
            v = look(n.id, names)
            if callable(v) or isinstance(v, dict):
                raise BadExpression(f"“{n.id}” needs more after it, for example {n.id}{'(…)' if callable(v) else '.diameter'}")
            return v
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and not n.attr.startswith("_"):
            v = look(n.value.id, names)
            if isinstance(v, dict):
                return look(n.attr, v, "measurement")
        if isinstance(n, ast.UnaryOp):
            v = go(n.operand)
            if isinstance(n.op, ast.Not):
                return not v
            if isinstance(n.op, ast.USub):
                return -v
            if isinstance(n.op, ast.UAdd):
                return +v
        if isinstance(n, ast.BinOp):
            a, b = go(n.left), go(n.right)
            if isinstance(a, str) or isinstance(b, str):
                raise BadExpression("Words cannot be added or multiplied.")
            if isinstance(n.op, ast.Pow):
                if abs(b) > 6 or abs(a) > 1e6:
                    raise BadExpression("That power is too large.")
                return a ** b
            if type(n.op) in BINARY:
                return BINARY[type(n.op)](a, b)
        if isinstance(n, ast.BoolOp):
            if isinstance(n.op, ast.And):
                return all(go(v) for v in n.values)
            return any(go(v) for v in n.values)
        if isinstance(n, ast.Compare):
            left = go(n.left)
            for o, r in zip(n.ops, n.comparators):
                right = go(r)
                if isinstance(o, (ast.Eq, ast.NotEq)):
                    same = left == right if isinstance(left, (str, bool)) or isinstance(right, (str, bool)) else abs(left - right) <= SAME
                    ok = same if isinstance(o, ast.Eq) else not same
                elif type(o) in COMPARE:
                    ok = COMPARE[type(o)](left, right)
                else:
                    raise BadExpression("Use <, <=, >, >=, == or != to compare.")
                if not ok:
                    return False
                left = right
            return True
        if isinstance(n, ast.IfExp):
            return go(n.body) if go(n.test) else go(n.orelse)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            f = FUNCTIONS.get(n.func.id) or look(n.func.id, {**names, **FUNCTIONS}, "function")
            if callable(f):
                return f(*[go(a) for a in n.args])
        raise BadExpression(f"“{text}” uses something that is not allowed here. Use numbers, names, + - * / and brackets.")
    try:
        return go(tree)
    except ZeroDivisionError:
        raise NotMeasured("this divides by zero on this part") from None
    except (TypeError, OverflowError, ValueError) as e:
        raise BadExpression(f"“{text}” cannot be worked out: {e}") from None
