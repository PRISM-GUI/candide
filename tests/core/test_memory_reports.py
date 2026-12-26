"""Reports of the sanitizers and of valgrind, as they printed them (GCC 16, clang 22, valgrind 3.27)."""

from candide.core.memory_reports import reports, shortened

LIBC = "    #3 0x7f9e190f5680 in __libc_start_call_main (/lib64/libc.so.6+0x3680) (BuildId: 85075e2a)"
FREED = f"""=================================================================
==2120996==ERROR: AddressSanitizer: heap-use-after-free on address 0x7bbe181e0010 at pc 0x000000400724 bp 0x7ffc5b9d4f80 sp 0x7ffc5b9d4f78
READ of size 4 at 0x7bbe181e0010 thread T0
    #0 0x000000400723 in sum(Node*) /home/me/a b/use.cpp:8
    #1 0x000000400837 in after_free() /home/me/a b/use.cpp:13:10
{LIBC}

0x7bbe181e0010 is located 0 bytes inside of 16-byte region [0x7bbe181e0010,0x7bbe181e0020)
freed by thread T0 here:
    #0 0x7f9e19dee3bf in operator delete(void*, unsigned long) (/lib64/libasan.so.8+0xf13bf) (BuildId: fd074f20)
    #1 0x00000040082b in after_free() /home/me/a b/use.cpp:12
{LIBC}

previously allocated by thread T0 here:
    #0 0x7f9e19ded4ff in operator new(unsigned long) (/lib64/libasan.so.8+0xf04ff) (BuildId: fd074f20)
    #1 0x00000040073e in after_free() /home/me/a b/use.cpp:11

SUMMARY: AddressSanitizer: heap-use-after-free /home/me/a b/use.cpp:8 in sum(Node*)
Shadow bytes around the buggy address:
  0x7bbe181dfd80: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00"""
RACE = """==================
WARNING: ThreadSanitizer: data race (pid=2121010)
  Read of size 4 at 0x0000004090e8 by thread T2:
    #0 operator() /home/me/use.cpp:21 (gt+0x400849) (BuildId: 80e1b4f1)
    #1 __invoke_impl<void, race()::<lambda()> > /usr/include/c++/16/bits/invoke.h:63 (gt+0x4014ec) (BuildId: 80e1b4f1)
    #6 execute_native_thread_routine <null> (libstdc++.so.6+0x51435) (BuildId: 1acb19d3)

  Previous write of size 4 at 0x0000004090e8 by thread T1:
    #0 operator() /home/me/use.cpp:20 (gt+0x4007fe) (BuildId: 80e1b4f1)

  Location is global '<null>' at 0x000000000000 (gt+0x4090e8)

  Thread T2 (tid=2121014, running) created by main thread at:
    #0 pthread_create <null> (libtsan.so.2+0x1fd86) (BuildId: 1754b10f)
    #2 race() /home/me/use.cpp:21 (gt+0x4008b6) (BuildId: 80e1b4f1)

SUMMARY: ThreadSanitizer: data race /home/me/use.cpp:21 in operator()
=================="""
LEAKS = """=================================================================
==9==ERROR: LeakSanitizer: detected memory leaks

Direct leak of 100 byte(s) in 1 object(s) allocated from:
    #0 0x7f in operator new[](unsigned long) (/lib64/libasan.so.8+0xf04ff)
    #1 0x40 in leak() /home/me/use.cpp:16

Direct leak of 32 byte(s) in 2 object(s) allocated from:
    #0 0x7f in malloc (/lib64/libasan.so.8+0xf04ff)
    #1 0x40 in more /home/me/more.c:4

Indirect leak of 8 byte(s) in 1 object(s) allocated from:
    #0 0x7f in malloc (/lib64/libasan.so.8+0xf04ff)

SUMMARY: AddressSanitizer: 140 byte(s) leaked in 4 allocation(s)."""
VALGRIND = """==2121022== Memcheck, a memory error detector
==2121022== Command: ./plain free
==2121022==
==2121022== Invalid read of size 4
==2121022==    at 0x400582: sum(Node*) (/home/me/use.cpp:8)
==2121022==    by 0x4005E1: after_free() (/home/me/use.cpp:13)
==2121022==  Address 0x4e6c080 is 0 bytes inside a block of size 16 free'd
==2121022==    at 0x4846053: operator delete(void*, unsigned long) (in /usr/libexec/valgrind/vgpreload_memcheck-amd64-linux.so)
==2121022==    by 0x4005D5: after_free() (/home/me/use.cpp:12)
==2121022==  Block was alloc'd at
==2121022==    at 0x484226C: operator new(unsigned long) (vg_replace_malloc.c:501)
==2121022==    by 0x400597: after_free() (/home/me/use.cpp:11)
==2121022==
said by the program
==2121022== Conditional jump or move depends on uninitialised value(s)
==2121022==    at 0x40076B: unset() (/home/me/use.cpp:24)
==2121022==  Uninitialised value was created by a stack allocation
==2121022==    at 0x400750: unset() (/home/me/use.cpp:23)
==2121022==
==2121022== HEAP SUMMARY:
==2121022==     in use at exit: 100 bytes in 1 blocks
==2121022==
==2121022== 100 bytes in 1 blocks are definitely lost in loss record 1 of 1
==2121022==    at 0x48439B2: operator new[](unsigned long) (vg_replace_malloc.c:717)
==2121022==    by 0x40062C: leak() (/home/me/use.cpp:16)
==2121022==
==2121022== ERROR SUMMARY: 1 errors from 1 contexts (suppressed: 0 from 0)"""


