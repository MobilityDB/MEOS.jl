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

using Aqua
using Libdl
using MEOS
using MEOS: LibMEOS
using Test

include("generated/layout.jl")

"The text of a temporal value, MEOS's own copy of it freed."
function text(temporal)
    size = Ref{Csize_t}(0)
    pointer = LibMEOS.temporal_out(temporal, 15, size)
    answer = unsafe_string(pointer)
    LibMEOS.meos_free(pointer)
    # The size counts the null byte that ends the text
    @test size[] == sizeof(answer) + 1
    return answer
end

@testset "MEOS.jl" begin
    @testset "Aqua" begin
        Aqua.test_all(MEOS)
    end

    @testset "The structs are laid out as in C" begin
        for (type, size, offsets) in LAYOUT
            @test (type, sizeof(type)) == (type, size)
            @test (type, [Int(fieldoffset(type, i)) for i in 1:fieldcount(type)]) ==
                  (type, offsets)
        end
    end

    @testset "The library has every function" begin
        library = dlopen(LibMEOS.libmeos)
        written = mapreduce(vcat, readdir(joinpath(@__DIR__, "..", "src", "generated"); join=true)) do file
            [match[1] for match in eachmatch(r"@ccall libmeos\.(\w+)\(", read(file, String))]
        end
        @test length(written) > 5000
        @test allunique(written)
        @test filter(name -> dlsym(library, name; throw_error=false) === nothing, written) == []
        @test filter(name -> !isdefined(LibMEOS, Symbol(name)), written) == []
    end

    @testset "A value is read, asked and written" begin
        temporal = LibMEOS.tint_in("[1@2001-01-01 00:00:00+00, 5@2001-01-03 00:00:00+00]")
        @test LibMEOS.temporal_num_instants(temporal) == 2
        @test LibMEOS.tint_end_value(temporal) == 5
        @test text(temporal) == "[1@2001-01-01 00:00:00+00, 5@2001-01-03 00:00:00+00]"
        LibMEOS.meos_free(temporal)
    end

    @testset "An integer of 64 bits keeps every bit" begin
        # The largest value of a tbigint, whose bounding span ends at the next integer
        temporal = LibMEOS.tbigint_in("9223372036854775806@2001-01-01 00:00:00+00")
        @test LibMEOS.tbigint_start_value(temporal) === typemax(Int64) - 1
        @test text(temporal) == "9223372036854775806@2001-01-01 00:00:00+00"
        LibMEOS.meos_free(temporal)
    end

    @testset "A struct is read through its pointer" begin
        pointer = LibMEOS.stbox_in("STBOX X((1,2),(3,4))")
        box = unsafe_load(pointer)
        @test (box.xmin, box.ymin, box.xmax, box.ymax) == (1.0, 2.0, 3.0, 4.0)
        LibMEOS.meos_free(pointer)
    end

    @testset "An error is raised as the exception of its code" begin
        @test_throws LibMEOS.MeosTextInputException LibMEOS.tint_in("abc")
        @test LibMEOS.meos_errno() == 0
        error = try
            LibMEOS.meos_error(Cint(LibMEOS.MEOS_ERROR), Cint(LibMEOS.MEOS_ERR_INVALID_ARG), "100%s of it")
        catch e
            e
        end
        @test error isa LibMEOS.MeosInvalidArgException
        @test sprint(showerror, error) == "MeosInvalidArgException: 100%s of it"
        # An error leaves nothing behind for the next call
        temporal = LibMEOS.tint_in("1@2001-01-01")
        @test LibMEOS.temporal_num_instants(temporal) == 1
        LibMEOS.meos_free(temporal)
    end

    @testset "A warning and a notice are logged" begin
        @test_logs (:warn, "careful") LibMEOS.meos_error(Cint(LibMEOS.MEOS_WARNING), 0, "careful")
        @test_logs (:info, "by the way") LibMEOS.meos_error(Cint(LibMEOS.MEOS_NOTICE), 0, "by the way")
    end

    @testset "Each task reads its own errors" begin
        outcomes = map(1:200) do i
            Threads.@spawn try
                temporal = LibMEOS.tint_in(isodd(i) ? "$i@2001-01-01" : "wrong $i")
                value = LibMEOS.tint_start_value(temporal)
                LibMEOS.meos_free(temporal)
                value
            catch e
                e
            end
        end .|> fetch
        @test all(outcomes[i] == i for i in 1:2:200)
        @test all(occursin("wrong $i", outcomes[i].message) for i in 2:2:200)
        @test LibMEOS.PENDING[] == 0
    end
end
