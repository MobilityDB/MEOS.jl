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

"""Write the C layer of MEOS.jl from the MEOS-API catalog.

The catalog, tools/meos-idl.json, is derived from MobilityDB master
(tools/refresh-from-master.sh). Everything written here is read from it: a new
function, family, type or error code of MEOS reaches the binding with the next
catalog, and no header is read. The files of src/generated/ are

  constants.jl   one constant per macro the catalog states a value for
  enums.jl       one @enum per enum
  types.jl       one struct per C struct, its fields in the order of C
  errors.jl      one exception per error code
  <header>.jl    one function per C function, one file per header
  functions.jl   the list of the files of functions

and test/generated/layout.jl holds the sizes and the offsets the catalog states,
which the tests compare the structs with.

Its sibling is tools/codegen.py of MEOS.NET, in whose terms it reads the catalog:
#projected chooses the functions, #C_TYPES, #TYPEDEFS and #resolve map the types,
#UnmappedType stops the run, and #by_header names the files. In this repository the
nearest routine is #generated of tools/license_banner.py, which opens every file.

    python3 tools/codegen.py [--catalog tools/meos-idl.json]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

import license_banner

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "tools" / "meos-idl.json"
SOURCES = ROOT / "src" / "generated"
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


def gen_function(function: dict, types: Types) -> str:
    """One function: the call, and the reading of what MEOS reported in it."""
    name = function["name"]
    params = function["params"]
    names = [identifier(p["name"]) for p in params]
    typed = [f"{n}::{types.argument(p['canonical'], name)}" for n, p in zip(names, params)]
    if function.get("variadic"):
        # The last argument C names is a format, which reads a conversion in the
        # text given for it, so the text is the argument of a format of its own
        typed[-1] = f'"%s"::Cstring; {names[-1]}::Cstring'
    result = types.julia(function["returnType"]["canonical"], name)
    spelled = ", ".join(f"{p['cType']} {p['name']}" for p in params) or "void"
    c_signature = f"{function['returnType']['c']} {name}({spelled})".replace("* ", "*")
    text = docstring(f"    {name}({', '.join(p['name'] for p in params)})",
                     function.get("doc", ""), f"C: `{c_signature}`")
    return (f"{text}function {name}({', '.join(names)})\n"
            f"    result = @ccall libmeos.{name}({', '.join(typed)})::{result}\n"
            "    check_messages()\n"
            "    return result\n"
            "end\n")


def gen_layout(catalog: dict) -> str:
    """The size and the offsets of the fields of each struct, in bytes."""
    rows = []
    for struct in catalog["structs"]:
        if struct["fields"]:
            offsets = ", ".join(str(f["offset_bits"] // 8) for f in struct["fields"])
            rows.append(f"    (LibMEOS.{struct['name']}, {struct['sizeBytes']}, [{offsets}]),\n")
    return f"const LAYOUT = [\n{''.join(rows)}]\n"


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
    catalog = json.loads(parser.parse_args().catalog.read_text(encoding="utf-8"))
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
        "types": opaque + structs,
        "errors": gen_errors(catalog),
        "functions": "".join(f'include("{header}.jl")\n' for header in headers),
        **{header: "\n".join(texts) for header, texts in headers.items()},
    })
    write_files(TESTS, {"layout": gen_layout(catalog)})
    print(f"{len(functions)} functions of {len(headers)} headers, {len(catalog['structs'])} "
          f"structs, {len(catalog['enums'])} enums, {len(catalog['macros'])} constants")


if __name__ == "__main__":
    main()
