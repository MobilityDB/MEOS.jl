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

# MEOS reports a message through a handler it calls in the middle of a function, and
# then returns to the function. No exception may cross the frames of C, so the
# handler keeps the message, and the function of the binding reads it once the call
# is over.

"A message MEOS reported: its level, its error code and its text."
struct Message
    level::Cint
    code::Cint
    text::String
end

# The number of the messages kept and not yet read, by any task. It is 0 after nearly
# every call, which is all that such a call reads. A task keeps its own messages, as
# the handler runs in the task that called MEOS.
const PENDING = Threads.Atomic{Int}(0)

function record_message(level::Cint, code::Cint, text::Cstring)::Cvoid
    messages = get!(() -> Message[], task_local_storage(), :meos_messages)::Vector{Message}
    push!(messages, Message(level, code, unsafe_string(text)))
    Threads.atomic_add!(PENDING, 1)
    return nothing
end

"Raise the error MEOS reported in the last call of this task, and log its other messages."
@inline check_messages() = PENDING[] == 0 ? nothing : read_messages()

@noinline function read_messages()
    messages = pop!(task_local_storage(), :meos_messages, nothing)
    messages === nothing && return nothing
    Threads.atomic_sub!(PENDING, length(messages))
    for message in messages
        if message.level < Cint(MEOS_WARNING)
            @info message.text
        elseif message.level < Cint(MEOS_ERROR)
            @warn message.text
        end
    end
    first_error = findfirst(message -> message.level >= Cint(MEOS_ERROR), messages)
    first_error === nothing && return nothing
    @ccall libmeos.meos_errno_reset()::Cint
    message = messages[first_error]
    throw(get(EXCEPTIONS, message.code, MeosInternalErrorException)(message.text))
end

function Base.showerror(io::IO, error::MeosException)
    print(io, nameof(typeof(error)), ": ", error.message)
end
