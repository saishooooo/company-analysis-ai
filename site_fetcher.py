"""Fetch public company pages and a small number of relevant same-site pages."""

import re
import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup


MAX_PAGES = 10
MAX_TOTAL_CHARS = 20_000
MAX_RESPONSE_BYTES = 2_000_000
MAX_REDIRECTS = 5
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
MIN_USEFUL_PAGE_CHARS = 120
MIN_USEFUL_TOTAL_CHARS = 250
MIN_PREFERRED_CONTENT_CHARS = 250


class UnsafeTargetError(requests.RequestException):
    """Raised when a URL does not resolve exclusively to public web addresses."""


class ResponseTooLargeError(requests.RequestException):
    """Raised when a page response exceeds the configured download limit."""


def _validate_public_http_url(url):
    """Reject non-web URLs, unusual ports, and private or reserved IP targets."""
    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise UnsafeTargetError("Invalid URL authority") from error

    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise UnsafeTargetError("Only public HTTP(S) URLs without credentials are allowed")

    expected_port = 443 if parsed.scheme == "https" else 80
    if port not in (None, expected_port):
        raise UnsafeTargetError("Only standard HTTP(S) ports are allowed")

    normalized_host = hostname.rstrip(".").lower()
    if (
        normalized_host == "localhost"
        or normalized_host.endswith((".localhost", ".local", ".internal"))
    ):
        raise UnsafeTargetError("Local and internal hostnames are not allowed")

    try:
        literal_ip = ipaddress.ip_address(normalized_host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if isinstance(literal_ip, ipaddress.IPv6Address) and literal_ip.ipv4_mapped:
            literal_ip = literal_ip.ipv4_mapped
        if not literal_ip.is_global:
            raise UnsafeTargetError("Non-public IP addresses are not allowed")
        return

    try:
        addresses = socket.getaddrinfo(
            normalized_host,
            port or expected_port,
            type=socket.SOCK_STREAM,
        )
    except OSError as error:
        raise UnsafeTargetError("The host could not be resolved as a public address") from error

    resolved_ips = set()
    for address in addresses:
        try:
            resolved_ip = ipaddress.ip_address(address[4][0])
        except (ValueError, IndexError, TypeError) as error:
            raise UnsafeTargetError("The host resolved to an invalid address") from error
        if isinstance(resolved_ip, ipaddress.IPv6Address) and resolved_ip.ipv4_mapped:
            resolved_ip = resolved_ip.ipv4_mapped
        resolved_ips.add(resolved_ip)

    if not resolved_ips or any(not address.is_global for address in resolved_ips):
        raise UnsafeTargetError("The host must resolve only to public IP addresses")


def _fetch_bounded_response(target_url, timeout):
    """Fetch a public URL, validating every redirect and bounding downloaded bytes."""
    current_url = target_url
    for redirect_count in range(MAX_REDIRECTS + 1):
        _validate_public_http_url(current_url)
        response = requests.get(
            current_url,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0"},
            allow_redirects=False,
            stream=True,
        )

        if response.status_code in REDIRECT_STATUSES:
            location = response.headers.get("location")
            response.close()
            if not location:
                raise requests.TooManyRedirects("Redirect response did not include a target")
            if redirect_count >= MAX_REDIRECTS:
                raise requests.TooManyRedirects("Too many redirects")
            current_url = urljoin(current_url, location)
            continue

        try:
            response.raise_for_status()
            final_url = response.url or current_url
            _validate_public_http_url(final_url)
            response_headers = dict(response.headers)
            content_type = response_headers.get("content-type", "").lower()
            if content_type and "html" not in content_type:
                return b"", final_url, response_headers

            content_length = response_headers.get("content-length")
            try:
                declared_length = int(content_length) if content_length else None
            except (TypeError, ValueError):
                declared_length = None
            if declared_length is not None and declared_length > MAX_RESPONSE_BYTES:
                raise ResponseTooLargeError("Page response exceeded the download limit")

            chunks = []
            downloaded_bytes = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                downloaded_bytes += len(chunk)
                if downloaded_bytes > MAX_RESPONSE_BYTES:
                    raise ResponseTooLargeError("Page response exceeded the download limit")
                chunks.append(chunk)
            return b"".join(chunks), final_url, response_headers
        finally:
            response.close()

    raise requests.TooManyRedirects("Too many redirects")

COMPANY_LABEL_KEYWORDS = (
    "会社概要", "会社情報", "企業情報", "会社案内", "企業概要",
    "運営会社", "私たちについて", "会社紹介", "company profile",
)
COMPANY_PATH_KEYWORDS = {"company", "corporate", "corp", "about", "profile", "outline"}
SERVICE_LABEL_KEYWORDS = (
    "事業内容", "事業紹介", "事業案内", "事業領域", "サービス", "サービス一覧",
    "製品", "製品一覧", "プロダクト", "商品", "ソリューション", "機能", "機能一覧", "プラン",
    "services", "products", "solutions", "our business",
    "stream x", "streamx", "zoom phone", "不動産アライアンス",
)
RESULT_LABEL_KEYWORDS = (
    "導入事例", "導入実績", "活用事例", "導入企業", "導入先", "を導入", "が導入",
    "導入した", "導入を決定", "お客様の声",
    "事例一覧", "導入現場", "case study", "case studies", "customer story",
    "customer stories", "success story", "success stories", "customer case",
    "adopted", "implementation case", "customer success",
)
RESULT_EXCLUDED_LABEL_KEYWORDS = (
    "開催", "出展", "登壇", "セミナー", "ウェビナー", "カンファレンス", "イベント",
    "event", "seminar", "webinar", "conference",
)
NEWS_INDEX_PATHS = {
    "news", "press", "newsroom", "pressroom", "topics", "updates",
    "announcement", "announcements",
}
SERVICE_PATH_KEYWORDS = {
    "service", "services", "business", "product", "products", "solution",
    "solutions", "feature", "features", "project", "projects", "division",
    "divisions", "industry", "industries", "rakurakucloud", "sidestorage",
}
EXCLUDED_PATH_SEGMENTS = {
    "term", "terms", "privacy", "policy", "legal", "disclaimer", "recruit",
    "career", "careers", "job", "jobs", "contact", "inquiry", "sitemap",
    "action-plan", "news", "press", "blog", "blogs", "event", "events",
    "seminar", "webinar", "media", "case", "cases", "case-study",
    "case-studies", "stories", "ir", "safety", "product-releases",
    "press-release", "press-releases",
    "timeline", "history", "leadership", "pressroom",
    "whitepaper", "white-paper", "download", "downloads", "resource",
    "resources", "library", "ebook", "ebooks", "article", "articles",
    "integratedreport", "annualreport", "annual-report",
}
CHALLENGE_PHRASES = (
    "just a moment...", "checking your browser", "verify you are human",
    "enable javascript and cookies to continue", "attention required! | cloudflare",
)
NEWS_BLOCK_RE = re.compile(
    r"^(?:(?:20\d{2}[./-]\d{1,2}[./-]\d{1,2}|20\d{2}年\d{1,2}月\d{1,2}日?)"
    r"\s*(?:news|press|プレスリリース|ニュース|お知らせ)|"
    r"(?:news|press release|プレスリリース|ニュース|お知らせ).{0,80}"
    r"(?:20\d{2}[./-]\d{1,2}|20\d{2}年\d{1,2}月))",
    re.IGNORECASE,
)
DATE_RE = re.compile(r"20\d{2}[./-]\d{1,2}[./-]\d{1,2}|20\d{2}年\d{1,2}月\d{1,2}日?")
NEWS_LABEL_RE = re.compile(r"(?:news|press release|プレスリリース|ニュース|お知らせ)", re.I)
NEWS_HEADING_RE = re.compile(r"^(?:(?:latest )?news(?: & (?:updates|media))?|press room|最新情報|新着情報|ニュース|ニュースリリース|お知らせ|プレスリリース)(?:一覧)?$", re.I)
NEWS_SECTION_RE = re.compile(
    r"(?:^|[-_ ])(?:news|press|event|seminar|timeline|history|milestone|"
    r"slidetext|slidecontent)(?:$|[-_ ])",
    re.I,
)
CURRENT_NEWS_SECTION_RE = re.compile(
    r"(?:^|[-_ ])(?:news|press|announcement|announcements|updates?|お知らせ|ニュース)(?:$|[-_ ])",
    re.I,
)
BUSINESS_UPDATE_RE = re.compile(
    r"新規事業|事業開始|事業を開始|事業を展開|事業参入|提携|開始しました|"
    r"提供開始|販売開始|サービス開始|事業譲渡|吸収分割|事業統合|"
    r"出資|資本提携|株式取得|買収|子会社化|突破|組織体制強化|新拠点|パートナー募集|"
    r"new business|launch(?:ed|es)?|introduc(?:e|ed|es|tion)|"
    r"start(?:ed|s)?|expan(?:d|ded|sion)|partnership|enter(?:ed|s)? the market",
    re.I,
)
NEWS_EVENT_RE = re.compile(
    r"セミナー|ウェビナー|カンファレンス|展示会|登壇|出展|seminar|webinar|conference|exhibition",
    re.I,
)


def _path_segments(url):
    return [part.lower() for part in urlparse(url).path.split("/") if part]


def _japanese_profile_alternate(url):
    """Map an explicitly localized /global company profile to its /jp page."""
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    profile_tokens = {"outline", "profile", "company", "company-profile", "company-info"}
    if len(parts) < 2 or parts[0].lower() != "global":
        return None
    if not any(part.lower() in profile_tokens for part in parts[1:]):
        return None
    localized_path = "/jp/" + "/".join(parts[1:]) + ("/" if parsed.path.endswith("/") else "")
    return parsed._replace(path=localized_path, query="", fragment="").geturl()


def _is_excluded_path(url):
    return any(
        segment in EXCLUDED_PATH_SEGMENTS
        or any(
            segment.startswith(f"{prefix}-")
            or segment.endswith(f"-{prefix}")
            or f"-{prefix}-" in segment
            for prefix in EXCLUDED_PATH_SEGMENTS
        )
        for segment in _path_segments(url)
    )


def _find_related_links(soup, page_url):
    """Return company, service, and a small number of official case/news links."""
    base_domain = urlparse(page_url).netloc.lower()
    base_path_parts = _path_segments(page_url)
    base_locale = base_path_parts[0] if base_path_parts and base_path_parts[0] != "lp" and (
        base_path_parts[0] == "global"
        or re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", base_path_parts[0])
    ) else None
    company_links = []
    service_links = []
    result_links = []

    for link in soup.select("a[href]"):
        link_url = urldefrag(urljoin(page_url, link["href"]))[0]
        parsed_link = urlparse(link_url)
        link_path_parts = _path_segments(link_url)
        link_locale = link_path_parts[0] if link_path_parts and link_path_parts[0] != "lp" and re.fullmatch(
            r"[a-z]{2}(?:-[a-z]{2})?", link_path_parts[0]
        ) else None
        label_parts = [" ".join(link.stripped_strings)]
        label_parts.extend(
            link.get(attribute, "") for attribute in ("aria-label", "title")
        )
        label = " ".join(label_parts).strip().lower()
        path_parts = set(link_path_parts)
        is_news_index = bool(link_path_parts) and link_path_parts[-1] in NEWS_INDEX_PATHS
        case_path_tokens = {
            "case", "cases", "case-study", "case-studies", "stories", "customers",
            "customer-story", "customer-stories",
        }
        is_case_path = bool(path_parts.intersection(case_path_tokens))
        is_case_index = bool(link_path_parts) and link_path_parts[-1] in {
            "case", "cases", "case-studies", "stories", "customers", "customer-stories",
        }
        is_result_label = any(keyword in label for keyword in RESULT_LABEL_KEYWORDS)
        news_path_tokens = NEWS_INDEX_PATHS | {"press-release", "press-releases"}
        has_news_path = bool(path_parts.intersection(news_path_tokens))
        generic_news_labels = {
            "news", "press", "products", "product", "services", "service",
            "お知らせ", "ニュース", "製品", "製品情報", "サービス",
        }
        is_news_article = (
            has_news_path
            and not is_news_index
            and label.casefold() not in generic_news_labels
            and not any(keyword in label for keyword in RESULT_EXCLUDED_LABEL_KEYWORDS)
            and (is_result_label or len(label) >= 9)
        )
        is_result_article = (is_case_path and not is_case_index) or is_news_article
        is_japanese_language_switch = (
            base_locale == "global"
            and link_locale == "jp"
            and any(
                part.strip().lower() in {"ja", "日本語"}
                for part in label_parts
            )
        )
        if (
            parsed_link.scheme not in ("http", "https")
            or parsed_link.netloc.lower() != base_domain
            or link_url.rstrip("/") == page_url.rstrip("/")
            or (_is_excluded_path(link_url) and not is_news_index and not is_result_article)
            # 言語がURLの先頭に明示されていないページからは、
            # /en/ など別言語版のページへは移動しない。
            or ("group" in path_parts)
            or (link_locale and not base_locale and not is_japanese_language_switch)
            or (
                base_locale and link_locale and link_locale != base_locale
                and not is_japanese_language_switch
            )
        ):
            continue
        english_tokens = set(re.findall(r"[a-z]+", f"{label} {parsed_link.path.lower()}"))

        is_company = (
            is_japanese_language_switch
            or
            any(keyword in label for keyword in COMPANY_LABEL_KEYWORDS)
            or bool(path_parts.intersection(COMPANY_PATH_KEYWORDS))
            or bool(english_tokens.intersection(COMPANY_PATH_KEYWORDS))
        )
        is_service = (
            any(keyword in label for keyword in SERVICE_LABEL_KEYWORDS)
            or bool(path_parts.intersection(SERVICE_PATH_KEYWORDS))
            or bool(english_tokens.intersection(SERVICE_PATH_KEYWORDS))
        )

        if is_company and link_url not in company_links:
            company_links.append(link_url)
        if is_service and link_url not in service_links:
            service_links.append(link_url)
        if (is_news_index or is_result_article) and link_url not in result_links:
            result_links.append((0 if is_result_article else 1, link_url))

    def company_priority(link_url):
        parts = [part.lower() for part in _path_segments(link_url)]
        normalized_parts = [part.split(".", 1)[0] for part in parts]
        if any(part in {"profile", "outline", "gaiyo", "overview", "company-profile", "company-info"}
               for part in normalized_parts):
            rank = 0
        elif any(part in {"company", "corporate"} for part in normalized_parts):
            rank = 1
        else:
            rank = 2
        return rank, len(parts)

    def service_priority(link_url):
        parts = _path_segments(link_url)
        if any(
            part in {"search", "catalog", "finder", "category"}
            or part.endswith(("-search", "-catalog", "-finder"))
            for part in parts
        ):
            rank = 6
        elif any(part in {"project", "projects", "division", "divisions"} for part in parts):
            rank = 0
        elif "software" in parts:
            rank = 1
        elif any(part in {"product", "products"} for part in parts):
            rank = 2
        elif any(part in {"service", "services"} for part in parts):
            rank = 3
        elif any(part in {"business", "solution", "solutions"} for part in parts):
            rank = 4
        else:
            rank = 5
        return rank, len(parts)

    company_links.sort(key=company_priority)
    service_links.sort(key=service_priority)
    result_links.sort(
        key=lambda item: (
            0 if BUSINESS_UPDATE_RE.search(item[1]) else item[0],
            item[1],
        )
    )
    selected = []
    selection_groups = [
        company_links[:1],
        service_links[:1],
        [result_links[0][1]] if result_links else [],
        company_links[1:2],
        service_links[1:3],
        [link_url for _, link_url in result_links[1:3]],
    ]
    for group in selection_groups:
        for candidate in group:
            if candidate not in selected:
                selected.append(candidate)
            if len(selected) >= 5:
                return selected
    return selected


def _extract_recent_business_updates(soup):
    """Keep a few dated business announcements that are otherwise removed as news chrome."""
    updates = []
    seen = set()

    def add_if_business_update(item):
        text = re.sub(r"\s+", " ", " ".join(item.stripped_strings)).strip()
        if (
            not text
            or len(text) > 500
            or not DATE_RE.search(text)
            or not BUSINESS_UPDATE_RE.search(text)
            or NEWS_EVENT_RE.search(text)
            or text in seen
        ):
            return
        seen.add(text)
        updates.append(text)

    for tag in soup.find_all(True):
        id_value = str(tag.get("id", ""))
        class_value = " ".join(tag.get("class", []))
        if not CURRENT_NEWS_SECTION_RE.search(f" {id_value} {class_value} "):
            continue
        if any(
            CURRENT_NEWS_SECTION_RE.search(
                f" {parent.get('id', '')} {' '.join(parent.get('class', []))} "
            )
            for parent in tag.parents
            if getattr(parent, "name", None)
        ):
            continue

        for item in tag.find_all(["article", "li", "p", "h2", "h3", "h4"]):
            add_if_business_update(item)

        # Some corporate sites render their news cards as bare links inside
        # nested divs. Walk only a few ancestors and keep the smallest dated
        # card that contains the announcement, so the news heading/navigation
        # does not swallow the whole section.
        for link in tag.select("a[href]"):
            candidate = link
            for _ in range(5):
                if not candidate or candidate is tag:
                    break
                add_if_business_update(candidate)
                candidate = candidate.parent

    return updates[:4]


def _read_page(target_url, timeout=15, discover_links=False):
    response_content, page_url, response_headers = _fetch_bounded_response(
        target_url,
        timeout,
    )
    content_type = response_headers.get("content-type", "").lower()
    if content_type and "html" not in content_type:
        return "", page_url, "", []

    # BeautifulSoup can detect the document's declared charset from the response bytes.
    soup = BeautifulSoup(response_content, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    candidate_links = _find_related_links(soup, page_url) if discover_links else []
    recent_business_updates = _extract_recent_business_updates(soup)

    # News and event cards tend to dominate home-page text without describing
    # the company's business. They are not needed for the current report.
    for tag in list(soup.find_all(True)):
        if tag.name in {"body", "main"} or not tag.parent:
            continue
        id_value = str(tag.get("id", ""))
        class_value = " ".join(tag.get("class", []))
        if NEWS_SECTION_RE.search(f" {id_value} {class_value} "):
            tag.decompose()

    for tag in soup.select("script, style, noscript, header, footer, nav, aside"):
        tag.decompose()

    preferred_content = soup.find("main") or soup.find("article")
    body_content = soup.body or soup
    preferred_text_length = (
        len(" ".join(preferred_content.stripped_strings))
        if preferred_content
        else 0
    )
    # 一部サイトは <main> が空のJavaScript枠だけで、本文は body の別要素にある。
    # 優先領域が短い場合は、ナビゲーション等を除いた body から再取得する。
    main_content = (
        preferred_content
        if preferred_content and preferred_text_length >= MIN_PREFERRED_CONTENT_CHARS
        else body_content
    )
    block_tags = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "dt", "dd", "tr")
    content_blocks = []
    seen_blocks = set()
    inside_news_section = False

    for tag in main_content.find_all(block_tags):
        if tag.find_parent(block_tags):
            continue
        block_text = " ".join(tag.stripped_strings).strip()
        if tag.name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            inside_news_section = bool(NEWS_HEADING_RE.fullmatch(block_text))
            if inside_news_section:
                continue
        if inside_news_section:
            continue
        if NEWS_BLOCK_RE.match(block_text):
            continue
        if len(block_text) < 500 and DATE_RE.search(block_text) and NEWS_LABEL_RE.search(block_text):
            continue
        if block_text and block_text not in seen_blocks:
            content_blocks.append(block_text)
            seen_blocks.add(block_text)

    page_text = (
        "\n".join(content_blocks)
        if content_blocks
        else "\n".join(main_content.stripped_strings)
    ).strip()
    if recent_business_updates:
        page_text = "\n".join(
            part
            for part in (
                page_text,
                "公開ページ上の事業関連のお知らせ:\n"
                + "\n".join(recent_business_updates),
            )
            if part
        )
    is_business_portfolio_index = False
    if len(page_text) < MIN_USEFUL_PAGE_CHARS:
        # Hub pages may contain only links to their business areas in the HTML.
        # Keep those visible names as source text so an index page is not lost.
        link_labels = []
        business_unit_labels = []
        ignored_labels = {
            "ホーム", "会社情報", "会社概要", "事業紹介", "関連リンク",
            "プロジェクトストーリー", "一時停止", "再生", "more", "read more",
        }
        for link in main_content.select("a[href]"):
            label = re.sub(r"\s+", " ", " ".join(link.stripped_strings)).strip()
            link_path = urlparse(urljoin(page_url, link["href"])).path.lower()
            if (
                not label
                or label.casefold() in ignored_labels
                or len(label) > 120
            ):
                continue
            if label not in link_labels:
                link_labels.append(label)
            if "/business/" in link_path and label.endswith("本部"):
                business_unit_labels.append(label)
        is_business_portfolio_index = len(set(business_unit_labels)) >= 3
        if len(link_labels) >= 2 and (
            len("\n".join([title, *link_labels])) >= MIN_USEFUL_PAGE_CHARS
            or is_business_portfolio_index
        ):
            page_text = "\n".join([title, *link_labels]).strip()
    normalized_title = title.casefold()
    normalized_text = page_text.casefold()
    if any(phrase in normalized_title or phrase in normalized_text[:1000]
           for phrase in CHALLENGE_PHRASES):
        page_text = ""
    elif len(page_text) < MIN_USEFUL_PAGE_CHARS and not is_business_portfolio_index:
        # A JS shell, consent screen, or very sparse page is not evidence for analysis.
        page_text = ""

    return page_text, page_url, title, candidate_links


def fetch_public_page(url, timeout=15):
    """Fetch one public HTML page and return its usable text, final URL, and title."""
    page_text, page_url, title, _ = _read_page(
        url,
        timeout=timeout,
        discover_links=False,
    )
    return page_text, page_url, title


def fetch_company_pages(url):
    """Return numbered page text and URLs for the input page plus related pages."""
    first_text, first_url, first_title, candidate_links = _read_page(
        url, timeout=(3, 6), discover_links=True
    )
    pages = []
    fetched_urls = {first_url}
    if first_text:
        pages.append((first_text, first_url, first_title))

    parsed_first_url = urlparse(first_url)
    is_homepage = not parsed_first_url.path.strip("/")
    input_path_parts = set(_path_segments(first_url))
    service_page_tokens = {
        "business", "service", "services", "product", "products", "solution", "solutions",
        "project", "projects", "division", "divisions", "industry", "industries",
    }
    company_page_tokens = {"company", "corp", "profile", "outline", "about", "corporate"}
    has_company_path = bool(input_path_parts.intersection(company_page_tokens)) or any(
        part.startswith(("about-", "company-", "profile-", "outline-"))
        for part in input_path_parts
    )
    is_company_page = has_company_path and not bool(
        input_path_parts.intersection(service_page_tokens)
    )

    homepage_fallback = None
    homepage_url = f"{parsed_first_url.scheme}://{parsed_first_url.netloc}/"
    if not is_homepage:
        try:
            homepage_fallback = _read_page(
                homepage_url, timeout=(2, 4), discover_links=True
            )
            homepage_text, homepage_final_url, homepage_title, homepage_links = homepage_fallback
            fetched_urls.add(homepage_final_url)
            if homepage_text and homepage_final_url.rstrip("/") != first_url.rstrip("/"):
                candidate_links = list(dict.fromkeys(candidate_links + homepage_links))
        except requests.RequestException:
            homepage_fallback = None

    # If an English official profile links into a /global/ section, also
    # inspect the matching /jp/ company profile when the path is explicit.
    # This supplies local legal names and executive names on bilingual sites.
    localized_profile_links = [
        alternate
        for link in candidate_links
        if (alternate := _japanese_profile_alternate(link))
    ]
    candidates = list(dict.fromkeys(localized_profile_links + candidate_links))
    futures_to_url = []
    child_link_groups = []
    with ThreadPoolExecutor(max_workers=3) as executor:
        for link_url in candidates:
            if link_url in fetched_urls:
                continue
            if len(futures_to_url) + len(pages) >= MAX_PAGES - (1 if homepage_fallback else 0):
                break
            futures_to_url.append((
                link_url,
                executor.submit(_read_page, link_url, (3, 6), True),
            ))

        for link_url, future in futures_to_url:
            fetched_urls.add(link_url)
            try:
                page_text, page_url, title, related_links = future.result()
                fetched_urls.add(page_url)
                if page_text and page_url not in {item[1] for item in pages}:
                    pages.append((page_text, page_url, title))
                if related_links:
                    child_link_groups.append((page_url, related_links))
            except requests.RequestException:
                continue

    # 会社概要や事業紹介からさらに製品詳細へつながるサイトに備え、
    # もう一段だけ同一サイト内の関連ページを調べる。巡回数は全体上限内にする。
    child_candidates = []
    for parent_url, related_links in reversed(child_link_groups):
        parent_parts = _path_segments(parent_url)
        is_company_hub = bool(parent_parts) and parent_parts[-1].lower() in {
            "company", "corporate", "about",
        }
        for child_url in related_links:
            child_parts = set(_path_segments(child_url))
            is_result_url = bool(child_parts.intersection({
                "case", "cases", "case-study", "case-studies", "stories", "news", "press",
            })) and len(child_parts) > 1
            child_normalized_parts = {part.split(".", 1)[0].lower() for part in child_parts}
            is_company_profile_url = any(
                part in {"profile", "outline", "company-profile", "company-info"}
                for part in child_normalized_parts
            )
            if not (
                child_parts.intersection(SERVICE_PATH_KEYWORDS | {"software"})
                or is_result_url
                or (is_company_hub and is_company_profile_url)
            ):
                continue
            if "group" in child_parts:
                continue
            if child_url not in fetched_urls and child_url not in child_candidates:
                child_candidates.append(child_url)

    reserved_homepage_slots = 1 if homepage_fallback else 0
    child_limit = max(0, MAX_PAGES - len(pages) - reserved_homepage_slots)
    if child_candidates and child_limit:
        child_results = []
        with ThreadPoolExecutor(max_workers=3) as executor:
            child_futures = [
                (child_url, executor.submit(_read_page, child_url, (2, 4)))
                for child_url in child_candidates[:child_limit]
            ]
            for child_url, future in child_futures:
                fetched_urls.add(child_url)
                try:
                    page_text, page_url, title, _ = future.result()
                    fetched_urls.add(page_url)
                    if page_text and page_url not in {item[1] for item in pages}:
                        child_results.append((page_text, page_url, title))
                except requests.RequestException:
                    continue
        pages.extend(child_results)

    if (
        homepage_fallback
        and len(pages) < MAX_PAGES
        and homepage_fallback[0]
        and homepage_fallback[1] not in {item[1] for item in pages}
    ):
        pages.append((homepage_fallback[0], homepage_fallback[1], homepage_fallback[2]))

    if not pages:
        return "", first_url

    source_urls = []
    page_sections = []
    page_limits = {1: 4800, 2: 4000, 3: 3400, 4: 3000, 5: 2600, 6: 2200}
    for source_index, (page_text, page_url, title) in enumerate(pages, start=1):
        source_urls.append(page_url)
        page_limit = page_limits.get(source_index, 3000)
        page_name = f" / ページ名: {title}" if title else ""
        page_sections.append(
            f"【出典番号: 出典{source_index} / URL: {page_url}{page_name}】\n"
            f"{page_text[:page_limit]}"
        )

    combined_text = "\n\n".join(page_sections)[:MAX_TOTAL_CHARS]
    useful_text = sum(len(text) for text, _, _ in pages)
    if useful_text < MIN_USEFUL_TOTAL_CHARS:
        return "", "\n".join(source_urls)
    return combined_text, "\n".join(source_urls)
