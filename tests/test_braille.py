import pytest

from pdf_map_to_stl.braille import (
    NUMBER_SIGN,
    BrailleSpec,
    dot_centres,
    to_cells,
    unwritten,
    width_mm,
    wrap,
)


def test_letters():
    assert to_cells("key") == ["13", "15", "13456"]


def test_capitals_and_accents_are_plain_letters_in_english():
    assert to_cells("Città", "en") == to_cells("citta", "en")


def test_italian_braille_has_its_accented_letters_and_question_mark():
    assert to_cells("città?", "it")[-2:] == ["12356", "26"]  # a with grave accent; the Italian question mark
    assert to_cells("perché più", "it") == to_cells("perché più", "it") and "123456" in to_cells("perché", "it")
    assert to_cells("?", "en") == ["236"]

def test_italian_punctuation_follows_the_codice_braille_italiano():
    # Biblioteca Italiana per i Ciechi, Codice Braille italiano a sei punti, pp. 9-10
    assert to_cells("e/o", "it") == ["15", "34", "135"]  # the code's own example: the slash is dots 34
    assert to_cells("Navile (nord)", "it")[6:8] == ["", "2356"] and to_cells("(nord)", "it")[-1] == "2356"
    assert to_cells("«via»", "it") == ["236", "1236", "24", "1", "356"]
    assert to_cells('"via"', "it") == to_cells("«via»", "it")  # straight quotes: open, then close


def test_every_dash_is_the_hyphen_and_blanks_do_not_pile_up():
    assert to_cells("Città – prova", "it") == to_cells("Città - prova", "it")
    assert to_cells("a—b") == to_cells("a-b") == ["1", "36", "12"]
    assert to_cells("  a   b ") == ["1", "", "12"]


def test_unwritten_says_what_is_left_out_or_written_plain():
    assert unwritten("Navile (nord) e/o", "it") == {}
    assert unwritten(["Müller", "5 €"], "it") == {"ü": "u", "€": ""}
    assert unwritten("a#b") == {"#": ""}


def test_numbers_get_a_number_sign_and_letters_after_them_a_letter_sign():
    assert to_cells("12") == [NUMBER_SIGN, "1", "12"]
    assert to_cells("2b") == [NUMBER_SIGN, "12", "56", "12"]
    assert to_cells("2 b") == [NUMBER_SIGN, "12", "", "12"]


def test_unknown_characters_are_dropped():
    assert to_cells("a#b") == ["1", "12"]


def test_wrap_breaks_at_spaces():
    assert wrap("open land with trees", 10) == ["open land", "with trees"]


def test_dot_positions_follow_standard_spacing():
    spec = BrailleSpec()
    # "l" = dots 1, 2, 3: one column, 2.5 mm apart, going down from the top edge.
    pts = dot_centres("l", spec, 0.0, 10.0)
    assert [round(y, 3) for _, y in pts] == [9.25, 6.75, 4.25]
    # second cell starts 6 mm to the right
    (x1, _), (x2, _) = dot_centres("aa", spec, 0.0, 10.0)
    assert x2 - x1 == pytest.approx(6.0)
    assert width_mm("aa", spec) == pytest.approx(6.0 + 2.5 + 1.5)