def _read(text: str) -> list[tuple]:
    """What is said, then the lines of the project's own calls of each stack."""
    return [
        (report.said, *((stack.title, [call.line for call in stack.calls if call.file.startswith("/home")]) for stack in report.stacks))
        for report in reports(text.split("\n"))
    ]


def test_memory_used_after_it_was_freed():
    assert _read(FREED) == [("memory used after it was freed (heap-use-after-free, read of 4 bytes)", ("", [8, 13]), ("freed", [12]), ("allocated", [11]))]
    call = reports(FREED.split("\n"))[0].stacks[0].calls[0]
    assert (call.function, call.file) == ("sum(Node*)", "/home/me/a b/use.cpp")


def test_a_data_race():
    assert _read(RACE) == [(
        "two threads use the same memory at once, and one writes (data race)", ("", [21]), ("written before by thread T1", [20]), ("Thread T2 started", [21]),
    )]


def test_each_leak_is_one_but_for_what_is_lost_with_another():
    assert _read(LEAKS) == [("100 bytes never freed", ("", [16])), ("32 bytes never freed, in 2 blocks", ("", [4]))]


def test_undefined_behaviour():
    said = "../src/use.cpp:17:30: runtime error: shift exponent 40 is too large for 32-bit type 'int'\n    #0 0x40 in shift(int) ../src/use.cpp:17\n    #1 0x41 in main ../src/use.cpp:30"
    report, = reports(said.split("\n"))
    assert report.said == "shift exponent 40 is too large for 32-bit type 'int'"
    assert [(call.file, call.line) for call in report.stacks[0].calls] == [("../src/use.cpp", 17), ("../src/use.cpp", 17), ("../src/use.cpp", 30)]


def test_what_valgrind_says():
    assert _read(VALGRIND) == [
        ("Invalid read of size 4", ("", [8, 13]), ("freed", [12]), ("allocated", [11])),
        ("Conditional jump or move depends on uninitialised value(s)", ("", [24]), ("made", [23])),
        ("100 bytes never freed (definitely lost)", ("", [16])),
    ]


def test_the_ways_a_pointer_is_wrong():
    head = "==1==ERROR: AddressSanitizer: "
    said = [report.said for report in reports([
        head + "SEGV on unknown address 0x000000000000 (pc 0x40 bp 0x7f sp 0x7f T0)", head + "SEGV on unknown address 0x602000000010 (pc 0x40 bp 0x7f sp 0x7f T0)",
        head + "attempting double-free on 0x602000000010 in thread T0:", head + "attempting free on address which was not malloc()-ed: 0x7ffd in thread T0",
        head + "alloc-dealloc-mismatch (operator new [] vs operator delete) on 0x602000000010", head + "strcpy-param-overlap: memory ranges [0x1,0x2) and [0x1, 0x2) overlap",
    ])]
    assert said == [
        "a null pointer was followed (SEGV)", "a pointer to memory the program does not have was followed (SEGV)", "memory freed twice (double-free)",
        "freed memory that was never allocated (bad-free)", "memory freed in another way than it was asked for (alloc-dealloc-mismatch)", "strcpy-param-overlap",
    ]


def test_what_says_nothing_of_memory_has_no_report():
    assert reports(["use.cpp:3:4: error: no", "#0 a comment", "==1== Command: ./a", "==1==LeakSanitizer has encountered a fatal error."]) == []


def test_a_long_report_is_kept_from_its_cause_on():
    report = "==1==ERROR: AddressSanitizer: heap-use-after-free on address 0x1\n" + "    #0 0x1 in f() a.cpp:1\n" * 5
    dump = "Shadow bytes around the buggy address:\n" + "  0x1: 00 00\n" * 100 + "==1==ABORTING\n"
    assert shortened("a" * 50 + "\n" + report + dump, 400) == "a" * 50 + "\n" + report + "==1==ABORTING\n"
    assert shortened("a" * 500 + "\n" + report * 9, 400) == (report * 9)[:800]
    assert shortened("a" * 500 + "b", 3) == "aab"
    assert shortened(report + dump.removesuffix("==1==ABORTING\n"), 400) == report
