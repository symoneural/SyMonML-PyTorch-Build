import re

from symon_trade.endpoints import ENDPOINTS, by_name, read_endpoints, write_endpoints

_VALID_METHODS = {"GET", "POST", "PUT", "DELETE", "PATCH"}
_BRACE = re.compile(r"\{([^}]+)\}")


def test_names_and_keys_unique():
    names = [e.name for e in ENDPOINTS]
    keys = [e.key for e in ENDPOINTS]
    assert len(names) == len(set(names)), "duplicate endpoint names"
    assert len(keys) == len(set(keys)), "duplicate method+path keys"


def test_methods_and_paths_well_formed():
    for e in ENDPOINTS:
        assert e.method in _VALID_METHODS, e
        assert e.path.startswith("/"), e
        assert "?" not in e.path, "paths must be query-less templates"


def test_write_flag_matches_method():
    for e in ENDPOINTS:
        assert e.write == (e.method in {"POST", "PUT", "DELETE", "PATCH"})


def test_path_params_derived_from_template():
    for e in ENDPOINTS:
        assert set(e.path_params) == set(_BRACE.findall(e.path)), e


def test_partition_counts():
    assert len(read_endpoints()) + len(write_endpoints()) == len(ENDPOINTS)
    # core trading writes are present
    for name in ("create_order", "cancel_order", "amend_order"):
        assert by_name(name).write
