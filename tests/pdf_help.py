"""A PDF small enough to be written by hand: two pages, the second turned, with text, a chapter, a link inside it and one to the web."""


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


def _stream(text: bytes) -> bytes:
    return b"<</Length %d>>\nstream\n%s\nendstream" % (len(text), text)


def _pdf(objects: list[bytes]) -> bytes:
    out, places = b"%PDF-1.7\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + table + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, len(out))
