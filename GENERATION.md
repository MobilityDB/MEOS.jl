# MEOS.jl generation

MEOS.jl is a projection of the MEOS-API catalog (`meos-idl.json`), derived from MobilityDB
master. This document states the rule every MobilityDB binding follows, as MobilityDB's
`doc/contributing/generation/BINDINGS.md` writes it, and how MEOS.jl meets each part of it. The
method is that of `doc/specs/meos-new-binding.md` of MobilityDB; its steps 1 to 4 are done.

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

`src/MEOS.jl` and `src/LibMEOS.jl`, which load the files and start MEOS, `src/messages.jl`, which
turns what MEOS reports into exceptions and log records, and `src/memory.jl`, which holds the values
MEOS answers and releases them.

## What MEOS reports

MEOS reports a message through a handler, which it calls in the middle of a function, and then
returns to that function. An exception may not cross the frames of C, so the handler keeps the
message with the task that made the call, and every function reads it once the call is over: an
error is raised as the exception of its code, a warning and a notice are logged
(`src/messages.jl`). Tasks on several threads may call MEOS at the same time; MEOS needs no call
per thread (MobilityDB's `doc/specs/meos-caches.md`, section 3).

## Who releases a value

Julia does, when it collects the value, and `finalize` does at once. The catalog states who owns
what (`ownership`, `release`, `shape`), and `src/memory.jl` holds the value in an `Owned`, whose
finalizer calls the release function the catalog names, one method each in
`src/generated/releases.jl`. A text, a buffer of bytes or an array is copied into one of Julia and
released; an array released with its elements stays one of MEOS, an `OwnedArray`. A value that a
call frees or replaces is no longer the caller's, and using it again raises an `ArgumentError`.

MEOS allocates with the counted allocator of Julia, `jl_malloc`, as GMP does in Julia itself
(`LibMEOS.initialize`). Julia then counts the memory the values of MEOS take, and collects when it
grows. Without it Julia sees only the small `Owned` that holds a value, and the memory grows between two
collections.

An internal function takes and answers its C arguments as they are: some free an array they are
given, which must then be one of MEOS.

## What answers nothing

`nothing` is the answer where the catalog states that the function has none: a NULL pointer, a
`false` beside a value written through a pointer, or a number that meets `shape.noAnswerTest`.
It is an argument where `shape.nullable` says that MEOS takes NULL, and a `MethodError` elsewhere.

## What is open

Nine functions answer a pointer whose release the catalog does not state: `meos_array_create`,
`index_result_create`, `meos_pc_schema_from_dims` and six on the states of the raster aggregates.
They answer the pointer itself, which the caller releases: `meos_array_destroy` for the first two.
