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

# The tables of section 5 of doc/specs/meos-bindings-algebra.md of MobilityDB, in the test
# set of runtests.jl.

import Dates

const REFUSED = MEOS.MeosDatetimeOutOfRangeException

@testset "The time values of Julia" begin
    timestamptz(text) = parse(TimestampTz, text)
    date(text) = parse(MEOS.Date, text)
    interval(text) = parse(Interval, text)

    @testset "timestamptz" begin
        for (text, count) in (
                "2001-01-01 00:00:00+00" => 978307200000000, "1970-01-01 00:00:00+00" => 0,
                "1969-12-31 23:59:59.999999+00" => -1, "2025-03-01 08:00:00.123456+00" => 1740816000123456,
                "2025-03-01 09:00:00.123456+01" => 1740816000123456)
            @test LibMEOS.timestamptz_to_unix_us(timestamptz(text)) == count
            @test LibMEOS.unix_us_to_timestamptz(count) == timestamptz(text).value
        end
        for (text, count, back) in (
                ("1970-01-01 00:00:00+00", 0, "1970-01-01 00:00:00+00"),
                ("1969-12-31 23:59:59.999999+00", -1, "1969-12-31 23:59:59.999+00"),
                ("2025-03-01 08:00:00.123456+00", 1740816000123, "2025-03-01 08:00:00.123+00"),
                ("4714-11-24 00:00:00+00 BC", -210866803200000, "4714-11-24 00:00:00+00 BC"),
                ("294276-12-31 23:59:59.999999+00", 9224318015999999, "294276-12-31 23:59:59.999+00"))
            @test LibMEOS.timestamptz_to_unix_ms(timestamptz(text)) == count
            @test string(TimestampTz(LibMEOS.unix_ms_to_timestamptz(count))) == back
        end
        @test LibMEOS.timestamptz_to_unix_us(TimestampTz(LibMEOS.unix_us_to_timestamptz(typemax(Int64)))) == typemax(Int64)
        for text in ("infinity", "-infinity")
            @test_throws REFUSED LibMEOS.timestamptz_to_unix_us(timestamptz(text))
            @test_throws REFUSED Dates.DateTime(timestamptz(text))
        end
        @test_throws REFUSED LibMEOS.timestamptz_to_unix_us(timestamptz("294276-12-31 23:59:59.999999+00"))
        @test_throws REFUSED LibMEOS.unix_us_to_timestamptz(typemin(Int64))
        for count in (-210866803200001, 9224318016000000, typemax(Int64))
            @test_throws REFUSED LibMEOS.unix_ms_to_timestamptz(count)
        end
    end

    @testset "DateTime" begin
        for (text, host) in (
                "2001-01-01 00:00:00+00" => Dates.DateTime(2001), "1969-12-31 23:59:59.999+00" => Dates.DateTime(1969, 12, 31, 23, 59, 59, 999),
                "2025-03-01 09:00:00.123+01" => Dates.DateTime(2025, 3, 1, 8, 0, 0, 123),
                "4714-11-24 00:00:00+00 BC" => Dates.DateTime(-4713, 11, 24))
            @test Dates.DateTime(timestamptz(text)) == host
            @test TimestampTz(host) == timestamptz(text)
        end
        # A DateTime has no microseconds, which are refused and not rounded
        @test_throws InexactError Dates.DateTime(timestamptz("2025-03-01 08:00:00.123456+00"))
        @test_throws REFUSED TimestampTz(typemax(Dates.DateTime))
        @test_throws REFUSED TimestampTz(typemin(Dates.DateTime))
    end

    @testset "timestamp" begin
        for (text, count) in (
                "2001-01-01 00:00:00" => 978307200000000, "1970-01-01 00:00:00" => 0,
                "1969-12-31 23:59:59.999999" => -1, "2025-03-01 08:00:00.123456" => 1740816000123456)
            @test LibMEOS.timestamp_to_unix_us(LibMEOS.timestamp_in(text, -1)) == count
            @test LibMEOS.unix_us_to_timestamp(count) == LibMEOS.timestamp_in(text, -1)
        end
        @test_throws REFUSED LibMEOS.timestamp_to_unix_us(LibMEOS.timestamp_in("infinity", -1))
        @test_throws REFUSED LibMEOS.unix_us_to_timestamp(typemin(Int64))
    end

    @testset "date" begin
        for (text, count, host) in (
                ("2001-01-01", 11323, Dates.Date(2001)), ("1970-01-01", 0, Dates.Date(1970)),
                ("1969-12-31", -1, Dates.Date(1969, 12, 31)), ("2025-03-01", 20148, Dates.Date(2025, 3, 1)))
            @test LibMEOS.date_to_unix_days(date(text)) == count
            @test Dates.Date(date(text)) == host && MEOS.Date(host) == date(text)
        end
        for text in ("infinity", "-infinity")
            @test_throws REFUSED Dates.Date(date(text))
        end
        for count in (typemin(Int32), typemax(Int32))
            @test_throws REFUSED LibMEOS.unix_days_to_date(count)
        end
        @test_throws REFUSED MEOS.Date(typemax(Dates.Date))
        @test_throws REFUSED MEOS.Date(typemin(Dates.Date))
        scaled(span, width) = string(scale(parse(DateSpan, span), width))
        @test scaled("[2001-01-01,2001-01-02)", 4) == "[2001-01-01, 2001-01-02)"
        @test scaled("[2001-01-01,2001-01-03)", 4) == "[2001-01-01, 2001-01-06)"
        @test string(scale(parse(IntSpan, "[1,2)"), 4)) == "[1, 2)"
        @test string(scale(parse(IntSpan, "[1,3)"), 4)) == "[1, 6)"
        @test string(scale(parse(TsTzSpan, "[2001-01-01,2001-01-02]"), Interval(Dates.Hour(1)))) ==
              "[2001-01-01 00:00:00+00, 2001-01-01 01:00:00+00]"
    end

    @testset "interval" begin
        for (text, parts, host) in (
                ("1 mon 2 days 03:00:00.5", (1, 2, 10800500000),
                 Dates.Month(1) + Dates.Day(2) + Dates.Hour(3) + Dates.Millisecond(500)),
                ("-1 year", (-12, 0, 0), Dates.Year(-1)), ("36 hours", (0, 0, 129600000000), Dates.Hour(36)),
                ("1 day", (0, 1, 0), Dates.Day(1)), ("2 weeks", (0, 14, 0), Dates.Week(2)),
                ("3 mons", (3, 0, 0), Dates.Quarter(1)), ("00:00:00.000001", (0, 0, 1), Dates.Nanosecond(1000)))
            @test LibMEOS.interval_to_parts(interval(text)) == parts
            @test LibMEOS.interval_to_parts(Interval(host)) == parts
            @test Dates.CompoundPeriod(interval(text)) ==
                  Dates.Month(parts[1]) + Dates.Day(parts[2]) + Dates.Microsecond(parts[3])
        end
        @test_throws InexactError Interval(Dates.Nanosecond(1))
        @test_throws InexactError Interval(Dates.Year(typemax(Int32)))
        @test_throws InexactError Interval(Dates.Hour(typemax(Int64)))
        for text in ("infinity", "-infinity")
            @test_throws REFUSED Dates.CompoundPeriod(interval(text))
        end
        @test_throws REFUSED LibMEOS.interval_from_parts(typemax(Int32), typemax(Int32), typemax(Int64))
        @test_throws REFUSED LibMEOS.interval_from_parts(typemin(Int32), typemin(Int32), typemin(Int64))
    end

    @testset "time and timetz" begin
        for (text, count) in ("00:00:00" => 0, "00:00:00.000001" => 1, "12:34:56.789012" => 45296789012,
                "23:59:59.999999" => 86399999999, "24:00:00" => 86400000000)
            time = LibMEOS.time_in(text, -1)
            @test LibMEOS.time_to_parts(time) == count && LibMEOS.time_from_parts(count) == time
        end
        for (text, count, offset) in (("12:00:00+01", 43200000000, 3600), ("12:00:00-05", 43200000000, -18000),
                ("23:59:59.999999+15:59", 86399999999, 57540), ("24:00:00+00", 86400000000, 0))
            @test LibMEOS.timetz_to_parts(LibMEOS.timetz_in(text, -1)) == (count, offset)
            @test LibMEOS.timetz_to_parts(LibMEOS.timetz_from_parts(count, offset)) == (count, offset)
        end
        for count in (-1, 86400000001)
            @test_throws REFUSED LibMEOS.time_from_parts(count)
            @test_throws REFUSED LibMEOS.timetz_from_parts(count, 0)
        end
        @test_throws REFUSED LibMEOS.timetz_from_parts(0, 57601)
    end

    @testset "A bare value may be infinite, a value made of it may not" begin
        for (class, text, message) in (
                (TsTzSpan, "[-infinity, 2001-01-01]", "The timestamp must be finite"),
                (DateSpan, "[2001-01-01, infinity)", "The date must be finite"),
                (TsTzSet, "{2001-01-01, infinity}", "The timestamp must be finite"),
                (TFloat, "1@infinity", "The timestamp must be finite"))
            error = try parse(class, text) catch raised; raised end
            @test error isa MeosException && occursin(message, error.message)
        end
        @test !MEOS.contains(parse(TsTzSpan, "[2001-01-01, 2001-01-02]"), timestamptz("infinity"))
    end

    @testset "A temporal value is made from the times of Julia" begin
        first, last = Dates.DateTime(2024, 8, 1, 13, 52, 28, 123), Dates.DateTime(2024, 8, 1, 13, 52, 28, 456)
        instants = [make(TIntInst, i, TimestampTz(time)) for (i, time) in enumerate((first, last))]
        @test string(make(TSequence, instants, true, true, "step", true)) ==
              "[1@2024-08-01 13:52:28.123+00, 2@2024-08-01 13:52:28.456+00]"
        # No method takes a time of Julia in place of one of MEOS
        @test_throws MethodError make(TIntInst, 1, first)
    end

    @testset "Each task reads the zone of the program" begin
        written() = string(timestamptz("2001-12-06 00:00:00"))
        try
            LibMEOS.meos_initialize_timezone("Asia/Kathmandu")
            @test fetch(Threads.@spawn written()) == "2001-12-06 00:00:00+05:45"
        finally
            LibMEOS.meos_initialize_timezone("UTC")
        end
        @test written() == "2001-12-06 00:00:00+00"
    end
end
