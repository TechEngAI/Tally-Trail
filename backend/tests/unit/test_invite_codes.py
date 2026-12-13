import re

import pytest

from app.core import invite_codes
from app.core.errors import AppError
from app.services.secrets_policy import validate_password, validate_pin

FORMAT = re.compile(r"^TT-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$")


def test_generated_code_format() -> None:
    codes = {invite_codes.generate() for _ in range(200)}
    assert len(codes) == 200
    for code in codes:
        assert FORMAT.match(code), code
        assert not set(code[3:]) & set("ILOU")


@pytest.mark.parametrize(
    "variant",
    [
        "TT-7KQ2-M9XD-4RPA",
        "tt-7kq2 m9xd-4rpa",
        "TT 7KQ2 M9XD 4RPA",
        "tt7kq2m9xd4rpa",
        " TT-7KQ2-M9XD-4RPA ",
    ],
)
def test_normalisation_ignores_case_spaces_and_dashes(variant: str) -> None:
    assert invite_codes.normalise(variant) == "TT7KQ2M9XD4RPA"


def test_confusable_letters_map_to_digits() -> None:
    assert invite_codes.normalise("TT-I0L0-OOII-LLLL") == "TT-1010-0011-1111".replace("-", "")
    assert invite_codes.code_hash("TT-IOLO-AAAA-BBBB") == invite_codes.code_hash(
        "TT-1010-AAAA-BBBB"
    )


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "TT-7KQ2-M9XD",
        "TT-7KQ2-M9XD-4RPAX",
        "XX-7KQ2-M9XD-4RPA",
        "TT-7KQ2-M9XD-4RPU",
        "TT-7KQ2-M9XD-4RP!",
    ],
)
def test_bad_codes_normalise_to_none(bad: str) -> None:
    assert invite_codes.normalise(bad) is None
    with pytest.raises(ValueError):
        invite_codes.code_hash(bad)


def test_hash_is_stable_sha256_of_normalised_code() -> None:
    digest = invite_codes.code_hash("tt-7kq2-m9xd-4rpa")
    assert digest == invite_codes.code_hash("TT7KQ2M9XD4RPA")
    assert re.fullmatch(r"[0-9a-f]{64}", digest)


@pytest.mark.parametrize("pin", ["482913", "000001", "987650"])
def test_good_pins(pin: str) -> None:
    validate_pin(pin)


@pytest.mark.parametrize("pin", ["111111", "123456", "654321", "12345", "12a456", "1234567", ""])
def test_bad_pins_rejected(pin: str) -> None:
    with pytest.raises(AppError) as excinfo:
        validate_pin(pin)
    assert excinfo.value.code == "VALIDATION_FAILED"
    assert excinfo.value.details is not None
    assert excinfo.value.details[0]["field"] == "secret"


def test_password_length() -> None:
    validate_password("x" * 12)
    validate_password("x" * 128)
    for bad in ("x" * 11, "x" * 129):
        with pytest.raises(AppError):
            validate_password(bad)
