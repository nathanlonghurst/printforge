"""Folders in the library are real folders on disk."""

import json

import pytest

from printforge import library, viewer, workspace
from test_viewer import _env, _get, _post  # noqa: F401 - _env isolates the home folder


def test_prints_keep_working_when_they_move():
    slug = workspace.save_model("Hook", "// tags: wall\ncube(1);")
    assert library.create_folder("Gifts") == "Gifts"
    deep = library.create_folder("For Robin", "Gifts")
    library.move(slug, deep)
    assert (workspace.home() / "Gifts" / "For Robin" / "hook" / "hook.scad").is_file()
    assert not (workspace.home() / "hook").exists()

    workspace.save_model("Hook", "cube(2);")  # the AI saves again: same place, next version
    assert workspace.load_meta(slug)["version"] == 2 and len(library.entries()) == 1
    assert library.search("robin")[0]["folder"] == "Gifts/For Robin"
    assert library.rename_folder("Gifts", "gifts") == "gifts"  # only the case
    assert library.folders() == ["gifts", "gifts/For Robin"]
    assert workspace.load_source(slug) == "cube(2);"


def test_the_deepest_folder_still_works():
    slug, folder = workspace.save_model("Hook", "cube(1);"), ""
    for _ in range(workspace.MAX_DEPTH):
        folder = library.create_folder("in", folder)
    library.move(slug, folder)
    assert library.entries()[0]["folder"] == folder
    with pytest.raises(library.FolderError, match="deep"):
        library.create_folder("in", folder)


def test_folders_made_in_finder_show_up():
    slug = workspace.save_model("Hook", "cube(1);")
    shelf = workspace.home() / "Shelf"
    shelf.mkdir()
    (workspace.home() / slug).rename(shelf / slug)
    assert library.folders() == ["Shelf"] and library.entries()[0]["folder"] == "Shelf"


def test_removing_a_folder_keeps_everything_in_it():
    slug = workspace.save_model("Hook", "cube(1);")
    library.move(slug, library.create_folder("A"))
    library.create_folder("B", "A")
    (workspace.home() / "A" / "notes.txt").write_text("mine")
    (workspace.home() / "A" / ".DS_Store").write_text("")
    assert library.remove_folder("A") == ""
    assert library.exists(slug) and library.folders() == ["B"]
    assert (workspace.home() / "notes.txt").read_text() == "mine"


def test_nothing_moves_when_a_name_is_taken():
    slug = workspace.save_model("Hook", "cube(1);")
    library.create_folder("A")
    library.move(slug, "A")
    library.create_folder("Z", "A")
    library.create_folder("Z")
    with pytest.raises(library.FolderError, match="taken"):
        library.remove_folder("A")
    assert library.entries()[0]["folder"] == "A" and "A/Z" in library.folders()


def test_a_print_and_a_folder_with_the_same_name():
    other = workspace.save_model("Hook", "cube(1);")
    with pytest.raises(library.FolderError, match="already"):
        library.create_folder("hook")
    library.create_folder("wizard")
    library.move(other, "wizard")
    slug = workspace.save_model("Wizard", "cube(1);")
    assert {i["slug"] for i in library.entries()} == {"hook", slug}  # the folder did not turn into a print


def test_trash_puts_a_print_back_in_its_folder():
    slug = workspace.save_model("Hook", "cube(1);")
    library.move(slug, library.create_folder("A"))
    trash_id = library.trash(slug)
    library.remove_folder("A")
    assert library.restore(trash_id) == slug and library.entries()[0]["folder"] == "A"


@pytest.mark.parametrize("name", ["", "  ", "..", ".trash", "a/b", "a\\b", "what?", "x" * 61, "con", "end."])
def test_odd_names_are_refused(name):
    with pytest.raises(library.FolderError):
        library.create_folder(name)


@pytest.mark.parametrize("folder", ["..", "../..", ".trash", "A/../..", "hook", "missing"])
def test_moves_stay_inside_the_library(folder):
    slug = workspace.save_model("Hook", "cube(1);")
    with pytest.raises(library.FolderError):
        library.move(slug, folder)
    assert library.entries()[0]["folder"] == ""


def test_reading_a_missing_print_leaves_no_folder():
    assert workspace.load_meta("ghost") == {} and workspace.load_source("ghost") is None
    assert library.folders() == []


def test_over_http():
    base = viewer.ensure_running()
    token = viewer._token
    slug = workspace.save_model("Hook", "cube(1);")
    assert _post(f"{base}/api/folders/create", {"name": "A"}, token="wrong")[0] == 403
    assert json.loads(_post(f"{base}/api/folders/create", {"name": "A"}, token=token)[1])["folder"] == "A"
    assert _post(f"{base}/api/folders/create", {"name": "A"}, token=token)[0] == 409
    assert _post(f"{base}/api/folders/move", {"slug": slug, "folder": "A"}, token=token)[0] == 200
    data = json.loads(_get(f"{base}/api/library", token=token)[1])
    assert data["folders"] == ["A"] and data["items"][0]["folder"] == "A"
    assert _get(f"{base}/api/m/{slug}", token=token)[0] == 200
