"""Screener query language: text -> syntax tree -> parameterised DuckDB SQL.

    Market Cap > 500 AND (ROCE > 20 OR ROE > 18) AND Sales growth 3Years > 15 AND Debt to equity < 0.5

Safety: the text is never executed. Field names are resolved against the registry
(`fields.FIELDS`) and only registry keys are emitted as identifiers; every literal becomes
a bound parameter. Anything that is not a known field, number, operator or bracket is a
syntax error.

Grammar (lowest to highest precedence):
    or      := and ( OR and )*
    and     := not ( AND not )*
    not     := NOT not | compare
    compare := sum ( (> | < | >= | <= | = | != | <>) sum )?
    sum     := product ( (+ | -) product )*
    product := unary ( (* | /) unary )*
    unary   := - unary | primary
    primary := number | 'text' | field | custom ratio | ( or )
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from . import fields as F


class QueryError(Exception):
    def __init__(self, message: str, position: int | None = None, suggestions: list[str] | None = None):
        super().__init__(message)
        self.message = message
        self.position = position
        self.suggestions = suggestions or []

    def to_dict(self) -> dict:
        return {"message": self.message, "position": self.position, "suggestions": self.suggestions}


@dataclass
class Node:
    kind: str                     # num | str | field | neg | arith | cmp | and | or | not
    type: str                     # number | text | bool
    value: object = None
    op: str | None = None
    children: list[Node] = field(default_factory=list)
    pos: int = 0


_NUMBER = re.compile(r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)\s*(%)?")
_COMPARE = re.compile(r">=|<=|<>|!=|==|>|<|=")
# An unknown name: words that may contain / % & . - but each word must start with a letter or digit,
# so a lone operator ("Market Capp / Sales") ends the name instead of being swallowed by it.
_WORDISH = re.compile(r"[A-Za-z0-9][A-Za-z0-9_%/&.\-]*(?:\s+(?!(?:and|or|not)\b)[A-Za-z0-9][A-Za-z0-9_%/&.\-]*)*", re.I)
MAX_QUERY_LENGTH = 4000
MAX_DEPTH = 60


_REGEX_CACHE: dict[tuple, re.Pattern] = {}


def _alias_regex(index: dict[str, str]) -> re.Pattern:
    key = tuple(sorted(index))
    cached = _REGEX_CACHE.get(key)
    if cached is not None:
        return cached
    if len(_REGEX_CACHE) > 16:
        _REGEX_CACHE.clear()
    _REGEX_CACHE[key] = _build_alias_regex(index)
    return _REGEX_CACHE[key]


def _build_alias_regex(index: dict[str, str]) -> re.Pattern:
    parts = [r"\s+".join(re.escape(tok) for tok in alias.split(" ")) for alias in sorted(index, key=len, reverse=True)]
    return re.compile(r"(?:" + "|".join(parts) + r")(?![A-Za-z0-9_])", re.I)


class Parser:
    def __init__(self, text: str, custom: dict[str, str] | None = None, _stack: tuple[str, ...] = ()):
        if len(text) > MAX_QUERY_LENGTH:
            raise QueryError(f"Query is too long (limit {MAX_QUERY_LENGTH} characters).")
        self.s = text
        self.i = 0
        self.custom = custom or {}
        self.index = F.alias_index(self.custom)
        self.field_re = _alias_regex(self.index)
        self.stack = _stack
        self.depth = 0
        self.used: list[str] = []

    # ---- scanning helpers
    def ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def keyword(self, word: str) -> bool:
        self.ws()
        end = self.i + len(word)
        if self.s[self.i:end].lower() == word and (end >= len(self.s) or not (self.s[end].isalnum() or self.s[end] == "_")):
            self.i = end
            return True
        return False

    def char(self, c: str) -> bool:
        self.ws()
        if self.s.startswith(c, self.i):
            self.i += len(c)
            return True
        return False

    def enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise QueryError("Query is nested too deeply.", self.i)

    # ---- grammar
    def parse(self) -> Node:
        self.ws()
        if self.i >= len(self.s):
            raise QueryError("Type a condition, for example: ROCE > 20 AND Debt to equity < 0.5", 0)
        node = self.parse_or()
        self.ws()
        if self.i < len(self.s):
            rest = self.s[self.i:self.i + 20]
            hint = " Did you forget AND or OR?" if node.type == "bool" else ""
            raise QueryError(f"Unexpected text '{rest.strip()}'.{hint}", self.i)
        return node

    def parse_or(self) -> Node:
        self.enter()
        left = self.parse_and()
        while self.keyword("or"):
            pos = self.i
            right = self.parse_and()
            left = Node("or", "bool", children=[self.need_bool(left), self.need_bool(right)], pos=pos)
        self.depth -= 1
        return left

    def parse_and(self) -> Node:
        left = self.parse_not()
        while self.keyword("and"):
            pos = self.i
            right = self.parse_not()
            left = Node("and", "bool", children=[self.need_bool(left), self.need_bool(right)], pos=pos)
        return left

    def parse_not(self) -> Node:
        if self.keyword("not"):
            pos = self.i
            self.enter()
            inner = self.parse_not()
            self.depth -= 1
            return Node("not", "bool", children=[self.need_bool(inner)], pos=pos)
        return self.parse_compare()

    def parse_compare(self) -> Node:
        left = self.parse_sum()
        self.ws()
        m = _COMPARE.match(self.s, self.i)
        if not m:
            return left
        op = {"==": "=", "!=": "<>"}.get(m.group(), m.group())
        pos = self.i
        self.i = m.end()
        right = self.parse_sum()
        if left.type == "bool" or right.type == "bool":
            raise QueryError("A comparison needs a number or a field on both sides.", pos)
        if (left.type == "text") != (right.type == "text"):
            raise QueryError("Text fields can only be compared with quoted text, for example Sector = 'Energy'.", pos)
        if left.type == "text" and op not in ("=", "<>"):
            raise QueryError("Text fields support only = and !=.", pos)
        self.ws()
        if _COMPARE.match(self.s, self.i):
            raise QueryError("Chain conditions with AND, for example: PE > 5 AND PE < 20.", self.i)
        return Node("cmp", "bool", op=op, children=[left, right], pos=pos)

    def parse_sum(self) -> Node:
        left = self.parse_product()
        while True:
            self.ws()
            if self.i < len(self.s) and self.s[self.i] in "+-":
                op, pos = self.s[self.i], self.i
                self.i += 1
                right = self.parse_product()
                left = Node("arith", "number", op=op, children=[self.need_num(left, pos), self.need_num(right, pos)], pos=pos)
            else:
                return left

    def parse_product(self) -> Node:
        left = self.parse_unary()
        while True:
            self.ws()
            if self.i < len(self.s) and self.s[self.i] in "*/":
                op, pos = self.s[self.i], self.i
                self.i += 1
                right = self.parse_unary()
                left = Node("arith", "number", op=op, children=[self.need_num(left, pos), self.need_num(right, pos)], pos=pos)
            else:
                return left

    def parse_unary(self) -> Node:
        self.ws()
        if self.i < len(self.s) and self.s[self.i] == "-":
            pos = self.i
            self.i += 1
            self.enter()
            inner = self.parse_unary()
            self.depth -= 1
            return Node("neg", "number", children=[self.need_num(inner, pos)], pos=pos)
        if self.i < len(self.s) and self.s[self.i] == "+":
            self.i += 1
            return self.parse_unary()
        return self.parse_primary()

    def parse_primary(self) -> Node:
        self.ws()
        pos = self.i
        if pos >= len(self.s):
            raise QueryError("The query ends too early: a field or number is expected here.", pos)
        c = self.s[pos]
        if c == "(":
            self.i += 1
            inner = self.parse_or()
            if not self.char(")"):
                raise QueryError("Missing closing bracket ')'.", self.i)
            return inner
        if c in "'\"":
            end = self.s.find(c, pos + 1)
            if end < 0:
                raise QueryError("Missing closing quote.", pos)
            self.i = end + 1
            return Node("str", "text", value=self.s[pos + 1:end], pos=pos)
        m = self.field_re.match(self.s, pos)
        if m:
            self.i = m.end()
            target = self.index[F.normalise(m.group())]
            return self.field_node(target, m.group(), pos)
        m = _NUMBER.match(self.s, pos)
        if m:
            digits_end = m.end(1)
            glued = digits_end < len(self.s) and (self.s[digits_end].isalpha() or self.s[digits_end] == "_")
            if not glued:
                self.i = m.end() if m.group(2) else digits_end      # "20%" means 20
                return Node("num", "number", value=float(m.group(1).replace(",", "")), pos=pos)
        w = _WORDISH.match(self.s, pos)
        word = w.group().strip() if w else self.s[pos:pos + 12]
        if word.lower() in ("and", "or", "not"):
            raise QueryError(f"'{word.upper()}' needs a condition on both sides.", pos)
        names = {f.name for f in F.FIELDS.values()} | set(self.custom)
        lookup = {n.lower(): n for n in names}
        close = difflib.get_close_matches(word.lower(), list(lookup), n=4, cutoff=0.55)
        if not close:
            first = word.split()[0].lower()
            close = [n for n in lookup if n.startswith(first)][:4]
        suggestions = [lookup[c] for c in close]
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else " Press Ctrl+Space in the query box to browse fields."
        raise QueryError(f"Unknown field '{word}'.{hint}", pos, suggestions)

    def field_node(self, target: str, written: str, pos: int) -> Node:
        if target.startswith("custom:"):
            name = target[7:]
            if name in self.stack:
                raise QueryError(f"Custom ratio '{name}' refers to itself.", pos)
            if len(self.stack) > 6:
                raise QueryError("Custom ratios are nested too deeply.", pos)
            sub = Parser(self.custom[name], {k: v for k, v in self.custom.items()}, self.stack + (name,))
            try:
                node = sub.parse()
            except QueryError as exc:
                raise QueryError(f"Custom ratio '{name}' has a problem: {exc.message}", pos) from exc
            if node.type != "number":
                raise QueryError(f"Custom ratio '{name}' must be a formula that gives a number.", pos)
            self.used += sub.used
            return node
        f = F.FIELDS[target]
        if not f.available:
            raise QueryError(f"'{f.name}' is not available yet. {f.note}", pos)
        if target not in self.used:
            self.used.append(target)
        return Node("field", "text" if f.kind == "text" else "number", value=target, pos=pos)

    def need_bool(self, node: Node) -> Node:
        if node.type != "bool":
            what = self.describe(node)
            raise QueryError(f"{what} is a value, not a condition. Compare it with something, for example {what} > 10.", node.pos)
        return node

    def need_num(self, node: Node, pos: int) -> Node:
        if node.type != "number":
            raise QueryError("Arithmetic (+ - * /) works only on numbers and numeric fields.", pos)
        return node

    @staticmethod
    def describe(node: Node) -> str:
        if node.kind == "field":
            return F.FIELDS[str(node.value)].name
        if node.kind == "num":
            return f"{node.value:g}"
        return "This expression"


@dataclass
class Compiled:
    where: str
    params: list
    fields: list[str]


_IDENT = re.compile(r"^[a-z][a-z0-9_]*$")


def _emit(node: Node, params: list) -> str:
    k = node.kind
    if k == "num":
        params.append(float(node.value))  # type: ignore[arg-type]
        return "CAST(? AS DOUBLE)"
    if k == "str":
        params.append(str(node.value))
        return "lower(CAST(? AS VARCHAR))"
    if k == "field":
        key = str(node.value)
        if key not in F.FIELDS or not _IDENT.match(key):      # defence in depth: registry keys only
            raise QueryError("Internal error: unknown field key.")
        return f'lower("{key}")' if node.type == "text" else f'"{key}"'
    if k == "neg":
        return f"(-{_emit(node.children[0], params)})"
    if k == "arith":
        left, right = _emit(node.children[0], params), _emit(node.children[1], params)
        if node.op == "/":
            return f"({left} / NULLIF({right}, 0))"
        return f"({left} {node.op} {right})"
    if k == "cmp":
        left, right = _emit(node.children[0], params), _emit(node.children[1], params)
        if node.op not in (">", "<", ">=", "<=", "=", "<>"):
            raise QueryError("Internal error: unknown operator.")
        return f"({left} {node.op} {right})"
    if k in ("and", "or"):
        left, right = _emit(node.children[0], params), _emit(node.children[1], params)
        return f"({left} {k.upper()} {right})"
    if k == "not":
        return f"(NOT {_emit(node.children[0], params)})"
    raise QueryError("Internal error: unknown node.")


def compile_query(text: str, custom: dict[str, str] | None = None) -> Compiled:
    """Parse and compile a screen. Raises QueryError with a position and suggestions."""
    parser = Parser(text, custom)
    tree = parser.parse()
    if tree.type != "bool":
        what = Parser.describe(tree)
        raise QueryError(f"{what} is a value, not a condition. Add a comparison, for example {what} > 10.", tree.pos)
    params: list = []
    where = _emit(tree, params)
    return Compiled(where=where, params=params, fields=parser.used)


def compile_expression(text: str, custom: dict[str, str] | None = None) -> Compiled:
    """Compile a numeric formula (used to validate and to display custom ratios)."""
    parser = Parser(text, custom)
    tree = parser.parse()
    if tree.type != "number":
        raise QueryError("A custom ratio must be a formula that gives a number, for example Market Cap / Sales.", tree.pos)
    params: list = []
    return Compiled(where=_emit(tree, params), params=params, fields=parser.used)
