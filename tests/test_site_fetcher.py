import socket
from unittest.mock import Mock

import pytest

from bs4 import BeautifulSoup

from site_fetcher import (
    ResponseTooLargeError,
    UnsafeTargetError,
    _find_related_links,
    _japanese_profile_alternate,
    _read_page,
    _validate_public_http_url,
    fetch_company_pages,
)


def test_english_global_company_profile_has_japanese_profile_alternate():
    assert _japanese_profile_alternate(
        "https://www.hennge.com/global/outline/"
    ) == "https://www.hennge.com/jp/outline/"
    assert _japanese_profile_alternate(
        "https://example.com/global/service/one/"
    ) is None


@pytest.fixture(autouse=True)
def resolve_test_domains_to_public_ip(monkeypatch):
    monkeypatch.setattr(
        "site_fetcher.socket.getaddrinfo",
        lambda host, port, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", port))
        ],
    )


def _html_response(html, url):
    content = html.encode("utf-8")
    response = Mock(
        status_code=200,
        content=content,
        url=url,
        headers={"content-type": "text/html; charset=utf-8", "content-length": str(len(content))},
    )
    response.iter_content.return_value = [content]
    response.raise_for_status.return_value = None
    return response


def test_english_link_labels_choose_company_and_services_not_news_or_blogs():
    html = """
    <html><body>
      <a href="/en/about/profile/">Company Profile</a>
      <a href="/en/about/business/">Our Business</a>
      <a href="/en/blog/post_20260807_0001/">Product announcement</a>
      <a href="/en/news/product-launch/">Products</a>
      <a href="/en/company/corporate-timeline/">Company history</a>
      <a href="/en/service/one/white-paper/">Download white paper</a>
      <a href="/en/service/one/">Services</a>
    </body></html>
    """
    soup = BeautifulSoup(html, "html.parser")

    selected = _find_related_links(soup, "https://example.com/en/about/")

    assert selected == [
        "https://example.com/en/about/profile/",
        "https://example.com/en/service/one/",
        "https://example.com/en/about/business/",
    ]


def test_named_stream_x_product_link_is_selected_as_a_service_page():
    soup = BeautifulSoup(
        '<a href="/lp/c">STREAM X</a>'
        '<a href="/lp/expo">STREAM X 展示会</a>',
        "html.parser",
    )
    selected = _find_related_links(soup, "https://stream-data.example/")
    assert selected[0] == "https://stream-data.example/lp/c"


def test_unprefixed_site_does_not_hop_to_a_different_language_version():
    soup = BeautifulSoup(
        """<a href="/company/">会社概要</a>
        <a href="/service/">サービス</a>
        <a href="/en/service/">Services</a>""",
        "html.parser",
    )

    selected = _find_related_links(soup, "https://example.jp/")

    assert "https://example.jp/en/service/" not in selected
    assert "https://example.jp/service/" in selected


def test_global_site_can_follow_explicit_japanese_language_switch():
    soup = BeautifulSoup(
        '<a href="/jp/" aria-label="JA">JA</a>'
        '<a href="/global/service/one/">Service</a>',
        "html.parser",
    )

    selected = _find_related_links(soup, "https://example.com/global/about/")

    assert "https://example.com/jp/" in selected
    assert "https://example.com/global/service/one/" in selected


def test_overview_pages_win_over_group_pages_but_software_detail_is_selected():
    smarthr = BeautifulSoup(
        """<a href="/company/">Company</a>
        <a href="/service/">Services</a>
        <a href="/service/group/">Group Company Services</a>""",
        "html.parser",
    )
    cybozu = BeautifulSoup(
        """<a href="/company/">Company</a>
        <a href="/business/">Business</a>
        <a href="/business/software/">Software Business</a>""",
        "html.parser",
    )

    assert _find_related_links(smarthr, "https://smarthr.example/") == [
        "https://smarthr.example/company/",
        "https://smarthr.example/service/",
    ]
    assert _find_related_links(cybozu, "https://cybozu.example/") == [
        "https://cybozu.example/company/",
        "https://cybozu.example/business/software/",
        "https://cybozu.example/business/",
    ]


