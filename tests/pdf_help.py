"""A PDF small enough to be written by hand: two pages, the second turned, with text, a chapter, a link inside it and one to the web."""

import hashlib


def small_pdf() -> bytes:
    return _pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R/Outlines 8 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 300]/Contents 5 0 R/Resources<</Font<</F 7 0 R>>>>/Annots[10 0 R 11 0 R]>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 300]/Rotate 90/Contents 6 0 R/Resources<</Font<</F 7 0 R>>>>>>",
            _stream(b"1 0 0 rg 0 290 10 10 re f 0 g BT /F 20 Tf 20 250 Td (Hello waves) Tj ET"),
            _stream(b"BT /F 20 Tf 20 250 Td (More waves) Tj ET"),
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
            b"<</Type/Outlines/First 9 0 R/Last 9 0 R/Count 1>>",
            b"<</Title(Second)/Parent 8 0 R/Dest[4 0 R/XYZ 0 100 0]>>",
            b"<</Type/Annot/Subtype/Link/Rect[20 240 120 270]/Dest[4 0 R/Fit]>>",
            b"<</Type/Annot/Subtype/Link/Rect[20 40 120 70]/A<</S/URI/URI(https://example.org/a)>>>>",
        ]
    )


def locked_pdf(password: str) -> bytes:
    """One page, kept under a password as the first PDF programs did (RC4 with 40 bits)."""
    padded = (password.encode("latin-1") + _FILL)[:32]
    owner = _rc4(hashlib.md5(padded).digest()[:5], padded)
    key = hashlib.md5(padded + owner + b"\xfc\xff\xff\xff" + b"id").digest()[:5]
    words = _rc4(hashlib.md5(key + b"\4\0\0\0\0").digest()[:10], b"BT /F 20 Tf 20 250 Td (Hidden waves) Tj ET")
    return _pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 300]/Contents 4 0 R/Resources<</Font<</F 5 0 R>>>>>>",
            _stream(words),
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
        ],
        b"/ID[<%s><%s>]/Encrypt<</Filter/Standard/V 1/R 2/P -4/O<%s>/U<%s>>>" % (b"id".hex().encode(), b"id".hex().encode(), owner.hex().encode(), _rc4(key, _FILL).hex().encode()),
    )


_FILL = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")


def _rc4(key: bytes, data: bytes) -> bytes:
    box, j = list(range(256)), 0
    for i in range(256):
        j = (j + box[i] + key[i % len(key)]) % 256
        box[i], box[j] = box[j], box[i]
    out, i, j = bytearray(), 0, 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + box[i]) % 256
        box[i], box[j] = box[j], box[i]
        out.append(byte ^ box[(box[i] + box[j]) % 256])
    return bytes(out)


def _stream(text: bytes) -> bytes:
    return b"<</Length %d>>\nstream\n%s\nendstream" % (len(text), text)


def _pdf(objects: list[bytes], more: bytes = b"") -> bytes:
    out, places = b"%PDF-1.7\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + table + b"trailer\n<</Size %d/Root 1 0 R%s>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, more, len(out))
