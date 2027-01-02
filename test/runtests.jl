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
using InteractiveUtils: subtypes
using Libdl
using MEOS
using MEOS: LibMEOS
using Test

include("generated/layout.jl")

"The bytes that Julia and MEOS hold, what is no longer used collected."
function held_bytes()
    foreach(_ -> GC.gc(), 1:3)
    return Base.gc_live_bytes()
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

    @testset "The library answers its version" begin
        @test occursin(r"\d+\.\d+", LibMEOS.meos_version())
    end

    @testset "A value is read, asked and written" begin
        temporal = LibMEOS.tint_in("[1@2001-01-01 00:00:00+00, 5@2001-01-03 00:00:00+00]")
        @test LibMEOS.temporal_num_instants(temporal) == 2
        @test LibMEOS.tint_end_value(temporal) == 5
        @test LibMEOS.temporal_out(temporal, 15) == "[1@2001-01-01 00:00:00+00, 5@2001-01-03 00:00:00+00]"
    end

    @testset "An integer of 64 bits keeps every bit" begin
        # The largest value of a tbigint, whose bounding span ends at the next integer
        temporal = LibMEOS.tbigint_in("9223372036854775806@2001-01-01 00:00:00+00")
        @test LibMEOS.tbigint_start_value(temporal) === typemax(Int64) - 1
        @test LibMEOS.temporal_out(temporal, 15) == "9223372036854775806@2001-01-01 00:00:00+00"
    end

    @testset "A struct is read through its pointer" begin
        box = LibMEOS.stbox_in("STBOX X((1,2),(3,4))")[]
        @test (box.xmin, box.ymin, box.xmax, box.ymax) == (1.0, 2.0, 3.0, 4.0)
    end

    @testset "A function without an answer answers nothing" begin
        temporal = LibMEOS.tint_in("[1@2001-01-01, 5@2001-01-03]")
        inside, outside = LibMEOS.timestamptz_in.(("2001-01-02", "2002-01-01"), -1)
        # A value written through a pointer, one answered through one, and a predicate
        # of three answers
        @test LibMEOS.tint_value_at_timestamptz(temporal, inside, true) === Int32(1)
        @test LibMEOS.tint_value_at_timestamptz(temporal, outside, true) === nothing
        @test LibMEOS.temporal_at_timestamptz(temporal, inside) isa LibMEOS.Owned
        @test LibMEOS.temporal_at_timestamptz(temporal, outside) === nothing
        point = LibMEOS.tgeompoint_in("[Point(0 0)@2001-01-01, Point(4 4)@2001-01-03]")
        met, missed = LibMEOS.geom_in.(("Point(2 2)", "Point(9 0)"), -1)
        @test LibMEOS.eintersects_tgeo_geo(point, met) === Cint(1)
        @test LibMEOS.eintersects_tgeo_geo(point, missed) === Cint(0)
        later = LibMEOS.tgeompoint_in("[Point(0 0)@2002-01-01, Point(4 4)@2002-01-03]")
        @test LibMEOS.eintersects_tgeo_tgeo(point, later) === nothing
    end

    @testset "An array crosses as an array" begin
        set = LibMEOS.intset_make([3, 1, 2])
        @test LibMEOS.intset_values(set) == [1, 2, 3]
        temporal = LibMEOS.tint_in("{1@2001-01-01, 5@2001-01-03, 1@2001-01-05}")
        instants = LibMEOS.temporal_instants(temporal)
        @test [LibMEOS.tint_start_value(instant) for instant in instants] == [1, 5, 1]
        # A value of a subtype is a temporal value, and the other way round
        sequence = LibMEOS.tsequence_make(instants, true, true, LibMEOS.DISCRETE, true)
        @test LibMEOS.temporal_eq(sequence, temporal)
        instant = LibMEOS.tint_in("1@2001-01-01")
        @test LibMEOS.temporal_num_instants(
            LibMEOS.tsequence_make([instant], true, true, LibMEOS.STEP, true)) == 1
        @test_throws ArgumentError LibMEOS.tsequence_make([temporal], true, true, LibMEOS.STEP, true)
        @test_throws ArgumentError("null array element not allowed in this context") LibMEOS.tsequence_make(
            [instant, nothing], true, true, LibMEOS.STEP, true)
        # Two arrays answered together, and several read together
        periods, values = LibMEOS.tint_unnest(temporal)
        @test values == [1, 5]
        @test LibMEOS.spanset_num_spans.(periods) == [2, 1]
        x, t = [1.0, 2.0], LibMEOS.timestamptz_in.(["2001-01-01", "2001-01-02"], -1)
        @test LibMEOS.temporal_num_instants(LibMEOS.tpointseq_make_coords(
            x, x, nothing, t, 0, false, true, true, LibMEOS.LINEAR, true)) == 2
        @test_throws DimensionMismatch LibMEOS.tpointseq_make_coords(
            x, [1.0], nothing, t, 0, false, true, true, LibMEOS.LINEAR, true)
        # The pairs of positions of two arrays
        points = LibMEOS.tgeompoint_in.(["Point(0 0)@2001-01-01", "Point(9 9)@2001-01-01"])
        @test LibMEOS.edwithin_tgeoarr_tgeoarr(points, points, 1.0, false) == [(0, 0), (1, 1)]
        bytes = LibMEOS.temporal_as_wkb(temporal, 0)
        @test bytes isa Vector{UInt8}
        @test LibMEOS.temporal_eq(LibMEOS.temporal_from_wkb(bytes), temporal)
    end

    @testset "An argument is nothing where MEOS takes none" begin
        temporal = LibMEOS.tint_in("[1@2001-01-01, 5@2001-01-03]")
        @test_throws MethodError LibMEOS.temporal_num_instants(nothing)
        @test_throws MethodError LibMEOS.temporal_num_instants(LibMEOS.intset_make([1]))
        # MEOS replaces the state it is given, which the caller holds no more
        first = LibMEOS.tnumber_extent_transfn(nothing, temporal)
        state = LibMEOS.tnumber_extent_transfn(first, LibMEOS.tint_in("9@2001-01-05"))
        @test (state[].span.lower, state[].span.upper) == (1, 10)
        @test_throws ArgumentError first[]
        # An array MEOS frees is one of its own
        raster = LibMEOS.raster_make_empty(2, 2, 0.0, 0.0, 1.0, -1.0, 0.0, 0.0, 0)
        raster = LibMEOS.raster_add_band(raster, 1, "8BUI", 7.0, 0.0, false)
        pixels = LibMEOS.raster_pixel_as_points(raster, 1, false)
        @test length(pixels) == 4
        @test_throws TypeError LibMEOS.pixel_arr_free(collect(pixels))
        LibMEOS.pixel_arr_free(pixels)
        @test isempty(pixels)
        finalize(temporal)
        @test_throws ArgumentError LibMEOS.temporal_num_instants(temporal)
    end

    @testset "What MEOS answers is released" begin
        instants = join(("$(i % 7)@2001-01-01 00:00:$(lpad(i, 2, '0'))" for i in 0:59), ", ")
        temporal = LibMEOS.tint_in("[$instants]")
        texts = LibMEOS.textset_in("{\"$(repeat('a', 500))\", \"$(repeat('b', 500))\"}")
        raster = LibMEOS.raster_make_empty(40, 40, 0.0, 0.0, 1.0, -1.0, 0.0, 0.0, 0)
        raster = LibMEOS.raster_add_band(raster, 1, "8BUI", 1.0, 0.0, false)
        answered = [
            "a value" => () -> LibMEOS.temporal_copy(temporal),
            "a text" => () -> LibMEOS.temporal_out(temporal, 15),
            "an array of values" => () -> LibMEOS.temporal_timestamps(temporal),
            "an array of pointers" => () -> LibMEOS.temporal_instants(temporal),
            "two arrays" => () -> LibMEOS.tint_unnest(temporal),
            "the bytes of a value" => () -> LibMEOS.temporal_as_wkb(temporal, 0),
            "a value written through a pointer" => () -> LibMEOS.textset_value_n(texts, 1),
            "an array released with its elements" => () -> LibMEOS.raster_pixel_as_points(raster, 1, false),
            "a value released by its own function" => () -> LibMEOS.rtree_create_stbox(),
            "a state that MEOS replaces" => () ->
                LibMEOS.tint_tmax_transfn(LibMEOS.tint_tmax_transfn(nothing, temporal), temporal),
        ]
        for (kind, call) in answered
            @test call() !== nothing
            before = held_bytes()
            foreach(_ -> call(), 1:1000)
            # An answer takes more than 100 bytes, so a thousand kept ones show
            @test (kind, held_bytes() - before < 50_000) == (kind, true)
        end
    end

    @testset "A million calls leave the memory where it was" begin
        text = "[1@2001-01-01, 2@2001-01-02, 3@2001-01-03, 4@2001-01-04, 5@2001-01-05]"
        call() = LibMEOS.tint_in(text)
        resident() = parse(Int, match(r"VmRSS:\s+(\d+)", read("/proc/self/status", String))[1])
        foreach(_ -> call(), 1:100_000)
        before = resident()
        foreach(_ -> call(), 1:1_000_000)
        # In kB. A million values take more than 300 MB, and nothing here asks Julia
        # to collect them
        @test resident() - before < 100_000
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
    end

    @testset "A warning and a notice are logged" begin
        @test_logs (:warn, "careful") LibMEOS.meos_error(Cint(LibMEOS.MEOS_WARNING), 0, "careful")
        @test_logs (:info, "by the way") LibMEOS.meos_error(Cint(LibMEOS.MEOS_NOTICE), 0, "by the way")
    end

    @testset "Each task reads its own errors" begin
        outcomes = map(1:200) do i
            Threads.@spawn try
                temporal = LibMEOS.tint_in(isodd(i) ? "$i@2001-01-01" : "wrong $i")
                LibMEOS.tint_start_value(temporal)
            catch e
                e
            end
        end .|> fetch
        @test all(outcomes[i] == i for i in 1:2:200)
        @test all(occursin("wrong $i", outcomes[i].message) for i in 2:2:200)
        @test LibMEOS.PENDING[] == 0
    end

    include("objects.jl")
    include("hosts.jl")
    include("manual.jl")
end