def test_related_links_include_news_index_for_later_case_discovery():
    soup = BeautifulSoup(
        """<a href="/company/">Company</a>
        <a href="/business/">Business</a>
        <a href="/news">お知らせ</a>
        <a href="/news/pr_123">Unrelated feature announcement</a>""",
        "html.parser",
    )

    assert _find_related_links(soup, "https://example.com/") == [
        "https://example.com/company/",
        "https://example.com/business/",
        "https://example.com/news/pr_123",
        "https://example.com/news",
    ]


def test_news_page_selects_customer_adoption_article():
    soup = BeautifulSoup(
        """<a href="/news/pr_customer">株式会社Example工場がExample製品を導入</a>
        <a href="/news/pr_feature">新機能を提供開始</a>""",
        "html.parser",
    )

    assert _find_related_links(soup, "https://example.com/news/") == [
        "https://example.com/news/pr_customer",
    ]


def test_news_page_skips_case_conference_and_keeps_customer_adoption():
    soup = BeautifulSoup(
        """<a href="/news/pr_case_event">導入事例を紹介するカンファレンスを開催</a>
        <a href="/news/pr_feature">生成AI導入を支援する新機能を提供開始</a>
        <a href="/news/pr_customer">Example Factory adopted ExampleFlow</a>""",
        "html.parser",
    )

    assert _find_related_links(soup, "https://example.com/news/") == [
        "https://example.com/news/pr_feature",
        "https://example.com/news/pr_customer",
    ]


def test_read_page_extracts_body_text_and_ignores_navigation(monkeypatch):
    html = """
    <html><head><title>Example Service</title></head><body>
      <nav>Services About</nav>
      <main><h1>Example Service</h1>
        <section class="news-list"><h2>News</h2>
          <p>2026.11.20 Press release A security incident was announced.</p>
        </section>
        <h2>News</h2>
        <p>Press release 2026.11.20 another security incident was announced.</p>
        <h2>Our Business</h2>
        <p>This service helps organizations manage information and work tasks.</p>
        <p>It provides a searchable workspace and administrative controls.</p>
        <p>Customers can access the service through a web browser.</p>
      </main>
      <footer>Privacy policy</footer>
    </body></html>
    """
    response = _html_response(html, "https://example.com/service/")
    monkeypatch.setattr("site_fetcher.requests.get", lambda *args, **kwargs: response)

    text, final_url, title, _ = _read_page(
        "https://example.com/service/", discover_links=True
    )

    assert final_url == "https://example.com/service/"
    assert title == "Example Service"
    assert "This service helps organizations" in text
    assert "Privacy policy" not in text
    assert "Services About" not in text
    assert "security incident" not in text


def test_read_page_uses_body_when_main_is_only_a_short_javascript_shell(monkeypatch):
    html = """<html><head><title>仮設機材の総合メーカー</title></head><body>
      <nav>ホーム 会社概要 事業案内 製品情報</nav>
      <main><div id="app">JavaScriptを有効にしてください。</div></main>
      <div class="page-content"><h1>事業内容</h1>
        <p>建設用の足場をはじめとした仮設機材の製造開発・販売・賃貸を行っています。建設現場で使われる安全性と品質を重視した機材を提供しています。</p>
        <p>住宅用鉄骨部材の受託加工も行っています。住宅メーカー向けに必要な部材を加工し、建物づくりを支援しています。</p>
      </div>
    </body></html>"""
    monkeypatch.setattr(
        "site_fetcher.requests.get",
        lambda *args, **kwargs: _html_response(html, "https://example.com/"),
    )

    text, _, _, _ = _read_page("https://example.com/")

    assert "仮設機材の製造開発・販売・賃貸" in text
    assert "住宅用鉄骨部材の受託加工" in text
    assert "JavaScriptを有効" not in text
    assert "会社概要" not in text


