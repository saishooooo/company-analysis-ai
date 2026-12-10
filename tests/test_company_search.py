from types import SimpleNamespace

from company_search import extract_official_site_candidates


def _grounded_response(text, title="limehair.jp", url="https://vertexaisearch.cloud.google.com/grounding-api-redirect/example"):
    annotation = SimpleNamespace(type="url_citation", title=title, url=url)
    block = SimpleNamespace(annotations=[annotation])
    step = SimpleNamespace(content=[block])
    return SimpleNamespace(output_text=text, steps=[step])


def test_extract_official_site_candidates_keeps_direct_urls_matching_grounded_source():
    response = _grounded_response(
        "公式サイト: [会社概要](https://limehair.jp/corp/?tracking=1#top) "
        "[別会社](https://other.example.jp/company)"
    )

    assert extract_official_site_candidates(response) == [
        {
            "title": "会社概要",
            "url": "https://limehair.jp/corp/",
            "domain": "limehair.jp",
        }
    ]


def test_official_site_search_needs_a_grounding_citation():
    response = SimpleNamespace(
        output_text="[公式サイト](https://limehair.jp/corp/)",
        steps=[],
    )

    assert extract_official_site_candidates(response) == []


def test_official_site_search_rejects_non_web_and_google_redirect_links():
    response = _grounded_response(
        "[検索結果](https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc) "
        "[ローカル](http://127.0.0.1/admin)",
        title="vertexaisearch.cloud.google.com",
    )

    assert extract_official_site_candidates(response) == []


def test_official_site_search_rejects_an_official_domain_image_link():
    response = _grounded_response(
        "[会社概要](https://www.chuo-build.co.jp/Portals/0/images/company/img_pagetitle.jpg)"
    )

    assert extract_official_site_candidates(response) == []
