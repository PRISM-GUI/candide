"""The requests of an `.http` file as a plugin: the environments they may be sent with, the file a body may come from,
and what an agent is told of an answer."""

import json
import os

import pytest
from fake_requests import Web
from plugins.test_fpga import new_core

from candide.core.http_file import HttpError
from candide.plugins import http_requests


def _plugin(root):
    """The plugin on a project, with the folder resolved as the window opens it: a link in its way would be another file."""
    core = new_core(root.resolve())
    http_requests.activate(core)
    return core


def opened(tmp_path, files: dict[str, str]):
    """A project with those files in it, and the plugin on it."""
    root = tmp_path / "project"
    root.mkdir(parents=True)
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return _plugin(root)


def test_the_requests_are_listed_without_any_value_of_the_file(tmp_path):
    core = opened(tmp_path, {"api.http": "@host = http://127.0.0.1:9\n@token = secret\n\n### List\nGET {{host}}/missions\n"})
    listed = core.commands.run("http.requests", path="api.http")

    assert listed == [{"title": "List", "method": "GET", "address": "{{host}}/missions", "line": 5}]
    assert "secret" not in json.dumps(listed)


def test_a_request_is_sent_with_its_values_filled(tmp_path):
    with Web() as web:
        core = opened(tmp_path, {"api.http": f"@host = {web.url}\n\n### List\nGET {{{{host}}}}/missions\n"})
        said = core.commands.run("http.send", path="api.http", line=4)

    assert said.splitlines()[0] == "200 OK"
    assert '"name": "a"' in said
    assert web.last().path == "/missions"


def test_what_sets_a_cookie_is_hidden_from_an_agent(tmp_path):
    with Web() as web:
        core = opened(tmp_path, {"api.http": f"### Cookie\nGET {web.url}/cookie\n"})
        said = core.commands.run("http.send", path="api.http", line=1)

    assert "Set-Cookie: (hidden)" in said and "session=secret" not in said


def test_sending_always_needs_the_approval_of_the_user(tmp_path):
    core = opened(tmp_path, {"api.http": "### List\nGET http://127.0.0.1:9/\n"})
    infos = {info.name: info for info in core.commands.list()}

    assert infos["http.send"].always_asks is True
    assert infos["http.send"].needs_approval({"path": "api.http", "line": 1}) and infos["http.send"].insists({})
    assert not infos["http.requests"].needs_approval({"path": "api.http"})


def test_the_environments_of_the_folder_above_are_read_and_the_private_ones_win(tmp_path):
    with Web() as public, Web() as private:
        core = opened(
            tmp_path,
            {
                "http-client.env.json": json.dumps({"dev": {"host": public.url}, "prod": {"host": public.url}}),
                "http-client.private.env.json": json.dumps({"dev": {"host": private.url}}),
                "sub/api.http": "### List\nGET {{host}}/missions\n",
            },
        )

        assert core.http.environments("sub/api.http") == ["dev", "prod"]
        core.commands.run("http.send", path="sub/api.http", line=2, environment="dev")
        assert [each.path for each in private.asked] == ["/missions"]
        assert public.asked == []
        core.commands.run("http.send", path="sub/api.http", line=2, environment="prod")
        assert [each.path for each in public.asked] == ["/missions"]


def test_an_environment_file_above_the_project_is_not_read(tmp_path):
    with Web() as web:
        (tmp_path / "http-client.env.json").write_text(json.dumps({"outside": {"host": web.url}}))
        core = opened(tmp_path, {"api.http": "### List\nGET http://127.0.0.1:9/\n"})

        assert core.http.environments("api.http") == []


def test_an_environment_file_that_is_not_json_is_said(tmp_path):
    core = opened(tmp_path, {"http-client.env.json": "not json", "api.http": "### List\nGET http://127.0.0.1:9/\n"})

    assert core.http.read("api.http", "### List\nGET http://127.0.0.1:9/\n").trouble == (
        "http-client.env.json is not JSON: no environment is read there"
    )
    assert core.http.environments("api.http") == []