def test_read_page_preserves_dated_business_updates_but_ignores_events(monkeypatch):
    html = """<html><body><main>
      <h1>株式会社Example</h1>
      <p>法人向けに業務データの整備と活用を支援しています。企業のデータ収集や情報管理に関するサービスを提供し、データを利用した事業活動を支援しています。</p>
      <section class="news-list"><h2>News</h2><ul>
        <li>2026.03.27 不動産アライアンス事業の提携パートナー募集を開始しました</li>
        <li>2026.03.05 データ活用のオンラインセミナーを開催します</li>
      </ul></section>
    </main></body></html>"""
    monkeypatch.setattr(
        "site_fetcher.requests.get",
        lambda *args, **kwargs: _html_response(html, "https://example.com/"),
    )

    text, _, _, _ = _read_page("https://example.com/")

    assert "2026.03.27 不動産アライアンス事業の提携パートナー募集を開始しました" in text
    assert "オンラインセミナー" not in text


def test_read_page_preserves_dated_updates_from_nested_news_anchor_cards(monkeypatch):
    html = """<html><body><main>
      <h1>株式会社ストリーム</h1>
      <p>企業の営業活動に必要なデータを提供し、法人向けの営業支援サービスを運営しています。</p>
      <p>公開情報をもとに企業の事業内容を調べるための確認用ページです。複数のサービスと事業領域について、企業の担当者や利用者に向けた情報を公式サイトで案内しています。</p>
      <section class="news related-contents"><h2>NEWS</h2>
        <div class="news-card"><a href="/news/press/">
          <span>2026.04.18 PRESS</span>
          <span>ST電話帳システム、累計データ取得件数7億件を突破しました</span>
        </a></div>
        <div class="news-card"><a href="/news/seminar/">
          <span>2026.03.05 PRESS</span>
          <span>データ活用のオンラインセミナーを開催します</span>
        </a></div>
      </section>
    </main></body></html>"""
    monkeypatch.setattr(
        "site_fetcher.requests.get",
        lambda *args, **kwargs: _html_response(html, "https://example.com/"),
    )

    text, _, _, _ = _read_page("https://example.com/")

    assert "2026.04.18 PRESS ST電話帳システム、累計データ取得件数7億件を突破しました" in text
    assert "2026.03.05 PRESS" not in text


def test_company_and_service_priority_prefers_overview_and_business_units():
    soup = BeautifulSoup(
        """<a href="/company/message/">Company message</a>
        <a href="/company/gaiyo/">会社概要</a>
        <a href="/project/product-search/">製品検索</a>
        <a href="/project/tekkotsu/">住宅鉄骨事業</a>
        <a href="/project/kasetsu/">仮設機材事業</a>
        <a href="/topics/">お知らせ</a>""",
        "html.parser",
    )

    selected = _find_related_links(soup, "https://example.com/")

    assert selected[0] == "https://example.com/company/gaiyo/"
    assert selected[1] in {
        "https://example.com/project/kasetsu/",
        "https://example.com/project/tekkotsu/",
    }
    assert "https://example.com/project/tekkotsu/" in selected
    assert "https://example.com/project/kasetsu/" in selected
    assert "https://example.com/topics/" in selected
    assert "https://example.com/project/product-search/" not in selected


def test_read_page_keeps_business_unit_index_with_link_only_content(monkeypatch):
    html = """<html><head><title>事業紹介</title></head><body><main>
      <h1>事業紹介</h1>
      <a href="/company/business/metal.html">メタル＋(Plus)本部</a>
      <a href="/company/business/circular-economy.html">サーキュラーエコノミー本部</a>
      <a href="/company/business/mobility.html">モビリティ本部</a>
      <a href="/company/business/lifestyle.html">ライフスタイル本部</a>
    </main></body></html>"""
    monkeypatch.setattr(
        "site_fetcher.requests.get",
        lambda *args, **kwargs: _html_response(html, "https://example.com/company/business/"),
    )

    text, _, _, _ = _read_page(
        "https://example.com/company/business/", discover_links=True
    )

    assert "メタル＋(Plus)本部" in text
    assert "サーキュラーエコノミー本部" in text
    assert "モビリティ本部" in text
    assert "ライフスタイル本部" in text


