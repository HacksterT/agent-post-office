import time

from postoffice import ids

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def test_ulid_shape():
    ulid = ids.new_ulid()
    assert len(ulid) == 26
    assert set(ulid) <= set(CROCKFORD)


def test_ulids_sort_in_creation_order():
    made = [ids.new_ulid() for _ in range(1000)]
    assert made == sorted(made)
    assert len(set(made)) == len(made)


def test_ulid_timestamp_is_now():
    prefix = ids.new_ulid()[:10]
    ms = 0
    for char in prefix:
        ms = ms * 32 + CROCKFORD.index(char)
    assert abs(ms - time.time() * 1000) < 5000


def test_short_id_shape():
    samples = [ids.short_id() for _ in range(2000)]
    for sample in samples:
        assert len(sample) == 5
        assert set(sample) <= set("abcdefghijkmnopqrstuvwxyz")
    assert not any("l" in sample for sample in samples)
