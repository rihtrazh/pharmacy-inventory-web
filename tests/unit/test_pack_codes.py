import pytest

from app.marking.codes import parse_sgtin

GTIN = "04601234567893"
SERIAL = "aB00123456789"
SCANNER = "01" + GTIN + "21" + SERIAL


@pytest.mark.parametrize(
    "raw", [GTIN + SERIAL, SCANNER, "]d2" + SCANNER, SCANNER + "\x1d91abcd\x1d92ABC123"]
)
def test_scanner_and_canonical_have_the_same_key(raw):
    assert parse_sgtin(raw) == GTIN + SERIAL


@pytest.mark.parametrize(
    "raw",
    [
        GTIN,
        "",
        " " + SCANNER,
        SCANNER + "91abcd",
        SCANNER + "\x1d",
        SCANNER + "\x1d10abcd",
        SCANNER[:-1],
        SCANNER + "\n",
        GTIN + "аB00123456789",
    ],
)
def test_ambiguous_or_incomplete_scans(raw):
    assert parse_sgtin(raw) is None
