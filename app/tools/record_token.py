# Part of CoreERP. See LICENSE file for full copyright and licensing details.
"""Record numbers in web addresses, coded: /my/bill/99 is shown as /my/bill/b4k2m9x7q1t8w.

A number is encrypted (XTEA, a 64-bit block) with a key of the database. Half of the block is zeros, so a changed or
invented code is recognised and left alone, and so is a word that only looks like one. A code starts with a letter, so
it is never taken for a number. web/static/src/core/browser/record_token.js is the same code for the
browser: change both together.

This hides the numbers, it is no access control: who may open a record is still decided by the access rules.
"""
import functools
import re

ALPHABET = '0123456789abcdefghjkmnpqrstvwxyz'
# a code stands alone: not inside a longer word, but after %2C (a comma) and the like
TOKEN_RE = re.compile(r'(%[0-9A-Fa-f]{2}|(?<![0-9A-Za-z]))([a-hjkmnp-t][0-9a-hjkmnp-tv-z]{12})(?![0-9A-Za-z])')

_MASK = 0xFFFFFFFF
_DELTA = 0x9E3779B9
_ROUNDS = 32


def _words(key):
    return [int(key[i:i + 8], 16) for i in range(0, 32, 8)]


@functools.lru_cache(maxsize=8192)
def encode(number, key):
    """The code of a record number; `key` is 32 hexadecimal digits."""
    if not 0 < number <= _MASK:
        return str(number)
    k = _words(key)
    v0, v1, total = 0, number, 0
    for _i in range(_ROUNDS):
        v0 = (v0 + ((((v1 << 4) ^ (v1 >> 5)) + v1) ^ (total + k[total & 3]))) & _MASK
        total = (total + _DELTA) & _MASK
        v1 = (v1 + ((((v0 << 4) ^ (v0 >> 5)) + v0) ^ (total + k[(total >> 11) & 3]))) & _MASK
    block = (v0 << 32) | v1
    return ALPHABET[10 + (block >> 60)] + ''.join(ALPHABET[(block >> shift) & 31] for shift in range(55, -1, -5))


@functools.lru_cache(maxsize=8192)
def decode(code, key):
    """The record number of a code, or None when it is not one of this database."""
    block = ALPHABET.index(code[0]) - 10
    if not 0 <= block < 16:
        return None
    for char in code[1:]:
        block = (block << 5) | ALPHABET.index(char)
    k = _words(key)
    v0, v1, total = block >> 32, block & _MASK, (_DELTA * _ROUNDS) & _MASK
    for _i in range(_ROUNDS):
        v1 = (v1 - ((((v0 << 4) ^ (v0 >> 5)) + v0) ^ (total + k[(total >> 11) & 3]))) & _MASK
        total = (total - _DELTA) & _MASK
        v0 = (v0 - ((((v1 << 4) ^ (v1 >> 5)) + v1) ^ (total + k[total & 3]))) & _MASK
    return v1 if not v0 and v1 else None


def decode_all(text, key):
    """`text` with every code of this database replaced by its number."""
    def number(match):
        value = decode(match.group(2), key)
        return match.group(0) if value is None else match.group(1) + str(value)
    return TOKEN_RE.sub(number, text)