def test_read_page_extracts_employee_count_table_row(monkeypatch):
    html = """<html><body><main><h1>会社概要</h1>
      <p>会社の基本情報や事業内容を掲載しています。企業活動に関する情報を確認できます。企業の概要、事業の内容、従業員数などの基本情報を確認するための会社概要ページです。</p><table>
      <tr><th>従業員数</th><td>（2026年3月末時点） 単体 3,260名 連結 74,927名</td></tr>
    </table></main></body></html>"""
    monkeypatch.setattr(
        "site_fetcher.requests.get",
        lambda *args, **kwargs: _html_response(html, "https://example.com/company/profile.html"),
    )

    text, _, _, _ = _read_page("https://example.com/company/profile.html")

    assert "従業員数" in text
    assert "単体 3,260名" in text
    assert "連結 74,927名" in text


def test_read_page_ignores_newsroom_company_history_slider(monkeypatch):
    html = """
    <html><head><title>About Example</title></head><body>
      <main>
        <h1>About us</h1>
        <p>Hosts offer stays and experiences through the marketplace. Guests can discover places to stay, local activities, and services while connecting with communities around the world.</p>
        <div class="T6HjnW_slideText">
          <div class="T6HjnW_slideContent">
            <p>Company timeline: Airbnb launches Payments, our bespoke payments platform.</p>
          </div>
        </div>
      </main>
    </body></html>
    """
    response = _html_response(html, "https://news.example.com/about-us/")
    monkeypatch.setattr("site_fetcher.requests.get", lambda *args, **kwargs: response)

    text, _, _, _ = _read_page("https://news.example.com/about-us/")

    assert "Hosts offer stays and experiences" in text
    assert "launches Payments" not in text


def test_fetch_company_pages_follows_one_more_link_to_product_details(monkeypatch):
    pages = {
        "https://example.com/": """<html><body><main>
          <h1>Example Inc.</h1><p>Official company homepage with business information and products. This page describes what the organization does and provides details for customers and partners.</p>
          <a href="/company/">Company profile</a><a href="/business/">Business</a>
        </main></body></html>""",
        "https://example.com/company/": """<html><body><main>
          <h1>Company profile</h1><p>Example Inc. is a software company serving business customers. It develops and operates online products for teams and organizations in multiple industries.</p>
        </main></body></html>""",
        "https://example.com/business/": """<html><body><main>
          <h1>Business</h1><p>Our software business develops tools for organizations. These products help teams coordinate their work, manage information, and improve business operations.</p>
          <a href="/business/software/">Software business</a>
        </main></body></html>""",
        "https://example.com/business/software/": """<html><body><main>
          <h1>Products</h1><p>ExampleFlow is a workflow product that helps teams automate approvals and manage records. The online service includes configurable workflows, shared task views, and administrative controls for organizations.</p>
        </main></body></html>""",
    }

    def fake_get(url, **kwargs):
        return _html_response(pages[url], url)

    monkeypatch.setattr("site_fetcher.requests.get", fake_get)

    text, urls = fetch_company_pages("https://example.com/")

    assert "https://example.com/business/software/" in urls.splitlines()
    assert "ExampleFlow" in text
    assert len(urls.splitlines()) <= 4


def test_fetch_company_pages_discovers_customer_case_from_news_index(monkeypatch):
    pages = {
        "https://example.com/": """<html><body><main>
          <h1>Example Inc.</h1><p>Example Inc. provides software for businesses and organizations in several industries. This is an official company description with enough content for extraction.</p>
          <a href="/company/">Company</a><a href="/business/">Business</a><a href="/news">お知らせ</a>
        </main></body></html>""",
        "https://example.com/company/": """<html><body><main>
          <h1>Company</h1><p>Example Inc. is a software company with business customers and a product team.</p>
        </main></body></html>""",
        "https://example.com/business/": """<html><body><main>
          <h1>Business</h1><p>Example Inc. develops a workflow service for business operations and customer teams.</p>
        </main></body></html>""",
        "https://example.com/news": """<html><body><main>
          <h1>News</h1><p>Recent company announcements and customer updates are listed here for readers.</p>
          <a href="/news/pr_customer">Example Factory adopted ExampleFlow</a>
        </main></body></html>""",
        "https://example.com/news/pr_customer": """<html><body><main>
          <h1>Example Factory adopted ExampleFlow</h1>
          <p>Example Inc. announces that Example Factory adopted ExampleFlow to digitize daily equipment inspections at its production site.</p>
          <p>The customer records results on tablets and reviews alerts in real time with its plant managers.</p>
        </main></body></html>""",
    }

    def fake_get(url, **kwargs):
        return _html_response(pages[url], url)

    monkeypatch.setattr("site_fetcher.requests.get", fake_get)

    text, urls = fetch_company_pages("https://example.com/")

    assert "https://example.com/news" not in urls.splitlines()
    assert "https://example.com/news/pr_customer" in urls.splitlines()
    assert "Example Factory adopted ExampleFlow" in text
    assert len(urls.splitlines()) <= 4