def test_a_body_is_sent_from_the_file_it_names(tmp_path):
    with Web() as web:
        core = opened(tmp_path, {"data.json": '{"a": 1}', "api.http": f"### Put\nPUT {web.url}/echo\n< ./data.json\n"})
        core.commands.run("http.send", path="api.http", line=2)

    assert web.last().body == b'{"a": 1}'


def test_a_body_file_has_its_values_filled_when_the_line_says_so(tmp_path):
    with Web() as web:
        core = opened(
            tmp_path,
            {"body.json": '{"name": "{{name}}"}', "api.http": f"@name = one\n\n### Put\nPUT {web.url}/echo\n<@ ./body.json\n"},
        )
        core.commands.run("http.send", path="api.http", line=4)

    assert web.last().body == b'{"name": "one"}'


def test_a_body_from_a_file_outside_the_project_is_refused(tmp_path):
    (tmp_path / "secret.json").write_text('{"name": "secret"}')
    core = opened(tmp_path, {"sub/api.http": "### Put\nPUT http://127.0.0.1:9/data\n< ../../secret.json\n"})

    with pytest.raises(HttpError, match="is not a file of the project"):
        core.commands.run("http.send", path="sub/api.http", line=2)


def test_a_body_from_a_file_reached_through_a_link_is_refused(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "real.json").write_text('{"a": 1}')
    try:
        os.symlink(tmp_path / "real.json", root / "data.json")
    except (OSError, NotImplementedError):
        pytest.skip("this system does not make links")
    core = _plugin(root)
    (root / "api.http").write_text("### Put\nPUT http://127.0.0.1:9/data\n< ./data.json\n")

    with pytest.raises(HttpError, match="is not a file of the project"):
        core.commands.run("http.send", path="api.http", line=2)


def test_what_is_not_a_file_of_the_project_is_not_read(tmp_path):
    core = opened(tmp_path, {"api.http": "### List\nGET http://127.0.0.1:9/\n"})

    with pytest.raises(HttpError, match="not a file of the project"):
        core.commands.run("http.requests", path="../api.http")
    with pytest.raises(HttpError, match="cannot be read"):
        core.commands.run("http.requests", path="gone.http")


def test_a_request_is_known_by_the_line_it_is_at(tmp_path):
    core = _plugin(tmp_path)
    text = "### One\nGET http://127.0.0.1:9/\n\n### Two\nGET http://127.0.0.1:9/\n"
    (tmp_path / "api.http").write_text(text)

    assert [(each.title, each.line) for each in core.http.read("api.http", text).requests] == [("One", 1), ("Two", 4)]


def test_the_user_reads_where_an_agent_s_request_goes_and_it_is_that_one_which_is_sent(tmp_path):
    with Web() as web:
        text = f"@token = secret\n### Add\nPOST {web.url}/echo?key={{{{token}}}}\n\n{{\"id\": \"{{{{$uuid}}}}\"}}\n"
        core = opened(tmp_path, {"api.http": text})
        info = next(each for each in core.commands.list() if each.name == "http.send")
        asked = {"path": "api.http", "line": 3}

        assert info.shown(asked) == {**asked, "sends": f"POST {web.url}/echo"}
        assert core.commands.run("http.send", **asked).startswith("200 OK")
        info.shown(asked)
        (core.workspace.root / "api.http").write_text(text.replace("/echo", "/missions"))
        with pytest.raises(HttpError, match="has changed since the user was asked"):
            core.commands.run("http.send", **asked)
        assert len(web.asked) == 1
        assert "no request at line 1" in info.shown({"path": "api.http", "line": 1})["sends"]


def test_an_environment_that_is_not_there_is_named(tmp_path):
    core = opened(tmp_path, {"api.http": "GET http://127.0.0.1:9/\n", "http-client.env.json": '{"dev": {}, "prod": {}}'})
    with pytest.raises(HttpError, match="no environment is named test: there is dev, prod"):
        core.commands.run("http.send", path="api.http", line=1, environment="test")
