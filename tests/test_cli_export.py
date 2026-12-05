"""``memoryserves-cli export`` (contract C1/C9, step 08)."""

import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from memoryserves import app, cli
from memoryserves.store import Store
from memoryserves.tmx import validator


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "data" / "memoryserves.db"
    path.parent.mkdir()
    store = Store.open(path)
    try:
        memory = store.create_memory({"name": "Mem", "memtype": "m", "source_language": "Japanese",
                                      "target_language": "English"})  # fmt: skip
        store.upsert_record(memory.id, {"source": "犬", "trans": "dog"})
        store.create_memory({"name": "Terms", "memtype": "g"})
    finally:
        store.close()
    return path


def run(*args):
    return cli.main(["export", *map(str, args)])


def test_export_all_writes_a_zip_of_felix_files(db, tmp_path, capsys):
    out = tmp_path / "all.zip"
    assert run("all", "--format", "felix", "--out", out, "--db", db) == 0
    archive = zipfile.ZipFile(io.BytesIO(out.read_bytes()))
    assert archive.namelist() == ["Mem.ftm", "Terms.fgloss"]
    assert len(list(ET.fromstring(archive.read("Mem.ftm")).iter("record"))) == 1
    assert str(out) in capsys.readouterr().out


def test_export_one_memory_as_felix_xml_to_a_file_or_a_folder(db, tmp_path):
    out = tmp_path / "mine.xml"
    assert run(1, "--format", "felix", "--out", out, "--db", db) == 0
    assert ET.fromstring(out.read_bytes()).findtext("head/num_records") == "1"
    folder = tmp_path / "out"
    folder.mkdir()
    assert run(2, "--format", "felix", "--out", folder, "--db", db) == 0
    assert (folder / "Terms.fgloss").exists()


def test_export_tmx_uses_the_memory_languages_or_the_codes_given(db, tmp_path, capsys):
    out = tmp_path / "m.tmx"
    assert run(1, "--format", "tmx", "--out", out, "--db", db) == 0
    assert validator.validate_data(out.read_bytes())
    assert ET.fromstring(out.read_bytes()).find("header").get("srclang") == "JA"
    assert run(2, "--format", "tmx", "--out", out, "--db", db) == 1  # no languages
    assert "--source-lang" in capsys.readouterr().err
    assert run(2, "--format", "tmx", "--out", out, "--db", db, "--source-lang", "EN-US", "--target-lang", "FR") == 0
    assert ET.fromstring(out.read_bytes()).find("header").get("srclang") == "EN-US"


def test_export_errors_exit_1_and_write_nothing(db, tmp_path, capsys):
    out = tmp_path / "x.xml"
    assert run(99, "--format", "felix", "--out", out, "--db", db) == 1
    assert "no memory with ID 99" in capsys.readouterr().err
    assert run("all", "--format", "tmx", "--out", out, "--db", db) == 1  # the ZIP holds Felix XML only
    assert "felix" in capsys.readouterr().err
    missing = tmp_path / "nope" / "memoryserves.db"
    assert run(1, "--format", "felix", "--out", out, "--db", missing) == 1
    assert "not found" in capsys.readouterr().err
    assert not out.exists() and not missing.parent.exists()  # no store was created


def test_export_bad_arguments_are_a_usage_error(db, tmp_path):
    with pytest.raises(SystemExit) as exc:
        run("abc", "--format", "felix", "--out", tmp_path / "x", "--db", db)
    assert exc.value.code == 2
    with pytest.raises(SystemExit):
        run(1, "--format", "csv", "--out", tmp_path / "x", "--db", db)


def test_export_defaults_to_the_stores_data_folder(db, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "default_data_folder", lambda: db.parent)
    out = tmp_path / "d.xml"
    assert run(1, "--format", "felix", "--out", out) == 0 and out.exists()


def test_a_file_name_the_console_cannot_show_does_not_fail_the_export(tmp_path, monkeypatch):
    """Found running the packaged memoryserves-cli.exe: a Japanese memory name made the final
    ``print`` raise UnicodeEncodeError on a cp1252 console, after the file was written."""
    path = tmp_path / "data" / "memoryserves.db"
    path.parent.mkdir()
    store = Store.open(path)
    try:
        store.create_memory({"name": "日本語 TM", "memtype": "m"})
    finally:
        store.close()
    folder = tmp_path / "out"
    folder.mkdir()
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr("sys.stdout", console)
    assert run(1, "--format", "felix", "--out", folder, "--db", path) == 0
    console.flush()
    assert len(list(folder.iterdir())) == 1
    assert b"Wrote" in console.buffer.getvalue()
