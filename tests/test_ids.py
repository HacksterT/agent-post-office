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


def test_valid_ulid_accepts_new_ids_and_rejects_bad_shape():
    for _ in range(20):
        assert ids.valid_ulid(ids.new_ulid())
    sample = ids.new_ulid()
    rest = "1" * 25
    assert ids.valid_ulid("0" + rest)
    assert ids.valid_ulid("7" + rest)
    assert not ids.valid_ulid(sample.lower())
    assert not ids.valid_ulid(sample[:25])
    assert not ids.valid_ulid(sample + "0")
    assert not ids.valid_ulid("8" + rest)
    assert not ids.valid_ulid("G" + rest)
    for letter in "ILOU":
        assert not ids.valid_ulid(sample[0] + letter + sample[2:])


def test_short_id_shape():
    samples = [ids.short_id() for _ in range(2000)]
    for sample in samples:
        assert len(sample) == 5
        assert set(sample) <= set("abcdefghijkmnopqrstuvwxyz")
    assert not any("l" in sample for sample in samples)
