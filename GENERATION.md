# MEOS.jl generation

MEOS.jl is a projection of the MEOS-API catalog (`meos-idl.json`), derived from MobilityDB
master. This document states the rule every MobilityDB binding follows, as MobilityDB's
`doc/contributing/generation/BINDINGS.md` writes it, and how MEOS.jl meets each part of it. The
method is that of `doc/specs/meos-new-binding.md` of MobilityDB; its steps 1 to 6 are done.

## The generator

- `tools/codegen.py` writes the C layer, `src/generated/`: one function per C function in one
  file per header, and the structs, enums, constants and exceptions. It also writes
  `test/generated/layout.jl`, the sizes and offsets the tests compare the structs with.
- `tools/objectgen.py`, which the first one calls, writes the object layer,
  `src/generated/objects/`: the types, one file of methods per class, the operators of Julia and
  the readable names. It also writes `docs/predicates.md`, the comparisons and relationships with
  their names, and `test/generated/members.jl`, the gap list.
- `tools/manualgen.py`, which the first one calls too, writes `test/generated/manual.jl` from the
  manual of the MobilityDB checkout `MDB_SRC_ROOT` names, the one the catalog is derived from. Each
  statement of a listing that is one expression becomes the call its SQL signature in the catalog
  names, beside the answer the manual prints, and `test/manual.jl` runs them all. The head of the
  file counts the statements left out by reason, and no statement is listed by hand.
- `tools/refresh-from-master.sh` derives the catalog and libmeos from MobilityDB master with
  MEOS-API's `refresh-binding.sh`, regenerates both layers and runs the tests;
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
   `MEOS` is the object layer, whose methods call it.
3. **A function is declared from its catalog signature.** Each `@ccall` is written from the
   `canonical` types of the catalog and its `typedefs`. A type the catalog states nowhere stops
   the generator. No header is read.
4. **A binding generates from the catalog of the MEOS it builds against.** CI derives both from
   one MobilityDB commit with MEOS-API's `provision-meos` action, and fails when the committed
   files are not the regenerated ones.
5. **A binding's object layer is generated from the catalog's object model.** Every
   member of its `classes` is a method or is in the gap list, and one that is neither stops the
   generator. The exceptions are written from its `errors`.

## The object layer in Julia

Julia has no classes, and chooses a method from the types of every argument. So:

- A class with classes under it is an abstract type and the others are structs, `TIntSeq <: TInt <:
  TNumber <: Temporal`. `TInstant`, `TSequence` and `TSequenceSet` are unions of structs. The type of
  an answer is read from the header of the value.
- A method is a function over the types of its arguments, one per function of MEOS. The pairs of
  types an operator takes are those its SQL signatures state (`instantiations`), so `contains` of
  a `TInt` and a `FloatSpan` is no method, as in SQL. No two methods may take one call, which the
  tests check.
- An operator takes its operands in the order of SQL. `adjacent(5, span)` and `adjacent(span, 5)`
  are two methods, and no name is made for the value on the right.
- A member without a value of its class takes the class first, `from_text(TInt, text)`.
- The default of an argument is the one the SQL signatures state, where they agree and every
  argument after it has one.
- An SQL signature with fewer arguments than the function of C is a call of its own, `space_split(temp, 2.0)`,
  which passes the values the signature binds or defaults. Where they depend on the type of an
  argument, the call is typed by it: `as_geo_json` of a geometry and of a geography.
- Rows are a vector of named tuples, with the columns of the SQL signature.
- A SQL function composed of others, `eIntersects(tpose, geometry)`, is a method that casts the
  arguments, makes the call and restores the type of the answer, as `compositions` in the catalog
  states it. It comes before a method of the same types on the function it calls.
- A text is a string, as in PyMEOS, and an enum with a text pair is given by its text.

MEOS has names that Julia exports for something else: `length`, `values`, `union`, `contains`. They
are functions of the module `MEOS` and no methods of those of Julia, and `using` does not bring them.
Only `==`, `<`, `+` and the other operators, `hash`, `copy`, `in`, `parse`, `show` and so `string`, and
the `length` of a set or a span set, its number of elements, are methods of those of Julia. `TPCBox` has an equality and no hash in MEOS, so all its values have one hash.

## What is written by hand

`src/MEOS.jl` and `src/LibMEOS.jl`, which load the files and start MEOS, `src/messages.jl`, which
turns what MEOS reports into exceptions and log records, `src/memory.jl`, which holds the values
MEOS answers and releases them, `src/objects.jl`, which passes a value of the object layer to the C
layer and reads one back, and `src/times.jl`, the `timestamptz`, `date` and `interval` of MEOS, which
the object model leaves to the host. `src/hosts.jl` converts them from and to those of Dates, by the
functions section 5 of `doc/specs/meos-bindings-algebra.md` of MobilityDB gives, and the tests hold
its tables. No other method takes a time of Julia. The `timestamp`, `time` and `timetz` of MEOS have no
type here, since no method of the object model takes one.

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
In an array it is the number `arrayShape.nullElement` states.
It is an argument where `shape.nullable` says that MEOS takes NULL, and a `MethodError` elsewhere.

## What is open

Nine functions answer a pointer whose release the catalog does not state: `meos_array_create`,
`index_result_create`, `meos_pc_schema_from_dims` and six on the states of the raster aggregates.
They answer the pointer itself, which the caller releases: `meos_array_destroy` for the first two.

The object layer answers no pointer, so the first three are in its gap list, with `meos_pc_schema`,
whose answer MEOS keeps. The list also has the aggregates `setUnion` and `extent` over plain
integers and floats, which are values of no class: `make(IntSet, values)` is the set of integers;
and `dumpValues` of a raster, which is one call per band.
