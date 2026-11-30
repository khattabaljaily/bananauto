"""Western digits only: whatever the source (typed data, AI replies, translations), pages show 0-9."""
import re

_MAP = {**{0x0660 + i: str(i) for i in range(10)}, **{0x06F0 + i: str(i) for i in range(10)},
        0x066A: '%', 0x066B: '.', 0x066C: ','}
# A raw character, or its JSON escape (an escaped backslash before "u" is literal text and stays).
_FOUND = re.compile(r'[٠-٬۰-۹]|(?<!\\)\\u(?:06[67][0-9a-cA-C]|06[fF][0-9])')


def _western(match):
    s = match.group()
    code = ord(s) if len(s) == 1 else int(s[2:], 16)
    return _MAP.get(code, s)


def western_digits(text):
    return _FOUND.sub(_western, text)


class WesternDigitsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        kind = response.get('Content-Type', '').split(';')[0]
        if kind in ('text/html', 'application/json') and not response.streaming and not response.has_header('Content-Encoding'):
            text = response.content.decode(response.charset)
            fixed = western_digits(text)
            if fixed != text:
                response.content = fixed.encode(response.charset)
                if response.has_header('Content-Length'):
                    response['Content-Length'] = str(len(response.content))
        return response
