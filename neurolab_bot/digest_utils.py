import html
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Topic:
    key: str
    label: str
    query: str  # поисковый запрос PubMed


GENERAL = "general"

_TOPIC_LIST = [
    Topic(
        GENERAL,
        "Общий поток (обзоры и РКИ)",
        '("cognition"[MeSH Terms] OR "memory"[MeSH Terms] OR "neuronal plasticity"[MeSH Terms] '
        'OR "brain"[MeSH Terms]) AND (review[pt] OR meta-analysis[pt] OR "randomized controlled trial"[pt])',
    ),
    Topic("memory", "Рабочая память", '"memory, short-term"[MeSH Terms] OR "working memory"[Title/Abstract]'),
    Topic(
        "sleep",
        "Сон и когниции",
        '("sleep"[MeSH Terms] OR sleep[Title]) AND ("cognition"[MeSH Terms] OR memory[Title/Abstract])',
    ),
    Topic("plasticity", "Нейропластичность", '"neuronal plasticity"[MeSH Terms]'),
    Topic("attention", "Внимание и контроль", '"attention"[MeSH Terms] OR "executive function"[MeSH Terms]'),
    Topic(
        "caffeine",
        "Кофеин и стимуляторы",
        '"caffeine"[MeSH Terms] AND ("cognition"[MeSH Terms] OR "attention"[MeSH Terms])',
    ),
    Topic(
        "aging",
        "Старение мозга",
        '"aging"[MeSH Terms] AND "brain"[MeSH Terms] AND "cognition"[MeSH Terms]',
    ),
]
TOPICS: dict[str, Topic] = {t.key: t for t in _TOPIC_LIST}


def clean_text(s) -> str:
    s = html.unescape(re.sub(r"<[^>]+>", "", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def parse_summaries(data: dict) -> list[dict]:
    """Разбор ответа PubMed esummary (JSON) в список словарей с метаданными статей."""
    result = data.get("result", {})
    out = []
    for uid in result.get("uids", []):
        d = result.get(uid) or {}
        title = clean_text(d.get("title"))
        if not title:
            continue
        authors = [a.get("name", "") for a in d.get("authors", []) if a.get("name")]
        names = ", ".join(authors[:3]) + (" и др." if len(authors) > 3 else "")
        out.append(
            {
                "pmid": str(uid),
                "title": title[:500],
                "authors": names[:300],
                "journal": clean_text(d.get("fulljournalname") or d.get("source"))[:255],
                "pub_date": clean_text(d.get("pubdate"))[:32],
            }
        )
    return out


def interleave(lists, limit: int, key=lambda x: x) -> list:
    """Берёт по одному элементу из каждого списка по кругу, пропуская дубликаты."""
    lists = [list(lst) for lst in lists]
    picked, seen = [], set()
    while len(picked) < limit and any(lists):
        for lst in lists:
            while lst and key(lst[0]) in seen:
                lst.pop(0)
            if lst and len(picked) < limit:
                item = lst.pop(0)
                picked.append(item)
                seen.add(key(item))
    return picked


HEADER = (
    "📰 <b>Дайджест NeuroLab</b>\n"
    "Свежие статьи из PubMed. Только ссылки на оригиналы, без пересказов: читайте источник и "
    "оценивайте сами. Попадание в PubMed не гарантирует качества исследования."
)


def format_digest(items) -> str:
    """items: список пар (статья, topic_key). Укладывается в лимит Telegram (4096 символов)."""
    esc = html.escape
    blocks = []
    for art, key in items:
        topic = TOPICS.get(key)
        blocks.append(
            f"<b>{esc(art.title[:220])}</b>\n"
            f"{esc(art.journal[:80])} · {esc(art.pub_date)}\n"
            f"{esc(art.authors[:120])}\n"
            f"Тема: {esc(topic.label if topic else key)}\n"
            f'🔗 <a href="https://pubmed.ncbi.nlm.nih.gov/{art.pmid}/">PubMed</a>'
        )
    while blocks:
        text = HEADER + "\n\n" + "\n\n".join(blocks)
        if len(text) <= 4000:
            return text
        blocks.pop()
    return HEADER
