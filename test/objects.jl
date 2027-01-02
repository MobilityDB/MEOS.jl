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

# The object layer, in the test set of runtests.jl.

include("generated/members.jl")

const PCPOINT = "0101000000640000006400000064000000"
const PCPATCH = "01010000000000000002000000640000006400000064000000C8000000C8000000C8000000"

# A text of a value of each class under Collection, Box and Value
const TEXTS = Dict(
    IntSet => "{1, 2, 3}", BigIntSet => "{1, 2, 3}", FloatSet => "{1.5, 2.5}", TextSet => "{\"a\", \"b\"}",
    DateSet => "{2001-01-01, 2001-01-03}", TsTzSet => "{2001-01-01, 2001-01-03}",
    IntSpan => "[1, 5)", BigIntSpan => "[1, 5)", FloatSpan => "[1.5, 2.5]",
    DateSpan => "[2001-01-01, 2001-01-03)", TsTzSpan => "[2001-01-01, 2001-01-03)",
    IntSpanSet => "{[1, 3), [5, 7)}", BigIntSpanSet => "{[1, 3), [5, 7)}", FloatSpanSet => "{[1.5, 2.5], (3, 4]}",
    DateSpanSet => "{[2001-01-01, 2001-01-03), [2001-01-05, 2001-01-07)}",
    TsTzSpanSet => "{[2001-01-01, 2001-01-03), [2001-01-05, 2001-01-07)}",
    TBox => "TBOXINT XT([1, 5),[2001-01-01, 2001-01-03])", STBox => "STBOX X((1,2),(3,4))",
    TPCBox => "TPCBOX(ZT(((1,1,1),(2,2,2)),[2001-01-01, 2001-01-03]), 1)",
    Geometry => "Point(1 1)", Geography => "Point(1 1)", GeomSet => "{\"Point(1 1)\", \"Point(2 2)\"}",
    GeogSet => "{\"Point(1 1)\", \"Point(2 2)\"}",
    CBuffer => "Cbuffer(Point(1 1),0.5)", CBufferSet => "{\"Cbuffer(Point(1 1),0.5)\", \"Cbuffer(Point(2 2),0.5)\"}",
    NPoint => "NPoint(1,0.5)", NPointSet => "{\"NPoint(1,0.5)\", \"NPoint(2,0.5)\"}", NSegment => "NSegment(1,0.5,0.7)",
    Pose => "Pose(Point(1 1),0.5)", PoseSet => "{\"Pose(Point(1 1),0.5)\", \"Pose(Point(2 2),0.5)\"}",
    PoseChain => "PoseChain(Pose(Point(0 0),0),Pose(Point(1 1),0.5))", PoseChainSet => "{\"PoseChain(Pose(Point(0 0),0))\"}",
    H3Index => "831c02fffffffff", H3IndexSet => "{831c02fffffffff}",
    Quadbin => "480fffffffffffff", QuadbinSet => "{480fffffffffffff}", S2Cell => "47c3c3", S2CellSet => "{47c3c3}",
    Jsonb => "{\"a\": 1}", JsonPath => "\$.\"a\"", JsonbSet => "{\"{\\\"a\\\": 1}\", \"{\\\"b\\\": 1}\"}",
    PCPoint => PCPOINT, PCPointSet => "{$PCPOINT}", PCPatch => PCPATCH, PCPatchSet => "{$PCPATCH}",
)

# The text of a base value of each temporal class, and what comes before the instants
const BASES = Dict(
    TBool => "true", TInt => "1", TBigInt => "1", TFloat => "1.5", TText => "\"a\"", TJsonb => "\"{\\\"a\\\": 1}\"",
    TGeomPoint => "Point(1 1)", TGeogPoint => "Point(1 1)", TGeometry => "Point(1 1)", TGeography => "Point(1 1)",
    TCBuffer => "Cbuffer(Point(1 1),0.5)", TNPoint => "NPoint(1,0.5)", TPose => "Pose(Point(1 1),0.5)",
    TPoseChain => "PoseChain(Pose(Point(0 0),0),Pose(Point(1 1),0.5))", TRGeometry => "Pose(Point(1 1),0.5)",
    TH3Index => "831c02fffffffff", TQuadbin => "480fffffffffffff", TS2Cell => "47c3c3",
    TPCPoint => PCPOINT, TPCPatch => PCPATCH,
)
const BEFORE = Dict(TRGeometry => "Polygon((0 0,1 0,1 1,0 1,0 0));")

