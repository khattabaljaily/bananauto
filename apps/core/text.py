"""Comparing what people type: the same name or line however its Arabic letters, spaces and capitals were written."""
import re

_LETTERS = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ى': 'ي', 'ة': 'ه', 'ـ': ''})
_MARKS = re.compile(r'[ً-ٰٟ]')


def fold(text):
    return ' '.join(_MARKS.sub('', str(text or '')).translate(_LETTERS).casefold().split())
