"""Phone normalization: national numbers + country code, or E.164."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .errors import InvalidPhoneError

COUNTRY_CALLING_CODES: dict[str, str] = {
    "US": "1",
    "CA": "1",
    "GB": "44",
    "IE": "353",
    "FR": "33",
    "DE": "49",
    "ES": "34",
    "IT": "39",
    "NL": "31",
    "PT": "351",
    "SE": "46",
    "NO": "47",
    "DK": "45",
    "FI": "358",
    "PL": "48",
    "IN": "91",
    "PK": "92",
    "BD": "880",
    "JP": "81",
    "CN": "86",
    "KR": "82",
    "AU": "61",
    "NZ": "64",
    "BR": "55",
    "MX": "52",
    "ZA": "27",
    "AE": "971",
    "SG": "65",
}
MIN_DIGITS = 7
MAX_DIGITS = 15
NANP_NATIONAL_DIGITS = 10
NANP_WITH_COUNTRY_DIGITS = 11


@dataclass(frozen=True)
class PhoneNumber:
    """A normalized phone number."""

    original: str
    e164: str
    country_code: str | None
    national_digits: str

    def attio_value(self, *, preserve_original: bool = False) -> dict[str, str]:
        """Attio ``phone_numbers`` entry; by default the compact E.164 form."""
        if preserve_original:
            value = {"original_phone_number": self.original}
            if self.country_code and not self.original.startswith("+"):
                value["country_code"] = self.country_code
            return value
        return {"original_phone_number": self.e164}


def _digits(raw: str) -> str:
    return re.sub(r"\D", "", raw)


def normalize_phone(
    phone: str,
    country_code: str | None = None,
) -> PhoneNumber:
    """Normalize ``phone`` to E.164.

    Accepts ``+``-prefixed international numbers, or national numbers with an
    explicit two-letter ``country_code``. Raises :class:`InvalidPhoneError`
    for ambiguous or malformed input instead of guessing.
    """
    raw = phone.strip()
    if not raw:
        msg = "phone must not be empty"
        raise InvalidPhoneError(msg)
    if re.search(r"[A-Za-z]", raw):
        msg = f"phone contains letters: {phone!r}"
        raise InvalidPhoneError(msg)
    is_intl = raw.startswith(("+", "00"))
    digits = _digits(raw[2:] if raw.startswith("00") else raw)

    if is_intl:
        if not MIN_DIGITS <= len(digits) <= MAX_DIGITS:
            msg = f"international phone must have {MIN_DIGITS}-{MAX_DIGITS} digits: {phone!r}"
            raise InvalidPhoneError(msg)
        inferred = next(
            (
                cc
                for cc, code in COUNTRY_CALLING_CODES.items()
                if digits.startswith(code)
            ),
            None,
        )
        return PhoneNumber(
            original=raw,
            e164=f"+{digits}",
            country_code=inferred,
            national_digits=digits,
        )

    if country_code is None:
        msg_0 = (
            "a national phone number requires country_code (e.g. 'US'); "
            "or pass an E.164 number starting with '+'"
        )
        raise InvalidPhoneError(
            msg_0,
        )
    cc = country_code.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", cc) or cc not in COUNTRY_CALLING_CODES:
        msg_0 = f"unsupported country_code: {country_code!r}"
        raise InvalidPhoneError(msg_0)
    calling = COUNTRY_CALLING_CODES[cc]
    national = digits
    if cc in {"US", "CA"}:
        if len(national) == NANP_WITH_COUNTRY_DIGITS and national.startswith("1"):
            national = national[1:]
        if len(national) != NANP_NATIONAL_DIGITS:
            msg = f"{cc} phone numbers need 10 national digits: {phone!r}"
            raise InvalidPhoneError(msg)
    elif cc != "IT" and national.startswith("0"):
        # Italy keeps the leading zero (it is part of the subscriber number);
        # most other countries use it only as a trunk prefix.
        national = national[1:]
    e164_digits = f"{calling}{national}"
    if not MIN_DIGITS <= len(e164_digits) <= MAX_DIGITS or not national:
        msg = f"phone must have {MIN_DIGITS}-{MAX_DIGITS} digits including country code: {phone!r}"
        raise InvalidPhoneError(msg)
    return PhoneNumber(
        original=raw,
        e164=f"+{e164_digits}",
        country_code=cc,
        national_digits=national,
    )


def phone_digits_match(stored: object, expected: PhoneNumber) -> bool:
    """Compare a stored original/country_code pair against the expected number."""
    if isinstance(stored, dict):
        canonical = stored.get("phone_number")
        original = str(
            stored.get("original_phone_number") or canonical or "",
        )
        stored_cc = stored.get("country_code") or expected.country_code
    else:
        canonical = getattr(stored, "phone_number", None)
        original = str(
            getattr(stored, "original_phone_number", None) or canonical or "",
        )
        stored_cc = getattr(stored, "country_code", None) or expected.country_code
    # Prefer the canonical E.164 number Attio returns alongside the raw input.
    for candidate in (canonical, original):
        if candidate and _digits(str(candidate)) == _digits(expected.e164):
            return True
    stored_digits = _digits(original)
    if not stored_digits:
        return False
    if stored_digits == _digits(expected.e164):
        return True
    # National form (e.g. "020 ...") stored with a country_code: normalize it
    # rather than comparing raw digits, which still carry the trunk zero.
    if stored_cc:
        try:
            if normalize_phone(original, str(stored_cc)).e164 == expected.e164:
                return True
        except InvalidPhoneError:
            pass
    if stored_digits == expected.national_digits:
        return True
    return stored_digits == _digits(expected.e164).removeprefix(
        COUNTRY_CALLING_CODES.get(expected.country_code or "", ""),
    )
