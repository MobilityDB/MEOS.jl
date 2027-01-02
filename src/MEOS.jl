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

"""
Julia binding for MEOS, the C library of MobilityDB for temporal and
spatiotemporal data.

There is one type per MEOS type, and a method is named as the SQL function of MobilityDB,
in snake case: `at_time(temp, span)` is `atTime(temp, span)`. A value is read from its text
with `from_text(TInt, text)` or `parse`, and `string` writes it. `nothing` is the NULL
of SQL, and an error of MEOS is the `MeosException` of its code.

A comparison or a relationship has a prefix: `e_` is true if it holds at some time
(ever), `a_` if it holds at every time (always), and `t_` is a temporal Boolean. Each has
a readable name too, `ever_equal` for `e_equal`.

`using MEOS` brings every name that Julia does not already use. The others, such as
`MEOS.length` or `MEOS.Set`, are written with the name of the module, since they are not
what Julia means by them.

`MEOS.LibMEOS` is the C layer: every function, type and constant of MEOS under its
C name.
"""
module MEOS

import Dates

include("LibMEOS.jl")

# The functions are declared first, so that a name of Base, `values`, is the one of MEOS
# in this module
include("generated/objects/names.jl")

"A value of MEOS."
abstract type Object end

include("generated/objects/classes.jl")
include("times.jl")
include("hosts.jl")
include("objects.jl")
include("generated/objects/wraps.jl")
include("generated/objects/methods.jl")
include("generated/objects/protocols.jl")
include("generated/objects/readable.jl")
include("generated/objects/exports.jl")

# A name that Base or Dates exports stays a name of the module, so a program may use them all
for name in EXPORTS
    Base.isexported(Base, name) || Base.isexported(Dates, name) || @eval export $name
end

# The exceptions of the C layer are those of the object layer
for name in names(LibMEOS; all=true)
    value = getfield(LibMEOS, name)
    if value isa Type && value <: LibMEOS.MeosException
        @eval import .LibMEOS: $name
        @eval export $name
    end
end

__init__() = LibMEOS.initialize()

end
