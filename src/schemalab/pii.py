"""Which columns of a user's own tables look like personal data.

Their values are never shared with the model, even when the user shares category values.
Rules only, and two kinds:
- the column's name: words such as email, phone, address, birth, or a person's name
  (first_name, customer_name, or a column called just `name`);
- its values: email addresses, phone numbers, card numbers (Luhn-checked), IPv4 addresses
  and US Social Security numbers.

ponytail: rules miss what they do not describe, most of all people's names in a column not
named like one. Microsoft Presidio with a spaCy model finds those (about 400 MB with
en_core_web_lg); see docs/research/v1.md section 2.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise

_PERSONAL_WORDS = {
    "email",
    "mail",
    "phone",
    "mobile",
    "ssn",
    "address",
    "street",
    "zip",
    "postcode",
    "postal",
    "dob",
    "birth",
    "birthday",
    "birthdate",
    "passport",
    "ip",
    "firstname",
    "lastname",
    "surname",
    "fullname",
    "username",
    "password",
    "passwd",
}
# Two words that together name personal data, though each alone does not (card_type is fine).
_PAIRS = {
    ("card", "number"),
    ("card", "num"),
    ("card", "no"),
    ("credit", "card"),
    ("cc", "num"),
    ("cc", "number"),
    ("national", "id"),
    ("tax", "id"),
    ("api", "key"),
}
# `name` with one of these is a person's name; product_name or zone_name is not.
_WHOSE = {
    "first",
    "last",
    "full",
    "middle",
    "given",
    "family",
    "maiden",
    "customer",
    "person",
    "user",
    "client",
    "contact",
    "patient",
    "student",
    "employee",
    "owner",
}
_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
_IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
_PHONE = re.compile(r"(?<!\d)(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)")
# International: a + and 8 to 15 digits in groups (+44 20 7946 0958).
_PHONE_INTL = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ .-]?\d{1,4}){2,5}(?!\d)")


def _intl_phone(m: re.Match[str]) -> bool:
    return 8 <= len(re.sub(r"\D", "", m.group())) <= 15


def _named_personal(column: str) -> bool:
    words = [w.lower() for w in _WORD.findall(column)]
    if any(w in _PERSONAL_WORDS for w in words) or _PAIRS & set(pairwise(words)):
        return True
    return "name" in words and (words == ["name"] or any(w in _WHOSE for w in words))


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _value_kind(value: str) -> str | None:
    if _EMAIL.search(value):
        return "email addresses"
    if _SSN.search(value):
        return "US Social Security numbers"
    for m in _CARD.finditer(value):
        if _luhn(re.sub(r"\D", "", m.group())):
            return "card numbers"
    for m in _IPV4.finditer(value):
        if all(int(octet) <= 255 for octet in m.groups()):
            return "IP addresses"
    if _PHONE.search(value) or any(_intl_phone(m) for m in _PHONE_INTL.finditer(value)):
        return "phone numbers"
    return None


def _keep_if(test: Callable[[re.Match[str]], bool]) -> Callable[[re.Match[str]], str]:
    return lambda m: "<value>" if test(m) else m.group()


def mask(text: str) -> str:
    """`text` with anything shaped like personal data replaced by <value>."""
    text = _EMAIL.sub("<value>", text)
    text = _SSN.sub("<value>", text)
    text = _CARD.sub(_keep_if(lambda m: _luhn(re.sub(r"\D", "", m.group()))), text)
    text = _IPV4.sub(_keep_if(lambda m: all(int(o) <= 255 for o in m.groups())), text)
    text = _PHONE_INTL.sub(_keep_if(_intl_phone), text)
    return _PHONE.sub("<value>", text)


def flag_columns(columns: Mapping[str, Sequence[str]]) -> dict[str, str]:
    """Each column that looks like personal data, with the reason, from its name or values."""
    flagged: dict[str, str] = {}
    for column, values in columns.items():
        if _named_personal(column):
            flagged[column] = "its name suggests personal data"
        elif kind := next((k for v in values if (k := _value_kind(str(v)))), None):
            flagged[column] = f"values look like {kind}"
    return flagged
