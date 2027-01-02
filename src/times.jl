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

# The time values of MEOS that the object model leaves to the host: a `timestamptz`, a
# `date` and an `interval`, each a value of MEOS read and written by MEOS.

"""
    TimestampTz

A `timestamptz` of MEOS, the microseconds from 2000-01-01 00:00:00 UTC.
"""
struct TimestampTz <: Value
    value::Int64
end

"""
    Date

A `date` of MEOS, the days from 2000-01-01.
"""
struct Date <: Value
    value::Int32
end

"""
    Interval

An `interval` of MEOS: months, days and microseconds.
"""
struct Interval <: Value
    owned::LibMEOS.Owned{LibMEOS.Interval}
end

Base.cconvert(::Type{Int64}, time::TimestampTz) = time.value
Base.cconvert(::Type{Int32}, date::Date) = date.value

from_text(::Type{TimestampTz}, text::AbstractString) = TimestampTz(LibMEOS.timestamptz_in(text, -1))
from_text(::Type{Date}, text::AbstractString) = Date(LibMEOS.date_in(text))
from_text(::Type{Interval}, text::AbstractString) = Interval(LibMEOS.interval_in(text, -1))

as_text(time::TimestampTz) = LibMEOS.timestamptz_out(time)
as_text(date::Date) = LibMEOS.date_out(date)
as_text(interval::Interval) = LibMEOS.interval_out(interval)

Base.isless(left::TimestampTz, right::TimestampTz) = Base.isless(left.value, right.value)
Base.isless(left::Date, right::Date) = Base.isless(left.value, right.value)

# Two intervals of one length are equal, as in PostgreSQL: 24 hours and 1 day
Base.isless(left::Interval, right::Interval) = LibMEOS.interval_cmp(left, right) < 0
Base.:(==)(left::Interval, right::Interval) = LibMEOS.interval_cmp(left, right) == 0
function Base.hash(interval::Interval, seed::UInt)
    held = interval.owned[]
    days = Int128(held.month) * 30 + held.day
    return Base.hash(days * 86_400_000_000 + held.time, seed)
end
