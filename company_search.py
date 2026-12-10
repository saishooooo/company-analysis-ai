"""Find candidate official company URLs using Gemini Google Search grounding."""

from __future__ import annotations

import re
from urllib.parse import urlparse, urlunparse


_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]{1,160})\]\((https?://[^\s)<>]+)\)")
_PLAIN_URL_RE = re.compile(r"https?://[^\s)\]>]+", re.IGNORECASE)
_DOMAIN_RE = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s<>\]\)]*)?", re.IGNORECASE)
_SEARCH_HOSTS = {
    "google.com", "www.google.com", "google.co.jp", "www.google.co.jp",
    "bing.com", "www.bing.com", "yahoo.com", "search.yahoo.co.jp",
    "vertexaisearch.cloud.google.com",
}
_NON_HTML_SUFFIXES = {
    ".7z", ".avi", ".csv", ".doc", ".docx", ".gif", ".gz", ".ico",
    ".jpeg", ".jpg", ".mp3", ".mp4", ".pdf", ".png", ".ppt", ".pptx",
    ".rar", ".svg", ".tar", ".webp", ".xls", ".xlsx", ".xml", ".zip",
}


def _canonical_url(value: str) -> str | None:
    value = value.strip().rstrip(".,;:")
    if not value.lower().startswith(("http://", "https://")):
        value = "https://" + value
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme not in {"http", "https"}
            or not host
            or host in _SEARCH_HOSTS
            or any(host.endswith("." + search_host) for search_host in _SEARCH_HOSTS)
            or "." not in host
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        netloc = host
        if parsed.port and parsed.port not in {80, 443}:
            return None
        if parsed.port and parsed.port == (443 if parsed.scheme == "https" else 80):
            netloc = f"{host}:{parsed.port}"
        path = parsed.path or "/"
        if path.lower().endswith(tuple(_NON_HTML_SUFFIXES)):
            return None
        return urlunparse((parsed.scheme, netloc, path, "", "", ""))
    except ValueError:
        return None


def _citation_hosts(response) -> set[str]:
    hosts = set()
    for step in getattr(response, "steps", []) or []:
        for block in getattr(step, "content", []) or []:
            for annotation in getattr(block, "annotations", []) or []:
                if getattr(annotation, "type", "") != "url_citation":
                    continue
                title = str(getattr(annotation, "title", "") or "").strip()
                cited_url = str(getattr(annotation, "url", "") or "").strip()
                candidates = [title]
                if cited_url:
                    candidates.append(cited_url)
                for candidate in candidates:
                    if not candidate.lower().startswith(("http://", "https://")):
                        candidate = "https://" + candidate
                    try:
                        host = (urlparse(candidate).hostname or "").lower().rstrip(".")
                    except ValueError:
                        continue
                    if host and host not in _SEARCH_HOSTS and not host.endswith(".google.com"):
                        hosts.add(host)
    return hosts


def extract_official_site_candidates(response, limit: int = 5) -> list[dict[str, str]]:
    """Extract direct URLs from cited Google Search results, never search snippets alone."""
    text = str(getattr(response, "output_text", "") or "")
    cited_hosts = _citation_hosts(response)
    if not text or not cited_hosts:
        return []

    found: list[tuple[str, str]] = []
    for title, raw_url in _MARKDOWN_LINK_RE.findall(text):
        url = _canonical_url(raw_url)
        if not url:
            continue
        host = urlparse(url).hostname or ""
        if any(host == cited or host.endswith("." + cited) for cited in cited_hosts):
            found.append((title.strip(), url))

    if not found:
        for raw_url in _PLAIN_URL_RE.findall(text):
            url = _canonical_url(raw_url)
            if not url:
                continue
            host = urlparse(url).hostname or ""
            if any(host == cited or host.endswith("." + cited) for cited in cited_hosts):
                found.append((host, url))

    if not found:
        for raw_domain in _DOMAIN_RE.findall(text):
            url = _canonical_url(raw_domain)
            if not url:
                continue
            host = urlparse(url).hostname or ""
            if any(host == cited or host.endswith("." + cited) for cited in cited_hosts):
                found.append((host, url))

    candidates = []
    seen_urls = set()
    for title, url in found:
        if url in seen_urls:
            continue
        seen_urls.add(url)
        candidates.append({
            "title": title or (urlparse(url).hostname or "公式サイト候補"),
            "url": url,
            "domain": urlparse(url).hostname or "",
        })
        if len(candidates) >= max(1, min(limit, 5)):
            break
    return candidates


def find_official_site_candidates(client, company_name: str, company_address: str = ""):
    """Search the web for candidate URLs; caller must ask the user to confirm one."""
    company_name = company_name.strip()
    company_address = company_address.strip()
    if not company_name:
        return []

    address_text = f"\n所在地の照合条件: {company_address}" if company_address else ""
    response = client.interactions.create(
        model="gemini-3.5-flash-lite",
        input=(
            "Google Searchを使い、入力された日本企業の公式サイトを探してください。"
            "企業名・所在地と一致する会社の公式ドメイン内にある会社概要ページを優先してください。"
            "検索結果に実在するリンクだけを使い、URLを推測・生成しないでください。"
            "最大5件の候補を、検索結果へのMarkdownリンク付きで簡潔に示してください。"
            "公式サイトと確認できない候補は含めず、見つからなければ見つからないと答えてください。\n"
            f"企業名: {company_name}{address_text}"
        ),
        tools=[{"type": "google_search"}],
    )
    return extract_official_site_candidates(response)
