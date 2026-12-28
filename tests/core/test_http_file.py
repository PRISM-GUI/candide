"""Reading an `.http` file: its requests, its variables and the values filled into them, with no disk and no network."""

import re
import time

import pytest

from candide.core import http_file
from candide.core.http_file import HttpError, colours, environments_of, filled, request_at, requests_of, variables_of

EXAMPLE = """\
@host = http://127.0.0.1:8000
@token = abc

### List the missions
GET {{host}}/missions?limit=3
    &sort=name
Accept: application/json
Authorization: Bearer {{token}}

###
# @name add
POST {{host}}/missions HTTP/1.1
Content-Type: application/json

{"name": "{{$uuid}}"}

### From a file
PUT {{host}}/data
< ./data.json
"""


def test_the_requests_of_the_example():
    requests = requests_of(EXAMPLE)

    assert [(each.title, each.method, each.address) for each in requests] == [
        ("List the missions", "GET", "{{host}}/missions?limit=3&sort=name"),
        ("add", "POST", "{{host}}/missions"),
        ("From a file", "PUT", "{{host}}/data"),
    ]
    assert [(each.first, each.line) for each in requests] == [(3, 4), (9, 11), (16, 17)]
    assert requests[0].headers == (("Accept", "application/json"), ("Authorization", "Bearer {{token}}"))
    assert (requests[0].body, requests[0].body_file) == ("", "")
    assert requests[1].headers == (("Content-Type", "application/json"),)
    assert requests[1].body == '{"name": "{{$uuid}}"}'
    assert (requests[2].body, requests[2].body_file, requests[2].fills_file) == ("", "./data.json", False)
    assert not any(each.has_script for each in requests)


def test_a_file_whose_lines_end_in_crlf_reads_the_same():
    assert requests_of(EXAMPLE.replace("\n", "\r\n")) == requests_of(EXAMPLE)
    assert variables_of(EXAMPLE.replace("\n", "\r\n")) == variables_of(EXAMPLE)


def test_a_file_of_comments_holds_no_request():
    assert requests_of("# a note\n// another\n\n@host = http://127.0.0.1\n\n# done\n") == []


def test_a_request_without_a_title_is_known_by_its_method_and_address():
    (request,) = requests_of("@host = http://localhost\n\nGET {{host}}/missions\n\n")

    assert request.title == "GET /missions"
    assert request.first == request.line == 2


def test_a_method_that_is_written_is_kept_and_get_is_the_one_nobody_writes():
    text = "###\nGET /a HTTP/1.1\n\n###\nDELETE /b\n\n###\n/only-an-address\n"

    assert [(each.method, each.address) for each in requests_of(text)] == [
        ("GET", "/a"),
        ("DELETE", "/b"),
        ("GET", "/only-an-address"),
    ]


def test_a_value_uses_the_variables_written_above_it():
    assert variables_of("@host = http://127.0.0.1:8000\n@api = {{host}}/api\n@one = {{api}}/1\n") == {
        "host": "http://127.0.0.1:8000",
        "api": "http://127.0.0.1:8000/api",
        "one": "http://127.0.0.1:8000/api/1",
    }


def test_a_variable_is_not_read_after_the_request_line():
    assert variables_of("@host = a\n\nGET {{host}}/x\n\n@late = b\n") == {"host": "a"}


def test_a_value_that_leads_to_itself_is_named():
    with pytest.raises(HttpError, match="`a` is defined by itself"):
        variables_of("@a = x{{a}}\n")
    with pytest.raises(HttpError, match="`a` is defined by itself"):
        filled("{{a}}", {"a": "x{{a}}"})


def test_a_value_that_leads_to_another_that_leads_back_is_named():
    with pytest.raises(HttpError, match="is defined by itself"):
        filled("{{a}}", {"a": "{{b}}", "b": "{{a}}"})


def test_values_that_double_stop_at_one_megabyte_and_not_later():
    text = "".join(f"@v{at} = " + ("x" if at == 0 else f"{{{{v{at - 1}}}}}{{{{v{at - 1}}}}}") + "\n" for at in range(40))
    started = time.monotonic()

    with pytest.raises(HttpError, match="1 MB"):
        variables_of(text)

    assert time.monotonic() - started < 1.0


def test_filling_stops_at_one_megabyte():
    with pytest.raises(HttpError, match="1 MB"):
        filled("{{a}}", {"a": "x" * 2_000_000})


def test_the_bytes_it_makes_are_counted_not_the_letters(monkeypatch):
    monkeypatch.setattr(http_file, "MOST_BYTES", 4)

    assert filled("éé", {}) == "éé"
    with pytest.raises(HttpError):
        filled("ééé", {})  # three letters, six bytes


def test_a_value_nobody_gives_is_named():
    with pytest.raises(HttpError, match=r"No value for \{\{token\}\}"):
        filled("Bearer {{token}}", {})

    with pytest.raises(HttpError, match=r"No value for \{\{\$whenever\}\}"):
        filled("{{$whenever}}", {})


