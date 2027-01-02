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

"""Write both layers of MEOS.jl from the MEOS-API catalog.

The catalog, tools/meos-idl.json, is derived from MobilityDB master
(tools/refresh-from-master.sh). Everything written here is read from it: a new
function, family, type or error code of MEOS reaches the binding with the next
catalog, and no header is read. The files of src/generated/ are

  constants.jl   one constant per macro the catalog states a value for
  enums.jl       one @enum per enum
  types.jl       one struct per C struct, its fields in the order of C, and the
                 subtypes of a temporal value
  errors.jl      one exception per error code
  releases.jl    one method per C function that releases a value
  <header>.jl    one function per C function, one file per header
  functions.jl   the list of the files of functions

The files of src/generated/objects/ are the object layer, which tools/objectgen.py
writes from the object model, and docs/predicates.md is its table of comparisons.

test/generated/members.jl is the gap list, and test/generated/layout.jl holds the sizes and the offsets the catalog states,
which the tests compare the structs with. tools/manualgen.py writes test/generated/manual.jl,
the examples of the MobilityDB manual as calls of the object layer.

Its sibling is tools/codegen.py of MEOS.NET, in whose terms it reads the catalog:
#projected chooses the functions, #C_TYPES, #TYPEDEFS and #resolve map the types,
#UnmappedType stops the run, and #by_header names the files. Who releases a value
and which arguments MEOS fills are read as build_pymeos_functions.py of PyMEOS-CFFI
reads them (#result_release, #owned_arrays, #consumed_parameters). In this repository
the nearest routine is #generated of tools/license_banner.py, which opens every file.

    MDB_SRC_ROOT=<MobilityDB> python3 tools/codegen.py [--catalog tools/meos-idl.json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from pathlib import Path

import license_banner
import manualgen

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "tools" / "meos-idl.json"
SOURCES = ROOT / "src" / "generated"
OBJECTS = SOURCES / "objects"
TABLE = ROOT / "docs" / "predicates.md"
TESTS = ROOT / "test" / "generated"

# The C standard types and the Julia types of the same width. Every other name
# the catalog uses is its own: a typedef, an enum, a struct or a callback.
C_TYPES = {
    "void": "Cvoid",
    "bool": "Bool",
    "char": "Cchar",
    "signed char": "Int8",
    "unsigned char": "UInt8",
    "short": "Cshort",
    "unsigned short": "Cushort",
    "int": "Cint",
    "unsigned int": "Cuint",
    "long": "Clong",
    "unsigned long": "Culong",
    "long long": "Clonglong",
    "unsigned long long": "Culonglong",
    "float": "Cfloat",
    "double": "Cdouble",
    "int8_t": "Int8",
    "uint8_t": "UInt8",
    "int16_t": "Int16",
    "uint16_t": "UInt16",
    "int32_t": "Int32",
    "uint32_t": "UInt32",
    "int64_t": "Int64",
    "uint64_t": "UInt64",
    "size_t": "Csize_t",
    "ssize_t": "Cssize_t",
    "intptr_t": "Int",
    "uintptr_t": "UInt",
}

# The reserved words of Julia, which name no argument.
RESERVED = set(
    "baremodule begin break catch const continue do else elseif end export false "
    "finally for function global if import let local macro module quote return "
    "struct true try using while".split()
)


class UnmappedType(SystemExit):
    """A type the catalog names that maps to no Julia type. The run stops: a
    guessed width reads the wrong bytes, and nothing after it can tell."""

    def __init__(self, c_type: str, where: str):
        super().__init__(f"codegen: {where}: the C type {c_type!r} is no C standard "
                         "type, and the catalog states it as no enum, struct, "
                         "callback or typedef")


def bare(c_type: str) -> str:
    """The type without its qualifiers and its tag, single-spaced."""
    return " ".join(re.sub(r"\b(const|volatile|struct|enum|union)\b", " ", c_type).split())


def is_bound(function: dict) -> bool:
    """Whether the binding binds a function of the catalog: every one but those of
    the code MobilityDB vendors, unless MEOS documents it as its own (#projected)."""
    return not function.get("vendored") or function.get("api") == "public"


class Types:
    """The Julia type of every C type the catalog names."""

    def __init__(self, catalog: dict):
        self.typedefs = {t["name"]: t["canonical"] for t in catalog["typedefs"]}
        self.enums = {e["name"] for e in catalog["enums"]}
        self.structs = {s["name"]: s for s in catalog["structs"]}
        self.callbacks = {c["name"] for c in catalog["callbacks"]}
        # The structs a pointer names and the catalog states nowhere else: each is
        # opaque, and has a type of its own, so that its pointers stay distinct
        self.unstated: set[str] = set()

    def value(self, c_type: str, where: str) -> str:
        """The Julia type of a C type that is no pointer (#resolve)."""
        name = bare(c_type)
        seen: set[str] = set()
        while name not in C_TYPES and name in self.typedefs and name not in seen:
            seen.add(name)
            name = bare(self.typedefs[name])
        if name in C_TYPES:
            return C_TYPES[name]
        if name in self.callbacks:
            return "Ptr{Cvoid}"
        if name in self.enums or name in self.structs:
            return name
        raise UnmappedType(c_type, where)

    def pointee(self, c_type: str, where: str) -> str:
        """The Julia type of what a pointer points to."""
        name = bare(c_type)
        known = (self.structs, self.enums, C_TYPES, self.typedefs, self.callbacks)
        if not any(name in names for names in known) and re.search(r"\bstruct\b", c_type):
            self.unstated.add(name)
            return name
        return self.value(name, where)

    def julia(self, c_type: str, where: str) -> str:
        """The Julia type of a C type, as an argument, a result or a field."""
        if "(" in c_type:
            return "Ptr{Cvoid}"
        array = re.fullmatch(r"(.*)\[(\d*)\]", c_type)
        if array:
            return f"NTuple{{{array[2] or 0}, {self.julia(array[1], where)}}}"
        depth = c_type.count("*")
        if depth == 0:
            return self.value(c_type, where)
        julia = self.pointee(c_type.replace("*", " "), where)
        return "Ptr{" * depth + julia + "}" * depth

    def argument(self, c_type: str, where: str) -> str:
        """The type an argument is converted to. A text MEOS reads takes a Julia
        string, which Cstring refuses when it holds a null character."""
        if " ".join(c_type.split()) == "const char *":
            return "Cstring"
        return self.julia(c_type, where)


def identifier(name: str) -> str:
    """The name of an argument or a field."""
    return f'var"{name}"' if name in RESERVED else name


def docstring(*paragraphs: str) -> str:
    """A docstring of the paragraphs that state something, the characters with a
    meaning to Julia escaped."""
    text = "\n\n".join(p for p in paragraphs if p)
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
    return f'"""\n{escaped}\n"""\n' if escaped else ""


def gen_constants(catalog: dict) -> str:
    """One constant per macro."""
    def literal(value: object) -> str:
        return str(value).lower() if isinstance(value, bool) else str(value)
    return "".join(f"const {m['name']} = {literal(m['value'])}\n" for m in catalog["macros"])


def gen_enums(catalog: dict) -> str:
    """One @enum per enum, of the width C gives it."""
    out = []
    for enum in catalog["enums"]:
        values = enum["values"]
        base = "Cint" if any(v["value"] < 0 for v in values) else "Cuint"
        stated = "\n".join(f"- `{v['name']}`: {v['doc']}" for v in values if v.get("doc"))
        out.append(docstring(enum.get("doc", ""), stated)
                   + f"@enum {enum['name']}::{base} begin\n"
                   + "".join(f"    {v['name']} = {v['value']}\n" for v in values)
                   + "end\n")
    return "\n".join(out)


def gen_types(catalog: dict, types: Types) -> str:
    """The structs, each after the ones it holds by value. A pointer to a struct
    written further down is a Ptr{Cvoid}: Julia declares no struct ahead."""
    written: list[str] = []
    out: list[str] = []

    def write(name: str) -> None:
        if name in written:
            return
        struct = types.structs[name]
        for field in struct["fields"]:
            held = bare(re.sub(r"\[\d*\]", "", field["canonical"]))
            if held in types.structs:
                write(held)
        written.append(name)
        lines = []
        for field in struct["fields"]:
            julia = types.julia(field["canonical"], f"{name}.{field['name']}")
            target = bare(field["canonical"].replace("*", " "))
            if "*" in field["canonical"] and target in types.structs and target not in written:
                julia = julia.replace(f"{{{target}}}", "{Cvoid}")
            lines.append(f"    {identifier(field['name'])}::{julia}\n")
        opening = "struct" if lines else "mutable struct"
        out.append(docstring(struct.get("doc", "")) + f"{opening} {name}\n{''.join(lines)}end\n")

    # The opaque structs first, so that a field pointing to one has its type
    for struct in sorted(catalog["structs"], key=lambda s: bool(s["fields"])):
        write(struct["name"])
    return "\n".join(out)


def gen_errors(catalog: dict) -> str:
    """The exceptions of the error contract of the catalog."""
    errors = catalog["objectModel"]["errors"]
    base = errors["base"]
    codes = [c for c in errors["codes"] if c.get("exception")]
    out = [docstring("An error MEOS reports, its text in the field `message`.")
           + f"abstract type {base} <: Exception end\n"]
    for code in codes:
        out.append(docstring(f"{code['meaning']} (`{code['name']}`).")
                   + f"struct {code['exception']} <: {base}\n    message::String\nend\n")
    rows = "".join(f"    {code['value']} => {code['exception']},\n" for code in codes)
    out.append(docstring("The exception each error code of MEOS raises.")
               + f"const EXCEPTIONS = Dict{{Cint, Type{{<:{base}}}}}(\n{rows})\n")
    return "\n".join(out)


class Answer:
    """What a function answers in Julia: the lines that return `nothing` where it has
    no answer, the values it returns, the type of each, and the slot of the catalog
    that states it: the result of C or a parameter."""

    def __init__(self) -> None:
        self.tests: list[str] = []
        self.values: list[tuple[str, str, dict]] = []

    def lines(self) -> list[str]:
        values = ", ".join(value for value, _, _ in self.values) or "nothing"
        return [*self.tests, f"return {f'({values})' if len(self.values) > 1 else values}"]

    def stated(self) -> str:
        kinds = [kind for _, kind, _ in self.values]
        if not kinds:
            return ""
        kind = f"({', '.join(kinds)})" if len(kinds) > 1 else kinds[0]
        return f"Answers `{kind}`" + (", or `nothing` for no answer." if self.tests else ".")


def element_kind(julia: str) -> str:
    """The Julia type of an element of an array the caller owns (#take_element)."""
    if julia == "Ptr{Cchar}":
        return "String"
    return f"Owned{{{julia[4:-1]}}}" if julia.startswith("Ptr{") else julia


def is_handle(param: dict) -> bool:
    """Whether a parameter the function fills is a struct the public headers keep
    opaque, which the catalog spells by its tag: MEOS makes it and the caller hands it
    over, so it stays an argument (#_load_shape_pairs of PyMEOS-CFFI)."""
    return re.fullmatch(r"struct \w+ \*", param["canonical"]) is not None


def read_arguments(function: dict, types: Types) -> tuple[list[str], list[str], dict[str, str]]:
    """The arguments of the Julia function, the lines before the call, and the
    expression each C argument is given. The catalog states which parameters are an
    array and its length, which take NULL, and which MEOS fills."""
    name = function["name"]
    shape = function.get("shape") or {}
    params = {p["name"]: p for p in function["params"]}
    given = {n: identifier(n) for n in params}
    filled = {n for n in shape.get("outParams", []) if not is_handle(params[n])}
    nullable = set(shape.get("nullable", [])) - filled
    before: list[str] = []

    for param in sorted(filled, key=list(params).index):
        held = types.julia(params[param]["canonical"], name)[4:-1]
        before.append(f"{given[param]} = Ref{{{held}}}({'C_NULL' if held.startswith('Ptr{') else 0})")

    # The length of an array is read from the array, so it is no argument. Arrays of
    # one length take it from the first that is never NULL
    first: dict[str, str] = {}
    for array in sorted(shape.get("inputArrays", []), key=lambda a: a["param"] in nullable):
        param, length = array["param"], array["lengthFrom"]["name"]
        value = identifier(param)
        element = types.julia(array["element"]["canonical"], name)
        if length in first:
            check = f"same_length({first[length]}, {value})"
            before.append(f"{value} === nothing || {check}" if param in nullable else check)
        first.setdefault(length, value)
        if params[param].get("ownership") == "freed":
            # MEOS frees the array, which is then its own and no copy of Julia
            read = f"({value}::OwnedArray)"
        elif element.startswith("Ptr{"):
            null = ", true" if params[param].get("nullableElements") else ""
            read = f"pointers({element[4:-1]}, {value}{null})"
        else:
            read = f"elements({element}, {value})"
        given[param] = f"({value} === nothing ? C_NULL : {read})" if param in nullable else read
    for length, value in first.items():
        given[length] = f"count_of({value})"

    for param in params:
        if param in nullable and param not in (a["param"] for a in shape.get("inputArrays", [])):
            given[param] = f"something({given[param]}, C_NULL)"

    arguments = [identifier(n) for n in params if n not in filled and n not in first]
    return arguments, before, given


def given_away(function: dict) -> list[str]:
    """The lines after the call for the arguments MEOS freed in it or replaced by its
    result, one of them only where a bool argument is true (#read_arguments writes the
    lines before the call)."""
    lines = []
    for param in function["params"]:
        if param.get("ownership") in ("freed", "replaced"):
            when = param.get("ownershipWhen")
            given = f"give({identifier(param['name'])})"
            lines.append(f"{identifier(when)} && {given}" if when else given)
    return lines


def read_answer(function: dict, types: Types, given: dict[str, str]) -> Answer:
    """What the function answers: its result, then the parameters it fills, in the
    order of C. The length of an array is not one of them, the array states it."""
    name = function["name"]
    shape = function.get("shape") or {}
    params = {p["name"]: p for p in function["params"]}
    filled = [n for n in params if n in shape.get("outParams", []) and not is_handle(params[n])]
    result = types.julia(function["returnType"]["canonical"], name)
    owned = function.get("ownership") == "caller"
    array = shape.get("arrayReturn")
    slot = function["returnType"]
    answer = Answer()
    lengths = set()

    def length_of(stated: dict) -> str:
        length = stated["lengthFrom"]["name"]
        lengths.add(length)
        return f"{identifier(length)}[]" if length in filled else given[length]

    if result.startswith("Ptr{"):
        answer.tests.append("answer == C_NULL && return nothing")
        held = result[4:-1]
        if array:
            count = length_of(array)
            pointer = "answer"
            if array.get("groupSize"):
                held = f"NTuple{{{array['groupSize']}, {held}}}"
                pointer = f"Ptr{{{held}}}(answer)"
            by = array.get("releasedBy")
            if by:
                answer.values.append((f"OwnedArray({pointer}, {count}, Val(:{by['function']}))",
                                      f"OwnedArray{{{held}}}", slot))
            elif owned:
                answer.values.append((f"take_array({pointer}, {count})", f"Vector{{{element_kind(held)}}}", slot))
            else:
                answer.values.append((f"read_array({pointer}, {count})", f"Vector{{{held}}}", slot))
        elif result in ("Ptr{Cchar}", "Ptr{UInt8}"):
            # The size of a text or of a buffer is its own, and no second answer
            sizes = [n for n in filled if params[n]["canonical"].replace(" ", "") == "size_t*"]
            lengths.update(sizes)
            if result == "Ptr{Cchar}":
                answer.values.append((f"{'take' if owned else 'unsafe'}_string(answer)", "String", slot))
            elif owned and len(sizes) == 1:
                answer.values.append((f"take_array(answer, {identifier(sizes[0])}[])", "Vector{UInt8}", slot))
            else:
                raise SystemExit(f"codegen: {name}: the catalog states no size of the bytes it answers")
        elif owned and function.get("release"):
            kept = [n for n, p in params.items() if p.get("ownership") == "borrowed"]
            keeping = f", ({', '.join(kept)},)" if kept else ""
            answer.values.append((f"adopt(answer, Val(:{function['release']}){keeping})", f"Owned{{{held}}}", slot))
        else:
            answer.values.append(("answer", result, slot))
    elif result == "Bool" and filled:
        # Whether the parameters are filled, which the answer says by being one
        answer.tests.append("answer || return nothing")
    elif result != "Cvoid":
        test = shape.get("noAnswerTest")
        if test:
            answer.tests.append(f"answer {test['op']} {test['value']} && return nothing")
        answer.values.append(("answer", result, slot))

    arrays = {a["param"]: a for a in shape.get("outputArrays", [])}
    outputs = []
    for param in filled:
        if param in arrays:
            count = length_of(arrays[param] if "lengthFrom" in arrays[param] else array)
            held = types.julia(params[param]["canonical"], name)[8:-2]
            outputs.append((param, f"take_array({identifier(param)}[], {count})",
                            f"Vector{{{element_kind(held)}}}"))
            continue
        held = types.julia(params[param]["canonical"], name)[4:-1]
        value = f"{identifier(param)}[]"
        if params[param].get("ownership") == "caller":
            value, held = f"adopt({value}, Val(:{params[param]['release']}))", f"Owned{{{held[4:-1]}}}"
        elif held.startswith("Ptr{"):
            raise SystemExit(f"codegen: {name}: the catalog states no owner of {param}")
        outputs.append((param, value, held))
    answer.values += [(value, kind, params[param]) for param, value, kind in outputs if param not in lengths]
    return answer


def gen_function(function: dict, types: Types) -> str:
    """One function: the call, the reading of what MEOS reported in it, and the answer.
    An internal function takes and answers its C arguments as they are, since some
    release an array they are given, which must then be one of MEOS."""
    name = function["name"]
    params = function["params"]
    public = function.get("api") == "public"
    if public:
        arguments, before, given = read_arguments(function, types)
        answer = read_answer(function, types, given)
        after = [*given_away(function), "check_messages()", *answer.lines()]
        stated = answer.stated()
    else:
        given = {p["name"]: identifier(p["name"]) for p in params}
        arguments, before, stated = list(given.values()), [], ""
        after = ["check_messages()", "return answer"]
    typed = [f"{given[p['name']]}::{types.argument(p['canonical'], name)}" for p in params]
    if function.get("variadic"):
        # The last argument C names is a format, which reads a conversion in the
        # text given for it, so the text is the argument of a format of its own
        typed[-1] = f'"%s"::Cstring; {arguments[-1]}::Cstring'
    result = types.julia(function["returnType"]["canonical"], name)
    spelled = ", ".join(f"{p['cType']} {p['name']}" for p in params) or "void"
    c_signature = f"{function['returnType']['c']} {name}({spelled})".replace("* ", "*")
    text = docstring(f"    {name}({', '.join(arguments)})",
                     function.get("doc", ""), stated, f"C: `{c_signature}`")
    lines = [*before, f"answer = @ccall libmeos.{name}({', '.join(typed)})::{result}", *after]
    return (f"{text}function {name}({', '.join(arguments)})\n"
            + "".join(f"    {line}\n" for line in lines) + "end\n")


def gen_releases(functions: list[dict]) -> str:
    """One method per C function that releases a result, a value written through a
    pointer, or an array given its length (#gen_errors writes one type per code)."""
    values, arrays = {"meos_free"}, set()
    for function in functions:
        if function.get("api") == "public":
            values.update(p["release"] for p in [function, *function["params"]] if p.get("release"))
            by = ((function.get("shape") or {}).get("arrayReturn") or {}).get("releasedBy")
            arrays.update([by["function"]] if by else [])
    return (docstring("Release a value of MEOS. Julia calls this while it collects, where no "
                      "message may be logged, so it reads none.")
            + "function release end\n\n"
            + "".join(f"release(::Val{{:{name}}}, pointer::Ptr) =\n"
                      f"    ccall((:{name}, libmeos), Cvoid, (Ptr{{Cvoid}},), pointer)\n"
                      for name in sorted(values))
            + "".join(f"release(::Val{{:{name}}}, pointer::Ptr, count::Cint) =\n"
                      f"    ccall((:{name}, libmeos), Cvoid, (Ptr{{Cvoid}}, Cint), pointer, count)\n"
                      for name in sorted(arrays)))


def gen_subtypes(catalog: dict) -> str:
    """The structs of the subtypes of a temporal value, each with its code."""
    values = [v for v in catalog["objectModel"]["axes"]["subtype"]["values"] if v["class"]]
    return (docstring("The structs of the subtypes of a temporal value.")
            + f"const Subtype = Union{{{', '.join(v['class'] for v in values)}}}\n\n"
            + docstring("The code of a subtype in the field `subtype` of a temporal value.")
            + "".join(f"subtype(::Type{{{v['class']}}}) = {v['value']}\n" for v in values))


def gen_layout(catalog: dict) -> str:
    """The size and the offsets of the fields of each struct, in bytes."""
    rows = []
    for struct in catalog["structs"]:
        if struct["fields"]:
            offsets = ", ".join(str(f["offset_bits"] // 8) for f in struct["fields"])
            rows.append(f"    (LibMEOS.{struct['name']}, {struct['sizeBytes']}, [{offsets}]),\n")
    return f"const LAYOUT = [\n{''.join(rows)}]\n"


def gen_members(layer: object) -> str:
    """The gap list: the members of the object model that are no method, each with why."""
    rows = "".join(f'    ("{owner}", "{name}", "{why}"),\n' for owner, name, why in layer.gaps)
    methods = sum(len(methods) for methods in layer.methods.values())
    return f"const METHODS = {methods}\nconst GAPS = [\n{rows}]\n"


def write_files(directory: Path, files: dict[str, str]) -> None:
    """Write a directory anew, so that what the catalog drops leaves it, each file
    opened by #generated."""
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    opening = license_banner.generated("tools/codegen.py")
    for name, text in files.items():
        (directory / f"{name}.jl").write_text(opening + text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--sources", type=Path, default=os.environ.get("MDB_SRC_ROOT"),
                        help="the MobilityDB checkout the catalog is derived from, whose manual the tests run")
    options = parser.parse_args()
    if not options.sources:
        parser.error("--sources or MDB_SRC_ROOT names the MobilityDB checkout of the catalog")
    catalog = json.loads(options.catalog.read_text(encoding="utf-8"))
    types = Types(catalog)

    functions = [f for f in catalog["functions"] if is_bound(f)]
    headers: dict[str, list[str]] = {}
    for function in functions:
        headers.setdefault(Path(function["file"]).stem, []).append(gen_function(function, types))
    structs = gen_types(catalog, types)
    opaque = "".join(f"mutable struct {name}\nend\n\n" for name in sorted(types.unstated))

    write_files(SOURCES, {
        "constants": gen_constants(catalog),
        "enums": gen_enums(catalog),
        "types": opaque + structs + "\n" + gen_subtypes(catalog),
        "errors": gen_errors(catalog),
        "releases": gen_releases(functions),
        "functions": "".join(f'include("{header}.jl")\n' for header in headers),
        **{header: "\n".join(texts) for header, texts in headers.items()},
    })
    # It reads the catalog with the routines of this file, so it is imported here
    import objectgen
    layer = objectgen.ObjectLayer(catalog, types)
    write_files(OBJECTS, layer.files())
    TABLE.write_text(f"<!-- Generated by tools/codegen.py from the MEOS-API catalog. -->\n\n{layer.table()}",
                     encoding="utf-8")
    write_files(TESTS, {"layout": gen_layout(catalog), "members": gen_members(layer),
                        "manual": manualgen.gen_manual(layer, catalog, options.sources)})
    print(f"{len(functions)} functions of {len(headers)} headers, {len(catalog['structs'])} "
          f"structs, {len(catalog['enums'])} enums, {len(catalog['macros'])} constants; "
          f"{sum(len(m) for m in layer.methods.values())} methods of {len(layer.methods)} classes, "
          f"{len(layer.gaps)} gaps")


if __name__ == "__main__":
    main()
