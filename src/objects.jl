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

# How a value of the object layer crosses to the C layer and back. The methods of
# src/generated/objects call #answered, #rows, #row, #record and #aggregate, as the
# functions of the C layer call #adopt and #take_array. The object layer defines its own
# `values`, `length` or `union`, so what is meant of Base is written with its name.

using .LibMEOS: Owned, held

# A value is passed where MEOS takes a pointer to it
Base.cconvert(::Type{Ptr{T}}, value::Object) where {T} = value.owned
LibMEOS.give(value::Object) = LibMEOS.give(value.owned)

const AnyTemporal = Union{LibMEOS.Temporal, LibMEOS.TInstant, LibMEOS.TSequence, LibMEOS.TSequenceSet}

"The value of the object layer over a value of the C layer, of the class its header names."
function wrap(owned::Owned{<:AnyTemporal})
    header = GC.@preserve owned unsafe_load(Ptr{LibMEOS.Temporal}(held(owned)))
    return TEMPORAL[Int(header.temptype), Int(header.subtype)](owned)
end
wrap(owned::Owned{LibMEOS.Set}) = SET[Int(owned[].settype)](owned)
wrap(owned::Owned{LibMEOS.Span}) = SPAN[Int(owned[].spantype)](owned)
wrap(owned::Owned{LibMEOS.SpanSet}) = SPANSET[Int(owned[].spansettype)](owned)
wrap(owned::Owned{LibMEOS.GSERIALIZED}) =
    (owned[].gflags & LibMEOS.LWFLAG_GEODETIC == 0 ? Geometry : Geography)(owned)
wrap(owned::Owned{LibMEOS.Interval}) = Interval(owned)
# A struct without a class is its own value
wrap(owned::Owned) = owned[]
# An element of an array of structs, which the value of its class copies
wrap(value) = wrap(LibMEOS.own(value))

"""
The reader of a value of a class from its bytes, which state its type: a value of
another class is refused, as `ensure_wkb_type` of MobilityDB refuses it.
"""
value_of(class) = function (owned)
    value = wrap(owned)
    value isa class && return value
    throw(LibMEOS.MeosWKBInputException("Invalid type in WKB string: $(typeof(value)), expected $class"))
end

"The string of a text, and the text of a string or of each of them."
text_of(owned::Owned) = LibMEOS.take_string(LibMEOS.text_to_cstring(owned))
texts(string::AbstractString) = LibMEOS.cstring_to_text(string)
texts(strings::AbstractVector) = Any[texts(string) for string in strings]
texts(::Nothing) = nothing

"The structs of an array whose elements state the fields by name, and the texts they point to."
struct LaidOut{T} <: AbstractVector{T}
    structs::Vector{T}
    texts::Vector{Any}
end
Base.size(array::LaidOut) = Base.size(array.structs)
Base.getindex(array::LaidOut, i::Int) = array.structs[i]
LibMEOS.elements(::Type{T}, array::LaidOut{T}) where {T} = array
Base.cconvert(::Type{Ptr{T}}, array::LaidOut{T}) where {T} = array
Base.unsafe_convert(::Type{Ptr{T}}, array::LaidOut{T}) where {T} = Base.pointer(array.structs)

function laid_out(::Type{T}, elements) where {T}
    texts = Any[]
    field(value, ::Type) = value
    field(::Nothing, ::Type{Ptr{Cchar}}) = Ptr{Cchar}(C_NULL)
    function field(value::AbstractString, ::Type{Ptr{Cchar}})
        push!(texts, Base.cconvert(Cstring, value))
        return Ptr{Cchar}(Base.unsafe_convert(Cstring, texts[end]))
    end
    structs = T[T((field(getproperty(element, name), fieldtype(T, name)) for name in fieldnames(T))...)
                for element in elements]
    return LaidOut{T}(structs, texts)
end

"Read what the C layer answers, or each element of it, and `nothing` as no answer."
answered(read, answer) = read(answer)
answered(read, ::Nothing) = nothing
answered(read, answers::AbstractVector) = [answered(read, answer) for answer in answers]
answered(read::Tuple, answers::Tuple) = Base.map(answered, read, answers)
answered(read::Tuple, ::Nothing) = nothing

"The numbers of an array, `nothing` for the one that stands for NULL in SQL."
numbers(answers::AbstractVector, null) = [number == null ? nothing : number for number in answers]
numbers(::Nothing, null) = nothing

"The answer of a predicate of MEOS, which is negative where it has none."
truth(answer::Integer) = answer < 0 ? nothing : answer != 0

"The rows of arrays that MEOS answers side by side, each made from its number and its values."
rows(make, answers::Tuple) =
    [make(i, Base.map(answer -> answer[i], answers)...) for i in Base.eachindex(answers[1])]
rows(make, answer) = rows(make, (answer,))
rows(make, ::Nothing) = nothing

"The one row of a function that answers one."
row(make, answers::Tuple) = make(1, answers...)
row(make, answer) = make(1, answer)
row(make, ::Nothing) = nothing

"The values a function answers, under the names the catalog gives them."
record(names, answers) = NamedTuple{names}(answers)
record(names, ::Nothing) = nothing

"The aggregate of the values, `nothing` passed over as a NULL row of SQL."
function aggregate(step, finish, values)
    state = nothing
    for value in values
        value === nothing || (state = step(state, value))
    end
    return state === nothing ? nothing : finish(state)
end

"The elements of a matrix row by row, as MEOS reads a block, with `null` for `nothing`."
by_rows(block::AbstractMatrix, null) = [something(value, null) for value in Base.vec(Base.permutedims(block))]
by_rows(::Nothing, null) = nothing

null_elements(block::AbstractMatrix) = [value === nothing for value in Base.vec(Base.permutedims(block))]

"The block of rows that MEOS answers row by row, `nothing` where an element is NULL."
block((values, nulls), columns) =
    Base.permutedims(Base.reshape([null ? nothing : value for (value, null) in zip(values, nulls)], Int(columns), :))
block(::Nothing, columns) = nothing

side(block::AbstractMatrix, dimension) = Base.size(block, dimension)
side(::Nothing, dimension) = 0

Base.parse(::Type{T}, text::AbstractString) where {T<:Object} = from_text(T, text)

# The text of a value is the one of `asText`, in `string`, in `print` and at the prompt
function Base.show(io::IO, value::Object)
    text = hasmethod(as_text, Tuple{typeof(value)}) ? as_text(value) : nothing
    return Base.print(io, something(text, nameof(typeof(value))))
end
