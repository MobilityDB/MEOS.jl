#!/usr/bin/env python3
#
# This MobilityDB code is provided under The PostgreSQL License.
# Copyright (c) 2020-2026, Université libre de Bruxelles and MobilityDB
# contributors
#
# Permission to use, copy, modify, and distribute this software and its
# documentation for any purpose, without fee, and without a written
# agreement is hereby granted, provided that the above copyright notice and
# this paragraph and the following two paragraphs appear in all copies.
#
# IN NO EVENT SHALL UNIVERSITE LIBRE DE BRUXELLES BE LIABLE TO ANY PARTY FOR
# DIRECT, INDIRECT, SPECIAL, INCIDENTAL, OR CONSEQUENTIAL DAMAGES, INCLUDING
# LOST PROFITS, ARISING OUT OF THE USE OF THIS SOFTWARE AND ITS DOCUMENTATION,
# EVEN IF UNIVERSITE LIBRE DE BRUXELLES HAS BEEN ADVISED OF THE POSSIBILITY
# OF SUCH DAMAGE.
#
# UNIVERSITE LIBRE DE BRUXELLES SPECIFICALLY DISCLAIMS ANY WARRANTIES,
# INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
# AND FITNESS FOR A PARTICULAR PURPOSE. THE SOFTWARE PROVIDED HEREUNDER IS ON
# AN "AS IS" BASIS, AND UNIVERSITE LIBRE DE BRUXELLES HAS NO OBLIGATIONS TO
# PROVIDE MAINTENANCE, SUPPORT, UPDATES, ENHANCEMENTS, OR MODIFICATIONS.
#

"""Write the tests of MEOS.jl that run the examples of the MobilityDB manual.

An example of the manual is a statement with its answer after it, in a listing of a
chapter, doc/*.xml of the MobilityDB checkout the catalog is derived from. A statement
that is one SELECT of an expression is translated into the call of the object layer that
its SQL signature in the catalog names, and test/generated/manual.jl holds the call beside
the statement and the answer. A statement that is no such expression, or that calls a
function of PostGIS or of PostgreSQL, is left out, and the head of the file counts those.
No example is listed here by hand.

Its sibling is #main of tools/codegen.py, which writes the other files of the tests and
calls #gen_manual. The methods are those of #ObjectLayer of tools/objectgen.py. The nearest
routine that reads a text of MobilityDB is #docstring of tools/codegen.py.
"""

from __future__ import annotations

import html
import re
from collections import Counter, defaultdict
from pathlib import Path

TOKEN = re.compile(r"""\s*(?:(?P<text>'(?:[^']|'')*')|(?P<number>\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)|(?P<cast>::)
 |(?P<name>[A-Za-z_]\w*)|(?P<mark>[()\[\],;.])|(?P<operator>[-+*/<>=~!@\#%^&|?]+))""", re.X)

# The names PostgreSQL gives a type beside the one the catalog states
ALIASES = {"int": "integer", "int4": "integer", "int8": "bigint", "float8": "float", "double": "float",
           "double precision": "float", "bool": "boolean", "varchar": "text"}
# The types of a number, each converted implicitly to those after it
NUMBERS = ["integer", "bigint", "numeric", "float"]
# The precedence of the operators of SQL; that of any other is 4
LEVELS = {"=": 3, "<": 3, ">": 3, "<=": 3, ">=": 3, "<>": 3, "+": 5, "-": 5, "*": 6, "/": 6}


class Untranslated(Exception):
    """A statement that is no call of the object layer, with the reason."""


def plain_type(name: str) -> str:
    """The name of the catalog for a SQL type. A modifier, as in geometry(Point), plays no
    part in the choice of a function."""
    name = re.sub(r"\(\w+\)", "", name)
    element = name.removesuffix("[]")
    return ALIASES.get(element, element) + name[len(element):]


