from peephole import pin


def test_roundtrip():
    h = pin.hash_pin("1234")
    parts = h.split("$")
    assert parts[0] == "scrypt" and len(bytes.fromhex(parts[1])) == 16
    assert pin.verify_pin("1234", h)
    assert not pin.verify_pin("1235", h)
    assert pin.hash_pin("1234") != h  # random salt


def test_malformed_stored():
    for bad in ["", "x", "scrypt$zz$zz", "md5$aa$bb", "scrypt$aa", "scrypt$aa$bb$cc"]:
        assert pin.verify_pin("1234", bad) is False


def test_valid_pin():
    assert pin.valid_pin("1234") and pin.valid_pin("1" * 12)
    assert not any(pin.valid_pin(p) for p in ["123", "1" * 13, "12a4", "", "١٢٣٤"])
