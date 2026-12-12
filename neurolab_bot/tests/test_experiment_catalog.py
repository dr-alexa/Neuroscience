from experiment_catalog import CATALOG

VALID_TESTS = {"stroop", "digit", "nback"}


def test_catalog_is_big_enough_and_titles_unique():
    titles = [e.title for e in CATALOG]
    assert len(titles) >= 10
    assert len(titles) == len(set(titles))


def test_each_experiment_is_well_formed():
    for e in CATALOG:
        assert e.test_type in VALID_TESTS, e.title
        assert 1 <= e.duration_days <= 60, e.title
        assert len(e.title) <= 120 and len(e.hypothesis) <= 500, e.title
        assert len(e.instruction_a) <= 1000 and len(e.instruction_b) <= 1000, e.title
        assert e.description and e.instruction_a and e.instruction_b, e.title
        assert e.instruction_a != e.instruction_b, e.title
