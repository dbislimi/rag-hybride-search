from generation.chain import to_subqueries
from retrieval.fusion import interleave_by_section


def test_interleave_keeps_one_chunk_per_section():
    first = ["a::0", "a::1", "b::0"]
    second = ["x::0", "y::0", "z::0"]
    result = interleave_by_section([first, second], k=10)
    assert result == ["a::0", "x::0", "b::0", "y::0", "z::0"]


def test_interleave_does_not_lose_a_turn_on_shared_section():
    result = interleave_by_section([["a::0", "b::0"], ["a::1", "x::0"]], k=10)
    assert result == ["a::0", "x::0", "b::0"]


def test_interleave_stops_at_k():
    assert interleave_by_section([["a::0"], ["x::0"]], k=1) == ["a::0"]


def test_interleave_compares_whole_section_names():
    first = ["library/json::0", "library/csv::0"]
    second = ["library/pickle::0"]
    result = interleave_by_section([first, second], k=10)
    assert result == ["library/json::0", "library/pickle::0", "library/csv::0"]


def test_two_subqueries_are_kept():
    result = to_subqueries("q", ["read a file", " parse json "])
    assert result == ["read a file", "parse json"]


def test_single_subquery_falls_back_to_question():
    assert to_subqueries("Original?", ["rewritten"]) == ["Original?"]


def test_duplicates_and_blanks_fall_back_to_question():
    assert to_subqueries("Original?", ["Same", "same", "  "]) == ["Original?"]


def test_extra_subqueries_are_dropped():
    assert to_subqueries("q", ["a", "b", "c"]) == ["a", "b"]
