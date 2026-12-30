"""A small, safe expression language for the fields of a flow: what is written between {{ }}.

It is Python's expression syntax with nothing that can reach the machine: names are the data of the run (trigger, prev, a node's
id) and a few helpers; attributes and items are looked up in the data (`prev.json.title`, `trigger.task["path"]`); what is not
there is empty, not an error. No loops, no imports, no assignments, no multiplication or powers (nothing can grow without bound),
and only the helpers and string methods named here can be called."""

import ast
import json
import re
import time

MAX_SRC = 500  # characters of one expression
MAX_NODES = 120  # syntax nodes of one expression
MAX_TEXT = 100_000  # characters a helper reads
OK = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Div,
    ast.Mod,
    ast.FloorDiv,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.UAdd,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Is,
    ast.IsNot,
    ast.IfExp,
    ast.Call,
    ast.keyword,
    ast.Attribute,
    ast.Subscript,
    ast.Slice,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
)
METHODS = {
    "lower",
    "upper",
    "strip",
    "split",
    "splitlines",
    "join",
    "replace",
    "startswith",
    "endswith",
    "title",
    "get",
    "keys",
    "values",
    "items",
    "count",
    "find",
    "removeprefix",
    "removesuffix",
}


class ExprError(ValueError):
    """The expression is not allowed or cannot be worked out (the message says why)."""


class Nil:
    """What is not there: empty, false, and every lookup in it is empty too."""

    def __bool__(self) -> bool:
        return False

    def __str__(self) -> str:
        return ""

    def __repr__(self) -> str:
        return "nil"

    def __getattr__(self, name: str) -> "Nil":
        if name.startswith("__"):
            raise AttributeError(name)
        return self

    def __getitem__(self, key) -> "Nil":
        return self

    def __iter__(self):
        return iter(())

    def __len__(self) -> int:
        return 0

    def __contains__(self, x) -> bool:
        return False

    def __eq__(self, other) -> bool:
        return other is None or isinstance(other, Nil) or other == ""

    def __hash__(self) -> int:
        return 0

    def __lt__(self, o) -> bool:
        return False

    __le__ = __gt__ = __ge__ = __lt__

    def __add__(self, o):
        return o

    def __radd__(self, o):
        return o


NIL = Nil()


class Obj:
    """A dict or a list of the data, read by attribute (`a.b`) or by key (`a["b"]`, `a[0]`)."""

    def __init__(self, d) -> None:
        self.d = d

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]

    def __getitem__(self, k):
        try:
            return wrap(self.d[k])
        except (KeyError, IndexError, TypeError):
            return NIL

    def __iter__(self):
        return iter(
            wrap(x) for x in (self.d.keys() if isinstance(self.d, dict) else self.d)
        )

    def __len__(self) -> int:
        return len(self.d)

    def __contains__(self, x) -> bool:
        return x in self.d

    def __bool__(self) -> bool:
        return bool(self.d)

    def __eq__(self, other) -> bool:
        return self.d == (other.d if isinstance(other, Obj) else other)

    def __hash__(self) -> int:
        return id(self.d)

    def __str__(self) -> str:
        return json.dumps(plain(self), default=str)

    def get(self, k, default=None):
        v = self[k]
        return default if isinstance(v, Nil) else v

    def keys(self):
        return list(self.d) if isinstance(self.d, dict) else []

    def values(self):
        return [
            wrap(v) for v in (self.d.values() if isinstance(self.d, dict) else self.d)
        ]

    def items(self):
        return (
            [(k, wrap(v)) for k, v in self.d.items()]
            if isinstance(self.d, dict)
            else []
        )


def wrap(v):
    """Data as the expression sees it: dicts and lists as Obj, None as nothing."""
    return NIL if v is None else Obj(v) if isinstance(v, (dict, list)) else v


def plain(v):
    """Back to plain data (dicts, lists, text, numbers)."""
    if isinstance(v, Obj):
        v = v.d
    if isinstance(v, Nil):
        return None
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return v


def text_of(v) -> str:
    """A value as it reads in a message: text as it is, data as JSON, nothing as empty."""
    v = plain(v)
    return (
        ""
        if v is None
        else v
        if isinstance(v, str)
        else json.dumps(v, default=str)
        if isinstance(v, (dict, list))
        else str(v)
    )


def parse_json(s) -> object:
    """JSON in a text (bare, or in a ``` fence, or the first {...} / [...] in it); nothing if there is none."""
    s = text_of(s)[:MAX_TEXT].strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", s, re.DOTALL)
    for cand in (
        ([fence[1]] if fence else [])
        + [s]
        + [s[s.find(a) : s.rfind(b) + 1] for a, b in ("{}", "[]") if a in s]
    ):
        try:
            return wrap(json.loads(cand))
        except ValueError:
            continue
    return NIL


def re_find(s, pat, group=0):
    """The first match of a pattern in a text (a group of it), "" if none."""
    m = re.search(str(pat)[:200], text_of(s)[:MAX_TEXT])
    try:
        return (m[group] or "") if m else ""
    except IndexError:
        return ""


