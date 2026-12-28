import json

from candide.plugins.github_model import (
    PrTarget,
    PullRequest,
    Repository,
    own_remote,
    parse_pull_requests,
    parse_repository,
    pr_line,
    pr_link,
    goes_nowhere,
    pr_target,
    proposed,
    remote_owner,
)


def _item(number, title, author, branch, draft=False, rollup="absent"):
    item = {
        "number": number,
        "title": title,
        "author": {"login": author},
        "headRefName": branch,
        "isDraft": draft,
    }
    if rollup != "absent":
        item["statusCheckRollup"] = rollup
    return item


def test_a_pr_with_all_passing_checks():
    text = json.dumps(
        [
            _item(12, "Fix the parser", "alice", "fix-parser"),
            _item(
                13,
                "Mixed conclusions",
                "bob",
                "b",
                rollup=[
                    {"status": "COMPLETED", "conclusion": "SUCCESS"},
                    {"status": "COMPLETED", "conclusion": "NEUTRAL"},
                    {"status": "COMPLETED", "conclusion": "SKIPPED"},
                    {"status": "COMPLETED", "conclusion": ""},
                ],
            ),
        ]
    )
    assert parse_pull_requests(text) == [
        PullRequest(12, "Fix the parser", "alice", "fix-parser", False, "none"),
        PullRequest(13, "Mixed conclusions", "bob", "b", False, "passing"),
    ]


def test_a_failing_check_among_passing_ones():
    text = json.dumps(
        [
            _item(
                14,
                "One fails",
                "carol",
                "c",
                rollup=[
                    {"status": "COMPLETED", "conclusion": "SUCCESS"},
                    {"status": "COMPLETED", "conclusion": "FAILURE"},
                ],
            ),
        ]
    )
    assert parse_pull_requests(text)[0].checks == "failing"


def test_every_failing_conclusion_and_state():
    failing = [
        {"status": "COMPLETED", "conclusion": c}
        for c in (
            "FAILURE",
            "TIMED_OUT",
            "ACTION_REQUIRED",
            "STARTUP_FAILURE",
            "CANCELLED",
        )
    ] + [{"state": "ERROR"}, {"state": "FAILURE"}]
    text = json.dumps([_item(15, "All failing", "d", "d", rollup=failing)])
    assert parse_pull_requests(text)[0].checks == "failing"


def test_a_check_still_running_is_pending():
    text = json.dumps(
        [
            _item(
                16,
                "In progress",
                "e",
                "e",
                rollup=[
                    {"status": "COMPLETED", "conclusion": "SUCCESS"},
                    {"status": "IN_PROGRESS", "conclusion": ""},
                ],
            ),
            _item(
                17, "Queued", "f", "f", rollup=[{"status": "QUEUED", "conclusion": ""}]
            ),
        ]
    )
    assert [pr.checks for pr in parse_pull_requests(text)] == ["pending", "pending"]


def test_a_status_context_pending_or_expected_is_pending():
    text = json.dumps(
        [
            _item(18, "Pending", "g", "g", rollup=[{"state": "PENDING"}]),
            _item(19, "Expected", "h", "h", rollup=[{"state": "EXPECTED"}]),
            _item(20, "Success", "i", "i", rollup=[{"state": "SUCCESS"}]),
        ]
    )
    assert [pr.checks for pr in parse_pull_requests(text)] == [
        "pending",
        "pending",
        "passing",
    ]


def test_a_rollup_that_is_null_or_missing_is_none():
    text = json.dumps(
        [
            _item(21, "Null rollup", "j", "j", rollup=None),
            _item(22, "Missing rollup", "k", "k"),
        ]
    )
    assert [pr.checks for pr in parse_pull_requests(text)] == ["none", "none"]


def test_a_draft_pr_parses():
    text = json.dumps([_item(23, "A draft", "l", "l", draft=True)])
    assert parse_pull_requests(text) == [
        PullRequest(23, "A draft", "l", "l", True, "none")
    ]


def test_a_pr_of_a_deleted_account_is_a_ghost():
    item = _item(24, "Gone", "ghost", "g")
    item["author"] = None
    assert parse_pull_requests(json.dumps([item])) == [
        PullRequest(24, "Gone", "ghost", "g", False, "none")
    ]


def test_label_of_a_passing_pr():
    pr = PullRequest(12, "Fix the parser", "alice", "b", False, "passing")
    assert pr_line(pr) == ("#12 Fix the parser", "alice", "passing")


def test_label_of_a_failing_draft():
    pr = PullRequest(12, "Fix the parser", "alice", "b", True, "failing")
    assert pr_line(pr) == ("#12 Fix the parser", "alice, draft", "failing")


def test_label_of_a_pending_pr_and_of_one_with_no_checks():
    assert pr_line(PullRequest(1, "T", "a", "b", False, "pending")) == ("#1 T", "a", "pending")
    assert pr_line(PullRequest(1, "T", "a", "b", False, "none")) == ("#1 T", "a", "none")


