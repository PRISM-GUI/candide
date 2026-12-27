"""What is read of a Dockerfile, and of what podman 5.8 and docker's BuildKit say when one fails."""

import time

import pytest

from candide.core.images import Instruction, Wrong, context_of, instructions, name_of, wrong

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
