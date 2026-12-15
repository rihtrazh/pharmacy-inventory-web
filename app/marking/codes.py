import re

# The stand uses 13 alphanumeric serial characters. Fixed length prevents a
# missing group separator from becoming part of the serial.
_GTIN = r"[0-9]{14}"
_SERIAL = r"[0-9A-Za-z]{13}"
_CANONICAL = re.compile(_GTIN + _SERIAL)
_SCANNER = re.compile(rf"(?:\]d2)?01({_GTIN})21({_SERIAL})(?:\x1d(?:91|92|93)[!-~]+)*")


def parse_sgtin(raw: str) -> str | None:
    if _CANONICAL.fullmatch(raw):
        return raw
    match = _SCANNER.fullmatch(raw)
    if match:
        return match[1] + match[2]
    return None