def test_a_fork_repository():
    text = json.dumps(
        {
            "nameWithOwner": "alice/candide",
            "isFork": True,
            "parent": {"name": "candide", "owner": {"login": "PRISM-GUI"}},
        }
    )
    assert parse_repository(text) == Repository(
        "alice/candide", True, "PRISM-GUI/candide"
    )


def test_a_plain_repository():
    text = json.dumps(
        {
            "nameWithOwner": "PRISM-GUI/candide",
            "isFork": False,
            "parent": None,
        }
    )
    assert parse_repository(text) == Repository("PRISM-GUI/candide", False, "")


def test_remote_owner_for_every_github_url_form():
    assert remote_owner("https://github.com/o/n") == ("o", "n")
    assert remote_owner("https://github.com/o/n.git") == ("o", "n")
    assert remote_owner("git@github.com:o/n.git") == ("o", "n")
    assert remote_owner("ssh://git@github.com/o/n.git") == ("o", "n")
    assert remote_owner("https://github.com/o/n/") == ("o", "n")
    assert remote_owner("ssh://git@github.com/o/n/") == ("o", "n")
    assert remote_owner("git@github.com:o/n") == ("o", "n")


def test_remote_owner_rejects_other_hosts_and_local_paths():
    assert remote_owner("https://gitlab.com/o/n") is None
    assert remote_owner("git@gitlab.com:o/n.git") is None
    assert remote_owner("/local/path") is None
    assert remote_owner("https://github.com/o") is None


def test_own_remote_prefers_the_users_own_remote():
    remotes = {
        "origin": "https://github.com/PRISM-GUI/candide.git",
        "alice": "https://github.com/alice/candide.git",
    }
    assert own_remote(remotes, "alice") == "alice"
    assert own_remote(remotes, "ALICE") == "alice"  # case-insensitive


def test_own_remote_falls_back_to_a_github_origin():
    remotes = {"origin": "https://github.com/PRISM-GUI/candide.git"}
    assert own_remote(remotes, "someone-else") == "origin"


def test_own_remote_is_none_without_a_github_remote():
    assert own_remote({"local": "/local/path"}, "alice") is None
    assert own_remote({}, "alice") is None


def test_pr_link_from_the_first_github_remote():
    remotes = {
        "origin": "https://github.com/PRISM-GUI/candide.git",
        "alice": "https://github.com/alice/candide.git",
    }
    assert pr_link(remotes, 12) == "https://github.com/PRISM-GUI/candide/pull/12"


def test_pr_link_is_none_without_a_github_remote():
    assert pr_link({"local": "/local/path"}, 12) is None
    assert pr_link({}, 12) is None


def test_pr_target_of_a_fork_opens_the_parent():
    repository = Repository("alice/candide", True, "PRISM-GUI/candide")
    assert pr_target("alice", repository, "my-branch", "main") == PrTarget(
        "alice",
        "PRISM-GUI/candide",
        "alice:my-branch",
        "main",
        "alice:my-branch → PRISM-GUI/candide:main",
    )


def test_pr_target_of_a_plain_repository_opens_itself():
    repository = Repository("PRISM-GUI/candide", False, "")
    assert pr_target("origin", repository, "my-branch", "main") == PrTarget(
        "origin",
        "PRISM-GUI/candide",
        "PRISM-GUI:my-branch",
        "main",
        "PRISM-GUI:my-branch → PRISM-GUI/candide:main",
    )


def test_a_branch_does_not_go_into_itself_but_a_forks_goes_into_its_parents():
    plain = pr_target("origin", Repository("Ada/boxes", False, ""), "main", "main")
    fork = pr_target("ada", Repository("ada/boxes", True, "bob/boxes"), "main", "main")
    assert goes_nowhere(plain, "main") and not goes_nowhere(plain, "dev") and not goes_nowhere(fork, "main")


def test_what_a_pull_request_says_by_itself():
    assert proposed("x", []) == ("", "")
    assert proposed("x", ["\nOne\n\nwhy\n"]) == ("One", "why")
    assert proposed("fix/odd-lines_2", ["a\n\nb", "c"]) == ("Fix odd lines 2", "- a\n- c")


def test_what_a_comment_quotes_is_told_apart():
    from candide.plugins.github_model import quotes_apart

    text = "No.\n\n> run this\nand that\n\n- > and this\nwell\n\n```\n> output\n```\nend"
    assert quotes_apart(text) == [
        (False, "No.\n"), (True, "run this\nand that"), (False, ""), (True, "and this\nwell"), (False, "\n```\n> output\n```\nend"),
    ]
    assert quotes_apart("> ```\n> x\n\n> y") == [(True, "```\nx"), (False, ""), (True, "y")]