def test_read_page_rejects_javascript_shell_and_cloudflare_challenge(monkeypatch):
    html_pages = [
        "<html><head><title>Company</title></head><body><div id='root'></div><script src='/app.js'></script></body></html>",
        "<html><head><title>Just a moment...</title></head><body>Checking your browser before accessing this site</body></html>",
    ]

    for html in html_pages:
        response = _html_response(html, "https://example.com/")
        monkeypatch.setattr("site_fetcher.requests.get", lambda *args, _r=response, **kwargs: _r)

        text, _, _, _ = _read_page("https://example.com/")

        assert text == ""


def test_non_html_response_is_not_sent_to_analysis(monkeypatch):
    response = Mock(
        status_code=200,
        content=b"%PDF-1.7 fake document",
        url="https://example.com/company.pdf",
        headers={"content-type": "application/pdf"},
    )
    response.raise_for_status.return_value = None
    response.close.return_value = None
    monkeypatch.setattr("site_fetcher.requests.get", lambda *args, **kwargs: response)

    text, final_url, title, links = _read_page("https://example.com/company.pdf")

    assert text == ""
    assert final_url == "https://example.com/company.pdf"
    assert title == ""
    assert links == []


def test_url_validation_blocks_local_private_and_non_http_targets(monkeypatch):
    for url in (
        "http://localhost/admin",
        "http://127.0.0.1/",
        "http://[::1]/",
        "file:///etc/passwd",
        "https://user:password@example.com/",
        "https://example.com:8443/",
    ):
        with pytest.raises(UnsafeTargetError):
            _validate_public_http_url(url)

    monkeypatch.setattr(
        "site_fetcher.socket.getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.8", 443))
        ],
    )
    with pytest.raises(UnsafeTargetError):
        _validate_public_http_url("https://private.example/")


def test_redirect_to_local_address_is_rejected_before_second_request(monkeypatch):
    first_response = Mock(
        status_code=302,
        url="https://example.com/",
        headers={"location": "http://127.0.0.1/admin"},
    )
    first_response.close.return_value = None
    requested_urls = []

    def fake_get(url, **kwargs):
        requested_urls.append(url)
        return first_response

    monkeypatch.setattr("site_fetcher.requests.get", fake_get)

    with pytest.raises(UnsafeTargetError):
        _read_page("https://example.com/")

    assert requested_urls == ["https://example.com/"]


def test_download_size_is_limited(monkeypatch):
    response = _html_response(
        "<html><body><main><p>Example page content long enough to parse.</p></main></body></html>",
        "https://example.com/",
    )
    response.headers.pop("content-length")
    response.iter_content.return_value = [b"x" * 11]
    monkeypatch.setattr("site_fetcher.MAX_RESPONSE_BYTES", 10)
    monkeypatch.setattr("site_fetcher.requests.get", lambda *args, **kwargs: response)

    with pytest.raises(ResponseTooLargeError):
        _read_page("https://example.com/")


def test_invalid_content_length_header_does_not_skip_streaming_limit(monkeypatch):
    response = _html_response(
        "<html><body><main><p>Example page content long enough to parse.</p></main></body></html>",
        "https://example.com/",
    )
    response.headers["content-length"] = "not-a-number"
    response.iter_content.return_value = [b"x" * 11]
    monkeypatch.setattr("site_fetcher.MAX_RESPONSE_BYTES", 10)
    monkeypatch.setattr("site_fetcher.requests.get", lambda *args, **kwargs: response)

    with pytest.raises(ResponseTooLargeError):
        _read_page("https://example.com/")
