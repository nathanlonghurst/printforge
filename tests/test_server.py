"""Drive the real MCP server through an in-memory client: the same path an AI app takes."""

import json

import pytest
from conftest import needs_openscad
from mcp import Client

from printforge import workspace
from printforge.server import mcp

TOOLS = {"read_guide", "get_template", "check_model", "open_viewer", "export_model", "import_file", "find_prints",
         "edit_model", "check_fit", "arrange_prints", "organize_prints"}
BLOCK = {"name": "Block", "parameters": "w = 20; // [10:40]", "code": "cube([w, 10, 5]);"}


def payload(result):
    if result.structured_content:
        return result.structured_content
    return json.loads(result.content[0].text)


def text(result):
    return " ".join(getattr(b, "text", "") for b in result.content)


async def test_tools_and_instructions():
    async with Client(mcp) as client:
        listed = await client.list_tools()
        assert {t.name for t in listed.tools} == TOOLS
        for tool in listed.tools:
            assert tool.description and len(tool.description) > 40, tool.name
        guide = await client.call_tool("read_guide", {})
        assert "Customizer" in text(guide)


async def test_blank_templates():
    async with Client(mcp) as client:
        both = payload(await client.call_tool("get_template", {}))["templates"]
        assert [t["kind"] for t in both] == ["parametric", "fixed"]
        assert "{{parameters}}" in both[0]["layout"] and "// [30:120]" in both[0]["example"]["parameters"]
        missing = await client.call_tool("get_template", {"kind": "planter"})
        assert missing.is_error and "Available" in text(missing)


@needs_openscad
async def test_check_model_builds_from_two_boxes_and_saves():
    async with Client(mcp) as client:
        good = payload(await client.call_tool("check_model", {**BLOCK, "values": {"w": 25}}))
        assert good["ok"] and good["size_mm"]["x"] == 25.0 and good["saved_as"]["version"] == 1
        source = workspace.load_source("block")
        assert "w = 20; // [10:40]" in source and source.startswith("// title: Block")  # values are a try-out
        again = payload(await client.call_tool("check_model", BLOCK))
        assert again["saved_as"]["version"] == 1  # nothing changed, so no new version


@needs_openscad
async def test_check_model_reports_problems_and_saves_nothing():
    async with Client(mcp) as client:
        for boxes in ({"code": "cube(1);\nx = ;"}, {"code": "cube(1);", "parameters": "w = 20;"}):
            bad = await client.call_tool("check_model", {"name": "Bad", **boxes})
            report = payload(bad)
            assert not report["ok"] and report["problems"]
            assert not [b for b in bad.content if type(b).__name__ == "ImageContent"]  # nothing to show
        assert workspace.list_models() == []


@needs_openscad
async def test_check_model_shows_pictures_when_it_builds():
    async with Client(mcp) as client:
        result = await client.call_tool("check_model", BLOCK)
        kinds = [type(b).__name__ for b in result.content]
        assert kinds == ["TextContent", "ImageContent"]  # report first, then the iso picture
        assert "pictures" in payload(result)
        three = await client.call_tool("check_model", {**BLOCK, "code": 'color("red") ' + BLOCK["code"], "views": ["iso", "front", "top"]})
        assert [type(b).__name__ for b in three.content].count("ImageContent") == 3
        unknown = await client.call_tool("check_model", {**BLOCK, "views": ["sideways"]})
        assert unknown.is_error and "Unknown view" in text(unknown)


@needs_openscad
async def test_find_edit_and_export(isolated_home):
    async with Client(mcp) as client:
        await client.call_tool("check_model", {**BLOCK, "description": "A plain block", "tags": "test, shop"})
        listed = payload(await client.call_tool("find_prints", {"query": "shop plain"}))
        assert listed["found"] == 1 and listed["prints"][0]["name"] == "Block"
        found = payload(await client.call_tool("find_prints", {"name": "block"}))
        assert found["parameters"].endswith(BLOCK["parameters"]) and "cube([w, 10, 5]);" in found["code"]

        out = payload(await client.call_tool("export_model", {"name": "Block", "values": {"w": 33}}))
        assert out["size_mm"]["x"] == 33.0
        files = {p.rsplit(".", 1)[1]: p for p in out["files"]}
        assert set(files) == {"scad", "stl", "3mf"}
        assert "w = 33; // [10:40]" in open(files["scad"]).read()  # baked in, Customizer comment kept
        assert workspace.load_meta("block")["version"] == 2


@needs_openscad
async def test_open_viewer_saves_print_files():
    from printforge import viewer

    async with Client(mcp) as client:
        await client.call_tool("check_model", BLOCK)
        try:
            out = payload(await client.call_tool("open_viewer", {"name": "Block"}))
            assert "/m/block?t=" in out["url"] and len(out["files"]) == 3
            assert payload(await client.call_tool("open_viewer", {}))["prints"] == 1
        finally:
            viewer.stop()


@pytest.mark.parametrize("tool", ["export_model", "open_viewer", "find_prints"])
async def test_unknown_print_is_explained(tool):
    workspace.save_model("Wall hook", "cube(1);")
    async with Client(mcp) as client:
        result = await client.call_tool(tool, {"name": "never-saved"})
        assert result.is_error and "Wall hook" in text(result)


@pytest.mark.parametrize("name, slug", [("Wall Hook!", "wall-hook"), ("", "model"), ("../../etc", "etc")])
def test_slugify(name, slug):
    assert workspace.slugify(name) == slug
