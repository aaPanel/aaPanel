# coding: utf-8
"""Strict POSIX argument encoding for data passed to existing shell templates."""
import os
import shlex


def quote_arg(value):
    """Encode string value as one shell argument; reject non-strings and NUL."""
    if not isinstance(value, str):
        raise TypeError('shell arguments must be strings')
    if '\x00' in value:
        raise ValueError('shell arguments cannot contain NUL')
    return shlex.quote(value)


def join_args(args):
    """Encode a sequence of raw string args; return a space-separated command."""
    if isinstance(args, (str, bytes)):
        raise TypeError('expected an argument sequence, not a command string')
    return ' '.join(quote_arg(arg) for arg in args)


def literal_file_operand(path):
    """Return path with special operand prefixes neutralized, without resolving it."""
    quote_arg(path)  # Fail before a caller can put invalid data in a command.
    # A relative dash is an option; @ is a list file for RAR/7z. Preserve all
    # other spellings, including symlinks and relative paths used in tool logs.
    # find also treats these complete operands as expression operators.
    if path.startswith(('-', '@')) or path in ('!', '(', ')'):
        return '.' + os.sep + path
    return path
