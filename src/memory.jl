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

# The memory of MEOS in Julia: who releases what a function answers, and how the
# arrays cross. Each public function calls these, as it calls #check_messages.

"""
    Owned{T}

A value MEOS answered, released when Julia collects it, or at once by `finalize`.
It is passed to the functions as the C pointer `T *` it holds, and `value[]` reads
the struct it points to.
"""
mutable struct Owned{T}
    pointer::Ptr{T}
    # The values MEOS reads through this one, which live as long as it does
    const kept::Any
end

"The value a pointer names, which the C function `by` releases, or nothing for NULL."
function adopt(pointer::Ptr{T}, by::Val, kept=nothing) where {T}
    pointer == C_NULL && return nothing
    return finalizer(Owned{T}(pointer, kept)) do owned
        owned.pointer == C_NULL || release(by, owned.pointer)
        owned.pointer = C_NULL
    end
end

"The pointer a value holds, which a value released or given to MEOS has no more."
function held(owned::Owned{T}) where {T}
    owned.pointer == C_NULL &&
        throw(ArgumentError("this $(nameof(T)) was released, or given to MEOS"))
    return owned.pointer
end

"Leave to MEOS a value that it released in a call, or replaced by its result."
give(owned::Owned) = (owned.pointer = C_NULL; nothing)
give(::Union{Ptr, Nothing}) = nothing

Base.getindex(owned::Owned) = GC.@preserve owned unsafe_load(held(owned))

Base.unsafe_convert(::Type{Ptr{T}}, owned::Owned{T}) where {T} = held(owned)
Base.unsafe_convert(::Type{Ptr{Cvoid}}, owned::Owned) = Ptr{Cvoid}(held(owned))

# A temporal value is passed where MEOS takes its subtype, and the other way round:
# the struct of each subtype opens as the one of Temporal
Base.unsafe_convert(::Type{Ptr{Temporal}}, owned::Owned{<:Subtype}) = Ptr{Temporal}(held(owned))
function Base.unsafe_convert(::Type{Ptr{T}}, owned::Owned{Temporal}) where {T<:Subtype}
    owned[].subtype == subtype(T) || throw(ArgumentError("this temporal value is no $(nameof(T))"))
    return Ptr{T}(held(owned))
end

"The array of the pointers of several values, which live as long as it does."
struct Pointers{T}
    pointers::Vector{Ptr{T}}
    kept::Any
end

"The pointers of the values of an array, NULL for `nothing` where MEOS reads it, and
the error of MobilityDB elsewhere."
function pointers(::Type{T}, values, null::Bool=false) where {T}
    read(value) = Base.cconvert(Ptr{T}, value)
    read(::Nothing) = null ? Ptr{T}(C_NULL) :
        throw(ArgumentError("null array element not allowed in this context"))
    kept = Any[read(value) for value in values]
    return Pointers{T}(Ptr{T}[Base.unsafe_convert(Ptr{T}, value) for value in kept], kept)
end

Base.cconvert(::Type{Ptr{Ptr{T}}}, array::Pointers{T}) where {T} = array
Base.unsafe_convert(::Type{Ptr{Ptr{T}}}, array::Pointers{T}) where {T} = pointer(array.pointers)

"The elements of an array as C lays them out."
elements(::Type{T}, values) where {T} = T[Base.cconvert(T, value) for value in values]
elements(::Type{T}, values::Vector{T}) where {T} = values

"A value of MEOS that holds a copy of a struct, which C answered as an element of an array."
function own(value::T) where {T}
    pointer = Ptr{T}(ccall(:jl_malloc, Ptr{Cvoid}, (Csize_t,), sizeof(T)))
    unsafe_store!(pointer, value)
    return adopt(pointer, Val(:meos_free))
end

"The number of elements of an array, 0 for no array."
count_of(values) = length(values)
count_of(::Nothing) = 0

"Refuse arrays that MEOS reads side by side and that differ in length."
function same_length(first, second)
    counts = (count_of(first), count_of(second))
    allequal(counts) || throw(DimensionMismatch("the arrays have $(counts[1]) and $(counts[2]) elements"))
    return nothing
end

"The text MEOS answered, its own copy released."
function take_string(pointer::Ptr{Cchar})
    text = unsafe_string(pointer)
    release(Val(:meos_free), pointer)
    return text
end

"A copy of an array of MEOS, which MEOS keeps."
read_array(pointer::Ptr, count) = copy(unsafe_wrap(Array, pointer, Int(count)))

"The array MEOS answered, its own copy released, or nothing for NULL."
function take_array(pointer::Ptr, count)
    pointer == C_NULL && return nothing
    values = take_elements(read_array(pointer, count))
    release(Val(:meos_free), pointer)
    return values
end

take_elements(values::Vector) = values
take_elements(values::Vector{Ptr{T}}) where {T} = [adopt(value, Val(:meos_free)) for value in values]
take_elements(texts::Vector{Ptr{Cchar}}) =
    [text == C_NULL ? nothing : take_string(text) for text in texts]

"""
    OwnedArray{T}

An array MEOS answered whose elements point to values that are released with it.
"""
mutable struct OwnedArray{T} <: AbstractVector{T}
    pointer::Ptr{T}
    const count::Int
end

"The array a pointer names, which the C function `by` releases given its length."
function OwnedArray(pointer::Ptr{T}, count, by::Val) where {T}
    return finalizer(OwnedArray{T}(pointer, count)) do array
        array.pointer == C_NULL || release(by, array.pointer, Cint(array.count))
        array.pointer = C_NULL
    end
end

give(array::OwnedArray) = (array.pointer = C_NULL; nothing)
Base.cconvert(::Type{Ptr{T}}, array::OwnedArray{T}) where {T} = array
Base.unsafe_convert(::Type{Ptr{T}}, array::OwnedArray{T}) where {T} = array.pointer

Base.size(array::OwnedArray) = (array.pointer == C_NULL ? 0 : array.count,)
function Base.getindex(array::OwnedArray, i::Int)
    checkbounds(array, i)
    return GC.@preserve array unsafe_load(array.pointer, i)
end
