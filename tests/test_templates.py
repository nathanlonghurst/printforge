"""The templates are blank forms: every slot in them gets filled."""

import re

import pytest

from printforge import sections

SLOTS = {"title", "description", "tags", "parameters", "quality", "code"}


def test_only_the_two_blank_templates_ship():
    names = {p.name for p in sections.TEMPLATES.iterdir() if p.name.endswith(".scad")}
    assert names == {f"{k}.scad" for k in sections.KINDS}


@pytest.mark.parametrize("kind", sections.KINDS)
def test_slots(kind):
    found = set(re.findall(r"\{\{(\w+)\}\}", sections.template(kind)))
    assert found == (SLOTS if kind == "parametric" else SLOTS - {"parameters"})


@pytest.mark.parametrize("kind", sections.KINDS)
def test_example_boxes_are_accepted(kind):
    example = sections.EXAMPLES[kind]
    code = example["code"].replace("...", "cube([1, 2, 3]); echo(style, lip, label);")
    source, problems = sections.assemble("Example", code, example["parameters"], "What it is", "a, b")
    assert problems == [] and "{{" not in source
