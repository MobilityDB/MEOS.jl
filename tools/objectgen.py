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

"""Write the object layer of MEOS.jl from the object model of the catalog.

#codegen.main calls #ObjectLayer.files after the C layer, whose functions the methods
of the object layer call. The catalog states the classes, the methods and operators of
each, their names, the types they take and the default of an argument, and nothing is
chosen here beyond the spelling of Julia.

A method is a Julia function over the types of its arguments. An operator is written in
the order of its operands in SQL, `adjacent(1, span)` beside `adjacent(span, 1)`, since
Julia chooses a method from every argument, so no name is given to the operand on the
right. A method without a value of its class takes the class first, `from_text(TInt, text)`.

Its sibling is tools/objectgen.py of MEOS.NET, in whose terms it reads the model:
#_instantiate, #class_for_ctype, #class_for_value, #row_signatures, #portable_methods
and #aggregate_methods. The snake case is #snake of tools/oo_codegen/classgen.py of
PyMEOS. In this repository the nearest routine is #gen_function of tools/codegen.py.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from codegen import Types, bare, docstring, identifier, is_bound, read_answer, read_arguments

SUFFIX = {"TInstant": "Inst", "TSequence": "Seq", "TSequenceSet": "SeqSet"}

# The formats of `typeEncodings` as the portable readers and writers spell them
# (#FORMAT_SPELLING of MEOS.NET)
FORMATS = {"text": "text", "ewkt": "ewkt", "wkb": "binary", "hexwkb": "hexwkb",
           "ewkb": "ewkb", "hexewkb": "hexewkb", "mfjson": "mfjson"}

# The names the object model gives a reader or a writer of a type, which the object
# layer calls by the format instead (#role_named of MEOS.NET)
ROLES = ("in", "out", "hexIn", "hexOut")

# The operators of SQL that Julia has, in its spelling
OPERATORS = {"+": "+", "-": "-", "*": "*", "/": "/", "=": "(==)", "<": "isless",
             "<=": "(<=)", ">": "(>)", ">=": "(>=)"}

# The operators a comparison of two values of one class answers, whose SQL operators may be those
# of PostgreSQL, which no SQL signature of MobilityDB names
COMPARISONS = {"eq": "=", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}

# The C types whose values are classes of src/times.jl
TIMES = {"TimestampTz": "TimestampTz", "DateADT": "Date", "Interval": "Interval"}

# The Julia type of an argument of a SQL type that is no class
SCALARS = {"boolean": "Bool", "integer": "Integer", "bigint": "Integer", "float": "Real",
           "double precision": "Real", "text": "AbstractString", "timestamptz": "TimestampTz",
           "date": "Date", "interval": "Interval"}

INTEGERS = {"int", "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t",
            "uint64_t", "size_t", "Oid"}


def snake(name: str) -> str:
    """The snake case of a name of the object model (#snake of PyMEOS)."""
    words = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z0-9]+|[A-Z]+[0-9]*", name)
    for i in range(len(words) - 1, 0, -1):
        if words[i - 1] == "Hex" and words[i].isupper():
            words[i - 1:i + 1] = [words[i - 1] + words[i]]
    return "_".join(word.lower() for word in words) if words else name.lower()


# What the letter before the name of a comparison or a relationship says
PREFIXES = {"ever": "`e_`: whether it holds at some time.", "always": "`a_`: whether it holds at every time.",
            "temporal": "`t_`: the answer at each time, a temporal Boolean."}


# The file of the functions of the module, which no class has
MODULE = "Module"


class Method:
    """One method: its name, the type and the default of each argument, and its body."""

    def __init__(self, name: str, function: dict, arguments: list[tuple[str, str, str | None]],
                 body: str, static: str | None = None):
        self.name = name
        self.function = function
        self.arguments = arguments
        self.body = body
        self.static = static
        self.prefix = ""
        self.sql = sorted({s.get("sqlName") or function.get("sqlfn")
                           for s in function.get("sqlSignatures") or []} - {None})
        self.calls = [function["name"]]

    def signatures(self) -> list[tuple[str, ...]]:
        """The types of the calls the method takes, one per number of arguments."""
        types = [kind for _, kind, _ in self.arguments]
        needed = sum(default is None for _, _, default in self.arguments)
        lead = (f"Type{{{self.static}}}",) if self.static else ()
        return [(*lead, *types[:n]) for n in range(needed, len(types) + 1)]

    def text(self) -> str:
        spelled = ([f"::Type{{{self.static}}}"] if self.static else []) + [
            f"{name}::{kind}" + (f"={default}" if default is not None else "")
            for name, kind, default in self.arguments]
        named = ([self.static] if self.static else []) + [name for name, _, _ in self.arguments]
        stated = "; ".join([*(["SQL: " + ", ".join(f"`{n}`" for n in self.sql)] if self.sql else []),
                            "C: " + ", ".join(f"`{n}`" for n in self.calls)])
        return (docstring(f"    {self.name}({', '.join(named)})", self.function.get("doc", ""), self.prefix, stated)
                + f"{self.name}({', '.join(spelled)}) =\n    {self.body}\n")


