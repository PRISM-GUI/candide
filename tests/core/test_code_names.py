import time

import pytest

from candide.core.code_names import place_of

FILES = {
    "app.py": """\
import prism


class Part(prism.Model):
    rate = prism.field(0.5)


class Lab(Part):
    name = prism.field("PRISM")
    notes = prism.document(
        '''
Lab notes
'''
    )

    # rate is of Part
    def view(self, vb):
        rate = 1
        vb.widget(self.name)


rate = 3
""",
    "src/lab.hpp": """\
#pragma once
struct Dial;
struct Bench;   // see below

namespace lab {
struct Dial {
    core::Field<int> count{0};
    core::Field<ui::Slider<double>> rate{{.value = 0.5}};
    void view(app::ViewBuilder& vb) { vb.widget(count); }
};
struct BenchOptions { int title; };
class PRISM_API Bench final : public Base {
public:
    void set(int title);
    core::Field<std::string> title{"Bench"},
                             other;
    Dial& dial;
    int plain;
};
}
""",
    "docs/lab.md": "class Lab:\n    name = 3\n",
}


def _found(name):
    place = place_of(name, FILES, FILES.get)
    if place is None:
        return None
    line = FILES[place.path].splitlines()[place.line]
    return place.path, line.strip(), line[place.column :].split("(")[0].split("{")[0].split()[0]


@pytest.mark.parametrize(
    ("name", "path", "line", "word"),
    [
        ("Lab.name", "app.py", 'name = prism.field("PRISM")', "name"),
        ("Part.rate", "app.py", "rate = prism.field(0.5)", "rate"),
        ("Lab.notes", "app.py", "notes = prism.document(", "notes"),
        ("Lab", "app.py", "class Lab(Part):", "Lab"),
        ("Dial::count", "src/lab.hpp", "core::Field<int> count{0};", "count"),
        ("Dial::rate", "src/lab.hpp", "core::Field<ui::Slider<double>> rate{{.value = 0.5}};", "rate"),
        ("Bench::title", "src/lab.hpp", 'core::Field<std::string> title{"Bench"},', "title"),
        ("Bench::dial", "src/lab.hpp", "Dial& dial;", "dial;"),
        ("Bench::plain", "src/lab.hpp", "int plain;", "plain;"),
        ("Bench", "src/lab.hpp", "class PRISM_API Bench final : public Base {", "Bench"),
    ],
)
def test_the_line_that_says_it_is_found(name, path, line, word):
    assert _found(name) == (path, line, word)


def test_a_member_that_is_made_as_the_program_runs_leads_to_its_class():
    assert _found("Lab.made")[1] == "class Lab(Part):"


@pytest.mark.parametrize("name", ["Nothing::here", "", 'Lab.made "here"', "a::b::c", "Lab.(.*)+"])
def test_what_is_nowhere_or_no_name_has_no_place(name):
    assert _found(name) is None


def test_the_first_file_that_has_it_is_meant():
    files = {"a.py": "class Lab:\n    x = 1\n", "b.py": "class Lab:\n    y = 1\n"}
    assert place_of("Lab.y", ["a.py", "b.py"], files.get) == ("b.py", 1, 4)
    assert place_of("Lab.z", ["a.py", "b.py"], files.get).path == "a.py"


@pytest.mark.timeout(60)  # a pattern that never ends; how long it may take is the CPU time below
@pytest.mark.parametrize("filling", ["struct Lab ", "{", "a ", " ", "&", "x&", "\n", "class ", "rate "])
def test_a_long_or_odd_file_takes_no_time(filling):
    began = time.process_time()  # not the clock: a loaded computer made it 2.5 times as long
    head = "struct Lab : Base {\n"
    for text in (filling * 200_000, head + filling * 200_000, filling * 200_000 + "\n" + head):
        for name in ("Lab::rate", "Lab.rate"):
            for path in ("a.hpp", "a.py"):
                place_of(name, [path], {path: text}.get)
    assert place_of("Lab::rate", ["a.hpp"], {"a.hpp": filling * 200_000 + "\n" + head}.get) is not None
    assert time.process_time() - began < 10
