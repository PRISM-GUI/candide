import threading

from candide.plugins.python_compiled import Compiled, CompiledWatch

LINES = [
    "Resolved 105 packages in 141ms", "   Building pandas==2.2.3", "   \x1b[1mBuilding\x1b[0m matplotlib==3.9.2", "   Building pandas==2.2.3",
    "   Building mine==1.0 @ file:///home/me/mine", "   Building pure==1.0", "   Building here==1.0",
]


def test_what_is_compiled_is_told_with_the_python_that_has_it_all_ready():
    ready = {"pandas": "3.13", "matplotlib": "3.12", "pure": "", "here": "3.14"}
    asked, told = [], []
    watch = CompiledWatch("3.14.1", lambda *package: asked.append(package) or ready[package[0]], told.append)
    assert [watch.read(line) for line in LINES] == [[line] for line in LINES]
    watch._worker.shutdown(wait=True)
    assert asked == [("pandas", "2.2.3"), ("matplotlib", "3.9.2"), ("pure", "1.0"), ("here", "1.0")]
    assert told == [Compiled(("pandas 2.2.3",), "3.13"), Compiled(("pandas 2.2.3", "matplotlib 3.9.2"), "3.12")]


def test_an_answer_that_comes_once_it_is_over_is_not_told():
    came, told = threading.Event(), []
    watch = CompiledWatch("3.14", lambda *_package: came.wait(5) and "3.13", told.append)
    watch.read("   Building pandas==2.2.3")
    watch.close()
    came.set()
    watch._worker.shutdown(wait=True)
    assert told == []


def test_pypi_is_not_asked_without_end():
    asked = []
    watch = CompiledWatch("3.14", lambda *package: asked.append(package) or "", None)
    for at in range(100):
        watch.read(f"   Building a{at}==1")
    watch._worker.shutdown(wait=True)
    assert len(asked) == 8
