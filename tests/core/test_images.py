"""What is read of a Dockerfile, and of what podman 5.8 and docker's BuildKit say when one fails."""

import re
import time

import pytest

from candide.core.images import (
    Instruction,
    Port,
    Wrong,
    container_name_of,
    context_of,
    given_ports,
    instructions,
    name_of,
    port_arguments,
    ports_of,
    said_of,
    wrong,
)
from candide.core.served_pages import address_in, shown

FILE = """\
FROM scratch
LABEL a=b
RUN apt-get update && \\
    # a remark
    apt-get install \\
    git
COPY a.txt /a.txt
COPY ${NAME} /b
"""


def test_an_instruction_goes_on_after_a_backslash():
    assert instructions(FILE)[2:4] == [Instruction(2, ("RUN", "apt-get", "update", "&&", "apt-get", "install", "git")), Instruction(6, ("COPY", "a.txt", "/a.txt"))]
    assert instructions("\\\n\\\nFROM a") == [Instruction(2, ("FROM", "a"))]
    assert instructions("") == []


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("Dockerfile", "my-project"),
        ("docker/Dockerfile", "my-project"),
        ("docker/Dockerfile.dev", "my-project:dev"),
        ("images/base/Containerfile", "base"),
        ("web/api.Dockerfile", "web:api"),
        ("-x/Dockerfile", "x"),
    ],
)
def test_an_image_is_named_after_its_folder_or_the_project(path, name):
    assert name_of(path, "My Project") == name


