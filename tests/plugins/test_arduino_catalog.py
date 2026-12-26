"""Which library has a header, among those of Arduino's catalogue."""

import json

import pytest

from candide.plugins.arduino_catalog import Library, catalog, examples, for_header, installed, is_name, lacks


def _library(name, *headers, used=0, about=""):
    return Library(name, about=about, headers=headers, used_by=used)


@pytest.mark.parametrize("header, there, best", [
    ("OneWire.h", [_library("OneWireNg", "OneWireNg.h", used=9), _library("OneWire")], "OneWire"),
    ("Adafruit_GFX.h", [_library("PL_microEPD", "Adafruit_GFX.h"), _library("Adafruit GFX Library")], "Adafruit GFX Library"),
    ("LiquidCrystal_I2C.h", [_library("LiquidCrystal I2C")], "LiquidCrystal I2C"),
    ("DHT.h", [_library("DHTNEW"), _library("DHT sensor library")], "DHT sensor library"),
    ("Pump.h", [_library("Garden kit", "Pump.h")], "Garden kit"),
])  # fmt: skip
def test_the_library_of_a_header(header, there, best):
    lack = for_header(header, there)
    assert lack.sure and lack.libraries[0].name == best


def test_one_that_may_have_it_is_not_sure():
    lack = for_header("motor.h", [_library("Two", "motor.h", used=1), _library("One", "motor.h", used=1), _library("Shield", about="Drives a motor"), _library("Lamp")])
    assert not lack.sure and [library.name for library in lack.libraries] == ["Two", "One", "Shield"]
    assert for_header("mine.h", [_library("Lamp")]).libraries == ()


def test_what_a_build_failed_without():
    assert lacks(["/a/a.ino:1:10: fatal error: DHT.h: No such file or directory", "x"]).header == "DHT.h"
    assert lacks(["Error during build: Platform 'esp32:esp32' not found: platform not installed"]).platform == "esp32:esp32"
    assert lacks(["a.ino:1: error: no such thing"]) == lacks([])


def test_the_reports_of_arduino_cli():
    said = {"libraries": [{"name": "A", "latest": {"author": "Me <a@b.c>", "sentence": "Does\n it."}}, {"name": "-x"}, 3, {"name": "B", "latest": {"dependencies": [{"name": "A"}]}}]}
    assert [str(library) for library in catalog(json.dumps(said), ["B"])] == ["A, by Me: Does it.", "B  (installed)"]
    assert catalog("", []) == installed("[]") == examples("{}") == []


def test_a_name_is_no_option():
    assert is_name("Adafruit GFX Library") and is_name("DHT-sensor_1.0+x")
    assert not any(map(is_name, ["", "-x", "a@1", "a;b", "../a"]))
