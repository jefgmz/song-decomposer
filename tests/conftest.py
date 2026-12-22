"""Tests read the product text in Spanish, the language it was first written in; test_i18n.py checks English."""

import pytest

from decomposer import i18n

i18n.set_lang("es")  # for the whole session, module-scoped fixtures included


@pytest.fixture(autouse=True)
def spanish():
    with i18n.use("es"):
        yield