def test_the_files_are_taken_from_the_folder_that_has_most_of_them(tmp_path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker/start.sh").write_text("")
    (tmp_path / "pyproject.toml").write_text("")
    of = lambda text: context_of(tmp_path, "docker/Dockerfile", text)
    assert of("FROM a\nCOPY start.sh /") == tmp_path / "docker"
    assert of("FROM a\nCOPY docker/start.sh /\nCOPY *.toml /app/") == tmp_path
    assert of('COPY ["docker/start.sh", "/"]') == tmp_path
    assert of("COPY --chown=a:a docker/start.sh /") == tmp_path
    for says_nothing in ("COPY . /app", "COPY --from=x /docker/start.sh /", "ADD https://a.b/c /", "COPY $A /", "COPY", 'COPY ["a'):
        assert of(says_nothing) == tmp_path / "docker"


def test_a_file_that_is_not_there_is_on_its_line_for_podman():
    said = [
        "STEP 3/4: COPY a.txt /a.txt",
        "--> c353dfb48279",
        "STEP 4/4: COPY nothere.txt /b",
        'Error: building at STEP "COPY nothere.txt /b": checking on sources under "/p": copier: stat: "/nothere.txt": no such file or directory',
    ]
    assert wrong(said, FILE.replace("${NAME}", "nothere.txt")) == Wrong(7, 'checking on sources under "/p": copier: stat: "/nothere.txt": no such file or directory')
    assert wrong(said, FILE).line in (6, 7)  # the variable is filled in by then


def test_a_command_that_fails_says_its_last_line_for_podman():
    said = [
        "STEP 1/3: FROM scratch",
        "of another step",
        "STEP 3/3: RUN nothing",
        "/bin/sh: nothing: not found",
        ": exit status 127",
        'time="2026-12-27T16:33:57+01:00" level=error msg="did not get container create message"',
        'Error: building at STEP "RUN nothing": while running runtime: exit status 127',
    ]
    assert wrong(said, "FROM scratch\n\nRUN nothing\n") == Wrong(2, "it ended with exit code 127: /bin/sh: nothing: not found")
    assert wrong(said[:3] + said[-1:], "FROM scratch\n\nRUN nothing\n") == Wrong(2, "it ended with exit code 127")


def test_an_instruction_that_does_not_exist_says_so_and_no_more():
    said = ['Error: building at STEP "RUNN ": Build error: Unknown instruction: "RUNN" &imagebuilder.Step{Env:[]string{"PATH=/bin"}}']
    assert wrong(said, "FROM scratch\nRUNN x\n") == Wrong(1, 'Build error: Unknown instruction: "RUNN"')


def test_docker_says_the_line_itself():
    said = [
        "#5 ERROR: process \"/bin/sh -c nothing\" did not complete successfully: exit code: 127",
        "Dockerfile:3",
        "--------------------",
        "   3 | >>> RUN nothing",
        "--------------------",
        'ERROR: failed to build: failed to solve: process "/bin/sh -c nothing" did not complete successfully: exit code: 127',
    ]
    assert wrong(said, "") == Wrong(2, 'process "/bin/sh -c nothing" did not complete successfully: exit code: 127')
    assert wrong(["Cannot connect to the Docker daemon"], "") is None
    assert wrong([], "") is None


def test_a_file_made_to_be_slow_is_not():
    before = time.monotonic()
    text = "COPY " + "a* " * 200_000 + "\n" + "RUN a \\\n" * 20_000
    instructions(text)
    wrong(['Error: building at STEP "' + '": ' * 100_000], text)
    assert time.monotonic() - before < 2


@pytest.mark.parametrize(
    "said, ports",
    [
        ('{"80/tcp":{}}', [Port(80)]),
        ('{"53/udp":{},"8000-8002/tcp":{},"80/tcp":{},"9000/tcp":{}}', [Port(53, "udp"), Port(80), Port(8000), Port(8001), Port(8002), Port(9000)]),
        ('{"1-40/tcp":{}}', [Port(port) for port in range(1, 17)]),
        ('{"80":{},"99999/tcp":{},"x/tcp":{},"8-x/tcp":{}}', [Port(80)]),
        ("null", []),
        ("[80]", []),
        ("", []),
    ],
)
def test_the_ports_of_an_image_are_those_podman_and_docker_tell(said, ports):
    assert ports_of(said) == ports


def test_a_port_below_1024_is_given_to_this_computer_8000_higher_up():
    assert given_ports([Port(80), Port(443), Port(8000)], lambda _port: True) == [8080, 8443, 8000]


def test_a_port_that_is_taken_goes_to_the_next_free_one_above_it():
    taken = {8000, 8001}
    assert given_ports([Port(8000)], lambda port: port not in taken) == [8002]
    assert given_ports([Port(8000)], lambda _port: False) == [8000]  # no free one: the container says so
    assert given_ports([Port(65535)], lambda port: port != 65535) == [65535]  # there is none above


def test_two_ports_of_one_image_are_never_given_the_same_one():
    assert given_ports([Port(80), Port(8080)], lambda _port: True) == [8080, 8081]


def test_a_port_is_bound_to_this_computer_only_and_keeps_its_protocol():
    assert port_arguments([Port(80), Port(53, "udp")], [8080, 8053]) == ["-p", "127.0.0.1:8080:80", "-p", "127.0.0.1:8053:53/udp"]


def test_a_line_says_where_each_port_answers_outside_the_image():
    assert said_of(Port(80), 8080) == "Port 80 of the image answers at http://127.0.0.1:8080"
    assert said_of(Port(53, "udp"), 8053) == "Port 53 of the image answers at 127.0.0.1:8053, over udp"


def test_the_line_of_a_port_is_one_the_browser_offer_opens():
    """The program inside the container names the port it has there: outside it is another one, so that address may be wrong."""
    opened = address_in(said_of(Port(80), 8080))
    assert opened == "http://127.0.0.1:8080" and shown(opened) == "127.0.0.1:8080"
    assert shown(address_in("listening on http://0.0.0.0:80")) == "localhost:80"


def test_a_container_is_named_after_its_image_and_eight_random_hex_digits():
    name = container_name_of("web:api")
    assert re.fullmatch(r"candide-web-api-[0-9a-f]{8}", name) is not None
    assert container_name_of("web:api") != name
