"""Reuse the second assignment's remote MCP client for publication discovery."""
import asyncio
import os
import re

from clinical_mcp.client import call_tool

DEFAULT_URL = "https://pubmed.caseyjhand.com/mcp"
LIMIT = 5


async def search_publications(query, *, on_read=None):
    url = os.getenv("MCP_REMOTE_URL", DEFAULT_URL)
    result, _ = await asyncio.wait_for(call_tool(
        "remote", url, "pubmed_search_articles",
        {"query": query, "sort": "relevance", "maxResults": LIMIT, "summaryCount": LIMIT},
    ), timeout=12)
    if on_read:
        on_read(result)
    total, ids = result.get("totalCount"), result.get("pmids")
    if type(total) is not int or total < 0 or not isinstance(ids, list):
        raise RuntimeError("Некорректный ответ PubMed MCP")
    if total == 0:
        return 0, []
    pmids = list(dict.fromkeys(id for id in ids[:LIMIT] if isinstance(id, str) and re.fullmatch(r"[0-9]+", id)))
    if not pmids:
        raise RuntimeError("В ответе PubMed MCP нет идентификаторов")
    summaries = {item["pmid"]: item for item in result.get("summaries", [])}
    # Search summaries lack publication types. Read metadata in one batch;
    # if it is unavailable, keep the already retrieved search results.
    try:
        details, _ = await asyncio.wait_for(call_tool(
            "remote", url, "pubmed_fetch_articles", {"pmids": pmids, "includeMesh": False},
        ), timeout=12)
        if on_read:
            on_read(details)
        articles = {item["pmid"]: item for item in details.get("articles", [])}
    except (TimeoutError, RuntimeError, TypeError, KeyError):
        articles = {}
    rows = []
    for pmid in pmids:
        article, summary = articles.get(pmid, {}), summaries.get(pmid, {})
        publication_date = article.get("journalInfo", {}).get("publicationDate", {})
        year = re.search(r"\b[12][0-9]{3}\b", str(publication_date.get("year") or summary.get("pubDate", "")))
        rows.append({
            "pmid": pmid,
            "title": article.get("title") or summary.get("title") or "Название недоступно",
            "year": year.group() if year else None,
            "types": article.get("publicationTypes", []),
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        })
    return total, rows
