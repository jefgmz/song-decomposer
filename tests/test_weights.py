import pytest

from decomposer.core.weights import TamperedWeights, verify


def test_a_model_with_another_hash_is_never_opened(tmp_path):
    p = tmp_path / "m.ckpt"
    p.write_bytes(b"weights")
    good = "f2af6e3a10f8ea1ca1f3ee9ab1ab0b9a"
    with pytest.raises(TamperedWeights):
        verify(p, good.ljust(64, "0"))
    import hashlib

    assert verify(p, hashlib.sha256(b"weights").hexdigest()) == p
