# MEOS.jl

Julia binding for [MEOS](https://libmeos.org/), the C library of
[MobilityDB](https://github.com/MobilityDB/MobilityDB) for temporal and spatiotemporal data.

The package is under construction. It has the C layer, `MEOS.LibMEOS`: every function, struct,
enum and constant of MEOS under its C name, generated from the
[MEOS-API](https://github.com/MobilityDB/MEOS-API) catalog. Types and methods in the Julia idiom
come next.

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
using MEOS: LibMEOS

temporal = LibMEOS.tint_in("[1@2001-01-01, 5@2001-01-03]")
LibMEOS.temporal_num_instants(temporal)   # 2
LibMEOS.temporal_out(temporal, 15)        # "[1@2001-01-01 00:00:00+00, 5@2001-01-03 00:00:00+00]"

spans, values = LibMEOS.tint_unnest(temporal)
values                                    # [1, 5]

later = LibMEOS.timestamptz_in("2002-01-01", -1)
LibMEOS.temporal_at_timestamptz(temporal, later)   # nothing: no value at that time

LibMEOS.tint_in("abc")                    # raises a MeosTextInputException
```

The functions have the names of C. A value is released when Julia collects it, or at once by
`finalize`. An argument that C fills is answered, an array is a Julia array without its length, and
`nothing` stands for no answer. `?LibMEOS.tint_in` shows the documentation of a function.

## Develop

[GENERATION.md](GENERATION.md) states how the sources are generated and checked. To bring them to
the current MobilityDB master and run the tests:

```bash
tools/refresh-from-master.sh
```

## License

[The PostgreSQL License](LICENSE).
