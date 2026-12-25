from candide.ui.waves_input import Heard, heard


def test_the_mouse_is_heard_in_columns_from_zero():
    assert heard(b"\x1b[<0;25;3M\x1b[<32;26;3M\x1b[<0;26;3m") == [
        Heard("press", "", 24, 2), Heard("drag", "", 25, 2), Heard("release", "", 25, 2),
    ]
    assert heard(b"\x1b[<64;1;1M\x1b[<65;1;1M\x1b[<80;1;1M") == [Heard("wheel_up"), Heard("wheel_down"), Heard("wheel_up", ctrl=True)]


def test_the_right_button_asks_for_a_menu_and_the_others_are_let_go():
    assert heard(b"\x1b[<2;25;3M\x1b[<34;26;3M\x1b[<2;26;3m") == [Heard("menu", "", 24, 2)]
    assert heard(b"\x1b[<1;25;3M\x1b[<66;1;1M") == []


def test_keys_are_heard_by_name():
    assert [each.key for each in heard(b"\x1b[C\x1bOD\x1b[5~\x1b[3~+m\x01")] == ["right", "left", "page_up", "delete", "+", "m"]
