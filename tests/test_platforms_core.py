import pytest

from app.core.platforms import ALL_PLATFORMS, normalize_platforms


def test_normalize_default_and_sort():
    assert normalize_platforms(None) == list(ALL_PLATFORMS)
    assert normalize_platforms(["tv", "web"]) == ["tv", "web"]


def test_normalize_rejects_empty_and_unknown():
    with pytest.raises(ValueError):
        normalize_platforms([])
    with pytest.raises(ValueError):
        normalize_platforms(["desktop"])
