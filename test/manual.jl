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

# The examples of the MobilityDB manual, run in Julia. tools/manualgen.py writes each as a
# statement, the answers it may have and its call, and an answer is compared as the text
# PostgreSQL prints.

include("generated/manual.jl")

"The text PostgreSQL prints for a value, with its SRID where the answer of the manual states one."
written(value::Nothing, srid) = "NULL"
written(value::Bool, srid) = value ? "t" : "f"
written(value::AbstractFloat, srid) = isinteger(value) && abs(value) < 1e15 ? string(Int(value)) : string(value)
written(value::AbstractVector{UInt8}, srid) = "\\x" * bytes2hex(value)
written(value::AbstractVector, srid) = "{" * join(written.(value, srid), ",") * "}"
written(value::AbstractMatrix, srid) = "{" * join(written.(collect.(eachrow(value)), srid), ",") * "}"
written(value::AbstractVector{<:NamedTuple}, srid) = join(written.(value, srid), " ")
written(value::NamedTuple, srid) = "(" * join(written.(collect(value), srid), ",") * ")"
written(box::LibMEOS.GBOX, srid) =
    "BOX($(written(box.xmin, srid)) $(written(box.ymin, srid)),$(written(box.xmax, srid)) $(written(box.ymax, srid)))"
written(value, srid) = srid && hasmethod(as_ewkt, Tuple{typeof(value)}) ? as_ewkt(value) : string(value)

# The bound within which two numbers are one. The area of a cell of H3 is the one least
# determined: its edge is 2e-4 of the radius of the Earth, so the rounding of a coordinate,
# 2e-16, is 2e-12 of the area, and two platforms differ by 1.5e-12.
const BOUND = 1e-11

"""
A text without its layout, and its numbers with decimals: the zone of a time, the midnight of a
date, the quotes, the spaces and the case. The last digit of a number is that of the C library
and of the platform, so the numbers are compared apart.
"""
function read_apart(text)
    text = replace(text, r"(\d\d:\d\d(:\d\d(\.\d+)?)?)[+-]\d\d(?!\d)" => s"\1")
    text = replace(text, r"(\d{4}-\d\d-\d\d) 00:00:00(?!\.)" => s"\1",
                   r"(\d{4}-\d\d-\d\d \d\d:\d\d):00(?!\.)" => s"\1")
    text = replace(text, r"\btrue\b"i => "t", r"\bfalse\b"i => "f", r"[\"\\'\s]" => "")
    numbers = r"(?<![\w.])-?\d+\.\d+(e[-+]?\d+)?(?![\w.])"i
    return lowercase(replace(text, numbers => "#")), [parse(Float64, m.match) for m in eachmatch(numbers, text)]
end

"Whether two texts are one, the first of them to its end where it stops at `...`."
function same_text(answer, text)
    open = endswith(rstrip(answer), "...")
    (left, x), (right, y) = read_apart(open ? rstrip(rstrip(answer), '.') : answer), read_apart(text)
    open && startswith(right, left) && length(y) >= length(x) && ((right, y) = (left, y[1:length(x)]))
    return left == right && all(isapprox.(x, y; rtol=BOUND))
end

# An answer that lists the versions of the libraries tells of the machine, so that their
# names are compared
const VERSIONS = r"^[\w-]+ \d+(\.\d+)+(, [\w-]+ \d+(\.\d+)+)+$"
libraries(text) = [first(split(library)) for library in split(text, ", ")]

"Whether a value is the answer of the manual."
function answers(answer, value)
    answer = strip(replace(answer, "\n" => " ", r"^\(empty string\)$" => ""))
    value === nothing && return isempty(answer) || startswith(uppercase(answer), "NULL")
    if value isa Number && !(value isa Bool)
        number = tryparse(Float64, answer)
        return number !== nothing && isapprox(number, value; rtol=BOUND)
    end
    value isa AbstractString && occursin(VERSIONS, answer) &&
        return occursin(VERSIONS, value) && libraries(answer) == libraries(value)
    srid = occursin("SRID=", answer)
    same_text(answer, written(value, srid)) && return true
    # The rows of a function that answers several
    value isa AbstractVector && return same_text(answer, join(written.(value, srid), " "))
    value isa Union{AbstractString, NamedTuple} && return false
    # Another way of writing the same value
    read = try parse(typeof(value), answer) catch; nothing end
    return read !== nothing && isequal(read, value)
end

"The answer of a call: nothing where an argument is, as a function of SQL answers NULL."
function answer_of(call)
    try
        return Core.eval(@__MODULE__, call)
    catch error
        error isa MethodError && nothing in error.args && return nothing
        error isa LibMEOS.MeosException && return error
        rethrow()
    end
end

"Whether what a call answers or raises is one of the answers of the manual."
outcome(answer, value) = answers(answer, value)
outcome(answer, error::LibMEOS.MeosException) =
    startswith(answer, "ERROR") && same_text(replace(answer, r"^ERROR:\s*" => ""), error.message)

@testset "The examples of the manual" begin
    # The schemas the chapter of the point clouds registers
    dimension(name, position) = (; name, description=nothing, position, interpretation="int32_t",
                                 scale=0.01, offset=0.0, active=true)
    for pcid in (1, 2, 5)
        register_dims(PCSchema, pcid, 4326, "none", [dimension("X", 1), dimension("Y", 2), dimension("Z", 3)])
    end
    for (chapter, statement, stated, call) in EXAMPLES
        value = answer_of(call)
        right = any(answer -> outcome(answer, value), stated)
        # A failure shows the statement, the answer of the manual and that of MEOS
        shown = right ? "" : value isa Exception ? sprint(showerror, value) : written(value, occursin("SRID=", stated[1]))
        @test (chapter, statement, right ? "" : stated[1]) == (chapter, statement, shown)
    end
end
