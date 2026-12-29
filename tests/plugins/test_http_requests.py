"""The requests of an `.http` file as a plugin: the environments they may be sent with, the file a body may come from,
and what an agent is told of an answer."""

import contextvars
import json
import os
import sys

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


def _asked(core, **arguments) -> dict:
    return next(each for each in core.commands.list() if each.name == "http.send").shown(arguments)


def test_the_user_reads_where_an_agent_s_request_goes_and_it_is_that_one_which_is_sent(tmp_path, as_agent):
    with Web() as web:
        text = f"@at = {web.url}\n### Add\nPOST {{{{at}}}}/echo?key={{{{token}}}}\nX-Key: {{{{ token }}}}\n\n{{\"id\": \"{{{{$uuid}}}}\"}}\n"
        core = opened(tmp_path, {"api.http": text, "http-client.private.env.json": '{"dev": {"token": "secret", "other": 1}}'})
        asked = {"path": "api.http", "line": 3, "environment": "dev"}

        said = _asked(core, **asked)
        assert said["sends"] == f"POST {web.url}/echo"
        assert said["along"] == "a query; the headers X-Key; a body of 46 bytes; token of http-client.private.env.json"
        assert "secret" not in str(said)
        assert as_agent(core, "http.send", **asked).startswith("200 OK")
        with pytest.raises(HttpError, match="not the one the user was asked about"):
            as_agent(core, "http.send", **asked)  # nobody was asked again
        assert len(web.asked) == 1


def test_a_private_value_is_named_however_it_gets_there_and_is_never_in_the_question(tmp_path):
    secret = {"dev": {"token": "s3cret", "my key": "k3y", "unused": "x", "base": "http://127.0.0.1:9/t3nant"}}
    core = opened(tmp_path, {
        "api.http": "@auth = Bearer {{token}}\n### One\nGET {{base}}/a/{{ my key }}/b?c=d\nAuthorization: {{auth}}\nX-Other: {{public}}\n"
        "### Two\nGET ftp-{{token}}://a/b\n### Three\nPOST http://127.0.0.1:9/\n\n<@ ./body.json\n",
        "body.json": "{{public}}",
        "http-client.env.json": '{"dev": {"public": "{{my key}}"}}',
        "http-client.private.env.json": json.dumps(secret),
    })
    said = _asked(core, path="api.http", line=3, environment="dev")
    assert said["sends"] == "GET http://127.0.0.1:9, as {{base}}/a/{{my key}}/b"
    assert said["along"] == "a query; the headers Authorization, X-Other; base, my key, token of http-client.private.env.json"
    assert _asked(core, path="api.http", line=9, environment="dev")["along"] == "./body.json, 3 bytes; my key of http-client.private.env.json"
    wrong = _asked(core, path="api.http", line=7, environment="dev")
    assert wrong["sends"] == "nothing: ftp-{{token}}://a/b is not an address of the web"
    assert not any(value in str((said, wrong)) for value in ("s3cret", "k3y", "t3nant"))


def test_a_private_server_and_a_value_that_cannot_be_filled_are_not_in_the_question(tmp_path):
    core = opened(tmp_path, {
        "api.http": "GET /missions\nHost: {{host}}\n### Two\nGET http://127.0.0.1:9/{{odd}}\n### Three\nGET http://127.0.0.1:9/{{ none }}\n",
        "http-client.private.env.json": json.dumps({"dev": {"host": "a.b:8/t3nant", "odd": "x{{s3cret}}"}}),
    })
    asked = {"path": "api.http", "environment": "dev"}
    assert _asked(core, line=1, **asked)["sends"] == "GET http://a.b:8, as {{host}}/missions"
    assert _asked(core, line=4, **asked)["sends"] == "nothing: a value of http-client.private.env.json asks for another one, which cannot be filled in"
    assert _asked(core, line=6, **asked)["sends"] == "nothing: No value for {{none}}"


def test_a_value_of_the_file_may_use_one_of_the_environment(tmp_path):
    with Web() as web:
        core = opened(tmp_path, {"api.http": f"@auth = Bearer {{{{token}}}}\nGET {web.url}/echo\nX-Auth: {{{{auth}}}}\n", "http-client.env.json": '{"dev": {"token": "t"}}'})
        core.commands.run("http.send", path="api.http", line=2, environment="dev")
        assert web.last().headers["x-auth"] == "Bearer t"


def test_what_changed_since_the_question_is_not_sent_even_when_another_call_asked_about_it(tmp_path, as_agent):
    with Web() as web:
        core = opened(tmp_path, {"api.http": f"POST {web.url}/echo\n\nfine\n"})
        asked = {"path": "api.http", "line": 1}
        first = contextvars.copy_context()  # as two calls of an agent are
        first.run(_asked, core, **asked)
        (core.workspace.root / "api.http").write_text(f"POST {web.url}/echo\n\nother\n")
        contextvars.copy_context().run(_asked, core, **asked)

        with pytest.raises(HttpError, match="ask again"):
            first.run(as_agent, core, "http.send", **asked)
        assert not web.asked


def test_a_question_that_could_not_be_put_sends_nothing(tmp_path, as_agent):
    with Web() as web:
        core = opened(tmp_path, {"api.http": f"GET {web.url}/missions?a={{{{none}}}}\n"})
        assert _asked(core, path="api.http", line=1)["sends"] == "nothing: No value for {{none}}"
        (core.workspace.root / "api.http").write_text(f"GET {web.url}/missions\n")
        with pytest.raises(HttpError, match="ask again"):
            as_agent(core, "http.send", path="api.http", line=1)
        assert not web.asked


def test_an_agent_is_told_of_a_redirect_to_another_server_and_does_not_follow_it(tmp_path, as_agent):
    with Web() as web, Web() as other:
        web.away = other.url
        core = opened(tmp_path, {"api.http": f"GET {web.url}/to-other\n"})
        _asked(core, path="api.http", line=1)
        said = as_agent(core, "http.send", path="api.http", line=1)
        assert said.startswith("302") and f"Location: {other.url}/echo" in said and not other.asked


@pytest.mark.parametrize("name", ["http-client.private.env.json", "HTTP-CLIENT.PRIVATE.ENV.JSON", "http-client.private.env.json. .", "http-client.private.env.json::$DATA", "other.json"])
def test_the_file_of_secrets_is_no_body(tmp_path, name):
    core = opened(tmp_path, {"api.http": f"POST http://127.0.0.1:9/\n\n< ./{name}\n", "http-client.private.env.json": "{}"})
    file = core.workspace.root / name
    if name == "other.json":
        os.link(file.with_name("http-client.private.env.json"), file)
    elif sys.platform != "win32":
        file.write_text("{}")
    is_a_name = sys.platform != "win32" or name.lower().endswith(".json")  # Windows opens the file of secrets by the others too
    with pytest.raises(HttpError, match="holds secrets" if is_a_name else "is not a file of the project"):
        core.commands.run("http.send", path="api.http", line=1)


def test_an_environment_that_is_not_there_is_named(tmp_path):
    core = opened(tmp_path, {"api.http": "GET http://127.0.0.1:9/\n", "http-client.env.json": '{"dev": {}, "prod": {}}'})
    with pytest.raises(HttpError, match="no environment is named test: there is dev, prod"):
        core.commands.run("http.send", path="api.http", line=1, environment="test")
