import pytest

from printforge import params

SOURCE = '''\
/* [Size] */
// Width (mm)
width = 20; // [10:60]
// Wall (mm)
wall = 2.5; // [1:0.5:5]
// Count
count = 3;
// Preset
preset = 10; // [5:Small, 10:Medium, 20:Large]
// Shape
shape = "round"; // [round, square]
// Label
label = "Hi \\"there\\""; // 12
// Hollow
hollow = true;
offset = [1, 2, 3];
derived = width * 2;

/* [Hidden] */
$fn = 64;
clearance = 0.2;

module thing() {
  inner = 5; // [1:10]
  cube(width);
}
after = 4; // [1:9]
thing();
'''


def by_name():
    return {p.name: p for p in params.parse(SOURCE)}


def test_kinds_and_ranges():
    p = by_name()
    assert p["width"].kind == "slider" and (p["width"].min, p["width"].max) == (10, 60)
    assert p["width"].label == "Width (mm)" and p["width"].group == "Size"
    assert p["wall"].step == 0.5 and p["wall"].value == 2.5
    assert p["count"].kind == "number"
    assert p["preset"].kind == "choice" and p["preset"].options[0] == {"value": 5, "label": "Small"}
    assert p["shape"].kind == "choice" and [o["value"] for o in p["shape"].options] == ["round", "square"]
    assert p["label"].kind == "text" and p["label"].max_length == 12 and p["label"].value == 'Hi "there"'
    assert p["hollow"].kind == "bool" and p["hollow"].value is True
    assert p["offset"].kind == "vector" and p["offset"].value == [1, 2, 3]


def test_skips_expressions_module_bodies_and_later_assignments():
    p = by_name()
    assert "derived" not in p  # not a literal
    assert "inner" not in p  # inside a module
    assert "after" not in p  # after the first module


def test_hidden_group():
    p = by_name()
    assert p["clearance"].hidden and "$fn" not in p
    assert not p["width"].hidden


def test_apply_values_rewrites_in_place_and_keeps_comments():
    out = params.apply_values(SOURCE, {"width": 42, "shape": "square", "hollow": False, "label": "Yo", "wall": 1.5})
    assert "width = 42; // [10:60]" in out
    assert 'shape = "square"; // [round, square]' in out
    assert "hollow = false;" in out
    assert 'label = "Yo"; // 12' in out
    assert "wall = 1.5; // [1:0.5:5]" in out
    assert params.defaults(out)["width"] == 42
    # Everything else untouched
    assert out.count("\n") == SOURCE.count("\n")


@pytest.mark.parametrize(
    "values, needle",
    [
        ({"width": 99}, "outside its range"),
        ({"preset": 7}, "not one of"),
        ({"hollow": "maybe"}, "true or false"),
        ({"label": "far too long text"}, "longer than"),
        ({"nope": 1}, "Unknown parameter"),
        ({"width": "abc"}, "expected a number"),
        ({"label": "a\nb"}, "single line"),
    ],
)
def test_apply_values_rejects_bad_input(values, needle):
    with pytest.raises(params.ParamError, match=needle):
        params.apply_values(SOURCE, values)


def test_text_escaping_round_trips():
    out = params.apply_values(SOURCE, {"label": 'a"b\\c'})
    assert params.defaults(out)["label"] == 'a"b\\c'


def test_no_parameters_is_fine():
    assert params.parse("cube(10);") == []
    assert params.apply_values("cube(10);", None) == "cube(10);"


def test_color_parameter():
    source = 'paint = "#c12e1f"; // color\nword = "red"; // color\ncube(1);'
    paint, word = params.parse(source)
    assert paint.kind == "color" and word.kind == "text"
    assert 'paint = "#00AE42"; // color' in params.apply_values(source, {"paint": "#00ae42"})
    with pytest.raises(params.ParamError):
        params.apply_values(source, {"paint": "red"})
