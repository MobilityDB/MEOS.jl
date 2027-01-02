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
The C layer of MEOS: one function per function of the library, under its C name and
with its C arguments, and the structs, enums and constants they use. All of it is
generated from the MEOS-API catalog by `tools/codegen.py`.

A value a function answers through a pointer belongs to the caller, who releases it
with the function its C documentation names, `meos_free` for most. An error MEOS
reports is raised as the `MeosException` of its code, and a warning or a notice is
logged.
"""
module LibMEOS

"The MEOS library, found as the system loader finds any library."
const libmeos = "libmeos"

include("generated/constants.jl")
include("generated/enums.jl")
include("generated/types.jl")
include("generated/errors.jl")
include("messages.jl")
include("generated/functions.jl")

"Start MEOS for the process, its messages read by this module."
function initialize()
    handler = @cfunction(record_message, Cvoid, (Cint, Cint, Cstring))
    meos_initialize_error_handler(handler)
    meos_initialize()
    return nothing
end

end
