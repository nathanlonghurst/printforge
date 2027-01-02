"""Listing, searching, picturing, trashing and restoring saved prints."""

import json
import re
import time

import pytest

from printforge import library, viewer, workspace
from test_viewer import MODEL_SOURCE, _env, _get, _post  # noqa: F401 - _env isolates the home folder

PNG = b"\x89PNG\r\n\x1a\nrest"


@pytest.fixture
def site():
    base = viewer.ensure_running()
    return base, viewer._token


def test_search_matches_every_word():
    workspace.save_model("Wall hook", "// description: Holds coats\n// tags: hook, hallway\ncube(1);")
    workspace.save_model("Pen cup", "// A cup for pens. More text.\ncube(1);")
    assert [i["name"] for i in library.search("coats HALL")] == ["Wall hook"]
    assert library.search("coats pens") == []
    assert library.search("pens")[0]["description"] == "A cup for pens."
    assert len(library.search()) == 2


def test_looking_up_a_missing_model_creates_nothing(site):
    base, token = site
    assert _get(f"{base}/api/m/ghost/version", token=token)[0] == 200
    assert not (workspace.home() / "ghost").exists()


def test_trash_and_restore(site):
    base, token = site
    slug = workspace.save_model("Hook", "cube(1);")
    status, body, _ = _post(f"{base}/api/m/{slug}/trash", {}, token=token)
    trash_id = json.loads(body)["trash_id"]
    assert status == 200 and library.entries() == []
    workspace.save_model("Hook", "cube(2);")
    assert _post(f"{base}/api/trash/{trash_id}/restore", {}, token=token)[0] == 409  # name in use
    library.trash(slug)
    assert _post(f"{base}/api/trash/{trash_id}/restore", {}, token=token)[0] == 200
    assert workspace.load_source(slug) == "cube(1);"


@pytest.mark.parametrize("bad", ["../../etc", "..", "hook", "hook.1/../.."])
def test_restore_refuses_odd_ids(bad):
    assert library.restore(bad) is None


def test_the_trash_lists_what_can_be_put_back():
    first, second = workspace.save_model("Cube", "cube(5);"), workspace.save_model("Big hook", "cube(6);")
    assert library.trashed() == []
    one = library.trash(first)
    time.sleep(0.005)
    two = library.trash(second)
    assert [(t["id"], t["name"]) for t in library.trashed()] == [(two, "Big hook"), (one, "Cube")]
    library.restore(two)
    assert [t["name"] for t in library.trashed()] == ["Cube"]


def test_trash_needs_the_token(site):
    slug = workspace.save_model("Hook", "cube(1);")
    assert _post(f"{site[0]}/api/m/{slug}/trash", {}, token="wrong")[0] == 403
    assert library.exists(slug)


def test_picture_goes_stale_with_a_new_version():
    slug = workspace.save_model("Hook", "cube(1);")
    assert not library.save_thumb(slug, b"<svg>", 1)
    assert library.save_thumb(slug, PNG, 1) and library.thumb_path(slug)
    workspace.save_model("Hook", "cube(2);")
    assert library.thumb_path(slug) is None
    assert not library.save_thumb(slug, PNG, 1)


def test_library_page_and_list(site):
    base, token = site
    workspace.save_model("Hook", "cube(1);")
    page = _get(f"{base}/")[1].decode()
    for file in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
        assert _get(f"{base}{file}")[0] == 200, file
    assert json.loads(_get(f"{base}/api/library", token=token)[1])["items"][0]["name"] == "Hook"
    assert _get(f"{base}/api/library")[0] == 403
