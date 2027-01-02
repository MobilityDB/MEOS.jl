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

# The casts between the time values of MEOS and those of Dates, the one way from one to the
# other. Each goes through the function of MEOS that states the conversion, and answers the
# equal value or raises an error.

"""
    TimestampTz(time::Dates.DateTime)

The `timestamptz` of a `DateTime` in UTC.
"""
TimestampTz(time::Dates.DateTime) =
    TimestampTz(LibMEOS.unix_ms_to_timestamptz(Dates.value(time - Dates.DateTime(1970))))

"""
    Dates.DateTime(time::TimestampTz)

The `DateTime` in UTC of a `timestamptz`. A `DateTime` counts milliseconds, so a `timestamptz`
with microseconds below them raises an `InexactError`.
"""
function Dates.DateTime(time::TimestampTz)
    count = LibMEOS.timestamptz_to_unix_ms(time)
    TimestampTz(LibMEOS.unix_ms_to_timestamptz(count)) == time || throw(InexactError(:DateTime, Dates.DateTime, time))
    return Dates.DateTime(1970) + Dates.Millisecond(count)
end

"""
    Date(date::Dates.Date)

The `date` of a `Date` of Julia.
"""
function Date(date::Dates.Date)
    count = Dates.value(date - Dates.Date(1970))
    return Date(LibMEOS.unix_days_to_date(clamp(count, typemin(Int32), typemax(Int32))))
end

"""
    Dates.Date(date::MEOS.Date)

The `Date` of Julia of a `date`.
"""
Dates.Date(date::Date) = Dates.Date(1970) + Dates.Day(LibMEOS.date_to_unix_days(date))

"""
    Interval(period::Dates.Period)
    Interval(periods::Dates.CompoundPeriod)

The `interval` of a duration of Julia. Years, quarters and months are its months, weeks and days
its days, and the others its microseconds; nanoseconds below them raise an `InexactError`.
"""
function Interval(periods::Dates.CompoundPeriod)
    months = days = nanoseconds = Int128(0)
    for period in Dates.periods(periods)
        if period isa Union{Dates.Year, Dates.Quarter, Dates.Month}
            months += Dates.value(convert(Dates.Month, period))
        elseif period isa Union{Dates.Week, Dates.Day}
            days += Dates.value(convert(Dates.Day, period))
        else
            nanoseconds += Int128(Dates.value(period)) * Dates.value(convert(Dates.Nanosecond, typeof(period)(1)))
        end
    end
    microseconds, rest = divrem(nanoseconds, 1000)
    rest == 0 || throw(InexactError(:Interval, Interval, periods))
    return Interval(LibMEOS.interval_from_parts(Int32(months), Int32(days), Int64(microseconds)))
end
Interval(period::Dates.Period) = Interval(Dates.CompoundPeriod(period))

"""
    Dates.CompoundPeriod(interval::Interval)

The months, days and microseconds of an `interval`.
"""
function Dates.CompoundPeriod(interval::Interval)
    months, days, microseconds = LibMEOS.interval_to_parts(interval)
    return Dates.Month(months) + Dates.Day(days) + Dates.Microsecond(microseconds)
end
