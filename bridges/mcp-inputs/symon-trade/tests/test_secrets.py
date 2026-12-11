import pytest

from symon_trade.secrets import SecureBuffer, SecretShredded


def test_roundtrip_and_shred():
    b = SecureBuffer("hunter2")
    assert b.text() == "hunter2"
    assert b.bytes() == b"hunter2"
    assert not b.shredded
    b.shred()
    assert b.shredded
    with pytest.raises(SecretShredded):
        b.bytes()


def test_shred_is_idempotent():
    b = SecureBuffer(b"x")
    b.shred()
    b.shred()  # must not raise
    assert b.shredded


def test_context_manager_shreds():
    with SecureBuffer("tok") as b:
        assert b.text() == "tok"
    assert b.shredded


def test_repr_does_not_leak_secret():
    b = SecureBuffer("TOPSECRET")
    assert "TOPSECRET" not in repr(b)
    assert "TOPSECRET" not in str(b)


def test_wipes_caller_bytearray():
    src = bytearray(b"secret-material")
    SecureBuffer(src)
    assert set(src) == {0}  # caller's mutable copy was overwritten
