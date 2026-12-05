"""Shared Pydantic field validators used across multiple schema modules."""


def empty_to_none(value: str | None) -> str | None:
    """Strip whitespace and convert empty strings to None."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def validate_password_strength(value: str) -> str:
    """Ensure a password contains at least one letter and one digit."""
    if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
        raise ValueError("Password must include at least one letter and one number")
    return value
