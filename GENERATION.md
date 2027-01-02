# MEOS.jl generation

MEOS.jl is a projection of the MEOS-API catalog (`meos-idl.json`), derived from MobilityDB
master. This document states the rule every MobilityDB binding follows, as MobilityDB's
`doc/contributing/generation/BINDINGS.md` writes it, and how MEOS.jl meets each part of it. The
method is that of `doc/specs/meos-new-binding.md` of MobilityDB; its steps 1 to 3 are done.

## The generator

- `tools/codegen.py` writes the C layer, `src/generated/`: one function per C function in one
  file per header, and the structs, enums, constants and exceptions. It also writes
  `test/generated/layout.jl`, the sizes and offsets the tests compare the structs with.
- `tools/refresh-from-master.sh` derives the catalog and libmeos from MobilityDB master with
  MEOS-API's `refresh-binding.sh`, regenerates the C layer and runs the tests;
  `tools/refresh.conf` is its last leg. `.github/workflows/meos-surface-refresh.yml` does it
  each day and opens a pull request when the files changed.

The generated files are committed, as a package is installed from its repository. The catalog
is not.

## The rule, part by part

1. **A binding binds every catalog function of an enabled family.** `tools/codegen.py` binds
   every function but those the catalog flags `vendored` whose `api` is not `public`, and keeps
   no list of headers or families. Julia looks a symbol up at its first call, so a libmeos built
   without a family serves the others, and a function of the missing one raises at its call.
2. **A binding has two layers.** `MEOS.LibMEOS` is the C layer, the internal functions included.
   The object layer is not written yet.
3. **A function is declared from its catalog signature.** Each `@ccall` is written from the
   `canonical` types of the catalog and its `typedefs`. A type the catalog states nowhere stops
   the generator. No header is read.
4. **A binding generates from the catalog of the MEOS it builds against.** CI derives both from
   one MobilityDB commit with MEOS-API's `provision-meos` action, and fails when the committed
   files are not the regenerated ones.
5. **A binding's object layer is generated from the catalog's object model.** It will be written
   from `objectModel`; the exceptions are written from its `errors`.

## What is written by hand

`src/MEOS.jl` and `src/LibMEOS.jl`, which load the files and start MEOS, and `src/messages.jl`,
which turns what MEOS reports into exceptions and log records.

## What MEOS reports

MEOS reports a message through a handler, which it calls in the middle of a function, and then
returns to that function. An exception may not cross the frames of C, so the handler keeps the
message with the task that made the call, and every function reads it once the call is over: an
error is raised as the exception of its code, a warning and a notice are logged
(`src/messages.jl`). Tasks on several threads may call MEOS at the same time; MEOS needs no call
per thread (MobilityDB's `doc/specs/meos-caches.md`, section 3).

## Who releases a value

In the C layer the caller does, with the function the catalog states, `meos_free` for most
values.
