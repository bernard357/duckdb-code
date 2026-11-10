"""The MATLAB extractor: nodes, defines edges and unresolved edges."""

from pathlib import Path

from duckdb_code.extractors.matlab import (
    MatlabExtractor,
    package_target,
    split_package_target,
)

FIXTURE = Path(__file__).parent / "fixtures" / "matlab"


def _extract(rel: str):
    return MatlabExtractor().extract((FIXTURE / rel).read_text(), rel)


def _nodes(extraction):
    return {(n.kind, n.qualified_name) for n in extraction.nodes}


def _raws(extraction, kind):
    return {e.dst_id.removeprefix("?") for e in extraction.edges if e.kind == kind}


def test_language_is_matlab():
    assert MatlabExtractor().language == "matlab"


def test_function_file_with_local_function():
    extraction = _extract("top.m")
    assert _nodes(extraction) >= {
        ("file", "top.m"),
        ("module", "top"),
        ("function", "top.top"),
        ("function", "top.twice"),
    }
    defines = [e for e in extraction.edges if e.kind == "defines"]
    assert defines
    assert all(e.resolution == "exact" for e in defines)


def test_local_call_is_emitted_and_best_effort():
    extraction = _extract("top.m")
    assert "twice" in _raws(extraction, "calls")
    calls = [e for e in extraction.edges if e.kind == "calls"]
    assert all(e.resolution == "best_effort" for e in calls)


def test_indexing_a_variable_is_not_a_call():
    # ``scale(2)`` indexes the local matrix ``scale``.
    assert "scale" not in _raws(_extract("top.m"), "calls")


def test_class_methods_and_inheritance():
    extraction = _extract("Dog.m")
    assert _nodes(extraction) >= {
        ("class", "Dog.Dog"),
        ("function", "Dog.Dog.Dog"),
        ("function", "Dog.Dog.bark"),
    }
    assert _raws(extraction, "inherits") == {"Animal"}
    # ``obj@Animal(n)`` calls the base constructor; ``obj.speak()`` is a member
    # call on a value of unknown class.
    assert {"Animal", "attr::speak", "helper_log"} <= _raws(extraction, "calls")


def test_dotted_superclass_uses_its_last_name():
    assert _raws(_extract("TopTest.m"), "inherits") == {"TestCase"}


def test_package_folder_is_dropped_from_the_module_name():
    extraction = _extract("+geo/area.m")
    assert ("module", "geo.area") in _nodes(extraction)
    assert ("function", "geo.area.area") in _nodes(extraction)


def test_class_folder_is_dropped_from_the_module_name():
    extraction = _extract("@Shape/perimeter.m")
    assert ("module", "Shape.perimeter") in _nodes(extraction)


def test_script_calls_hang_from_the_module():
    extraction = _extract("run_all.m")
    module_ids = {n.node_id for n in extraction.nodes if n.kind == "module"}
    calls = [e for e in extraction.edges if e.kind == "calls"]
    assert calls
    assert {e.src_id for e in calls} <= module_ids
    raws = _raws(extraction, "calls")
    assert {"Dog", "top", "Shape", "perimeter"} <= raws
    assert package_target("geo.area") in raws
    # ``d`` is assigned in the script, so ``d.bark()`` is a member call.
    assert "attr::bark" in raws


def test_function_handle_is_a_reference():
    assert "top" in _raws(_extract("run_all.m"), "references")


def test_docstring_is_the_first_comment():
    extraction = _extract("top.m")
    assert any("adds one" in text for text in extraction.docstrings.values())


def test_unparsable_file_does_not_raise():
    extraction = _extract("broken.m")
    assert ("module", "broken") in _nodes(extraction)


def test_package_target_round_trip():
    assert split_package_target(package_target("a.b.f")) == "a.b.f"
    assert split_package_target("plain") is None
