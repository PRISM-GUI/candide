from candide.ui import clipboard


def test_copy_uses_the_first_installed_clipboard_program(monkeypatch):
    monkeypatch.setattr(
        clipboard.shutil,
        "which",
        lambda name: "/usr/bin/xclip" if name == "xclip" else None,
    )
    calls = []
    monkeypatch.setattr(
        clipboard.subprocess,
        "run",
        lambda command, **kw: calls.append((command, kw["input"])),
    )

    assert clipboard.copy_text("hello") is True
    assert calls == [(("xclip", "-selection", "clipboard"), "hello")]


def test_copy_falls_back_to_wl_copy_when_xclip_is_missing(monkeypatch):
    monkeypatch.setattr(
        clipboard.shutil,
        "which",
        lambda name: "/usr/bin/wl-copy" if name == "wl-copy" else None,
    )
    calls = []
    monkeypatch.setattr(
        clipboard.subprocess,
        "run",
        lambda command, **kw: calls.append((command, kw["input"])),
    )

    assert clipboard.copy_text("hi") is True
    assert calls == [(("wl-copy",), "hi")]


def test_copy_without_any_clipboard_program_is_a_noop(monkeypatch):
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: None)
    calls = []
    monkeypatch.setattr(clipboard.subprocess, "run", calls.append)

    assert clipboard.copy_text("hello") is False
    assert calls == []
