import asyncio

import aiohttp

from config import NCBI_API_KEY, NCBI_EMAIL
from digest_utils import parse_summaries

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
# Без ключа PubMed разрешает ~3 запроса/с, с ключом ~10/с
_PAUSE = 0.12 if NCBI_API_KEY else 0.4


def _params(extra: dict) -> dict:
    p = {"retmode": "json", "tool": "neurolab_bot"}
    if NCBI_EMAIL:
        p["email"] = NCBI_EMAIL
    if NCBI_API_KEY:
        p["api_key"] = NCBI_API_KEY
    p.update(extra)
    return p


async def _get(http: aiohttp.ClientSession, endpoint: str, params: dict) -> dict:
    async with http.get(
        f"{BASE}/{endpoint}", params=_params(params), timeout=aiohttp.ClientTimeout(total=20)
    ) as resp:
        resp.raise_for_status()
        data = await resp.json(content_type=None)
    await asyncio.sleep(_PAUSE)
    return data


async def search_pmids(http: aiohttp.ClientSession, query: str, days: int = 30, retmax: int = 15) -> list[str]:
    """PMID недавно добавленных статей, отсортированных по релевантности."""
    term = (
        f'({query}) AND hasabstract AND English[lang] AND "journal article"[pt] '
        'NOT "retracted publication"[pt]'
    )
    data = await _get(
        http,
        "esearch.fcgi",
        {
            "db": "pubmed",
            "term": term,
            "retmax": retmax,
            "datetype": "edat",
            "reldate": days,
            "sort": "relevance",
        },
    )
    return list(data.get("esearchresult", {}).get("idlist", []))


async def fetch_summaries(http: aiohttp.ClientSession, pmids: list[str]) -> list[dict]:
    if not pmids:
        return []
    data = await _get(http, "esummary.fcgi", {"db": "pubmed", "id": ",".join(pmids)})
    return parse_summaries(data)
