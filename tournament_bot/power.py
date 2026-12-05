"""Parsing and comparing player power values."""
import re
from decimal import Decimal, localcontext

from .models import DomainError

SUFFIXES = {'': 0, 'k': 3, 'm': 6, 'b': 9, 't': 12, 'q': 15, 'qi': 18}
DISPLAY = {'': '', 'k': 'k', 'm': 'M', 'b': 'B', 't': 'T', 'q': 'Q', 'qi': 'Qi'}


def parse_power(value):
    match = re.fullmatch(r'(\d+(?:\.\d+)?)(qi|[kmbtq])?', str(value).strip(), re.I)
    if not match:
        raise DomainError('Power must be a decimal number with an optional k, M, B, T, Q, or Qi suffix.')
    suffix = (match.group(2) or '').lower()
    number = Decimal(match.group(1))
    with localcontext() as context:
        context.prec = max(28, len(match.group(1)) + 20)
        result = number * (Decimal(10) ** SUFFIXES[suffix])
    canonical = match.group(1).lstrip('0') or '0'
    if canonical.startswith('.'):
        canonical = '0' + canonical
    if '.' in canonical:
        canonical = canonical.rstrip('0').rstrip('.')
    return result, canonical + DISPLAY[suffix]