def quote(text: str) -> str:
    """A text as a literal of Julia."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("\n", "\\n") + '"'


def examples(chapter: str):
    """The statements of each SQL listing, with the lines of the comment after each. Where
    the last statement has no comment after it, the comments of the listing head the
    statements, and none of them is an answer."""
    for block in re.findall(r'<programlisting language="sql"[^>]*>(.*?)</programlisting>', chapter, re.S):
        block = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", "", block)).strip("\n")
        parts: list[tuple[str, list[str]]] = []
        for part in re.finditer(r"^/\*(?P<long>.*?)\*/[^\n]*|^(?P<run>--[^\n]*(?:\n--[^\n]*)*)|^(?P<sql>[^\n]*)",
                                block, re.M | re.S):
            if part.lastgroup == "run":
                parts.append(("answer", [re.sub(r"^-- ?", "", line) for line in part["run"].split("\n")]))
            elif part.lastgroup == "long":
                parts.append(("answer", [" ".join(line.strip() for line in part["long"].strip().split("\n"))]))
            elif parts and parts[-1][0] == "sql":
                parts[-1][1].append(part["sql"])
            else:
                parts.append(("sql", [part["sql"]]))
        if parts and parts[-1][0] == "sql":
            continue
        for statement, answer in zip(parts, parts[1:]):
            if statement[0] == "sql" and answer[0] == "answer":
                # A statement without an answer stands before the one that has it
                yield re.findall(r"(?:'[^']*'|[^';])+", "\n".join(statement[1]).strip())[-1].strip(), answer[1]


class Translator:
    """An expression of SQL read into a call of the object layer. Each routine of the
    reading answers the Julia text of what it reads, and its SQL type."""

    def __init__(self, layer, catalog: dict):
        self.layer = layer
        self.functions: dict[str, list] = defaultdict(list)
        self.operators: dict[str, list] = defaultdict(list)
        self.methods: dict[str, list] = defaultdict(list)
        composed: dict[str, list] = defaultdict(list)
        for method in [m for methods in layer.methods.values() for m in methods] + [m for _, m, _ in layer.second]:
            self.methods[method.function["name"]].append(method)
            if len(method.calls) > 1:
                composed[method.function["name"]].append(method)
        for function in catalog["functions"]:
            for signature in function.get("sqlSignatures") or []:
                self.admit(function, signature, signature.get("sqlName") or function.get("sqlfn") or "",
                           function.get("sqlop"))
        for stated in catalog["compositions"]:
            last = stated.get("call") or stated["operands"][0]["casts"][-1]
            function = {**layer.functions[last], "name": f"composed {last}"}
            self.methods[function["name"]] = composed[last] + self.methods[last]
            self.admit(function, stated, stated["sqlName"], None)
        self.casts = {(c["source"], c["target"]): c for c in catalog["sqlCasts"]}

    def admit(self, function: dict, signature: dict, name: str, symbol: str | None) -> None:
        """File a signature under its name and its operator."""
        signature = {**signature, "args": [plain_type(a) for a in signature["args"]]}
        self.functions[name.lower()].append((function, signature))
        operator = signature.get("operator")
        stated = signature.get("argDefaults") or []
        count = len(signature["args"])
        if operator:
            self.operators[operator["symbol"] if isinstance(operator, dict) else operator].append((function, signature))
        elif symbol and count >= 2 and count in (2, len(stated)) and None not in stated[2:count]:
            self.operators[symbol].append((function, signature))

    # Reading

    def translate(self, statement: str) -> str:
        """The call of a statement that is one SELECT of an expression."""
        statement = re.sub(r"/\*.*?\*/|--[^\n]*", " ", statement, flags=re.S).strip()
        self.tokens, self.at, place = [], 0, 0
        while place < len(statement):
            token = TOKEN.match(statement, place)
            if not token:
                raise Untranslated("a token of its own")
            self.tokens.append((token.lastgroup, token[token.lastgroup]))
            place = token.end()
        if self.next()[1].upper() != "SELECT":
            raise Untranslated("no SELECT")
        value, sql_type = self.expression(0)
        if self.at < len(self.tokens):
            raise Untranslated("a clause after the expression")
        if sql_type == "unknown":
            raise Untranslated("a text alone")
        return value

    def peek(self, ahead: int = 0) -> tuple[str, str]:
        place = self.at + ahead
        return self.tokens[place] if place < len(self.tokens) else ("end", "")

    def next(self) -> tuple[str, str]:
        token = self.peek()
        self.at += 1
        return token

    def expression(self, level: int) -> tuple[str, str]:
        """An expression of the operators above a level of precedence."""
        if self.peek() == ("operator", "-"):
            self.next()
            value, sql_type = self.expression(7)
            if sql_type not in NUMBERS:
                raise Untranslated("the minus of a value")
            left = (f"-{value}", sql_type)
        else:
            left = self.atom()
        while True:
            kind, text = self.peek()
            if kind == "cast":
                self.next()
                left = self.cast(left, self.type_name())
            elif kind == "operator" and LEVELS.get(text, 4) > level:
                self.next()
                right = self.expression(LEVELS.get(text, 4))
                left = self.resolve(self.operators.get(text, []), [left, right], f"the operator {text}")
            else:
                return left

    def type_name(self) -> str:
        name = self.next()[1].lower()
        if name == "double":
            self.next()
        if (self.peek()[1], self.peek(1)[1]) == ("[", "]"):
            self.at += 2
            name += "[]"
        return plain_type(name)

    def items(self, close: str) -> list[tuple[str, str]]:
        """The expressions up to a closing mark."""
        found = []
        while self.peek()[1] != close:
            if self.peek(1)[1].startswith((":", "=")) and self.peek(1)[1] != "::" and self.peek()[0] == "name":
                raise Untranslated("an argument by name")
            found.append(self.expression(0))
            if self.peek()[1] not in (",", close):
                raise Untranslated("a clause in the arguments")
            if self.peek()[1] == ",":
                self.next()
        self.next()
        return found

    def atom(self) -> tuple[str, str]:
        kind, text = self.next()
        if kind == "text":
            return text[1:-1].replace("''", "'"), "unknown"
        if kind == "number":
            return text, "numeric" if not text.isdigit() else "integer" if int(text) < 2**31 else "bigint"
        if text == "(":
            held = self.items(")")
            if len(held) != 1:
                raise Untranslated("a row")
            return held[0]
        if kind != "name":
            raise Untranslated("a token of its own")
        upper = text.upper()
        if upper in ("TRUE", "FALSE"):
            return text.lower(), "boolean"
        if upper == "NULL":
            return "nothing", "null"
        if upper == "ARRAY" and self.peek()[1] == "[":
            self.next()
            return self.array(self.items("]"))
        if self.peek()[0] == "text":
            sql_type = plain_type(text.lower())
            return self.literal(self.next()[1][1:-1].replace("''", "'"), sql_type), sql_type
        if self.peek()[1] != "(" or upper in ("SELECT", "CASE", "EXISTS", "NOT", "ROW"):
            raise Untranslated("a name or a clause")
        self.next()
        arguments = self.items(")")
        if not self.functions.get(text.lower()):
            raise Untranslated("a function of PostGIS or PostgreSQL")
        return self.resolve(self.functions[text.lower()], arguments, text)

    def array(self, items: list[tuple[str, str]]) -> tuple[str, str]:
        types = {sql_type for _, sql_type in items} - {"unknown"}
        if len(types) > 1 and types <= set(NUMBERS):
            types = {max(types, key=NUMBERS.index)}
        if len(types) > 1 or not items:
            raise Untranslated("an array of several types")
        element = types.pop() if types else "text"
        return f"[{', '.join(self.convert(item, element) for item in items)}]", f"{element}[]"

    # Values

    def literal(self, text: str, sql_type: str) -> str:
        """A literal of a SQL type: #from_text of its class."""
        if sql_type == "text":
            return quote(text)
        if sql_type == "boolean":
            return "true" if text[:1].lower() in ("t", "y", "1") else "false"
        if sql_type in NUMBERS:
            return text
        if sql_type == "bytea" and text.startswith("\\x"):
            return f'hex2bytes("{text[2:]}")'
        held = {"timestamptz": "TimestampTz", "date": "MEOS.Date", "interval": "Interval"}.get(
            sql_type, self.layer.sql_class.get(sql_type))
        if not held or held == "Text":
            raise Untranslated("a literal of a type of PostgreSQL")
        return f"from_text({held}, {quote(text)})"

    def convert(self, value: tuple[str, str], sql_type: str) -> str:
        """A value as an argument of a SQL type."""
        text, held = value
        if held == "unknown":
            return self.literal(text, sql_type)
        if held in (sql_type, "null") or {held.removesuffix("[]"), sql_type.removesuffix("[]")} <= set(NUMBERS):
            return text
        return self.cast(value, sql_type)[0]

    def cast(self, value: tuple[str, str], sql_type: str) -> tuple[str, str]:
        text, held = value
        if held in ("unknown", sql_type, "null"):
            return self.convert(value, sql_type), sql_type
        if {held, sql_type} <= set(NUMBERS):
            whole = held in NUMBERS[2:] and sql_type in NUMBERS[:2]
            return f"round(Int, {text})" if whole else text, sql_type
        methods = self.methods.get((self.casts.get((held, sql_type)) or {}).get("function"))
        if not methods:
            raise Untranslated("a cast of PostGIS or PostgreSQL")
        return self.call(methods[0], [text]), sql_type

    # Calls

    @staticmethod
    def call(method, arguments: list[str]) -> str:
        name = f"MEOS.{method.name}" if re.match(r"\w+$", method.name) else f"({method.name.strip('()')})"
        return f"{name}({', '.join([*([method.static] if method.static else []), *arguments])})"

    def score(self, held: str, wanted: str) -> float | None:
        """How near an argument is to the type of a signature, None where it is refused."""
        if held == wanted:
            return 3
        if held in ("unknown", "null"):
            return 0.5 if wanted.endswith("[]") else 1
        one, other = held.removesuffix("[]"), wanted.removesuffix("[]")
        if one in NUMBERS and other in NUMBERS and held[len(one):] == wanted[len(other):] \
                and NUMBERS.index(one) <= NUMBERS.index(other):
            return 2 - 0.1 * NUMBERS.index(other)
        cast = self.casts.get((held, wanted))
        return 1.5 if cast and cast["context"] == "implicit" else None

    def takes(self, method, types: list[str]) -> bool:
        """Whether the classes of a method admit those of a signature."""
        for (_, kind, _), sql_type in zip(method.arguments, types):
            held = self.layer.sql_class.get(sql_type)
            own = [name for name in re.findall(r"\w+", kind) if name in self.layer.parent]
            if held and own and not any(held in self.layer.below(name) for name in own):
                return False
        return True

    def resolve(self, candidates: list, arguments: list[tuple[str, str]], name: str) -> tuple[str, str]:
        """The call of the signature nearest to the arguments."""
        known = {sql_type for _, sql_type in arguments} - {"unknown", "null"}
        ranked = []
        for function, signature in candidates:
            types = signature["args"]
            scores = [self.score(held, wanted) for (_, held), wanted in zip(arguments, types)]
            if len(types) < len(arguments) or None in scores:
                continue
            same = sum(held == "unknown" and wanted in known for (_, held), wanted in zip(arguments, types))
            ranked.append((sum(scores) + 0.3 * same - 0.01 * (len(types) - len(arguments)), function, signature))
        if not ranked:
            return self.variadic(candidates, arguments, name)
        nearest = max(score for score, _, _ in ranked)
        for score, function, signature in ranked:
            if score > nearest - 1e-9:
                given = [self.convert(*pair) for pair in zip(arguments, signature["args"])]
                for method in self.methods.get(function["name"], []):
                    passed = self.passed(method, function, signature, given)
                    if passed is not None:
                        return self.call(method, passed), plain_type(signature["ret"])
        raise Untranslated("a function that is no method")

    def answers(self, method, function: dict, answered: str | None) -> bool:
        """Whether a method called on a class is the one for the class a signature answers:
        that class or one below it, else one above it, else any the function has."""
        def near(static: str | None) -> int:
            if static in self.layer.below(answered):
                return 2
            return int(static in self.layer.parent and answered in self.layer.below(static))

        if not method.static or method.static in ("Any", "TInstant", "TSequence", "TSequenceSet") or not answered:
            return True
        return near(method.static) == max(near(m.static) for m in self.methods[function["name"]])

    def variadic(self, candidates: list, arguments: list[tuple[str, str]], name: str) -> tuple[str, str]:
        """The call of a function that takes its last arguments as one array."""
        for first in range(len(arguments)):
            types = {sql_type for _, sql_type in arguments[first:]}
            if len(types) == 1 and not types & {"unknown", "null"} and not arguments[first][1].endswith("[]"):
                packed = [*arguments[:first], self.array(arguments[first:])]
                if any(len(s["args"]) == len(packed) and s["args"][-1] == packed[-1][1] for _, s in candidates):
                    return self.resolve(candidates, packed, name)
        raise Untranslated("no signature of the types, as a function of PostGIS or PostgreSQL has")

    def passed(self, method, function: dict, signature: dict, given: list[str]) -> list[str] | None:
        """The arguments of a method for those of a signature: in the order of C, with the
        values the signature binds, those it states for an argument that is given or left to
        NULL, and the defaults before the last of them. None where the method takes other
        arguments."""
        shape = function.get("shape") or {}
        kinds = {n.removeprefix('var"').rstrip('"'): (kind, default) for n, kind, default in method.arguments}
        bound = {**(shape.get("boundArgs") or {}), **(signature.get("boundArgs") or {})}
        order = signature.get("sqlArgParams") or shape.get("sqlArgParams")
        if not order or len(order) != len(signature["args"]):
            order = [n for n in kinds if n not in bound]
        if len(given) > len(order) or not set(order[:len(given)]) <= set(kinds) \
                or not self.takes(method, [t for _, t in sorted(
                    (list(kinds).index(n), t) for n, t in zip(order[:len(given)], signature["args"]))]):
            return None
        if not self.answers(method, function, self.layer.sql_class.get(signature["ret"])):
            return None
        values = dict(zip(order, given))
        for name, value in bound.items():
            if name in kinds:
                stated = self.layer.bound(str(value), kinds[name][0])
                if stated != kinds[name][1]:
                    values[name] = stated
        for stated, present in (("nullDefaultBinds", False), ("presentBinds", True)):
            for at, binds in (signature.get(stated) or {}).items():
                if (int(at) < len(given) and given[int(at)] != "nothing") == present:
                    values |= {n: self.layer.bound(v, kinds[n][0]) for n, v in binds.items() if n in kinds}
        # What the method states no default for comes from the signature
        for name, sql_type, default in zip(order, signature["args"], signature.get("argDefaults") or []):
            if name in kinds and name not in values and kinds[name][1] is None and default is not None:
                values[name] = self.layer.literal(default, sql_type, kinds[name][0])
        last = max((i for i, n in enumerate(kinds) if n in values), default=-1)
        passed = [values.get(n, default) if i <= last else default for i, (n, (_, default)) in enumerate(kinds.items())]
        return None if None in passed else passed[:last + 1]


def gen_manual(layer, catalog: dict, sources: Path) -> str:
    """The rows of the examples: the chapter, the statement, the answers it may have, and
    the call. The lines after an answer may be a remark, so each answer but the longest
    leaves one line more out."""
    translator = Translator(layer, catalog)
    rows, left = [], Counter()
    chapters = sorted((sources / "doc").glob("*.xml"))
    if not chapters:
        raise SystemExit(f"manualgen: {sources} holds no manual")
    for chapter in chapters:
        for statement, lines in examples(chapter.read_text(encoding="utf-8")):
            try:
                call = translator.translate(statement)
            except Untranslated as reason:
                left[str(reason)] += 1
                continue
            answers = ", ".join(quote("\n".join(lines[:n])) for n in range(len(lines), 0, -1))
            rows.append(f"    ({quote(chapter.stem)}, {quote(statement)}, [{answers}],\n     :({call})),\n")
    counts = "".join(f"# {count} {reason}\n" for reason, count in left.most_common())
    return (f"# {len(rows)} examples of the manual are calls of the object layer. Left out are those that state\n"
            f"{counts}const EXAMPLES = [\n{''.join(rows)}]\n")
