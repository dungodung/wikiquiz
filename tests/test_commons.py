from unittest import mock

import pytest

from wikiquiz import commons


@pytest.mark.parametrize("raw,expected", [
    ("", ""),
    ("Foo_bar.jpg", "Foo bar.jpg"),
    ("File:Foo bar.jpg", "Foo bar.jpg"),
    ("file:foo.jpg", "Foo.jpg"),
    ("Datoteka:Beograd.jpg", "Beograd.jpg"),
    ("Note: thing.jpg", "Note: thing.jpg"),
    ("https://commons.wikimedia.org/wiki/File:Lake_Baikal_%28Ru%29.jpg", "Lake Baikal (Ru).jpg"),
    ("https://upload.wikimedia.org/wikipedia/commons/a/ab/Some_Image.png", "Some Image.png"),
    ("https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Some_Image.png/800px-Some_Image.png", "Some Image.png"),
    ("https://en.wikipedia.org/wiki/Denali#/media/File:Denali_Mt_McKinley.jpg", "Denali Mt McKinley.jpg"),
    ("https://commons.wikimedia.org/w/index.php?title=File:X_y.svg&oldid=1", "X y.svg"),
    ("//upload.wikimedia.org/wikipedia/commons/1/12/Z.gif", "Z.gif"),
])
def test_normalize_filename(raw, expected):
    assert commons.normalize_filename(raw) == expected


API_OK = {"query": {"pages": [{"title": "File:Foo.jpg", "imageinfo": [{
    "thumburl": "https://upload.wikimedia.org/thumb/Foo.jpg/1280px-Foo.jpg", "thumbwidth": 1280, "thumbheight": 720,
    "url": "https://upload.wikimedia.org/Foo.jpg", "descriptionurl": "https://commons.wikimedia.org/wiki/File:Foo.jpg",
    "extmetadata": {"Artist": {"value": "<a href='//x'>Jane Doe</a>"}, "LicenseShortName": {"value": "CC BY-SA 4.0"}},
}]}]}}


def test_get_image_fetches_and_caches(app):
    app.config["WIKIQUIZ_COMMONS_ONLINE"] = True
    resp = mock.Mock(status_code=200)
    resp.json.return_value = API_OK
    resp.raise_for_status.return_value = None
    with mock.patch("wikiquiz.commons.requests.get", return_value=resp) as get:
        info = commons.get_image("File:Foo.jpg")
        again = commons.get_image("Foo.jpg")
    assert get.call_count == 1
    assert info == again
    assert info["artist"] == "Jane Doe"
    assert info["license"] == "CC BY-SA 4.0"
    assert info["thumb"].endswith("1280px-Foo.jpg")


def test_get_image_missing(app):
    app.config["WIKIQUIZ_COMMONS_ONLINE"] = True
    resp = mock.Mock()
    resp.json.return_value = {"query": {"pages": [{"title": "File:Nope.jpg", "missing": True}]}}
    with mock.patch("wikiquiz.commons.requests.get", return_value=resp):
        assert commons.get_image("Nope.jpg") is None


def test_get_image_offline(app):
    with mock.patch("wikiquiz.commons.requests.get") as get:
        assert commons.get_image("Foo.jpg") is None
    get.assert_not_called()