"The classes under a class that have none under them."
leaves(class) = isabstracttype(class) ? mapreduce(leaves, vcat, subtypes(class); init=[]) : [class]

"Whether Julia infers that a method answers a pointer, or an array or a row of them."
function answers_pointer(method)
    arguments = Base.unwrap_unionall(method.sig).parameters
    holds(T) = T isa Union ? holds(T.a) || holds(T.b) :
               T isa DataType && (T <: Ptr || T <: Union{AbstractArray, NamedTuple} && any(holds, T.parameters))
    return any(holds, Base.return_types(arguments[1].instance, Tuple{arguments[2:end]...}))
end

"The classes a text is read as."
read_from_text(class) = hasmethod(from_text, Tuple{Type{class}, String})

@testset "The object layer" begin
    # A point is read with its schema, three dimensions of four bytes
    dimension(name, position) = (; name, description=nothing, position, interpretation="int32_t",
                                 scale=1.0, offset=0.0, active=true)
    @test register_dims(PCSchema, 1, 0, "none", [dimension("X", 1), dimension("Y", 2), dimension("Z", 3)])

    @testset "No two methods take one call, and each name is exported" begin
        @test detect_ambiguities(MEOS) == []
        @test METHODS > 6000
        @test [name for name in names(MEOS) if !isdefined(MEOS, name)] == []
        @test :at_tstzspan in names(MEOS) && :TInt in names(MEOS)
        # What Julia means by a name is not replaced
        @test !(:length in names(MEOS)) && length([1, 2]) == 2
    end

    @testset "A value of each class is read from its text and written" begin
        classes = filter(read_from_text, leaves(MEOS.Object))
        @test setdiff(classes, keys(TEXTS), [TimestampTz, MEOS.Date, Interval]) == []
        for (class, text) in TEXTS
            value = parse(class, text)
            @test typeof(value) === class
            again = parse(class, string(value))
            @test string(again) == string(value)
            hasmethod(MEOS.eq, Tuple{class, class}) && @test value == again && hash(value) == hash(again)
        end
    end

    @testset "A temporal value has the class of its type and of its subtype" begin
        temporal = [class for class in subtypes(TSpatial) ∪ subtypes(TGeo) ∪ subtypes(TPoint) ∪ subtypes(TCellIndex) ∪
                    subtypes(TNumber) ∪ subtypes(MEOS.TAlpha) if read_from_text(class)]
        @test setdiff(temporal, keys(BASES)) == []
        for (class, base) in BASES, (subtype, text) in (
                TInstant => "$base@2001-01-01", TSequence => "[$base@2001-01-01, $base@2001-01-03]",
                TSequenceSet => "{[$base@2001-01-01, $base@2001-01-03], [$base@2001-01-05, $base@2001-01-07]}")
            value = parse(class, get(BEFORE, class, "") * text)
            @test value isa class && value isa subtype
            again = parse(class, string(value))
            @test again == value && hash(again) == hash(value)
        end
    end

    @testset "The binary and the JSON forms are read back" begin
        for class in (TInt, TFloat, TGeomPoint, TCBuffer)
            value = parse(class, "$(BASES[class])@2001-01-01")
            @test from_binary(class, as_binary(value)) == value
            @test from_hexwkb(class, as_hexwkb(value)) == value
            @test from_binary(class, as_binary(value, "XDR")) == value
        end
        span = parse(FloatSpanSet, "{[1, 2], [4, 5]}")
        @test as_hexwkb(span, "XDR") ==
              "00000E00000002033FF000000000000040000000000000000340100000000000004014000000000000"
        @test as_hexwkb(span) == as_hexwkb(span, "") && as_binary(span, "ndr") == hex2bytes(as_hexwkb(span, "NDR"))
        @test_throws MeosInvalidArgValueException as_hexwkb(span, "big")
        number = parse(TInt, "[1@2001-01-01, 3@2001-01-03]")
        @test from_mfjson(TInt, as_mfjson(number)) == number
        span = parse(IntSpan, "[1, 5)")
        @test from_hexwkb(IntSpan, as_hexwkb(span)) == span
    end

    @testset "The bytes of a value of another type are refused" begin
        bool, span = parse(TBool, "t@2001-01-01"), parse(TsTzSpan, "[2001-01-01, 2001-01-03)")
        @test_throws MeosWKBInputException("Invalid type in WKB string: TBoolInst, expected TInt") from_hexwkb(
            TInt, as_hexwkb(bool))
        @test_throws MeosWKBInputException from_binary(FloatSpan, as_binary(span))
        @test_throws MeosWKBInputException from_binary(IntSet, as_binary(parse(FloatSet, "{1, 2}")))
        @test_throws MeosWKBInputException from_hexwkb(TInt, as_hexwkb(span))
        @test from_hexwkb(MEOS.Temporal, as_hexwkb(bool)) == bool && from_binary(MEOS.Span, as_binary(span)) == span
    end

    @testset "The text of a value is the one of asText" begin
        # mobilitydb: SELECT asText(...), asEWKT(...)
        point = parse(TGeomPoint, "SRID=4326;[Point(1 1)@2001-01-01, Point(2 2)@2001-01-02]")
        @test string(point) == "[POINT(1 1)@2001-01-01 00:00:00+00, POINT(2 2)@2001-01-02 00:00:00+00]"
        @test as_ewkt(point) == "SRID=4326;" * string(point)
        @test as_text(parse(TFloat, "1.23456789@2001-01-01"), 3) == "1.235@2001-01-01 00:00:00+00"
        @test sprint(show, parse(IntSpan, "[1, 5)")) == "[1, 5)"
        # A value without a text is shown by its class
        @test string(create_intspan(RTree)) == "RTree"
    end

    @testset "An array of values is written as an array of texts" begin
        points = parse.(Geometry, ["SRID=4326;Point(1 1)", "SRID=4326;Point(2.55 2)"])
        @test as_text_array(MEOS.Geo, points) == ["POINT(1 1)", "POINT(2.55 2)"]
        @test as_ewkt_array(MEOS.Geo, points, 0) == ["SRID=4326;POINT(1 1)", "SRID=4326;POINT(3 2)"]
        trips = [parse(TGeomPoint, "Point(1 1)@2001-01-01"), parse(TCBuffer, "Cbuffer(Point(1 1),0.5)@2001-01-01")]
        @test as_text_array(TSpatial, trips) == as_text.(trips) && as_ewkt_array(TSpatial, trips) == as_ewkt.(trips)
    end

    @testset "An operand stands on either side" begin
        span, number = parse(IntSpan, "[1, 5)"), parse(TInt, "[1@2001-01-01, 3@2001-01-03]")
        @test MEOS.contains(span, 3) && contained(3, span)
        @test !MEOS.contains(span, 5) && adjacent(span, 5) && adjacent(5, span)
        @test string(1 + number) == string(number + 1) == "[2@2001-01-01 00:00:00+00, 4@2001-01-03 00:00:00+00]"
        @test string(10 - number) == "[9@2001-01-01 00:00:00+00, 7@2001-01-03 00:00:00+00]"
        @test string(number - 1) == "[0@2001-01-01 00:00:00+00, 2@2001-01-03 00:00:00+00]"
        @test before(parse(TsTzSpan, "[2001-01-01, 2001-01-02)"), parse(TsTzSpan, "[2001-01-03, 2001-01-04)"))
    end

    @testset "A predicate is ever, always or temporal" begin
        number = parse(TInt, "[1@2001-01-01, 3@2001-01-03]")
        @test e_equal(number, 3) === true && a_equal(number, 3) === false
        @test string(t_equal(number, 3)) == "[f@2001-01-01 00:00:00+00, t@2001-01-03 00:00:00+00]"
        @test ever_equal === e_equal && always_equal(number, 1) === false
        # Two points that share no time have no answer
        near, later = parse.(TGeomPoint, ("[Point(0 0)@2001-01-01, Point(4 4)@2001-01-03]", "Point(0 0)@2002-01-01"))
        @test e_intersects(near, parse(Geometry, "Point(2 2)")) === true
        @test e_intersects(parse(Geometry, "Point(9 0)"), near) === false
        @test e_intersects(near, later) === nothing
    end

    @testset "Values compare, sort and are keys" begin
        spans = parse.(IntSpan, ["[3, 5)", "[1, 5)", "[1, 2)"])
        @test string.(sort(spans)) == ["[1, 2)", "[1, 5)", "[3, 5)"]
        @test spans[1] > spans[2] && spans[1] != spans[2] && spans[2] >= spans[3]
        @test Dict(spans[1] => 7)[parse(IntSpan, "[3, 5)")] == 7
        days = parse(Interval, "1 day"), parse(Interval, "24 hours"), parse(Interval, "25 hours")
        @test days[1] == days[2] && hash(days[1]) == hash(days[2]) && days[2] < days[3]
        @test parse(TimestampTz, "2001-01-01") < parse(TimestampTz, "2001-01-02")
        @test string(parse(MEOS.Date, "2001-01-01")) == "2001-01-01"
    end

    @testset "A collection has a length and members, and a value a copy" begin
        set, spans = parse(IntSet, "{1, 3, 5}"), parse(IntSpanSet, "{[1, 3), [5, 7)}")
        @test length(set) == 3 && length(spans) == 2
        @test 3 in set && !(4 in set) && 5 in spans && parse(IntSpan, "[5, 6)") in spans
        @test copy(set) == set && copy(set) !== set
    end

    @testset "An argument has the default of SQL" begin
        number = parse(TInt, "[1@2001-01-01, 3@2001-01-03]")
        @test string(make(IntSpan, 1, 5)) == "[1, 5)" && string(make(IntSpan, 1, 5, true, true)) == "[1, 6)"
        day = parse(Interval, "1 day")
        @test string.(getproperty.(time_split(number, day), :time)) ==
              ["2001-01-01 00:00:00+00", "2001-01-02 00:00:00+00", "2001-01-03 00:00:00+00"]
        instants = [make(TIntInst, i, parse(TimestampTz, "2001-01-0$i")) for i in 1:3]
        @test subtype(make(TSequence, instants, true, true, "discrete", true)) == "Sequence"
        @test_throws MeosException make(TSequence, instants, true, true, "no such one", true)
    end

    @testset "A text is answered as one of Julia" begin
        words = parse(TText, "{[A@2001-01-01, B@2001-01-02], [C@2001-01-03, E@2001-01-05]}")
        @test (min_value(words), max_value(words), start_value(words), value_n(words, 2)) == ("A", "E", "A", "B")
        @test MEOS.values(words) == ["A", "B", "C", "E"] && unnest(words)[1].value == "A"
        @test MEOS.values(parse(TextSet, "{\"highway\", \"car\"}")) == ["car", "highway"]
        @test object_field_text(parse(Jsonb, "{\"a\": \"b\"}"), "a") == "b"
    end

    @testset "No method answers a pointer of C" begin
        pointers = [method for name in MEOS.EXPORTS for method in methods(getfield(MEOS, name))
                    if getfield(MEOS, name) isa Function && method.module === MEOS && answers_pointer(method)]
        @test pointers == []
    end

    @testset "Rows, records and blocks" begin
        number = parse(TInt, "{1@2001-01-01, 5@2001-01-03, 1@2001-01-05}")
        pairs = unnest(number)
        @test [row.value for row in pairs] == [1, 5]
        @test string(pairs[2].time) == "{[2001-01-03 00:00:00+00, 2001-01-03 00:00:00+00]}"
        circle = minimum_bounding_radius(parse(Geometry, "Linestring(0 0,2 0)"))
        @test string(circle.center) == "POINT(1 0)" && circle.radius == 1
        path = dyn_time_warp_path(parse(TFloat, "{1@2001-01-01, 2@2001-01-02}"), parse(TFloat, "{1@2001-01-01, 2@2001-01-02}"))
        @test (path[1].i, path[1].j) isa Tuple{Integer, Integer}
        @test MEOS.by_rows([1 nothing; 3 4], 0) == [1, 0, 3, 4] && MEOS.null_elements([1 nothing; 3 4]) == [0, 1, 0, 0]
        @test isequal(MEOS.block(([1, 2, 3, 4, 5, 6], Bool[0, 1, 0, 0, 0, 0]), Int32(3)), [1 nothing 3; 4 5 6])
    end

    @testset "An argument takes the type SQL states" begin
        point = parse(TGeomPoint, "[Point(1 1)@2001-01-01, Point(2 2)@2001-01-02]")
        number = parse(TFloat, "[1@2001-01-01, 2@2001-01-02]")
        @test as_text(make(TCBuffer, point, number)) ==
              "[Cbuffer(POINT(1 1),1)@2001-01-01 00:00:00+00, Cbuffer(POINT(2 2),2)@2001-01-02 00:00:00+00]"
        @test as_text(make(TPose, point, number)) ==
              "[Pose(POINT(1 1),1)@2001-01-01 00:00:00+00, Pose(POINT(2 2),2)@2001-01-02 00:00:00+00]"
        @test_throws MethodError make(TPose, number, point)
        cell = child_pos_to_cell(parse(TBigInt, "0@2001-01-01"), parse(TH3Index, "871fa44a8ffffff@2001-01-01"), 8)
        @test string(cell) == "881fa44a81fffff@2001-01-01 00:00:00+00"
    end

    @testset "A function composed of others" begin
        pose = parse(TPose, "[Pose(Point(0 0),0)@2001-01-01, Pose(Point(4 4),0)@2001-01-05]")
        area = parse(Geometry, "Polygon((1 1,1 2,2 2,2 1,1 1))")
        # The cast of an argument, where the function called refuses the type itself
        @test e_intersects(pose, area) && e_intersects(area, pose) && !a_intersects(pose, area)
        @test e_dwithin(pose, area, 1.0) && !e_intersects(pose, parse(Geometry, "Point(9 9)"))
        cell = parse(TQuadbin, "48a6227affffffff@2001-01-01")
        @test e_intersects(cell, cell)
        @test as_text(convex_hull(pose)) == "LINESTRING(0 0,4 4)"
        # A value the composition states, and arguments gathered into an array
        @test string(stbox_t(STBox, parse(TimestampTz, "2001-01-01"))) ==
              "STBOX T([2001-01-01 00:00:00+00, 2001-01-01 00:00:00+00])"
        @test hasmethod(make, Tuple{Type{PCPoint}, Int, Float64, Float64})
        # The type of the argument is restored in the answer, in a row too
        parts = space_split(pose, 2.0)
        @test [as_text(row.point) for row in parts] == ["POINT(0 0)", "POINT(2 2)", "POINT(4 4)"]
        @test all(row.tpose isa TPose for row in parts)
        @test as_text(parts[3].tpose) == "{[Pose(POINT(4 4),0)@2001-01-05 00:00:00+00]}"
    end

    @testset "Each SQL signature is a call" begin
        point = parse(TGeomPoint, "[Point(0 0)@2001-01-01, Point(4 0)@2001-01-05]")
        @test [as_text(row.point) for row in space_split(point, 2.0)] == ["POINT(0 0)", "POINT(2 0)", "POINT(4 0)"]
        @test space_boxes(point, 2.0) == space_boxes(point, 2.0, 0, 0)
        @test as_text(scale(parse(Geometry, "Point(1 2)"), 2, 3)) == "POINT(2 6)"
        @test string(make(STBox, 1, 2, 3, 4)) == "STBOX X((1,3),(2,4))"
        # The value of the others depends on the type
        crs(value) = occursin("\"crs\"", as_geo_json(value))
        @test crs(parse(Geometry, "SRID=3812;Point(1 2)")) && !crs(parse(Geography, "Point(1 2)"))
        float, int = parse(TFloat, "2@2001-01-02"), parse(TInt, "2@2001-01-02")
        @test string(append_tinstant(parse(TFloat, "1@2001-01-01"), float)) ==
              "[1@2001-01-01 00:00:00+00, 2@2001-01-02 00:00:00+00]"
        @test string(append_tinstant(parse(TInt, "1@2001-01-01"), int)) ==
              "[1@2001-01-01 00:00:00+00, 2@2001-01-02 00:00:00+00]"
        @test as_tsequence(float) isa TFloatSeq
        # An array of values: the default follows the class of its elements
        floats = [parse(TFloat, "1@2001-01-01"), parse(TFloat, "3@2001-01-03")]
        @test make(TSequence, floats) == parse(TFloat, "[1@2001-01-01, 3@2001-01-03]")
        ints = [parse(TInt, "1@2001-01-01"), parse(TInt, "3@2001-01-03")]
        @test make(TSequence, ints) == parse(TInt, "[1@2001-01-01, 3@2001-01-03]")
        @test make(TSequence, floats, "discrete") == parse(TFloat, "{1@2001-01-01, 3@2001-01-03}")
        # The time at a place, and the place alone
        halted = parse(TGeomPoint, "[Point(0 0)@2001-01-01, Point(0 0)@2001-01-03, Point(9 9)@2001-01-04]")
        @test stops(halted, from_text(Interval, "1 day")) == stops(halted, 0.0, from_text(Interval, "1 day"))
    end

    @testset "The number that stands for NULL in an array answers nothing" begin
        points = [parse(Geometry, text) for text in ("Point(0 0)", "Point(0 1)", "Point(9 9)")]
        @test cluster_dbscan(Geo, points, 2, 2) == [0, 0, nothing]
    end

    @testset "An array whose elements are the columns is one row" begin
        @test quaternion(parse(Pose, "Pose(Point Z(1 1 1), 0, 0, 0, 1)")) == (w = 0.0, x = 0.0, y = 0.0, z = 1.0)
        @test ypr(parse(Pose, "Pose(Point(1 1), 0.5)")) == (yaw = 0.5, pitch = 0.0, roll = 0.0)
    end

    @testset "An aggregate passes over nothing" begin
        number = parse(TInt, "[1@2001-01-01, 3@2001-01-03]")
        other = parse(TInt, "[5@2001-01-02, 5@2001-01-04]")
        @test t_min_agg(TInt, [number, nothing, other]) == t_min_agg(TInt, [number, other])
        @test string(extent(TInt, [number, other])) ==
              "TBOXINT XT([1, 6),[2001-01-01 00:00:00+00, 2001-01-04 00:00:00+00])"
        @test t_min_agg(TInt, [nothing]) === nothing && t_min_agg(TInt, []) === nothing
    end

    @testset "A null element is refused, and a wrong type is no method" begin
        @test_throws ArgumentError("null array element not allowed in this context") make(TextSet, ["a", nothing])
        @test_throws MethodError MEOS.contains(parse(IntSpan, "[1, 5)"), "a")
        @test_throws MethodError adjacent(parse(IntSpan, "[1, 5)"), parse(FloatSpan, "[1, 5)"))
        @test_throws MeosTextInputException parse(IntSpan, "nonsense")
    end

    @testset "200,000 calls of the object layer leave the memory where it was" begin
        number, one = parse(TInt, "[1@2001-01-01, 3@2001-01-03]"), 1
        calls(n) = for _ in 1:n
            string(number + one) == "" && error("no text")
        end
        calls(10)
        start = held_bytes()
        calls(200_000)
        @test held_bytes() - start < 5_000_000
    end
end