def test_the_values_only_one_place_gives_are_filled():
    *made, stamp, iso, number = filled("{{$uuid}} {{$guid}} {{$random.uuid}} {{$timestamp}} {{$isoTimestamp}} {{$randomInt}}", {}).split(" ")

    assert all(len(value) == 36 and value.count("-") == 4 for value in made)
    assert stamp.isdigit() and abs(int(stamp) - time.time()) < 60
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", iso)
    assert 0 <= int(number) <= 1000


def test_what_is_not_a_value_stays_as_it_is():
    assert filled("a {brace} and {{ host }}", {"host": "here"}) == "a {brace} and here"


def test_a_file_may_hold_five_hundred_requests():
    requests = requests_of("".join(f"### {at}\nGET http://h/{at}\n\n" for at in range(500)))

    assert len(requests) == 500
    assert (requests[-1].title, requests[-1].line) == ("499", 1498)


def test_no_more_than_five_hundred_requests_are_read():
    assert len(requests_of("".join(f"### {at}\nGET http://h/{at}\n\n" for at in range(600)))) == 500


def test_a_line_belongs_to_the_part_it_is_in():
    requests = requests_of(EXAMPLE)

    assert request_at(requests, 0) is None
    assert request_at(requests, 3) is requests[0]
    assert request_at(requests, 8) is requests[0]
    assert request_at(requests, 10) is requests[1]
    assert request_at(requests, 15) is requests[1]
    assert request_at(requests, 16) is requests[2]
    assert request_at(requests, 900) is requests[2]
    assert request_at([], 0) is None


def test_a_script_after_the_body_is_dropped_and_said():
    (request,) = requests_of("### One\nGET http://h/x\n\n> {% client.global.set('a', 1) %}\n<> ./handler.js\n")

    assert request.has_script and request.body == ""


def test_what_a_script_line_follows_does_not_become_part_of_the_body():
    (request,) = requests_of('### Two\nPOST http://h/x\nContent-Type: application/json\n\n{"a": 1}\n> ./sign.js\n')

    assert (request.body, request.has_script) == ('{"a": 1}', True)


def test_a_comment_between_the_headers_is_not_one_of_them():
    (request,) = requests_of("### One\nGET http://h/x\n# a note\n// another\nAccept: text/plain\n\nbody\n")

    assert request.headers == (("Accept", "text/plain"),)
    assert request.body == "body"


def test_the_body_keeps_its_lines_but_not_the_empty_ones_after():
    (request,) = requests_of("### One\nPOST http://h/x\n\nfirst\n\nsecond\n\n\n")

    assert request.body == "first\n\nsecond"


def test_a_body_that_begins_with_a_less_than_sign_is_what_is_sent():
    (request,) = requests_of("### One\nPOST http://h/x\n\n<note/>\n")

    assert (request.body, request.body_file) == ("<note/>", "")


def test_the_private_environments_win_name_by_name():
    public = '{"dev": {"host": "a", "port": 8080, "on": true, "more": [1]}, "prod": {"host": "b"}}'
    private = '{"dev": {"host": "c", "off": false}}'

    assert environments_of(public, private) == {
        "dev": {"host": "c", "port": "8080", "on": "true", "off": "false"},
        "prod": {"host": "b"},
    }


def test_what_is_not_json_is_not_an_error_here():
    assert environments_of("not json at all", "") == {}
    assert environments_of("[1, 2]", '{"dev": "no"}') == {}


def test_a_script_of_several_lines_is_not_a_body():
    text = """### One
< {%
  request.variables.set("a", "1")
%}
@b = 2
POST http://x/a

{"a": 1}
> {%
client.global.set("token", response.body.token);
%}

### Two
GET http://x/b

> ./after.js
>> answer.json

### Three
POST http://x/c

> a quoted line
and more
"""
    one, two, three = requests_of(text)
    assert (one.method, one.body, one.has_script, one.line) == ("POST", '{"a": 1}', True, 5)
    assert (two.body, two.has_script) == ("", True)
    assert (three.body, three.has_script) == ("> a quoted line\nand more", False)
    assert variables_of(text) == {"b": "2"}


def test_each_part_has_its_colour():
    text = "@h\u00e9 = x\n### One\nPOST {{h\u00e9}}/a?b={{c}}\n# why\nAccept: text\n\n# in the body\nAccept: {{c}}\n"
    assert colours(text) == [
        (0, 0, 5, "property"),
        (1, 0, 7, "function"),
        (2, 0, 4, "keyword"), (2, 5, 12, "number"), (2, 17, 22, "number"),
        (3, 0, 5, "comment"),
        (4, 0, 6, "property"),
        (7, 8, 13, "number"),
    ]
    assert colours("GET " + "{{a}}" * 200_000) == []
