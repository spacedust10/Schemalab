"""Which upload columns look like personal data, so their values never reach the model."""

import pytest

from schemalab.pii import flag_columns


@pytest.mark.parametrize(
    ("values", "why"),
    [
        (["ana@example.com", "paid"], "email addresses"),
        (["(734) 555-0142"], "phone numbers"),
        (["+1 313 555 0199"], "phone numbers"),
        (["+44 20 7946 0958"], "phone numbers"),
        (["4111 1111 1111 1111"], "card numbers"),
        (["4111-1111-1111-1111"], "card numbers"),
        (["192.168.10.4"], "IP addresses"),
        (["123-45-6789"], "US Social Security numbers"),
    ],
)
def test_a_value_that_looks_personal_flags_its_column(values: list[str], why: str) -> None:
    assert flag_columns({"contact": values}) == {"contact": f"values look like {why}"}


@pytest.mark.parametrize(
    "column",
    [
        "name",
        "customer_name",
        "FirstName",
        "last_name",
        "email",
        "e_mail",
        "phone_number",
        "mobile",
        "ssn",
        "home_address",
        "street",
        "zip_code",
        "postcode",
        "date_of_birth",
        "dob",
        "BirthDate",
        "passport_no",
        "ip_address",
        "card_number",
        "credit_card",
        "cc_num",
        "username",
        "national_id",
        "tax_id",
        "password",
        "api_key",
    ],
)
def test_a_column_named_like_personal_data_is_flagged_whatever_it_holds(column: str) -> None:
    assert flag_columns({column: ["x"]}) == {column: "its name suggests personal data"}


@pytest.mark.parametrize(
    ("column", "values"),
    [
        ("status", ["paid", "refunded"]),
        ("service_zone", ["Airports", "Boro Zone"]),
        ("product_name", ["Widget"]),  # a name, but not a person's
        ("zone_name_length", ["3"]),
        ("card_type", ["Visa", "Mastercard"]),  # about cards, not card numbers
        ("order_id", ["1234 5678 9012 3456"]),  # 16 digits, but not a valid card (Luhn)
        ("domain", ["example.com"]),
        ("year", ["2014", "2022"]),
    ],
)
def test_ordinary_categories_are_not_flagged(column: str, values: list[str]) -> None:
    assert flag_columns({column: values}) == {}
