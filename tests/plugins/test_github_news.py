from candide.plugins.github_model import Issue, PullRequest, Run
from candide.plugins.github_news import Seen, news_between


def _issue(number, author="bob"):
    return Issue(number, f"T{number}", author, (), ())


def _run(id, state):
    return Run(id, "CI", "main", "abc", "fix it", state, "")


def test_a_new_issue_of_someone_else_is_news_mine_is_not():
    before = Seen(issues=[_issue(3)])
    assert news_between(before, Seen(issues=[_issue(3), _issue(4, "me")]), "me") == []
    (news,) = news_between(before, Seen(issues=[_issue(5), _issue(3)]), "me")
    assert (news.title, news.text, news.marks) == ("New issue by bob", "#5 T5", True)


def test_an_older_one_that_comes_back_is_not_new():
    pull = PullRequest(9, "P", "eve", "p", False, "none")
    assert news_between(Seen(pulls=[pull]), Seen(issues=[_issue(2)], pulls=[pull]), "me") == []


def test_several_are_told_once():
    pull = PullRequest(9, "P", "eve", "p", False, "none")
    (news,) = news_between(Seen(), Seen(issues=[_issue(2)], pulls=[pull]), "me")
    assert (news.title, news.text) == ("2 new issues and pull requests", "#2 T2, and 1 more")


def test_a_run_is_told_when_it_ends_once():
    going = Seen(runs=[_run(1, "pending"), _run(2, "pending"), _run(3, "pending")])
    ended = Seen(runs=[_run(1, "passing"), _run(2, "failing"), _run(3, ""), _run(4, "failing")])
    (news,) = news_between(going, ended, "me")
    assert (news.title, news.marks) == ("CI failed", True)
    assert news.text == "CI failed on main: fix it, and 1 more"
    assert news_between(ended, ended, "me") == []
    (news,) = news_between(Seen(runs=[_run(1, "pending")]), Seen(runs=[_run(1, "passing")]), "me")
    assert (news.title, news.marks) == ("CI passed", False)
