from printforge import diagnose, rules


def problems(source):
    return rules.check(source)[0]


def hints(source):
    return rules.check(source)[1]


def test_clean_file_passes():
    assert problems("width = 10; // [1:20]\nmodule m() { cube(width); }\nm();") == []


def test_libraries_and_file_reads_are_blocked():
    assert "libraries are not available" in problems("include <BOSL2/std.scad>\ncube(1);")[0]
    assert "libraries" in problems("use <foo.scad>\ncube(1);")[0]
    assert "reads files" in problems('import("x.stl");')[0]
    assert "reads files" in problems('surface(file="x.dat");')[0]


def test_commented_out_include_is_ignored():
    assert problems("// include <BOSL2/std.scad>\n/* use <x.scad> */\ncube(1);") == []


def test_brackets():
    assert "never closed" in problems("module m() {\n cube(1);\n")[0]
    assert "unexpected" in problems("cube(1));")[0]
    assert problems('echo("( [ {");\ncube(1);') == []  # brackets in strings don't count


def test_empty_and_huge():
    assert problems("   ") == ["The file is empty."]
    assert "limit" in problems("cube(1);" * 50_000)[0]


def test_hints():
    assert any("No Customizer parameters" in h for h in hints("cube(10);"))
    assert any("$fn = 500" in h for h in hints("$fn = 500;\ncube(1);"))
    late = hints("a = 1; // [0:2]\nmodule m() { cube(a); }\nsize = 4;\nm();")
    assert any("size" in h and "won't appear" in h for h in late)


def test_excerpt_and_numbered():
    src = "\n".join(f"line{i}" for i in range(1, 21))
    ex = diagnose.excerpt(src, "ERROR: syntax error in file model.scad, line 10")
    assert " 7 | line7" in ex and "13 | line13" in ex and "line14" not in ex
    assert diagnose.numbered("a\nb").splitlines() == ["1 | a", "2 | b"]


def test_fatal_warnings_and_advice():
    err = 'WARNING: Ignoring unknown module \'foo\' in file model.scad, line 2\nGeometries in cache: 3\nWARNING: something harmless'
    assert diagnose.fatal_warnings(err) == ["WARNING: Ignoring unknown module 'foo' in file model.scad, line 2"]
    assert diagnose.other_warnings(err) == ["WARNING: something harmless"]
    assert any("not defined" in a for a in diagnose.advice_for(err))