def re_all(s, pat) -> list:
    """Every match of a pattern in a text (its first group if it has one), at most 50."""
    out = []
    for m in re.finditer(str(pat)[:200], text_of(s)[:MAX_TEXT]):
        out.append(m[1] if m.groups() else m[0])
        if len(out) >= 50:
            break
    return out


def default(a, b):
    """a, or b when a is empty."""
    return b if a is None or isinstance(a, Nil) or a == "" else a


def first(x):
    """The first of a list or text (nothing if empty)."""
    return x[0] if len(x) else NIL


def last(x):
    """The last of a list or text (nothing if empty)."""
    return x[len(x) - 1] if len(x) else NIL


FUNCS = {
    "json": parse_json,
    "re_find": re_find,
    "re_all": re_all,
    "default": default,
    "first": first,
    "last": last,
    "lower": lambda s: text_of(s).lower(),
    "upper": lambda s: text_of(s).upper(),
    "trim": lambda s: text_of(s).strip(),
    "len": len,
    "str": text_of,
    "int": lambda x: int(float(text_of(x))),
    "float": lambda x: float(text_of(x)),
    "lines": lambda s: [l for l in text_of(s).splitlines() if l.strip()],
    "join": lambda sep, xs: str(sep).join(text_of(x) for x in xs),
    "now": lambda fmt="%Y-%m-%d %H:%M": time.strftime(str(fmt)),
}


def check(tree: ast.AST, names: set[str]) -> None:
    """Refuse everything but the allowed syntax; ExprError says what."""
    for n, x in enumerate(ast.walk(tree), 1):
        if not isinstance(x, OK) or n > MAX_NODES:
            raise ExprError(
                "this is not allowed in an expression"
                if n <= MAX_NODES
                else "the expression is too long"
            )
        if isinstance(x, ast.Attribute) and x.attr.startswith("_"):
            raise ExprError(f"cannot read {x.attr}")
        if (
            isinstance(x, ast.Call)
            and not (isinstance(x.func, ast.Name) and x.func.id in names)
            and not (isinstance(x.func, ast.Attribute) and x.func.attr in METHODS)
        ):
            raise ExprError("only the helpers can be called")
        if (
            isinstance(x, ast.Constant)
            and isinstance(x.value, (str, bytes))
            and len(x.value) > MAX_SRC
        ):
            raise ExprError("a text in the expression is too long")


class Scope(dict):
    """The names of an expression: the data, then nothing."""

    def __missing__(self, key: str):
        return NIL


def evaluate(src: str, data: dict):
    """The value of an expression over the data of a run (plain data, text or numbers). ExprError if it cannot be worked out."""
    src = src.strip()
    if len(src) > MAX_SRC:
        raise ExprError("the expression is too long")
    try:
        tree = ast.parse(src, mode="eval")
    except (SyntaxError, ValueError) as e:
        raise ExprError(
            f"cannot read the expression: {e.msg if isinstance(e, SyntaxError) else e}"
        ) from e
    funcs = FUNCS | {"node": lambda k: wrap(data.get(str(k)))}
    check(tree, set(funcs))
    scope = Scope({k: wrap(v) for k, v in data.items() if k.isidentifier()} | funcs)
    try:
        return plain(eval(compile(tree, "<expr>", "eval"), {"__builtins__": {}}, scope))
    except (
        TypeError,
        ValueError,
        ZeroDivisionError,
        AttributeError,
        KeyError,
        IndexError,
        OverflowError,
        re.error,
    ) as e:
        raise ExprError(f"{type(e).__name__}: {e}") from e


def dotted(src: str, data: dict):
    """The old way, for names a Python expression cannot read (a node id with a dash): a.b.c looked up in the data."""
    v = data
    for k in src.strip().split("."):
        v = v.get(k) if isinstance(v, dict) else None
    return v


def value(src: str, data: dict):
    """One {{ }} worked out; a name Python cannot read falls back to a dotted lookup. Errors are raised."""
    try:
        return evaluate(src, data)
    except ExprError:
        if re.fullmatch(r"\s*[\w-]+(\.[\w-]+)*\s*", src):
            return dotted(src, data)
        raise


def render(src: str, data: dict, errors: list[str] | None = None):
    """Fill the {{ }} of a text. A text that is only one {{ }} gives its value as it is (data stays data); else text. What cannot be
    worked out is empty, and says why in `errors`."""

    def one(expr: str):
        try:
            return value(expr, data)
        except ExprError as e:
            if errors is not None and str(e) not in errors:
                errors.append(f"{{{{ {expr.strip()[:60]} }}}}: {e}")
            return None

    m = re.fullmatch(r"\s*\{\{(.+?)\}\}\s*", src, re.DOTALL)
    if m and "}}" not in m[1]:
        return one(m[1])
    return re.sub(r"\{\{(.+?)\}\}", lambda m: text_of(one(m[1])), src, flags=re.DOTALL)
