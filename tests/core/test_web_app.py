import pytest

from candide.core.web_app import web_app

FLASK = "from flask import Flask\napp = Flask(__name__)\n"
MANAGE = "import os\ndef main():\n    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mysite.settings')\nif __name__ == '__main__':\n    main()\n"


def _served(root, path, text, more=()):
    for name, said in {path: text, **dict(more)}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(said)
    return web_app(root, path)


def test_djangos_manage_py_serves_the_site(tmp_path):
    app = _served(tmp_path, "site/manage.py", MANAGE)
    assert app.after_python("site/manage.py") == ["site/manage.py", "runserver"] and app.alone == ("--noreload",)
    assert _served(tmp_path, "manage.py", "print('of something else')\n") is None


def test_a_flask_application_is_served_by_flask(tmp_path):
    app = _served(tmp_path, "my web/wsgi.py", FLASK.replace("app =", "site: Flask ="))
    assert app.after_python("my web/wsgi.py") == ["-m", "flask", "--app", "my web/wsgi.py:site", "run", "--debug"]


def test_one_made_by_a_function_is_flasks_when_the_project_says_it(tmp_path):
    text = "from app import create_app\napp = create_app()\n"
    assert _served(tmp_path, "microblog.py", text) is None
    for said in ("microblog.py", "microblog", "'microblog'", "microblog:app"):
        assert _served(tmp_path, "microblog.py", text, {".flaskenv": f"FLASK_DEBUG=1\nFLASK_APP={said}\n"}).module == "flask"
    assert _served(tmp_path, "microblog.py", text, {".flaskenv": "FLASK_APP=other.py\n"}) is None


def test_a_fastapi_application_is_served_by_uvicorn_as_a_part_of_its_package(tmp_path):
    app = _served(tmp_path, "backend/app/main.py", "import fastapi\nfrom app.x import y\napi = fastapi.FastAPI(title='a')\n", {"backend/app/__init__.py": ""})
    assert app.after_python("backend/app/main.py") == ["-m", "uvicorn", "--app-dir", str(tmp_path / "backend"), "app.main:api", "--reload"]
    assert _served(tmp_path, "my-app.py", "api = FastAPI()\n") is None


@pytest.mark.parametrize("text", [
    "import streamlit as st\nimport pandas as pd\nst.title('a')\n",
    "import streamlit\nif streamlit.button('a'):\n    print(1)\n",
    "from streamlit import title as t\nt('a')\n",
    "import streamlit as st\ndef main():\n    st.title('a')\nif __name__ == '__main__':\n    main()\n",
])
def test_a_page_of_streamlit_is_served_by_it_on_this_computer_only(tmp_path, text):
    app = _served(tmp_path, "my app.py", text)
    here = ["--server.headless", "true", "--server.address", "localhost"]
    assert app.after_python("my app.py") == ["-m", "streamlit", "run", "my app.py", *here, "--server.runOnSave", "true"]


@pytest.mark.parametrize("text", [
    "import streamlit as st\n@st.cache_data\ndef load():\n    st.title('a')\n",
    "from streamlit.web import cli as st\nst.main_run(['a.py'])\n",
    "from .streamlit import title\ntitle('a')\n",
    FLASK + "if __name__ == '__main__':\n    app.run(port=80)\n",
    FLASK + "app.run()\n",
    "import uvicorn\napp = FastAPI()\nuvicorn.run(app)\n",
    "def made():\n    app = Flask(__name__)\n    return app\n",
    "app = Flask(\n",
    "x, y = 1, 2\nprint('hello')\n",
], ids=["functions of a page", "its own command", "not streamlit", "main", "run", "uvicorn", "in a function", "not Python", "a script"])
def test_a_file_that_starts_by_itself_runs_as_any_other(tmp_path, text):
    assert _served(tmp_path, "a.py", text) is None
