"""
Source-Grounded Web Search Tool — Capability #1 (Research & Knowledge Intelligence).

Provides agents with live source-grounded research via:
1. SerpAPI (if SERPAPI_API_KEY is configured in environment)
2. DuckDuckGo Instant Answer API + Wikipedia REST summary (no API key needed)

Returns structured citations with source titles, snippets, and reference URLs.
Never fabricates fake search results when offline/unreachable.
"""

from __future__ import annotations

import logging
import os
from typing import Dict, List

import httpx

logger = logging.getLogger(__name__)


def search_web_sources(query: str, max_results: int = 4) -> List[Dict[str, str]]:
    """
    Search public web knowledge sources and return citation dicts:
    [{ "title": ..., "snippet": ..., "url": ... }, ...].
    """
    q = (query or "").strip()
    if not q:
        return []

    serpapi_key = os.getenv("SERPAPI_API_KEY", "").strip()
    if serpapi_key:
        try:
            with httpx.Client(timeout=6.0) as client:
                resp = client.get(
                    "https://serpapi.com/search.json",
                    params={"q": q, "api_key": serpapi_key, "num": max_results},
                )
                resp.raise_for_status()
                data = resp.json()
                results = []
                for item in data.get("organic_results", [])[:max_results]:
                    results.append({
                        "title": item.get("title", "Web Result"),
                        "snippet": item.get("snippet", ""),
                        "url": item.get("link", ""),
                    })
                if results:
                    return results
        except Exception as exc:
            logger.warning("SerpAPI lookup failed (%s); falling back to open sources", exc)

    results: List[Dict[str, str]] = []

    # 1. DuckDuckGo Instant Answer API (zero-key)
    try:
        with httpx.Client(timeout=5.0) as client:
            ddg = client.get(
                "https://api.duckduckgo.com/",
                params={"q": q, "format": "json", "no_html": 1, "skip_disambig": 1},
            )
            if ddg.status_code == 200:
                payload = ddg.json()
                abstract = payload.get("AbstractText")
                abstract_url = payload.get("AbstractURL")
                heading = payload.get("Heading") or q
                if abstract:
                    results.append({
                        "title": heading,
                        "snippet": abstract[:400],
                        "url": abstract_url or "https://duckduckgo.com",
                    })
                for topic in payload.get("RelatedTopics", [])[:max_results]:
                    if isinstance(topic, dict) and topic.get("Text"):
                        results.append({
                            "title": topic.get("Text", "")[:80],
                            "snippet": topic.get("Text", "")[:350],
                            "url": topic.get("FirstURL", ""),
                        })
                    if len(results) >= max_results:
                        break
    except Exception as exc:
        logger.debug("DuckDuckGo lookup failed: %s", exc)

    # 2. Wikipedia OpenSearch + Summary fallback
    if len(results) < max_results:
        try:
            with httpx.Client(timeout=5.0) as client:
                wiki = client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "opensearch",
                        "search": q,
                        "limit": max_results - len(results),
                        "namespace": 0,
                        "format": "json",
                    },
                    headers={"User-Agent": "AetherIntelligence/0.4"},
                )
                if wiki.status_code == 200:
                    data = wiki.json()
                    titles = data[1] if len(data) > 1 else []
                    descs = data[2] if len(data) > 2 else []
                    urls = data[3] if len(data) > 3 else []
                    for title, desc, url in zip(titles, descs, urls):
                        results.append({
                            "title": title,
                            "snippet": desc or f"Wikipedia article on {title}",
                            "url": url,
                        })
        except Exception as exc:
            logger.debug("Wikipedia lookup failed: %s", exc)

    return results[:max_results]


def format_web_search(query: str, max_results: int = 4) -> str:
    """Run web search and format citations as readable markdown with URLs."""
    hits = search_web_sources(query, max_results=max_results)
    if not hits:
        return f"No live web sources reachable for '{query}' (offline or no matches)."
    lines = [f"Sources for '{query}':"]
    for idx, h in enumerate(hits, 1):
        lines.append(f"{idx}. [{h['title']}]({h['url']}) — {h['snippet']}")
    return "\n".join(lines)
