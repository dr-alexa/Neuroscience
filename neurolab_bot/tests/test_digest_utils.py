from types import SimpleNamespace as NS

from digest_utils import TOPICS, clean_text, format_digest, interleave, parse_summaries


def test_clean_text_strips_tags_and_entities():
    assert clean_text("Sleep &amp; <i>memory</i>  consolidation.") == "Sleep & memory consolidation."


def test_parse_summaries_skips_empty_titles_and_shortens_authors():
    data = {
        "result": {
            "uids": ["1", "2"],
            "1": {
                "title": "A study",
                "source": "Neuron",
                "pubdate": "2026 Dec 5",
                "authors": [{"name": n} for n in ("A B", "C D", "E F", "G H")],
            },
            "2": {"title": ""},
        }
    }
    rows = parse_summaries(data)
    assert [r["pmid"] for r in rows] == ["1"]
    assert rows[0]["authors"] == "A B, C D, E F и др."
    assert rows[0]["journal"] == "Neuron"


def test_interleave_round_robin_without_duplicates():
    assert interleave([[1, 2, 3], [2, 4], [5]], 4) == [1, 2, 5, 3]
    assert interleave([[1, 1, 1], []], 5) == [1]
    assert interleave([], 3) == []


def test_format_digest_fits_telegram_limit():
    art = NS(title="T" * 400, journal="J" * 300, pub_date="2026", authors="A" * 500, pmid="123")
    text = format_digest([(art, "sleep")] * 5)
    assert len(text) <= 4096
    assert "https://pubmed.ncbi.nlm.nih.gov/123/" in text


def test_topics_have_queries():
    assert "general" in TOPICS
    assert all(t.query and t.label for t in TOPICS.values())
