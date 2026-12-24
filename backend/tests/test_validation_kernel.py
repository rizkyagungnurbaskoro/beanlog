"""app.core.validation is the home of the shared helpers; old import paths still work."""

import importlib

import pytest

from app.core import validation

# (public name, old module, old name)
MOVED = [
    ("escape_like", "app.library.service", "_escape_like"),
    ("int_range", "app.library.models", "_int_range"),
    ("not_blank", "app.library.models", "_not_blank"),
    ("flag", "app.library.models", "_flag"),
    ("single_line", "app.library.schemas", "_single_line"),
    ("field_error", "app.inventory.ledger", "field_error"),
    ("Page", "app.library.schemas", "Page"),
    ("ReadModel", "app.library.schemas", "ReadModel"),
    ("RequestModel", "app.library.schemas", "RequestModel"),
    ("MAX_ID", "app.library.schemas", "MAX_ID"),
]


@pytest.mark.parametrize("public, module, old", MOVED)
def test_old_name_is_the_public_object(public, module, old):
    assert getattr(importlib.import_module(module), old) is getattr(validation, public)
