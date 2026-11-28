import pytest

from sibertrace.sources import FileSource


@pytest.mark.parametrize("content", ["null", "42", '"text"', '{"urls":"https://fixture.example"}',
                                     '[{"url":42}]', '[null]', '{"urls":[true]}'])
def test_malformed_json_import_rejected(content):
    with pytest.raises(ValueError):
        FileSource().discover({"format": "json", "content": content})


def test_csv_quoted_url_and_notes():
    seeds = FileSource().discover({"format": "csv",
        "content": '"https://fixture.example/path?a=1,b=2","catatan, dua"\n'})
    assert seeds[0].url == "https://fixture.example/path?a=1,b=2"
    assert seeds[0].catatan == "catatan, dua"


def test_unsupported_file_format_rejected():
    with pytest.raises(ValueError):
        FileSource().discover({"format": "exe", "content": "https://fixture.example"})
