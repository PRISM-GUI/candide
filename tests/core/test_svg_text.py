"""The text of an exported SVG takes the same room in any font."""

import io
import pathlib

import pytest

from candide.core.svg_text import is_measured, steady, text_width

SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 60">\
<text xml:space="preserve" x="10" y="20" font-family="{font}, sans-serif" font-size="20" fill="black" dominant-baseline="hanging">\
What &lt;does&gt; &quot;it&quot; say?</text></svg>"""
DEJAVU = pathlib.Path("/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf")


def test_a_text_gets_the_baseline_and_the_width_prism_gave_it():
    out = steady(SVG.format(font="Noto Sans"))
    assert 'y="41.38"' in out and "dominant-baseline" not in out  # 20 + the ascent of 1.069 for a size of 1
    assert f'textLength="{text_width(chr(34).join(("What <does> ", "it", " say?")), 20):.1f}"' in out
    assert "What &lt;does&gt; &quot;it&quot; say?</text>" in out and 'xml:space="preserve"' in out


def test_a_centred_text_stays_centred_on_its_line():
    svg = '<text x="5" y="10" font-size="10" text-anchor="middle" dominant-baseline="central">ab</text>'
    assert 'y="13.88"' in steady(svg) and 'text-anchor="middle"' in steady(svg)


def test_bold_is_wider_and_an_empty_text_has_no_width():
    assert text_width("label", 10, bold=True) > text_width("label", 10) == pytest.approx(22.56)
    assert "textLength" not in steady('<text x="1" y="1" font-size="9"></text>')


def test_what_is_not_text_is_left_alone():
    svg = '<svg><rect width="3"/><g clip-path="url(#a)"></g></svg>'
    assert steady(svg) == svg


def test_what_no_xml_may_hold_is_left_out():
    assert steady("<g>a\x00b\x1b\ud800\uffff\n\U0001f600</g>") == "<g>ab\n\U0001f600</g>"


def test_the_letters_prisms_own_pictures_have():
    assert is_measured("naïve — “café” €\n") and not is_measured("Привет") and not is_measured("漢字")


@pytest.mark.skipif(not DEJAVU.is_file(), reason="needs a font wider than Noto Sans")
def test_another_font_draws_in_the_same_room():
    resvg_py, Image = pytest.importorskip("resvg_py"), pytest.importorskip("PIL.Image")

    def ink(svg):
        """Where a font that is not Noto Sans puts the text: left, top, right, bottom."""
        png = resvg_py.svg_to_bytes(
            svg_string=svg, skip_system_fonts=True, font_files=[str(DEJAVU)], font_family="DejaVu Sans", sans_serif_family="DejaVu Sans"
        )
        return Image.open(io.BytesIO(png)).getchannel("A").getbbox()

    svg = SVG.format(font="Noto Sans")
    end = 10 + text_width('What <does> "it" say?', 20)
    assert ink(svg)[2] > end + 10
    assert ink(steady(svg))[2] == pytest.approx(end, abs=2)
