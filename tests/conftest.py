import pytest
from sqlalchemy.pool import StaticPool

from monivahti.config import Watch
from monivahti.store import connect


@pytest.fixture
def session():
    # One shared in-memory database for the whole test (StaticPool reuses one connection;
    # otherwise every new connection would get its own empty database).
    factory = connect("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with factory() as s:
        yield s


@pytest.fixture
def make_watch():
    def make(**overrides):
        base = dict(
            name="price",
            source={"type": "http_json", "url": "https://example.test/price"},
            extract={"type": "fields", "fields": {"price": "data.0.price"}},
            condition={"type": "compare", "field": "price", "op": "<", "value": 3},
            actions=({"type": "record"},),
        )
        return Watch(**{**base, **overrides})

    return make
