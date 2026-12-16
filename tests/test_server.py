"""Drive the real MCP server through an in-memory client: the same path an AI app takes."""

import json

import pytest
from conftest import needs_openscad
from mcp import Client

from printforge import workspace
from printforge.server import mcp

TOOLS = {"read_guide", "get_template", "check_model", "render_preview", "open_viewer", "get_feedback", "export_model"}
MODEL = "w = 20; // [10:40]\ncube([w, 10, 5]);"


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


async def test_templates_listed_and_fetched():
    async with Client(mcp) as client:
        listed = payload(await client.call_tool("get_template", {}))["templates"]
        names = {t["name"] for t in listed}
        assert "name_plate" in names
        one = payload(await client.call_tool("get_template", {"name": "name_plate"}))
        assert one["has_parameters"] and "module plate" in one["source"]
        missing = await client.call_tool("get_template", {"name": "nope"})
        assert missing.is_error and "Available" in text(missing)


@needs_openscad
async def test_check_model_reports_problems_without_erroring():
    async with Client(mcp) as client:
        good = payload(await client.call_tool("check_model", {"source": MODEL, "values": {"w": 25}}))
        assert good["ok"] and good["size_mm"]["x"] == 25.0
        bad = payload(await client.call_tool("check_model", {"source": "cube(1);\nx = ;"}))
        assert not bad["ok"] and bad["problems"]


@needs_openscad
async def test_render_preview_returns_images():
    async with Client(mcp) as client:
        result = await client.call_tool("render_preview", {"source": MODEL, "views": ["iso", "top"]})
        assert not result.is_error
        kinds = [type(b).__name__ for b in result.content]
        assert kinds.count("ImageContent") == 2
        broken = await client.call_tool("render_preview", {"source": "cube(;"})
        assert broken.is_error


@needs_openscad
async def test_feedback_and_export_round_trip(isolated_home):
    async with Client(mcp) as client:
        unknown = await client.call_tool("get_feedback", {"name": "Block"})
        assert unknown.is_error and "No model named" in text(unknown)

        slug = workspace.save_model("Block", MODEL)  # what open_viewer does before serving
        empty = payload(await client.call_tool("get_feedback", {"name": "Block"}))
        assert empty["has_feedback"] is False and empty["source"] == MODEL

        workspace.save_feedback(slug, {"w": 33}, "a bit wider please")
        fb = payload(await client.call_tool("get_feedback", {"name": "Block"}))
        assert fb["new"] and fb["values"] == {"w": 33} and fb["note"] == "a bit wider please"
        assert fb["source"] == MODEL  # a fresh AI session can edit the shape from here
        again = payload(await client.call_tool("get_feedback", {"name": "Block"}))
        assert again["new"] is False

        out = payload(await client.call_tool("export_model", {"name": "Block", "values": fb["values"]}))
        assert out["size_mm"]["x"] == 33.0
        files = {p.rsplit(".", 1)[1]: p for p in out["files"]}
        assert set(files) == {"scad", "stl", "3mf"}
        scad = open(files["scad"]).read()
        assert "w = 33; // [10:40]" in scad  # values baked in, Customizer comment kept


@needs_openscad
async def test_open_viewer_rejects_broken_model():
    async with Client(mcp) as client:
        result = await client.call_tool("open_viewer", {"name": "x", "source": "cube(;"})
        assert result.is_error and "Fix these" in text(result)


async def test_export_without_source_or_saved_model_errors():
    async with Client(mcp) as client:
        result = await client.call_tool("export_model", {"name": "never-saved"})
        assert result.is_error


@pytest.mark.parametrize("name, slug", [("Wall Hook!", "wall-hook"), ("", "model"), ("../../etc", "etc")])
def test_slugify(name, slug):
    assert workspace.slugify(name) == slug
