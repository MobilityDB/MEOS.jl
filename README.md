# MEOS.jl

Julia binding for [MEOS](https://libmeos.org/), the C library of
[MobilityDB](https://github.com/MobilityDB/MobilityDB) for temporal and spatiotemporal data.

The package is under construction. It has the types, the methods and the operators of MobilityDB,
and the C functions of MEOS they call, all generated from the
[MEOS-API](https://github.com/MobilityDB/MEOS-API) catalog. The library itself
comes next.

## Install

MEOS.jl follows the master branch of MobilityDB. Build and install MEOS from it:

```bash
git clone https://github.com/MobilityDB/MobilityDB
cmake -S MobilityDB -B build -DMEOS=ON -DALL=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
sudo cmake --install build && sudo ldconfig
```

Then, in Julia 1.10 or later:

```julia
import Pkg
Pkg.add(url="https://github.com/MobilityDB/MEOS.jl")
```

The system loader has to find `libmeos.so`. Where it is installed in another directory, name that
directory in `LD_LIBRARY_PATH` before starting Julia.

Julia 1.10 carries its own `libcurl` and `libssh2`, which the PROJ and netCDF of Debian and Ubuntu
cannot use. Where loading MEOS fails with ``version `CURL_OPENSSL_4' not found`` or
`undefined symbol: libssh2_session_callback_set2`, start Julia with those of the system:

```bash
LD_PRELOAD="/usr/lib/x86_64-linux-gnu/libssh2.so.1 /usr/lib/x86_64-linux-gnu/libcurl.so.4" julia
```

Ubuntu 22.04 has no `libssh2` and needs `libcurl` alone. Julia 1.13 needs neither. Install packages in
a session without `LD_PRELOAD`: the package manager of Julia 1.10 may abort with another `libcurl`.

## Use

```julia
using MEOS

trip = parse(TGeomPoint, "[Point(0 0)@2001-01-01, Point(4 4)@2001-01-03]")
at_tstzspan(trip, parse(TsTzSpan, "[2001-01-02, 2001-01-03]"))
# [POINT(2 2)@2001-01-02 00:00:00+00, POINT(4 4)@2001-01-03 00:00:00+00]
e_intersects(trip, parse(Geometry, "Point(2 2)"))   # true

number = parse(TInt, "[1@2001-01-01, 5@2001-01-03]")
10 - number                     # [9@2001-01-01 00:00:00+00, 5@2001-01-03 00:00:00+00]
at_value(number, 7)             # nothing: the value is never 7
unnest(number)[1].value         # 1

parse(TInt, "abc")              # raises a MeosTextInputException
```

There is one type per type of MobilityDB. A method has the name it has in the other bindings, in
snake case. An operator takes its operands in the order of SQL, so the value may be on either
side. A function that makes a value takes its type first: `make(IntSpan, 1, 5)`,
`from_hexwkb(TInt, text)`.

`e_` in front of a name says whether it holds at some time, `a_` at every time, and `t_` answers a
temporal Boolean; [docs/predicates.md](docs/predicates.md) lists them with their SQL names and
their readable names, `ever_equal` for `e_equal`. `nothing` is the NULL of SQL. A value is
released when Julia collects it.

The times are those of MobilityDB: `TimestampTz`, `MEOS.Date` and `Interval`. Julia's are converted
by their constructors, both ways:

```julia
using Dates

instant = make(TIntInst, 1, TimestampTz(DateTime(2001, 1, 1, 8)))
DateTime(start_timestamptz(instant))               # 2001-01-01T08:00:00
shift_time(instant, Interval(Month(1) + Hour(2)))  # 1@2001-02-01 10:00:00+00
```

A `DateTime` is in UTC and counts milliseconds: a `timestamptz` with microseconds raises an
`InexactError`, and is never rounded.

`using MEOS` brings every name but those that Base or Dates export too. Write these with the module,
`MEOS.length(trip)` or `MEOS.contains(span, 3)`, since Julia means something else by them. `3 in span`
and `length(set)`, the number of values, are those of Julia.
`?at_tstzspan` shows the documentation of a method, with its SQL and C names.

`MEOS.LibMEOS` is the C layer: every function, struct, enum and constant of MEOS under its C name.

## Develop

[GENERATION.md](GENERATION.md) states how the sources are generated and checked. To bring them to
the current MobilityDB master and run the tests:

```bash
tools/refresh-from-master.sh
```

## License

[The PostgreSQL License](LICENSE).