class ObjectLayer:
    """The classes of the object model and their methods, in Julia."""

    def __init__(self, catalog: dict, types: Types):
        self.catalog = catalog
        self.types = types
        self.model = catalog["objectModel"]
        self.classes = self.model["classes"]
        self.functions = {f["name"]: f for f in catalog["functions"] if is_bound(f)}
        self.macros = {m["name"]: str(m["value"]).lower() for m in catalog["macros"]}
        self.enums = {e["name"]: e["text"] for e in catalog["enums"] if e.get("text")}
        self.gaps: list[tuple[str, str, str]] = []
        self.methods: dict[str, list[Method]] = defaultdict(list)
        self.taken: dict[tuple, Method] = {}
        self._read_classes()
        self._read_formats()

    def _read_classes(self) -> None:
        """The parent, the MEOS type and the C type of each class (#_build of MEOS.NET)."""
        self.parent: dict[str, str | None] = {}
        self.meostype: dict[str, str] = {}
        self.concrete: dict[str, tuple[str, str]] = {}
        for name, node in self.model["lattice"].items():
            self.parent[name] = node["parent"]
            if node["kind"] == "leaf":
                self.meostype[name] = node["temptypes"][0]
                for subtype, suffix in SUFFIX.items():
                    self.concrete[name + suffix] = (name, subtype)
        for family in self.model["companions"].values():
            if isinstance(family, dict):
                for name, node in family["nodes"].items():
                    self.parent[name] = node["parent"]
                    if node.get("temptype"):
                        self.meostype[name] = node["temptype"]
        for name, (leaf, _) in self.concrete.items():
            self.parent[name] = leaf
        self.children = defaultdict(list)
        for name, parent in self.parent.items():
            self.children[parent].append(name)
        self.ctype = {name: spec["cType"] for name, spec in self.classes.items() if spec.get("cType")}
        # A class held by value is named by a typedef, and the others by a struct, of
        # which a value takes the class nearest the root (#wrap_root of MEOS.NET)
        self.value_of = {spec["cType"]: name for name, spec in self.classes.items() if spec.get("byValue")}
        self.canonical_of = {slot["typedef"]: slot["canonical"] for f in self.functions.values()
                             for slot in [f["returnType"], *f["params"]]
                             if slot.get("typedef") in self.value_of and "*" not in slot["canonical"]}
        self.root_of: dict[str, str] = {}
        for name, c_type in self.ctype.items():
            if c_type not in self.value_of:
                best = self.root_of.get(c_type)
                if best is None or self.depth(name) < self.depth(best):
                    self.root_of[c_type] = name
        self.sql_class = {t[2:].lower(): name for name, t in self.meostype.items()}

    def _read_formats(self) -> None:
        """The defaults of the arguments of the readers and writers of a format, which the
        encodings state, and the digits of a text, which #to_string of MEOS.NET takes from
        OUT_DEFAULT_DECIMAL_DIGITS."""
        self.format_defaults: dict[str, dict[str, str]] = defaultdict(dict)
        for encoding in self.catalog["typeEncodings"].values():
            for by_type, by_class, aux in (("writers", "encoders", "encoderAux"),
                                           ("readers", "decoders", "decoderAux")):
                for form, function in (encoding.get(by_class) or {}).items():
                    for argument in (encoding.get(aux) or {}).get(form, []):
                        if "default" in argument:
                            value = argument["default"]
                            self.format_defaults[function][argument["name"]] = (
                                "nothing" if value is None else str(value))
                for functions in (encoding.get(by_type) or {}).values():
                    for function in functions.values():
                        self.format_defaults[function].setdefault("maxdd", self.macros["OUT_DEFAULT_DECIMAL_DIGITS"])

    def depth(self, name: str | None) -> int:
        return 0 if self.parent.get(name) is None else 1 + self.depth(self.parent[name])

    def below(self, name: str) -> set[str]:
        """The class and the classes under it."""
        return {name}.union(*(self.below(child) for child in self.children[name]))

    def is_leaf(self, name: str) -> bool:
        return not self.children[name]

    def spelled(self, name: str) -> str:
        """The Julia type of a class. A text is a string of Julia, as it is one of
        Python in PyMEOS."""
        return "AbstractString" if name == "Text" else name

    # ---- The types of the arguments

    def struct_class(self, c_type: str) -> str | None:
        """The class of the values a C type points to (#class_for_ctype)."""
        name = bare(c_type.replace("*", " "))
        return TIMES.get(name) or (self.spelled(self.root_of[name]) if name in self.root_of else None)

    def kind(self, slot: dict, name: str) -> str:
        """The Julia type of an argument."""
        canonical = slot["canonical"]
        base = bare(canonical.replace("*", " "))
        if "*" not in canonical:
            if slot.get("typedef") in self.value_of:
                return self.value_of[slot["typedef"]]
            if base in TIMES:
                return TIMES[base]
            if base == "bool":
                return "Bool"
            if base in ("double", "float"):
                return "Real"
            if base in INTEGERS:
                return "Integer"
            if base in self.enums:
                return f"Union{{AbstractString, LibMEOS.{base}}}"
            return f"LibMEOS.{self.types.julia(canonical, name)}"
        if base == "char":
            return "AbstractString"
        held = self.struct_class(canonical)
        if held:
            return held
        if base in self.types.structs and canonical.count("*") == 1:
            return f"LibMEOS.{base}"
        raise SystemExit(f"objectgen: {name}: no class takes an argument of type {canonical}")

    @staticmethod
    def byte_order(function: dict, name: str) -> bool:
        """Whether an argument is the output variant of a writer that SQL takes as the
        text `endian`, which wkb_variant_from_endian reads (classgen.py of PyMEOS)."""
        return name == "variant" and any("text" in s["args"] for s in function.get("sqlSignatures") or [])

    def spelling(self, function: dict, name: str) -> str:
        """The name of an argument in Julia."""
        return "endian" if self.byte_order(function, name) else identifier(name)

    def argument_types(self, function: dict, owner: str, entry: dict) -> tuple[dict[str, str], str | None]:
        """The type of each argument of the function of the C layer, and the class the
        method is given first where no argument is a value of it."""
        params = {p["name"]: p for p in function["params"]}
        shape = function.get("shape") or {}
        arrays = {a["param"] for a in shape.get("inputArrays", [])}
        blocks, parts = self.blocks(function)
        names = [n for n in self.visible(function) if n not in parts]
        kinds = {n: "AbstractMatrix" if n in blocks else "AbstractVector" if n in arrays
                 else "AbstractString" if self.byte_order(function, n)
                 else self.kind(params[n], function["name"]) for n in names}
        operator = entry.get("role") == "operator"
        receiver = entry.get("receiver")

        def holds(param: str) -> bool:
            slot, c_type = params[param], self.ctype.get(owner)
            if param in arrays:
                return False
            if c_type in self.value_of:
                return slot.get("typedef") == c_type and "*" not in slot["canonical"]
            return "*" in slot["canonical"] and bare(slot["canonical"].replace("*", " ")) == c_type

        if operator:
            at = {"left": 0, "right": 1}.get(receiver)
            if at is None:
                at = next((i for i, n in enumerate(names) if holds(n)), None)
            if at is not None and len(names) == 2 and not holds(names[at]) and holds(names[1 - at]):
                # One function of C answers both orders of SQL
                at = 1 - at
                entry["reversed"] = True
            if at is None or not holds(names[at]):
                raise SystemExit(f"objectgen: {function['name']} takes no {owner}")
            kinds[names[at]] = self.spelled(owner)
            if entry.get("otherClass") and len(names) > 1 - at:
                kinds[names[1 - at]] = self.spelled(entry["otherClass"])
            static = None
        elif entry.get("scope") == "module":
            at = static = None
            for n, types in self.stated_types(function, owner, snake(entry["ooName"]), kinds).items():
                if len(types) == 1 and n not in arrays:
                    kinds[n] = self.spelled(self.sql_class[next(iter(types))])
        else:
            # A C type is the one of many classes, so the SQL types tell which argument is
            # the value of the class: a constructor of it takes values of other ones
            stated = self.stated_types(function, owner, snake(entry["ooName"]), kinds)
            mine = self.sql_types(owner)
            at = next((i for i, n in enumerate(names)
                       if holds(n) and (not mine or not stated.get(n) or mine & stated[n])), None)
            if at is not None and (at == 0 or stated.get(names[0])):
                kinds[names[at]] = self.spelled(owner)
                static = None
            else:
                at, static = None, "String" if owner == "Text" else owner
            for n in names[:at]:
                if len(stated.get(n, ())) == 1:
                    kinds[n] = self.spelled(self.sql_class[next(iter(stated[n]))])
        own = None if at is None else names[at]
        for n in names:
            if n in shape.get("nullable", []) and n != own:
                kinds[n] = f"Union{{{kinds[n]}, Nothing}}"
        return kinds, static

    def blocks(self, function: dict) -> tuple[dict[str, str], dict[str, str]]:
        """The arguments that are a block of rows, each a matrix whose element `nothing`
        is a NULL, and the arguments that state its parts, with the expression of each
        (#blocks_of)."""
        blocks: dict[str, str] = {}
        parts: dict[str, str] = {}
        params = {p["name"]: p for p in function["params"]}
        for signature in function.get("sqlSignatures") or []:
            for lay in (signature.get("inputShape") or {}).values():
                if lay.get("rows") and lay.get("columns"):
                    name = lay["values"]
                    null = lay.get("nullElement") or ("false" if "bool" in params[name]["canonical"] else "0")
                    blocks[name] = f"by_rows({identifier(name)}, {null})"
                    parts[lay["rows"]] = f"side({identifier(name)}, 1)"
                    parts[lay["columns"]] = f"side({identifier(name)}, 2)"
                    if lay.get("nulls"):
                        parts[lay["nulls"]] = f"null_elements({identifier(name)})"
        return blocks, parts

    def given(self, function: dict) -> str:
        """The arguments of the call of the C layer."""
        blocks, parts = self.blocks(function)
        params = {p["name"]: p["canonical"] for p in function["params"]}
        arrays = {a["param"]: bare(a["element"]["canonical"])
                  for a in (function.get("shape") or {}).get("inputArrays", [])}
        out = []
        for n in self.visible(function):
            fields = self.types.structs.get(arrays.get(n), {}).get("fields", [])
            if arrays.get(n) not in self.root_of and any("*" in f["canonical"] for f in fields):
                out.append(f"laid_out(LibMEOS.{arrays[n]}, {identifier(n)})")
                continue
            plain = "*" in params[n] and n not in blocks and n not in parts and bare(
                params[n].replace("*", " ")) in self.types.structs and not self.struct_class(params[n])
            if bare(params[n].replace("*", " ")) == "text":
                out.append(f"texts({identifier(n)})")
                continue
            if self.byte_order(function, n):
                out.append("LibMEOS.wkb_variant_from_endian(endian)")
                continue
            out.append(blocks.get(n) or parts.get(n)
                       or (f"Ref({identifier(n)})" if plain and n not in arrays else identifier(n)))
        return ", ".join(out)

    def visible(self, function: dict) -> list[str]:
        """The C names of the arguments the function of the C layer takes."""
        arguments, _, _ = read_arguments(function, self.types)
        return [p["name"] for p in function["params"] if identifier(p["name"]) in arguments]

    # ---- The defaults

    def signatures_of(self, function: dict, owner: str, name: str) -> list[dict]:
        """The SQL signatures a method of the class answers: those of its name, where
        one has it, and of these the ones over its type (#row_signatures)."""
        stated = function.get("sqlSignatures") or []
        spelled = [(s, {snake(s.get("sqlName") or function.get("sqlfn") or ""), snake(s.get("altSqlName") or "")})
                   for s in stated]
        kept = ([s for s, names in spelled if name in names]
                or [s for s, names in spelled if any(n.endswith("_" + name) for n in names)] or stated)
        mine = self.sql_types(owner)
        over = [s for s in kept if mine & {*s["args"], s["ret"]}]
        return over or kept

    def sql_types(self, owner: str) -> set[str]:
        """The SQL types of the values of a class and of the ones under it (#below)."""
        return {self.meostype[c][2:].lower() for c in self.below(self.concrete.get(owner, (owner,))[0])
                if c in self.meostype}

    def stated_types(self, function: dict, owner: str, name: str, kinds: dict[str, str]) -> dict[str, set[str]]:
        """The SQL types of each argument, where every signature (#signatures_of) states a
        type of a class."""
        shape = function.get("shape") or {}
        out: dict[str, set[str]] = defaultdict(set)
        for signature in self.signatures_of(function, owner, name):
            bound = {**(shape.get("boundArgs") or {}), **(signature.get("boundArgs") or {})}
            order = signature.get("sqlArgParams") or shape.get("sqlArgParams") or [n for n in kinds if n not in bound]
            if len(order) != len(signature["args"]):
                return {}
            for n, sql_type in zip(order, signature["args"]):
                out[n].add(sql_type)
        # SQL writes an enum as text, where the method takes its value as well (#kind)
        enums = {p["name"] for p in function["params"] if p["canonical"] in self.enums}
        return {n: types for n, types in out.items() if types <= set(self.sql_class) and n not in enums}

    def literal(self, text: str, sql_type: str, kind: str) -> str | None:
        """The default a SQL signature states for an argument, in Julia."""
        if text.upper() in ("TRUE", "FALSE"):
            return text.lower()
        if text.upper() == "NULL":
            return "nothing" if "Nothing" in kind else None
        quoted = re.fullmatch(r"'(.*)'", text)
        if quoted:
            value = '"' + quoted[1].replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") + '"'
            if "AbstractString" in kind:
                return value
            if kind in ("Integer", "Real", "Bool"):
                return None
            held = {"timestamptz": "TimestampTz", "date": "Date", "interval": "Interval"}.get(
                sql_type, self.sql_class.get(sql_type))
            return f"from_text({held}, {value})" if held else None
        return text if re.fullmatch(r"-?\d+(\.\d+)?", text) else None

    def bound(self, text: str, kind: str) -> str | None:
        """The value a SQL signature binds an argument to, in Julia."""
        if text == "NULL":
            return "nothing" if "Nothing" in kind else None
        if text in ("true", "false") or re.fullmatch(r"-?\d+(\.\d+)?", text):
            return text
        return self.macros.get(text, f"LibMEOS.{text}")

    def defaults(self, function: dict, owner: str, name: str, kinds: dict[str, str]) -> dict[str, str]:
        """The default of each argument at the end of the method, where every SQL
        signature it answers states the same one."""
        shape = function.get("shape") or {}
        always = shape.get("boundArgs") or {}
        found: dict[str, set] = {n: set() for n in kinds}
        for signature in self.signatures_of(function, owner, name) or [{"args": []}]:
            bound = {**always, **(signature.get("boundArgs") or {})}
            order = signature.get("sqlArgParams") or shape.get("sqlArgParams") or [n for n in kinds if n not in bound]
            stated = signature.get("argDefaults") or []
            given = {}
            if len(order) == len(signature["args"]):
                given = {n: (d, a) for n, a, d in zip(order, signature["args"], stated) if d is not None}
            for n, kind in kinds.items():
                value = None
                if n in bound:
                    value = self.bound(str(bound[n]), kind)
                elif n in given:
                    value = self.literal(*given[n], kind)
                found[n].add(value)
        out: dict[str, str] = {}
        for n in reversed(kinds):
            value = next(iter(found[n])) if len(found[n]) == 1 else None
            if self.byte_order(function, n):
                value = '""'
            if value is None and n in self.format_defaults.get(function["name"], {}):
                value = self.format_defaults[function["name"]][n]
            if value is None:
                break
            out[n] = value
        return out

    def typed(self, sql_type: str, kind: str) -> str:
        """The kind of an argument for one SQL type: its class, or a vector of its class
        for an array (#shorter)."""
        held = self.sql_class.get(sql_type.removesuffix("[]"))
        if not held:
            return kind
        return f"AbstractVector{{<:{held}}}" if sql_type.endswith("[]") else held

    def shorter(self, owner: str, method: Method, typed_as: str, kinds: dict[str, str]) -> None:
        """The calls of the SQL signatures that state fewer arguments than the method takes
        (#signatures_of): each is the method, with the value the signature binds or
        defaults for the others. Where that value depends on the types, so does the call."""
        function = method.function
        shape = function.get("shape") or {}
        forms: dict[tuple, list[tuple[tuple, dict]]] = defaultdict(list)
        for signature in self.signatures_of(function, typed_as, method.name):
            bound = {**(shape.get("boundArgs") or {}), **(signature.get("boundArgs") or {})}
            order = signature.get("sqlArgParams") or shape.get("sqlArgParams") or [n for n in kinds if n not in bound]
            if len(order) != len(signature["args"]):
                continue
            types = dict(zip(order, signature["args"]))
            values = {n: self.bound(str(bound[n]), kinds[n]) for n in kinds if n in bound}
            needed = len(order)
            for i, default in reversed(list(enumerate(signature.get("argDefaults") or []))):
                if default is None:
                    break
                needed = i
                if order[i] in kinds:
                    values[order[i]] = self.literal(default, types[order[i]], kinds[order[i]])
            for count in range(needed, len(order) + 1):
                shown = tuple(n for n in kinds if n in order[:count])
                rest = tuple(values.get(n) for n in kinds if n not in shown)
                if rest and None not in rest:
                    forms[shown].append((rest, types))
        for shown, stated in sorted(forms.items()):
            one = len({rest for rest, _ in stated}) == 1
            typed: dict[tuple, set] = defaultdict(set)
            for rest, types in stated:
                typed[tuple(kinds[n] if one else self.typed(types[n], kinds[n]) for n in shown)].add(rest)
            for held, rests in typed.items():
                if len(rests) > 1:
                    continue  # Two SQL names, told apart by the value
                value = iter(next(iter(rests)))
                passed = [identifier(n) if n in shown else next(value) for n in kinds]
                call = f"{method.name}({', '.join([*([method.static] if method.static else []), *passed])})"
                short = Method(method.name, function, [(identifier(n), k, None) for n, k in zip(shown, held)],
                               call, method.static)
                if not any((short.name, types) in self.taken for types in short.signatures()):
                    self.taken[short.name, short.signatures()[0]] = short
                    self.methods[owner].append(short)

    # ---- The answer

    def reader(self, slot: dict, kind: str, function: dict, first: bool) -> str:
        """The function that reads a value of the C layer as one of the object layer."""
        canonical = slot["canonical"]
        base = bare(canonical.replace("*", " "))
        if slot.get("typedef") in self.value_of:
            return self.value_of[slot["typedef"]]
        if base in ("TimestampTz", "DateADT"):
            return TIMES[base]
        if base == "text" and "Owned{" in kind:
            return "text_of"
        if base in self.root_of and "Owned{" in kind and self.shared(base):
            return self.root_of[base]
        if "Owned{" in kind or re.search(r"Vector\{(?!UInt8|String)", kind) and self.struct_class(canonical):
            return "wrap"
        returned = {s["ret"] for s in function.get("sqlSignatures") or []}
        if first and canonical == "int" and returned == {"boolean"}:
            return "truth"
        return ""

    def shared(self, c_type: str) -> bool:
        """Whether the struct of a class has another name of C too, as the varlena of a
        text and of a JSON path, so that the slot tells the class (#class_for_value) and
        the struct does not."""
        return self.types.pointee("struct " + c_type, c_type) != c_type

    def body(self, function: dict, owner: str, name: str, call: str, entry: dict,
             columns: list[dict] | None = None) -> str:
        """The call, its answer read, and named where the catalog names its fields."""
        answer = read_answer(function, self.types, {p["name"]: "" for p in function["params"]})
        readers = [self.reader(slot, kind, function, i == 0 and slot is function["returnType"])
                   for i, (_, kind, slot) in enumerate(answer.values)]
        sources = ["return" if slot is function["returnType"] else slot["name"] for _, _, slot in answer.values]
        if re.fullmatch(r"from_(hex|)e?wkb|from_binary", name) and readers == ["wrap"]:
            # One function of C reads the bytes of every class of a family
            readers = [f"value_of({owner})"]
        if any(kind.startswith("Ptr{") for _, kind, _ in answer.values):
            raise Kept(f"{function['name']} answers a value whose release the catalog does not state")
        read = call
        if any(readers):
            reading = [r or "identity" for r in readers]
            read = (f"answered({reading[0]}, {call})" if len(reading) == 1
                    else f"answered(({', '.join(reading)}), {call})")
        nulls = {(s.get("arrayShape") or {}).get("nullElement") for s in self.signatures_of(function, owner, name)}
        if len(nulls) == 1 and None not in nulls and len(readers) == 1 and not any(readers):
            read = f"numbers({read}, {nulls.pop()})"
        laid = [s.get("arrayShape") or {} for s in self.signatures_of(function, owner, name)]
        if laid and all(lay.get("rowLength") and lay.get("nulls") and lay == laid[0] for lay in laid):
            length = laid[0]["rowLength"]
            arguments = ", ".join(identifier(n) for n in length["args"])
            read = f"block({read}, LibMEOS.{length['call']}({arguments}))"
        if columns is None:
            columns = next((s["columns"] for s in self.signatures_of(function, owner, name) if s.get("columns")), None)
        if columns:
            return self.rows(function, call, columns, answer, sources, readers)
        if entry.get("record"):
            named = {f.get("param", "return"): f["name"] for f in entry["record"]["fields"]}
            return f"record({self.fields([named[s] for s in sources])}, {read})"
        return read

    def rows(self, function: dict, call: str, columns: list[dict], answer, sources: list[str],
             readers: list[str]) -> str:
        """The rows a function answers, each with the columns its SQL signature states: the
        number of the row, a value, a field of it or an element of a group (#row_column)."""
        item = {source: f"item{i}" if len(sources) > 1 else "item" for i, source in enumerate(sources, 1)}
        out = []
        for column in columns:
            if column["from"] == "ordinal":
                out.append(f"{snake(column['name'])} = i")
                continue
            at = sources.index(column["from"])
            value = item[column["from"]]
            if "field" in column:
                value += f".{identifier(column['field'])}"
                struct = self.types.structs[bare(answer.values[at][2]["canonical"].replace("*", " "))]
                held = next(f["canonical"] for f in struct["fields"] if f["name"] == column["field"])
                if bare(held.replace("*", " ")) == "char":
                    value = f"unsafe_string({value})"
                elif "*" in held:
                    # The array releases the values its elements point to, so a row has a copy
                    value = f"wrap(LibMEOS.{self.copier(held)}({value}))"
            elif "element" in column:
                value += f"[{column['element'] + 1}]"
                value += f" + {column['offset']}" if column.get("offset") else ""
            elif "restored" in column:
                value = column["restored"].format(value)
            elif readers[at]:
                value = f"answered({readers[at]}, {value})"
            out.append(f"{snake(column['name'])} = {value}")
        # An array of plain numbers whose elements are the columns is one row, and one of
        # groups has a row in each
        kind = answer.values[0][1]
        one = all("element" in c for c in columns) and "Tuple{" not in kind
        several = not one and ("Vector{" in kind or "OwnedArray{" in kind)
        arguments = ", ".join(["i", *item.values()])
        return (f"{'rows' if several else 'row'}({call}) do {arguments}\n"
                f"        ({', '.join(out)})\n    end")

    def copier(self, c_type: str) -> str:
        """The function that copies a value of a class."""
        owner = self.root_of[bare(c_type.replace("*", " "))]
        return next(m["function"] for m in self.classes[owner]["methods"] if m["ooName"] == "copy")

    @staticmethod
    def fields(names: list[str]) -> str:
        return "(" + ", ".join(f":{snake(n)}" for n in names) + ("," if len(names) == 1 else "") + ")"

    # ---- The methods

    def entries(self, owner: str) -> list[dict]:
        """The methods and operators of a class, each operator once per pair of classes
        the catalog instantiates it for (#_instantiate)."""
        spec = self.classes.get(owner, {})
        out = [m for m in spec.get("methods") or [] if not m.get("ooExclude") and m["ooName"] not in ROLES]
        for entry in spec.get("operators") or []:
            reason = entry.get("ooExcludeReason", "")
            if entry.get("ooExclude") and not reason.startswith(("commutative", "converse")):
                continue
            name = entry["ooName"]
            if entry.get("receiver") == "right" and re.match(r"r[A-Z]", name):
                name = name[1].lower() + name[2:]
            entry = dict(entry, ooName=name)
            pairs = entry.pop("instantiations", None) or []
            if not pairs:
                out.append(entry)
            for pair in pairs:
                typed = dict(entry, owner=pair["receiverClass"], otherClass=pair["otherClass"])
                out.append(typed)
                if pair.get("ooName") and pair["ooName"] != name:
                    out.append(dict(typed, ooName=pair["ooName"]))
        return out

    def portable(self, owner: str) -> list[dict]:
        """The reader and the writer of every format of the type of a class
        (#portable_methods)."""
        encoding = self.catalog["typeEncodings"].get(self.ctype.get(owner))
        sql_type = self.meostype.get(owner, "")[2:].lower()
        if not encoding or not sql_type or owner in self.concrete:
            return []
        out = []
        for form in encoding["encodings"]:
            for verb, by_type, by_class in (("as", "writers", "encoders"), ("from", "readers", "decoders")):
                function = ((encoding.get(by_type) or {}).get(form, {}).get(sql_type)
                            or (encoding.get(by_class) or {}).get(form))
                if function and form in FORMATS:
                    out.append({"function": function, "ooName": f"{verb}_{FORMATS[form]}", "portable": True})
        return out

    def add(self, owner: str, entry: dict) -> None:
        function = self.functions.get(entry["function"])
        if function is None:
            self.gaps.append((owner, entry["ooName"], f"{entry['function']} is no function of the catalog"))
            return
        name = entry["ooName"] if entry.get("portable") else snake(entry["ooName"])
        if name == "from_text" and not entry.get("portable"):
            entry = dict(entry, portable=True)
        entry = dict(entry)
        typed_as = entry.get("owner", owner)
        kinds, static = self.argument_types(function, typed_as, entry)
        if entry.get("portable") and name.startswith("from_"):
            static = owner
        defaults = self.defaults(function, typed_as, name, kinds)
        call = f"LibMEOS.{function['name']}({self.given(function)})"
        try:
            body = self.body(function, typed_as, name, call, entry)
        except Kept as kept:
            self.gaps.append((owner, name, str(kept)))
            return
        arguments = [(self.spelling(function, n), kind, defaults.get(n)) for n, kind in kinds.items()]
        if entry.get("reversed"):
            arguments.reverse()
        method = Method(name, function, arguments, body, static)
        self.declare(owner, method, entry)
        if not entry.get("reversed") and not entry.get("portable"):
            self.full.append((owner, method, typed_as, kinds))
        if entry.get("role") == "operator" and len(arguments) == 2:
            orders = {tuple(s["sqlArgParams"]) for s in function.get("sqlSignatures") or [] if s.get("sqlArgParams")}
            if not entry.get("reversed") and tuple(reversed(kinds)) in orders and arguments[0][1] != arguments[1][1]:
                self.second.append((owner, Method(name, function, arguments[::-1], body, static), entry))

    def declare(self, owner: str, method: Method, entry: dict) -> None:
        """Keep a method, unless another function answers the same call, which the gap
        list then states (#operator_methods defers the same)."""
        for i in range(2):
            others = {self.taken[key].function["name"] for s in method.signatures()
                      if (key := (method.name, s)) in self.taken}
            if not others:
                break
            if others == {method.function["name"]}:
                return
            if i == 0 and any(default is not None for _, _, default in method.arguments):
                # Without its defaults, the method leaves the shorter call to the other
                method.arguments = [(n, kind, None) for n, kind, _ in method.arguments]
                continue
            if not entry.get("portable"):
                self.gaps.append((owner, method.name, f"{method.function['name']} takes the call of "
                                                      f"{', '.join(sorted(others))}"))
            return
        for signature in method.signatures():
            self.taken[method.name, signature] = method
        self.methods[owner].append(method)
        if entry.get("readableName"):
            self.readable[snake(entry["readableName"])] = method.name

    def compositions(self) -> None:
        """The functions SQL states over the one of another type: the arguments pass through
        casts, or are values the composition states, and the answer may be the argument at
        the time of the answer of the call (#_composition_overload of JMEOS)."""
        for stated in self.catalog.get("compositions") or []:
            try:
                self.composition(stated)
            except Kept as kept:
                self.gaps.append(("compositions", snake(stated["sqlName"]), str(kept)))

    def composition(self, stated: dict) -> None:
        """The method of one composition, in the class of the argument it casts."""
        operands = stated["operands"]
        if "call" not in stated:
            # The answer is the one of the last cast
            *casts, last = operands[0]["casts"]
            operands = [dict(operands[0], casts=casts, param=self.functions[last]["params"][0]["name"])]
        function = self.functions[stated.get("call") or last]
        if any("each" in o for o in operands):
            raise Kept(f"{function['name']} is called once per element of an argument")
        names, kinds = self.composed_arguments(stated["args"], operands)
        given = {o["param"]: self.composed_operand(o, names, function) for o in operands}
        call = f"LibMEOS.{function['name']}({', '.join(given[n] for n in self.visible(function))})"
        entry = self.entry_of.get(function["name"], {})
        cast = next((self.sql_class.get(stated["args"][o["arg"]]) for o in operands if o.get("casts")), None)
        if entry.get("role") == "constructor":
            owner = static = self.sql_class[stated["ret"]]
            name = "make" if stated["sqlName"].lower() == stated["ret"] else snake(stated["sqlName"])
        else:
            owner, static = cast, None
            name = snake(entry["ooName"] if "call" in stated else stated["sqlName"])
        restore, columns = stated.get("restore"), None
        steps = []
        if restore:
            steps = [restore["time"], restore["at"]]
            part = "{}" if stated.get("columns") else "part"
            restored = (f"answered(wrap, LibMEOS.{restore['at']}({names[restore['of']]}, "
                        f"LibMEOS.{restore['time']}({part})))")
        if stated.get("columns"):
            columns = self.composed_columns(stated, function)
            if restore:
                columns = [dict(c, restored=restored) if c["name"] == restore["column"] else c for c in columns]
            body = self.body(function, owner, name, call, {}, columns)
        elif restore:
            body = f"answered(part -> {restored},\n             {call})"
        else:
            body = self.body(function, owner, name, call, {}, [])
        defaults: dict[int, str] = {}
        for i in reversed(range(len(names))):
            text = stated["argDefaults"][i]
            value = self.literal(text, stated["args"][i], kinds[i]) if text is not None else None
            if value is None:
                break
            defaults[i] = value
        arguments = [(names[i], kinds[i], defaults.get(i)) for i in range(len(names))]
        method = Method(name, function, arguments, body, static)
        method.sql = [stated["sqlName"]]
        method.calls = [*dict.fromkeys(c for o in operands for c in o.get("casts", [])), function["name"], *steps]
        self.declare(owner, method, {})

    def composed_arguments(self, sql_types: list[str], operands: list[dict]) -> tuple[list[str], list[str]]:
        """The name and the type of each argument: the name of the parameter of its first
        cast, or of the call where two arguments have the same one."""
        names: dict[bool, list[str]] = {}
        for cast in (True, False):
            named = {}
            for o in operands:
                for k, i in enumerate(o.get("gather", []), 1):
                    named[i] = f"{identifier(o['param'])}{k}"
                if "arg" in o:
                    first = self.functions[o["casts"][0]]["params"][0]["name"] if cast and o.get("casts") else o["param"]
                    named.setdefault(o["arg"], identifier(first))
            names[cast] = [named[i] for i in range(len(sql_types))]
        kinds = [self.spelled(self.sql_class[t]) if t in self.sql_class else SCALARS[t] for t in sql_types]
        return names[len(set(names[True])) == len(sql_types)], kinds

    def composed_operand(self, operand: dict, names: list[str], function: dict) -> str:
        """The expression of one argument of the call of the C layer (#given)."""
        slot = next(p for p in function["params"] if p["name"] == operand["param"])
        if "value" in operand:
            return self.bound(operand["value"], "Nothing")
        if "gather" in operand:
            return f"[{', '.join(names[i] for i in operand['gather'])}]"
        value = names[operand["arg"]]
        for cast in operand.get("casts", []):
            value = f"LibMEOS.{cast}({value})"
        return f"texts({value})" if bare(slot["canonical"].replace("*", " ")) == "text" else value

    @staticmethod
    def composed_columns(stated: dict, function: dict) -> list[dict]:
        """The columns of the rows of a composition, each read where the signature of the
        call (#rows) reads the one of its name, or the one the composition restores."""
        restore = stated.get("restore") or {}
        called = {restore["from"] if c["name"] == restore.get("column") else c["name"]: c["name"]
                  for c in stated["columns"]}
        columns = next(s["columns"] for s in function["sqlSignatures"]
                       if [c["name"] for c in s.get("columns") or []] == list(called))
        return [dict(c, name=called[c["name"]]) for c in columns]

    def aggregates(self) -> None:
        """The aggregates over the values of a class, each a method given the class and
        the values (#aggregate_methods)."""
        leaves = {prefix: name for name, node in self.model["lattice"].items() if node["kind"] == "leaf"
                  for prefix in node.get("prefixes") or []}
        seen: dict[tuple[str, str], tuple] = {}
        for aggregate in self.catalog.get("aggregates") or []:
            transition = self.functions.get((aggregate.get("transition") or {}).get("meos"))
            final = (aggregate.get("final") or {}).get("meos")
            if transition is None or len(transition["params"]) < 2:
                continue
            value = transition["params"][1]
            owner = (leaves.get((aggregate.get("args") or [None])[0])
                     or self.sql_class.get((aggregate.get("args") or [None])[0])
                     or self.struct_class(value["canonical"]))
            name = snake(aggregate.get("altSqlName") or aggregate["sqlName"])
            functions = (transition["name"], final)
            if owner is None or owner == "AbstractString":
                self.gaps.append(("aggregates", name, f"{transition['name']} aggregates values of no class"))
                continue
            if seen.setdefault((owner, name), functions) != functions:
                self.gaps.append((owner, name, f"{transition['name']} takes the call of {seen[owner, name][0]}"))
                continue
            if (name, owner) in self.aggregated:
                continue
            self.aggregated.add((name, owner))
            self.aggregate(owner, name, transition, self.functions[final] if final else None)

    def aggregate(self, owner: str, name: str, transition: dict, final: dict | None) -> None:
        params = {p["name"]: p for p in transition["params"]}
        names = self.visible(transition)[2:]
        nullable = (transition.get("shape") or {}).get("nullable", [])
        arguments = [("values", "AbstractVector", None)]
        for n in names:
            kind = self.kind(params[n], transition["name"])
            arguments.append((identifier(n), f"Union{{{kind}, Nothing}}" if n in nullable else kind, None))
        last = final or transition
        answer = read_answer(last, self.types, {p["name"]: "" for p in last["params"]})
        reading = self.reader(last["returnType"], answer.values[0][1], last, True) or "identity"
        given = "".join(f", {identifier(n)}" for n in names)
        finish = f"LibMEOS.{final['name']}" if final else "identity"
        body = (f"answered({reading}, aggregate({finish}, values) do state, value\n"
                f"        LibMEOS.{transition['name']}(state, value{given})\n    end)")
        method = Method(name, dict(transition, sqlSignatures=[]), arguments, body, owner)
        self.declare(owner, method, {})

    # ---- The files

    def gen_types(self) -> str:
        """One abstract type per class with classes under it, and one struct per other
        class, which holds the value of the C layer."""
        out = []
        held: dict[str, list[str]] = defaultdict(list)
        for name in sorted(self.parent, key=lambda n: (self.depth(n), n)):
            if name == "Text":
                continue
            above = self.parent[name] or ("Any" if name == "Object" else "Object")
            doc = self.node_doc(name)
            if not self.is_leaf(name):
                out.append(docstring(f"    {name}", doc) + f"abstract type {name} <: {above} end\n")
                continue
            if name in self.value_of.values():
                c_type = self.types.julia(self.canonical_of[self.ctype[name]], name)
                out.append(docstring(f"    {name}", doc)
                           + f"struct {name} <: {above}\n    value::{c_type}\nend\n"
                           + f"Base.cconvert(::Type{{{c_type}}}, cell::{name}) = cell.value\n")
                continue
            if name in self.concrete:
                subtype = self.concrete[name][1]
                field = f"Union{{LibMEOS.Owned{{LibMEOS.Temporal}}, LibMEOS.Owned{{LibMEOS.{subtype}}}}}"
                held[subtype].append(name)
            else:
                field = f"LibMEOS.Owned{{LibMEOS.{self.types.pointee('struct ' + self.ctype[name], name)}}}"
            out.append(docstring(f"    {name}", doc) + f"struct {name} <: {above}\n    owned::{field}\nend\n")
        for subtype, names in held.items():
            out.append(docstring(f"    {subtype}", "The temporal values of this subtype, whatever their type.")
                       + f"const {subtype} = Union{{{', '.join(names)}}}\n")
        return "\n".join(out)

    def node_doc(self, name: str) -> str:
        if name in self.concrete:
            leaf, subtype = self.concrete[name]
            return f"A temporal value of the class {leaf} and the subtype {subtype}."
        nodes = [self.model["lattice"], *(f["nodes"] for f in self.model["companions"].values() if isinstance(f, dict))]
        return next((n[name].get("doc", "") for n in nodes if name in n), "")

    def gen_wraps(self) -> str:
        """The class of each value of the C layer, read in its header where several
        classes hold one struct."""
        codes = {v["name"]: v["value"] for e in self.catalog["enums"] if e["name"] == "MeosType" for v in e["values"]}
        subtypes = {v["class"]: v["value"] for v in self.model["axes"]["subtype"]["values"] if v["class"]}
        out = []
        rows = "".join(f"    ({codes[self.meostype[leaf]]}, {subtypes[sub]}) => {name},\n"
                       for name, (leaf, sub) in self.concrete.items())
        out.append("const TEMPORAL = Dict{Tuple{Int, Int}, DataType}(\n" + rows + ")\n")
        for c_type in ("Set", "Span", "SpanSet"):
            rows = "".join(f"    {codes[self.meostype[n]]} => {n},\n" for n in self.parent
                           if self.ctype.get(n) == c_type and self.is_leaf(n))
            out.append(f"const {c_type.upper()} = Dict{{Int, DataType}}(\n{rows})\n")
        single = Counter(c for n, c in self.ctype.items() if n not in self.concrete)
        done = {"Temporal", "TInstant", "TSequence", "TSequenceSet", "Set", "Span", "SpanSet", "GSERIALIZED", "text"}
        lines = []
        for name, c_type in sorted(self.ctype.items()):
            if c_type in done or c_type in self.value_of:
                continue
            if single[c_type] != 1:
                raise SystemExit(f"objectgen: nothing tells the classes of {c_type} apart")
            held = self.types.pointee("struct " + c_type, name)
            if not self.shared(c_type):
                lines.append(f"wrap(owned::LibMEOS.Owned{{LibMEOS.{held}}}) = {name}(owned)\n")
        out.append("".join(lines))
        # The struct of a value, where MEOS takes an array of structs
        out.append("".join(f"Base.cconvert(::Type{{LibMEOS.{c}}}, value::{name}) = value.owned[]\n"
                           for c, name in sorted(self.root_of.items())
                           if name != "Text" and not self.shared(c) and c not in SUFFIX))
        out.append("".join(
            f"Base.cconvert(::Type{{LibMEOS.{enum}}}, name::AbstractString) = LibMEOS.{text['fromString']}(name)\n"
            for enum, text in self.enums.items()))
        return "\n".join(out)

    def gen_protocols(self) -> str:
        """The functions of Base a value answers: its text, its order and its hash."""
        out = []
        for owner, methods in self.methods.items():
            named = {(m.name, s) for m in methods for s in m.signatures()}
            cls = self.spelled(owner)
            if owner == "Text":
                continue
            if ("hash", (cls,)) in named:
                out.append(f"Base.hash(value::{cls}, seed::UInt) = Base.hash(hash(value), seed)\n")
            elif ("eq", (cls, cls)) in named:
                # MEOS has no hash for the class: equal values share the one of the class
                out.append(f"Base.hash(::{cls}, seed::UInt) = Base.hash({cls}, seed)\n")
            for size in ("num_values", "num_spans"):
                if (size, (cls,)) in named and owner in ("Set", "SpanSet"):
                    out.append(f"Base.length(value::{cls}) = {size}(value)\n")
                    break
            if ("copy", (cls,)) in named:
                out.append(f"Base.copy(value::{cls}) = copy(value)\n")
            out += sorted({f"Base.in(item::{s[1]}, value::{s[0]}) = contains(value, item)\n"
                           for m in methods if m.name == "contains" and not m.static
                           for s in m.signatures() if len(s) == 2})
            for method in methods:
                symbols = {s["operator"]["symbol"] for s in method.function.get("sqlSignatures") or []
                           if s.get("operator")}
                if method.name in COMPARISONS and (cls, cls) in method.signatures():
                    symbols.add(COMPARISONS[method.name])
                for symbol in sorted(symbols & OPERATORS.keys()):
                    for signature in method.signatures():
                        if len(signature) != 2 or method.static:
                            continue
                        key = (OPERATORS[symbol], signature)
                        if key in self.operators:
                            if self.operators[key] != method.name:
                                raise SystemExit(f"objectgen: {key} is {method.name} and {self.operators[key]}")
                            continue
                        self.operators[key] = method.name
                        left, right = signature
                        out.append(f"Base.:{key[0]}(left::{left}, right::{right}) = {method.name}(left, right)\n"
                                   .replace("Base.:isless", "Base.isless"))
        return "".join(out)

    def check(self, order: list[str]) -> None:
        """Stop on a member of the object model that is no method and no gap. A reader or
        a writer named by its role is the method of its format, if it has one."""
        methods = {m.function["name"] for methods in self.methods.values() for m in methods}
        stated = {why.split()[0] for _, _, why in self.gaps}
        lost = sorted({entry["function"] for owner in order for entry in self.entries(owner)} - methods - stated)
        if lost:
            raise SystemExit(f"objectgen: no method calls {', '.join(lost)}")

    def table(self) -> str:
        """The comparisons and relationships with a prefix, each with its names."""
        rows = set()
        names = {method: readable for readable, method in self.readable.items()}
        for methods in self.methods.values():
            for method in methods:
                if method.name in names:
                    sql = {s.get("sqlName") or method.function.get("sqlfn")
                           for s in method.function.get("sqlSignatures") or []} - {None}
                    rows.add((method.name, names[method.name], ", ".join(f"`{n}`" for n in sorted(sql)),
                              method.function["name"]))
        return ("# The comparisons and the relationships\n\nA name starts with `e_`, whether it holds at some "
                "time, `a_`, whether it\nholds at every time, or `t_`, the answer at each time, as a temporal "
                "Boolean.\n\n| Method | Readable name | SQL | C |\n|---|---|---|---|\n"
                + "".join(f"| `{m}` | `{r}` | {s} | `{c}` |\n" for m, r, s, c in sorted(rows)))

    def files(self) -> dict[str, str]:
        """The text of each file, by its name."""
        self.readable: dict[str, str] = {}
        self.second: list[tuple[str, Method, dict]] = []
        self.full: list[tuple[str, Method, str, dict[str, str]]] = []
        self.aggregated: set[tuple[str, str]] = set()
        self.operators: dict[tuple, str] = {}
        order = sorted(self.parent, key=lambda n: (self.depth(n), n)) + list(SUFFIX)
        self.entry_of = {entry["function"]: entry for owner in order for entry in self.entries(owner)}
        # A composition takes the calls of its types before the function it calls does
        self.compositions()
        composed, self.methods = self.methods, defaultdict(list)
        for owner in order:
            for entry in self.entries(owner):
                self.add(owner, entry)
        for owner in order:
            for entry in self.portable(owner):
                self.add(owner, entry)
        # A function whose first argument is no value of a class has the module for its place
        for entry in self.model.get("functions") or []:
            self.add(MODULE, entry)
        # The other order of an operator, where no function of its own answers it
        for owner, method, entry in self.second:
            if not any((method.name, s) in self.taken for s in method.signatures()):
                self.declare(owner, method, entry)
        for owner, method, typed_as, kinds in self.full:
            if any(method is m for m in self.methods[owner]):
                self.shorter(owner, method, typed_as, kinds)
        self.check(order)
        for owner, methods in composed.items():
            self.methods[owner] += methods
        self.aggregates()
        protocols = self.gen_protocols()
        names = sorted({m.name for methods in self.methods.values() for m in methods})
        clash = set(self.readable) & set(names)
        if clash:
            raise SystemExit(f"objectgen: readable names that are methods: {sorted(clash)}")
        exported = [*sorted(set(self.parent) - {"Text"} | {"Object"} | set(SUFFIX) | set(TIMES.values())),
                    *sorted({*names, *self.readable})]
        prefixes = {name: PREFIXES[readable.split("_")[0]] for readable, name in self.readable.items()}
        for methods in self.methods.values():
            for method in methods:
                method.prefix = prefixes.get(method.name, "")
        written = [owner for owner in [*order, MODULE] if self.methods.get(owner)]
        return {
            "names": "".join(f"function {n} end\n" for n in names),
            "classes": self.gen_types(),
            "wraps": self.gen_wraps(),
            "protocols": protocols,
            "readable": "".join(f"const {n} = {m}\n" for n, m in sorted(self.readable.items())),
            "exports": "const EXPORTS = [\n" + "".join(f"    :{n},\n" for n in exported) + "]\n",
            "methods": "".join(f'include("{owner}.jl")\n' for owner in written),
            **{owner: "\n".join(m.text() for m in self.methods[owner]) for owner in written},
        }


class Kept(Exception):
    """A value that MEOS keeps, which the object layer does not answer."""
