import sqlite3
import zipfile

import duckdb
import pytest

from candide.core import tables
from candide.core.data_file import DataError, DataFile
from candide.core.tables import names


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "it's.db"
    with sqlite3.connect(path) as made:
        made.execute("create table people (name text, age integer, picture blob)")
        made.executemany("insert into people values (?, ?, ?)", [("Ada, \"the first\"", 36, b"abc"), (None, 41, None), ("", 7, None)])
        made.execute('create table "odd ""name" (a)')
        made.execute("create view old as select name from people where age > 40")
    made.close()
    return path


def test_the_tables_of_a_database(database):
    assert names(database) == ['odd "name', "people", "old"]
    file = DataFile(database, "people")
    assert [(column.name, column.is_number) for column in file.columns] == [("name", False), ("age", True), ("picture", False)]
    assert file.rows(0, 9) == [('Ada, "the first"', "36", "(3 bytes)"), ("", "41", ""), ("", "7", "")]
    assert file.where("age < 40") == 2
    file.close()
    assert DataFile(database, "old").count == 1
    empty = DataFile(database, "gone")
    assert (empty.table, empty.count, [column.name for column in empty.columns]) == ('odd "name', 0, ["a"])


def test_reading_a_database_leaves_nothing_beside_it(database, tmp_path):
    with sqlite3.connect(database) as made:
        made.execute("pragma journal_mode = wal")
    made.close()
    before = database.read_bytes()
    DataFile(database, "people").close()
    assert database.read_bytes() == before and [each.name for each in tmp_path.iterdir()] == [database.name]


def test_a_database_that_a_program_is_writing(database):
    with sqlite3.connect(database) as made:
        made.execute("pragma journal_mode = wal")
        made.execute("insert into people values ('Eve', 5, null)")
    assert DataFile(database, "people").count == 4
    made.close()


def test_a_long_value_is_cut_and_columns_of_one_name_stay_apart(tmp_path):
    path = tmp_path / "a.sqlite"
    with sqlite3.connect(path) as made:
        made.execute("create table t (v text, w text)")
        made.execute("insert into t values (?, 'x')", ["a" * 100_000])
        made.execute("create view two as select v as n, w as n from t")
    made.close()
    file = DataFile(path, "t")
    assert file.where("length(v) = 10000 and w = 'x'") == 1
    assert len(DataFile(path, "two").columns) == 2


def test_a_column_that_changes_its_kind_late(tmp_path):
    path = tmp_path / "a.sqlite"
    with sqlite3.connect(path) as made:
        made.execute("create table t (v)")
        made.executemany("insert into t values (?)", [*((n,) for n in range(60_000)), ("word",)])
    made.close()
    file = DataFile(path)
    assert file.count == 60_001 and file.rows(60_000, 1) == [("word",)]


def test_a_table_that_never_ends_is_given_up(tmp_path, monkeypatch, book):
    path = tmp_path / "a.sqlite"
    with sqlite3.connect(path) as made:
        made.execute("create view big as with recursive n(i) as (select 1 union all select i + 1 from n) select hex(zeroblob(1000)) from n")
        made.execute("create view slow as with recursive n(i) as (select 1 union all select i + 1 from n) select count(*) from n")
    made.close()
    monkeypatch.setattr(tables, "_MOST_TEXT", 1 << 20)
    with pytest.raises(DataError, match="too large"):
        DataFile(path, "big")
    monkeypatch.setattr(tables, "_MOST_SECONDS", 0.2)
    with pytest.raises(DataError, match="interrupted"):
        DataFile(path, "slow")
    monkeypatch.setattr(tables, "_MOST_TEXT", 20)
    with pytest.raises(DataError, match="too large"):
        DataFile(book)


def test_a_database_of_duckdb(tmp_path):
    path = tmp_path / "b's.duckdb"
    with duckdb.connect(str(path)) as made:
        made.execute("create schema other_one; create table other_one.t as select range as n, 'x' as word from range(5)")
    file = DataFile(path)
    assert (file.tables, file.count, file.rows(4, 1)) == (["t"], 5, [("4", "x")])


def test_what_is_no_database_says_so(tmp_path):
    (tmp_path / "a.db").write_bytes(b"something else entirely")
    with pytest.raises(DataError, match="neither"):
        DataFile(tmp_path / "a.db")
    (tmp_path / "a.xlsx").write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(DataError, match="no Excel file"):
        DataFile(tmp_path / "a.xlsx")
    sqlite3.connect(tmp_path / "e.sqlite").close()
    with pytest.raises(DataError, match="no table"):
        DataFile(tmp_path / "e.sqlite")


MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
SHEET = f"""<worksheet {MAIN}><sheetData>
<row r="1"/>
<row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2" t="s"><v>1</v></c><c r="D2" t="inlineStr"><is><t>note</t></is></c></row>
<row r="3"><c r="A3" s="1"><v>45658.5</v></c><c r="B3"><v>1.5</v></c><c r="D3" t="b"><v>1</v></c></row>
<row r="4"><c r="A4" s="1"><v>45659</v></c><c r="B4" s="2"><v>400</v></c></row>
</sheetData></worksheet>"""


@pytest.fixture
def book(tmp_path):
    path = tmp_path / "a.xlsx"
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("xl/workbook.xml", f'<workbook {MAIN}><sheets><sheet name="Runs" sheetId="1" r:id="rId7"/><sheet name="None" sheetId="2" r:id="rId8"/></sheets></workbook>')
        book.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId7" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId8" Target="/xl/worksheets/sheet2.xml"/></Relationships>',
        )
        book.writestr("xl/sharedStrings.xml", f"<sst {MAIN}><si><t>time</t></si><si><r><t>spe</t></r><r><t>ed</t></r></si></sst>")
        styles = '<numFmts><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd hh:mm"/><numFmt numFmtId="165" formatCode="0.0 &quot;days&quot;"/></numFmts>'
        book.writestr("xl/styles.xml", f'<styleSheet {MAIN}>{styles}<cellXfs><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/></cellXfs></styleSheet>')
        book.writestr("xl/worksheets/sheet1.xml", SHEET)
        book.writestr("xl/worksheets/sheet2.xml", f"<worksheet {MAIN}><sheetData/></worksheet>")
    return path


def test_the_sheets_of_a_workbook(book):
    file = DataFile(book)
    assert file.tables == ["Runs", "None"]
    assert [column.name for column in file.columns] == ["time", "speed", "column 3", "note"]
    assert file.columns[0].is_time and file.columns[1].is_number
    assert file.rows(0, 9) == [("2025-01-01 12:00:00", "1.5", "", "true"), ("2025-01-02 00:00:00", "400.0", "", "")]
    assert DataFile(book, "None").count == 0


def test_two_columns_of_one_name_are_never_given_the_same_one():
    assert tables._heads(["a (3)", "a", "a"]) == ["a (3)", "a", "a (4)"]
    assert tables._heads(["a", "a", None]) == ["a", "a (2)", "column 3"]


def test_a_text_named_as_a_database_is_known(database, tmp_path):
    (tmp_path / "motor.db").write_text('record(ao, "motor") {}\n')
    assert tables.may_be_text(tmp_path / "motor.db") and not tables.may_be_text(tmp_path / "gone.db")
    database.rename(tmp_path / "real.db")
    assert not tables.may_be_text(tmp_path / "real.db")
