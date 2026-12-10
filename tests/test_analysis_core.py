from analysis_core import (
    STREAM_X_PRODUCT_EVIDENCE,
    make_prompt,
    validate_report_citations,
)

COMPANY_URLS = [
    "https://sample.example/company",
    "https://sample.example/business",
    "https://sample.example/service",
]


def make_company_page_text(company_pages):
    sections = []
    for index, (url, body) in enumerate(zip(COMPANY_URLS, company_pages), start=1):
        sections.append(f"【出典番号: 出典{index} / URL: {url}】\n{body}")
    return "\n\n".join(sections), "\n".join(COMPANY_URLS)


def make_page_text(company_pages):
    company_text, _ = make_company_page_text(company_pages)
    sections = [company_text]
    source_urls = list(COMPANY_URLS)
    for index, item in enumerate(STREAM_X_PRODUCT_EVIDENCE, start=4):
        source_urls.append(item["url"])
        quotes = "\n".join(f"「{quote}」" for quote in item["quotes"])
        sections.append(
            f"【出典番号: 出典{index} / URL: {item['url']}】\n{quotes}"
        )
    return "\n\n".join(sections), "\n".join(source_urls)


def make_test_prompt(company_name, page_text, source_urls):
    product_url = STREAM_X_PRODUCT_EVIDENCE[0]["url"]
    if product_url.rstrip("/") in {
        url.strip().rstrip("/") for url in source_urls.splitlines()
    }:
        return make_prompt(company_name, page_text, source_urls)
    product_page_text = "\n".join(STREAM_X_PRODUCT_EVIDENCE[0]["quotes"])
    return make_prompt(
        company_name,
        page_text,
        source_urls,
        stream_x_page_text=product_page_text,
        stream_x_source_url=product_url,
    )


def sample_company_pages():
    return [
        "\n".join(
            [
                "株式会社サンプルは、企業の現場業務を支援するクラウドサービスを提供しています。",
                "サンプル点検システム: 工場の点検表をアプリ化し、現場で記録と管理ができるサービスを提供しています。",
                "サンプル従業員アプリ: 現場従業員と本部の連絡や書類のやりとりを一つのアプリで完結するサービスを提供しています。",
                "サンプル教育システム: 教育計画と受講履歴を一元管理する現場向けサービスを提供しています。",
                "製造業や物流業の企業で導入されています。",
                "製造業の企業向けに現場業務を支援するサービスを提供しています。",
                "従業員数 123名",
                "サービス導入社数 500社 2026年3月末時点",
                "現場の複数業務に対応し、業界横断型のクラウドサービスを提供しています。",
            ]
        ),
        "ラクスグループ全体の累計導入社数",
        "会社概要とサービス情報を掲載しています。",
    ]


def test_prompt_assigns_company_and_product_source_numbers():
    page_text, _ = make_company_page_text(sample_company_pages())

    prompt, evidence, report_sources = make_test_prompt(
        "株式会社サンプル", page_text, "\n".join(COMPANY_URLS)
    )

    expected_sources = COMPANY_URLS + [
        item["url"] for item in STREAM_X_PRODUCT_EVIDENCE
    ]
    assert report_sources.splitlines() == expected_sources
    assert "株式会社サンプル" in prompt
    assert "回答は日本語で書く" in prompt
    assert "ニュース、沿革、イベント" in prompt
    assert "接続語を製品名として使わない" in prompt
    assert "商品名と機能を直接説明している場合" in prompt
    assert "その説明全体を直接支える引用" in prompt
    assert "[出典1] https://sample.example/company" in prompt
    assert evidence.startswith(page_text)
    assert expected_sources[3] in evidence


def test_prompt_uses_input_address_only_to_identify_the_company():
    page_text, _ = make_company_page_text(sample_company_pages())
    prompt, _, _ = make_prompt(
        "株式会社サンプル",
        page_text,
        "\n".join(COMPANY_URLS),
        company_address="東京都千代田区丸の内1-1-1",
    )

    assert "東京都千代田区丸の内1-1-1" in prompt
    assert "本文にない住所を事実として出力しない" in prompt
    assert "新規事業・最近の動き" in prompt
    assert "代表者" in prompt


def test_company_overview_reports_full_business_portfolio_and_scoped_employee_counts():
    company_pages = [
        "豊田通商株式会社は、トヨタグループの総合商社です。",
        "\n".join(
            [
                "事業内容 各種物品の国内取引、輸出入取引、外国間取引、建設工事請負、各種保険代理業務 等",
                "従業員数 （2026年3月末時点） 単体 3,260名（出向者を含み、受入出向者を除く） 連結 74,927名",
                "事業紹介",
                "メタル＋(Plus)本部",
                "サーキュラーエコノミー本部",
                "サプライチェーン本部",
                "モビリティ本部",
                "グリーンインフラ本部",
                "デジタルソリューション本部",
                "ライフスタイル本部",
                "アフリカ本部",
            ]
        ),
        "会社情報を掲載しています。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    raw_report = """## 会社の事業
- 「豊田通商はトヨタグループの総合商社です。」[出典1]
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report,
        page_text,
        source_urls,
        company_name="豊田通商株式会社",
    )
    business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    profile = report.split("## 企業規模・導入実績・事業特性", 1)[1].split("\n## ", 1)[0]

    assert "各種物品の国内取引、輸出入取引、外国間取引" in business
    assert "メタル＋(Plus)本部" in business
    assert "サーキュラーエコノミー本部" in business
    assert "モビリティ本部" in business
    assert "アフリカ本部" in business
    assert "従業員数（2026年3月末時点）単体3,260名" in profile
    assert "連結74,927名" in profile
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    assert "会社概要に記載された主な事業活動" in services
    assert "国内取引、輸出入取引、外国間取引" in services


def test_industry_shift_news_is_not_mislabeled_as_company_target_industry():
    company_pages = [
        "豊田通商株式会社。自動車業界は今、100年に一度の大転換期を迎えています。",
        "会社情報です。",
        "事業紹介です。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report,
        page_text,
        source_urls,
        company_name="豊田通商株式会社",
    )
    customer_section = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]

    assert "自動車業界は今" not in customer_section
    assert "業界・利用現場: 確認したページからは分かりません" in customer_section


def test_empty_business_heading_does_not_create_an_empty_citation():
    company_pages = [
        "サンプル株式会社の会社情報です。",
        "会社名 サンプル株式会社\n事業内容",
        "サービス紹介です。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="サンプル株式会社"
    )

    assert "「」" not in report


def test_prompt_uses_live_stream_x_text_only_when_fetched():
    page_text, source_urls = make_company_page_text(sample_company_pages())
    product_url = STREAM_X_PRODUCT_EVIDENCE[0]["url"]
    product_text = (
        "公式ページで確認できるSTREAM Xの商品説明。"
        "企業データベースから企業を検索・抽出できます。"
    )

    prompt, evidence, report_sources = make_prompt(
        "株式会社サンプル",
        page_text,
        source_urls,
        stream_x_page_text=product_text,
        stream_x_source_url=product_url,
    )

    assert report_sources.splitlines() == [*COMPANY_URLS, product_url]
    assert product_text in prompt
    assert product_text in evidence
    assert f"[出典4] {product_url}" in prompt


def test_prompt_does_not_cite_stream_x_when_official_page_fetch_fails():
    page_text, source_urls = make_company_page_text(sample_company_pages())

    prompt, evidence, report_sources = make_prompt(
        "株式会社サンプル", page_text, source_urls
    )
    report = validate_report_citations(
        "## STREAM Xとの接点\n"
        "- 推測: 新規営業先リスト作成に役立つ可能性があります。",
        evidence,
        report_sources,
        company_name="株式会社サンプル",
    )

    assert report_sources.splitlines() == COMPANY_URLS
    assert "公式ページを取得できませんでした" in prompt
    assert "https://stream-data.co.jp/lp/c" not in report_sources
    assert "新規営業先リスト作成に役立つ" not in report
    assert "公式ページから根拠を取得できなかった" in report


def test_report_removes_unverified_quote_and_links_supported_sources():
    page_text, source_urls = make_page_text(sample_company_pages())
    generated_report = """前置きの要約は出さない。
## 会社の事業
- 「架空の売上は100億円です」[出典1]
## 主なサービス
- 「サンプル点検システム: 工場の点検表をアプリ化し、現場で記録と管理ができるサービスを提供しています。」[出典1]
## 顧客・対象市場
- 「製造業や物流業の企業で導入されています。」[出典1]
## 企業規模・導入実績・事業特性
- 「従業員数 123名」[出典1]
## STREAM Xとの接点
- 推測: 適合する可能性があります。
"""

    report = validate_report_citations(generated_report, page_text, source_urls)

    assert "前置きの要約" not in report
    assert "架空の売上" not in report
    assert "[引用元未確認]" not in report
    assert "https://sample.example/company" in report
    assert "https://stream-data.co.jp/lp/c" in report
    assert "実際のニーズは公開情報からは分かりません" in report


def test_nested_quoted_explanation_keeps_the_immediately_cited_evidence():
    company_pages = [
        "We are committed to bridging the technology gap and provide new value to clients.",
        "会社概要",
        "会社情報",
    ]
    page_text, source_urls = make_company_page_text(company_pages)
    raw_report = (
        "## 会社の事業\n"
        "HENNGE株式会社は、「顧客のテクノロジー活用を支援し、新たな価値を提供する企業」です。"
        "（根拠:「We are committed to bridging the technology gap and provide new value to clients.」[出典1]）"
    )

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="HENNGE株式会社"
    )

    assert "顧客のテクノロジー活用を支援し、新たな価値を提供する企業" in report
    assert "[出典1](https://sample.example/company)" in report
    assert "[引用元未確認]" not in report


def test_company_summary_uses_officially_labeled_business_activity():
    company_pages = [
        "中央ビルト工業株式会社",
        "会社名 中央ビルト工業株式会社\n"
        "業務内容(営業品目) 土木・建築用仮設機材の製造・販売ならびに賃貸 "
        "各種省力化型枠工法の設計・施工ならびに関連部材の製造・販売及び賃貸 "
        "住宅用鉄骨部材の加工および販売",
        "仮設機材事業",
    ]
    page_text, source_urls = make_company_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="中央ビルド",
    )

    business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    assert "中央ビルト工業株式会社は" in business
    assert "仮設機材" in business
    assert "住宅用鉄骨部材" in business
    assert "[出典2](https://sample.example/business)" in business


def test_stream_x_service_uses_product_description_instead_of_company_table():
    company_pages = [
        "STREAMX\n"
        "オーダーメイドで営業リストを作成。情報付与・クレンジングから企業データ検索まで、我々が一気通貫で支援します。\n"
        "事業内容 法人 STREAMX（オーダーメイド営業リストの作成・提供） 法人 Zoom Phoneの取扱い 個人 不動産アライアンス\n"
        "不動産アライアンス 入居者へのおもてなしコールで、顧客満足度の向上と収益の最大化を実現します。",
        "会社概要",
        "サービス一覧",
    ]
    page_text, source_urls = make_company_page_text(company_pages)
    raw_report = (
        "## 会社の事業\n## 主なサービス\n"
        "- STREAM X:「事業内容 法人 STREAMX（オーダーメイド営業リストの作成・提供） 法人 Zoom Phoneの取扱い 個人 不動産アライアンス」[出典1]\n"
        "## 顧客・対象市場\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点"
    )

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="株式会社STREAM"
    )
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "STREAM X" in services
    assert "オーダーメイドで営業リストを作成" in services
    assert "事業内容 法人 STREAMX" not in services


def test_english_source_keeps_japanese_service_summary_when_citation_is_valid():
    company_pages = [
        "HENNGE One provides ID integration with single sign-on for IDs from various systems in the organization, access management with MFA, and measures against unauthorized access.",
        "Company profile",
        "Company information",
    ]
    page_text, source_urls = make_company_page_text(company_pages)
    raw_report = (
        "## 会社の事業\n## 主なサービス\n"
        "- HENNGE One: 組織内のID統合、シングルサインオン、MFAによるアクセス管理を提供するクラウドセキュリティサービスです。"
        "（根拠:「provides ID integration with single sign-on for IDs from various systems in the organization, access management with MFA, and measures against unauthorized access.」[出典1]）\n"
        "## 顧客・対象市場\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点"
    )

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="HENNGE株式会社"
    )
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "組織内のID統合" in services
    assert "クラウドセキュリティサービス" in services
    assert "[出典1](https://sample.example/company)" in services


def test_report_limits_services_to_four_source_backed_items():
    page_text, source_urls = make_page_text(sample_company_pages())
    generated_report = """## 会社の事業
## 主なサービス
- 確認した情報
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(generated_report, page_text, source_urls)
    service_section = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert service_section.count("[出典") <= 4
    assert "サンプル点検システム" in service_section
    assert "サンプル従業員アプリ" in service_section


def test_valid_ai_output_is_still_limited_to_four_service_items():
    page_text, source_urls = make_page_text(sample_company_pages())
    generated_report = """## 会社の事業
## 主なサービス
- 点検システム：「サンプル点検システム: 工場の点検表をアプリ化し、現場で記録と管理ができるサービスを提供しています。」[出典1]
- 従業員アプリ：「サンプル従業員アプリ: 現場従業員と本部の連絡や書類のやりとりを一つのアプリで完結するサービスを提供しています。」[出典1]
- 教育システム：「サンプル教育システム: 教育計画と受講履歴を一元管理する現場向けサービスを提供しています。」[出典1]
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(generated_report, page_text, source_urls)
    service_section = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert service_section.count("[出典") == 3
    assert "サンプル点検システム" in service_section
    assert "サンプル従業員アプリ" in service_section
    assert "サンプル教育システム" in service_section
    assert all(
        line.startswith("-")
        for line in service_section.splitlines()
        if line.strip()
    )


def test_missing_customer_and_industry_are_marked_unknown():
    company_pages = [
        "株式会社サンプルは、新しい技術を研究しています。",
        "会社情報です。",
        "事業情報です。",
    ]
    page_text, source_urls = make_page_text(company_pages)

    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n",
        page_text,
        source_urls,
    )
    customer_section = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]

    assert "対象: 確認したページからは分かりません" in customer_section
    assert "業界・利用現場: 確認したページからは分かりません" in customer_section


def test_english_source_with_unheaded_gemini_output_keeps_verified_service():
    source_url = "https://example.test/global/service/"
    company_page = (
        f"【出典番号: 出典1 / URL: {source_url} / ページ名: Service】\n"
        "HENNGE One is a cloud security service that provides identity integration, "
        "single sign-on, access management, and information protection for companies.\n"
        "It is used by companies in manufacturing and financial services."
    )
    raw_report = """HENNGE株式会社は「HENNGE One is a cloud security service that provides identity integration, single sign-on, access management, and information protection for companies.」[出典1]を提供している。
- 会社の事業: 「HENNGE One is a cloud security service that provides identity integration, single sign-on, access management, and information protection for companies.」[出典1]
- 主なサービス:
  - HENNGE One「HENNGE One is a cloud security service that provides identity integration, single sign-on, access management, and information protection for companies.」[出典1]
- 顧客・対象市場: 「It is used by companies in manufacturing and financial services.」[出典1]
"""

    prompt, evidence, sources = make_test_prompt(
        "HENNGE株式会社", company_page, source_url
    )
    report = validate_report_citations(raw_report, evidence, sources)

    assert "## 会社の事業" in report
    assert "## 主なサービス" in report
    assert "HENNGE One is a cloud security service" in report
    assert "確認したページからは、商品名と提供内容の組み合わせ" not in report
    assert "https://example.test/global/service/" in report


def test_unverified_claim_is_removed_even_when_line_also_says_unknown():
    page_text, source_urls = make_page_text(sample_company_pages())
    raw_report = """## 会社の事業
- 企業は世界最大で、導入企業が1億社ですが、公開ページからは分かりません。
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(raw_report, page_text, source_urls)

    assert "世界最大" not in report
    assert "1億社" not in report
    assert "500社" in report


def test_multiline_quote_is_collapsed_before_display():
    source_url = "https://example.test/company/"
    quote = "当社は、企業向けに\nクラウドサービスを提供しています。"
    page_text = f"【出典番号: 出典1 / URL: {source_url}】\n{quote}"
    raw_report = f"## 会社の事業\n- 「{quote}」[出典1]\n"

    _, evidence, sources = make_test_prompt("株式会社サンプル", page_text, source_url)
    report = validate_report_citations(raw_report, evidence, sources)

    assert "\nクラウドサービス" not in report
    assert f"[出典1]({source_url})" in report


def test_verified_service_quotes_are_not_replaced_by_unrelated_keyword_matches():
    company_pages = [
        "サイボウズ株式会社はソフトウェア事業を展開しています。",
        "会社情報です。",
        "kintoneは業務改善プラットフォームです。\n"
        "サイボウズのパートナーネットワークは、サービス導入・運用を支援します。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    raw_report = """## 会社の事業
- 「サイボウズ株式会社はソフトウェア事業を展開しています。」[出典1]
## 主なサービス
- kintone：「kintoneは業務改善プラットフォームです。」[出典3]
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(raw_report, page_text, source_urls)
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "kintoneは業務改善プラットフォーム" in services
    assert "パートナーネットワーク" not in services
    assert "サイボウズ株式会社はソフトウェア事業" in report


def test_service_fallback_uses_named_product_evidence_not_customer_counts():
    company_pages = [
        "Example Inc. provides cloud storage services for organizations.",
        "An association consortium supports software development services.\n"
        "The company develops services to manage business files.",
        "「サイドストレージ」は、保存用文書などのデータを安全に保管するホットストレージを提供します。\n"
        "業種・業界を問わず、25,000社以上の企業にご利用いただいています。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(raw_report, page_text, source_urls)
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    company_section = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]

    assert "サイドストレージ" in services
    assert "25,000社以上" not in services
    assert "Association" not in company_section


def test_service_fallback_recovers_smarther_name_and_description():
    page_text, source_urls = make_company_page_text(
        [
            "株式会社SmartHRは、人と組織のためのサービスを開発しています。",
            "会社情報です。",
            "SmartHRは人事労務や給与計算をまとめて効率化するバックオフィスシステムです。",
        ]
    )
    raw_report = """## 会社の事業
## 主なサービス
- 確認したページからは、商品名と提供内容の組み合わせを確認できませんでした。
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    _, evidence, sources = make_test_prompt("株式会社SmartHR", page_text, source_urls)
    report = validate_report_citations(raw_report, evidence, sources)
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "SmartHR:" in services
    assert "バックオフィスシステムです" in services
    assert "確認できません" not in services


def test_service_fallback_rejects_unknown_and_english_clause_labels():
    source_url = "https://www.nvidia.com/en-us/about-nvidia/"
    body = (
        "NVIDIA RTX™ taps into AI and ray tracing to deliver a whole new level of realism in graphics.\n"
        "Omniverse, our platform for industrial digitalization, enables industries grounded in physical processes to become software-defined."
    )
    page_text = f"【出典番号: 出典1 / URL: {source_url}】\n{body}"
    raw_report = f"""## 会社の事業
## 主なサービス
- NVIDIA RTX™: 確認したページからは分からない（根拠:「NVIDIA RTX™ taps into AI and ray tracing to deliver a whole new level of realism in graphics.」[出典1]）
- Within:「Within HR Technology SBU offers products and services.」[出典1]
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    _, evidence, sources = make_test_prompt("NVIDIA Corporation", page_text, source_url)
    report = validate_report_citations(raw_report, evidence, sources)
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "NVIDIA RTX™:" in services
    assert "Omniverse:" in services
    assert "Within:" not in services
    assert "分からない" not in services


def test_service_fallback_rejects_partner_pages_and_extracts_embedded_product_name():
    page_text, source_urls = make_company_page_text(
        [
            "サイボウズ株式会社はソフトウェア事業を展開しています。",
            "サイボウズのパートナーネットワークは、サービス導入・運用を支援するパートナー企業を紹介します。",
            "ソフトウェア事業kintoneを中核に、現場の業務改善から大企業の全社基盤まで幅広い組織の仕事を支えています。",
        ]
    )
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    _, evidence, sources = make_test_prompt("サイボウズ株式会社", page_text, source_urls)
    report = validate_report_citations(raw_report, evidence, sources)
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "kintone" in services
    assert "パートナー" not in services


def test_english_service_fragments_are_not_mistaken_for_product_names():
    page_text, source_urls = make_company_page_text(
        [
            "Airbnb, Inc. operates a platform for travel experiences.",
            "Company facts are listed here.",
            "Every day, hosts offer unique stays, experiences, and services that make it possible for guests to connect with communities in a more authentic way.",
        ]
    )
    raw_report = """## 会社の事業
## 主なサービス
- unique stays:「unique stays」[出典3]
- experiences, and services:「experiences, and services」[出典3]
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    _, evidence, sources = make_test_prompt("Airbnb, Inc.", page_text, source_urls)
    report = validate_report_citations(
        raw_report, evidence, sources, company_name="Airbnb, Inc."
    )
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "Airbnb:" in services
    assert "unique stays:" not in services
    assert "experiences, and services:" not in services


def test_service_fallback_recovers_keyence_product_category_from_long_page():
    page_text, source_urls = make_company_page_text(
        [
            "株式会社キーエンスはFAの総合メーカーです。",
            "会社情報です。",
            "現在ではFA用センサをはじめとする付加価値の高い商品が、自動車や半導体など幅広い業界で採用されています。",
        ]
    )
    raw_report = """## 会社の事業
## 主なサービス
- 確認したページからは、商品名と提供内容の組み合わせを確認できませんでした。
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    _, evidence, sources = make_test_prompt("株式会社キーエンス", page_text, source_urls)
    report = validate_report_citations(raw_report, evidence, sources)
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "FA用センサ" in services
    assert "確認できません" not in services
    assert "FA用センサを:" not in services


def test_fileforce_company_summary_fallback_keeps_verified_company_description():
    page_text, source_urls = make_company_page_text(
        [
            "セキュアなクラウド ファイルサーバー Fileforce",
            "わたしたちファイルフォースは、「よりシンプルに、よりセキュアに、より低コストで」クラウドストレージを基点に業務高度化を支援し、日本全国の企業のDXを下支えし続けるサービスを展開します。",
            "サイドストレージは、他のデータと区別して管理したいファイルの保管に最適です。",
        ]
    )
    _, page_text, source_urls = make_test_prompt(
        "ファイルフォース株式会社", page_text, source_urls
    )
    raw_report = """## 会社の事業
ファイルフォース株式会社は、クラウドストレージを基点に企業の業務高度化を支援しています[出典2]。
## 主なサービス
- サイドストレージ:「他のデータと区別して管理したいファイルの保管に最適です。」[出典3]
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="ファイルフォース株式会社"
    )
    business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]

    assert "## 会社の事業" in report
    assert "[出典2](https://sample.example/business)" in business
    assert "クラウドストレージを基点に業務高度化を支援し" in business


def test_kaminashi_audience_prefers_explicit_audience_sentence_over_mission_slogan():
    page_text, source_urls = make_company_page_text(
        [
            "ノンデスクワーカーの 才能を解き放つ。 "
            "カミナシは、さまざまな現場で働くノンデスクワーカーのために存在しています。",
            "会社情報です。",
            "製造や飲食、宿泊、小売、物流など、あらゆる業界で導入いただいています。",
        ]
    )
    _, page_text, source_urls = make_test_prompt("株式会社カミナシ", page_text, source_urls)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="株式会社カミナシ"
    )
    customer_section = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]

    assert "さまざまな現場で働くノンデスクワーカーのために存在しています" in customer_section
    assert "ノンデスクワーカーの才能を解き放つ" not in customer_section


def test_keyence_adopted_industries_are_not_marked_unknown():
    page_text, source_urls = make_company_page_text(
        [
            "キーエンスは、ファクトリー・オートメーション（FA）の総合メーカーです。",
            "会社情報です。",
            "FA用センサなどの商品が自動車・半導体・電子機器など幅広い業界で採用されています。",
        ]
    )
    _, page_text, source_urls = make_test_prompt("株式会社キーエンス", page_text, source_urls)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="株式会社キーエンス"
    )
    customer_section = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]

    assert "自動車・半導体・電子機器" in customer_section
    assert "業界・利用現場: 確認したページからは分かりません" not in customer_section


def test_kaminashi_trait_quote_includes_specific_field_driven_behavior():
    field_driven = (
        "お客様のもとに直接足を運び、現場が抱える課題にとことん向き合うこと。"
        "そして現場で得たリアルな情報をもとにテクノロジーを駆使して、"
        "アイデアをスピーディーにカタチにすること。"
        "それが、カミナシが大切にしている「現場ドリブン」のものづくりです。"
    )
    page_text, source_urls = make_company_page_text(
        [
            "現場の作業・人・設備をつなぎ、現場から経営課題を解決する事業を展開しています。",
            "会社情報です。",
            field_driven,
        ]
    )
    _, page_text, source_urls = make_test_prompt("株式会社カミナシ", page_text, source_urls)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="株式会社カミナシ"
    )
    profile = report.split("## 企業規模・導入実績・事業特性", 1)[1].split("\n## ", 1)[0]

    assert "お客様のもとに直接足を運び" in profile
    assert "現場で得たリアルな情報" in profile
    assert "現場ドリブン" in profile


def test_qualitative_adoption_evidence_is_not_mislabeled_as_unknown():
    page_text, source_urls = make_company_page_text(
        [
            "企業向けの現場DXサービスを提供しています。",
            "会社情報です。",
            "製造や飲食、宿泊などの業界で多くの企業に導入されています。",
        ]
    )
    _, page_text, source_urls = make_test_prompt("株式会社カミナシ", page_text, source_urls)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report, page_text, source_urls, company_name="株式会社カミナシ"
    )
    customer = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]
    profile = report.split("## 企業規模・導入実績・事業特性", 1)[1].split("\n## ", 1)[0]

    assert "多くの企業に導入されています" in customer
    assert "導入実績の数値: 確認したページからは分かりません" in profile
    assert "公開導入実績: 確認したページからは分かりません" not in profile
    assert "公開導入事例: 確認したページからは分かりません" in profile


def test_extracts_field_deployment_metric_and_named_customer_case():
    urls = [
        "https://corp.example/",
        "https://corp.example/company",
        "https://corp.example/business",
        "https://corp.example/news/pr_20260701",
    ]
    page_bodies = [
        "現場の業務を支援するクラウドサービスを提供しています。",
        "現場DXプラットフォーム「Example」シリーズの開発および提供を行っています。",
        "ノンデスクワーカー向けに業界横断型のサービスを提供しています。",
        "2026.7.1 プレスリリース\n"
        "株式会社カミナシは、製造を手掛けるTBグローバルテクノロジーズ株式会社が、"
        "品質管理体制の強化を目的に、現場帳票システム「Example Report」を導入したことをお知らせします。\n"
        "2020年6月の提供開始以来、製造や飲食など、業界問わず17,000以上の現場のDXを推進しています。",
    ]
    evidence = "\n\n".join(
        f"【出典番号: 出典{number} / URL: {url}】\n{body}"
        for number, (url, body) in enumerate(zip(urls, page_bodies), start=1)
    )
    source_urls = "\n".join(urls)
    _, evidence, source_urls = make_test_prompt("株式会社カミナシ", evidence, source_urls)
    raw_report = """## 会社の事業
## 主なサービス
## 顧客・対象市場
## 企業規模・導入実績・事業特性
## STREAM Xとの接点
"""

    report = validate_report_citations(
        raw_report, evidence, source_urls, company_name="株式会社カミナシ"
    )
    profile = report.split("## 企業規模・導入実績・事業特性", 1)[1].split("\n## ", 1)[0]
    customer = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]

    assert "17,000以上の現場のDXを推進しています" in profile
    assert "導入実績の数値" in profile and "[出典4]" in profile
    assert "公開導入事例" in profile
    assert "TBグローバルテクノロジーズ株式会社" in profile
    assert "Example Report" in profile
    assert "[出典4]" in profile
    assert "TBグローバルテクノロジーズ株式会社" not in customer


def test_representative_is_added_only_from_a_direct_company_profile_quote():
    url = "https://sample.example/company/profile"
    body = "会社情報\n代表取締役社長 鈴木太郎\n現場向けのクラウドサービスを提供しています。"
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="株式会社サンプル",
    )

    representative = report.split("## 代表者", 1)[1].split("\n## ", 1)[0]
    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert "鈴木太郎" in representative
    assert "[出典1](https://sample.example/company/profile)" in representative
    assert "直近2年以内" in recent


def test_representative_name_parser_uses_direct_company_label_not_an_article_sentence():
    url = "https://sample.example/company/"
    body = (
        "代表者 代表取締役CEO 芹澤 雅人\n"
        "代表取締役CEO芹澤によるこれからの10年に向けたメッセージを掲載しています。"
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="株式会社サンプル",
    )

    representative = report.split("## 代表者", 1)[1].split("\n## ", 1)[0]
    assert "芹澤雅人" in representative
    assert "これからの" not in representative


def test_recent_business_activity_accepts_a_year_only_announcement():
    url = "https://sample.example/company/about"
    body = (
        "株式会社サンプルはソフトウェア事業を展開しています。\n"
        "2025年に新たにスタートしたまちづくり事業の2つの軸で事業を展開しています。"
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        evidence,
        url,
        company_name="株式会社サンプル",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert "2025年に新たにスタートしたまちづくり事業" in recent
    assert "[出典1](https://sample.example/company/about)" in recent


def test_past_news_person_is_not_misreported_as_current_representative():
    urls = ["https://sample.example/company/", "https://sample.example/news/2020/old-story"]
    evidence = (
        f"【出典番号: 出典1 / URL: {urls[0]}】\n会社情報です。\n\n"
        f"【出典番号: 出典2 / URL: {urls[1]}】\n"
        "2020.01.01 News 代表取締役社長 鈴木太郎が登壇しました。"
    )
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        "\n".join(urls),
        company_name="株式会社サンプル",
    )

    representative = report.split("## 代表者", 1)[1].split("\n## ", 1)[0]
    assert "鈴木太郎" not in representative
    assert "確認したページからは分かりません" in representative


def test_recent_business_updates_are_taken_from_recent_dated_official_text():
    from datetime import date, timedelta

    published = (date.today() - timedelta(days=30)).strftime("%Y.%m.%d")
    url = "https://sample.example/company/"
    body = (
        "株式会社サンプルは法人向けサービスを提供しています。\n"
        f"{published} NEWS 不動産アライアンス事業の提携パートナー募集を開始しました\n"
        f"{published} NEWS オンラインセミナーを開催します"
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n- 確認したページからは分かりません。\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="株式会社サンプル",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert "提携パートナー募集を開始しました" in recent
    assert "オンラインセミナーを開催します" not in recent
    assert "継続状況" in recent
    assert f"[出典1]({url})" in recent


def test_service_fallback_ignores_old_press_items_and_joins_service_heading_to_description():
    company_pages = [
        "株式会社サンプルは美容師向けのサービスを提供しています。\n"
        "2018/10 プレスリリース 旧アプリが予約機能をリリース\n"
        "STREAMX\nオーダーメイドで営業リストを作成し、企業データ検索を支援します。\n"
        "Zoom Phoneの取扱い\nAIを活用したクラウド電話を販売し、架電体制の構築を支援します。\n"
        "不動産アライアンス\n入居者へのおもてなしコールで顧客満足度の向上を実現します。",
        "会社情報です。",
        "事業紹介です。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n"
        "- 旧サービス：「2018/10 プレスリリース 旧アプリが予約機能をリリース」[出典1]\n"
        "## 顧客・対象市場\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="株式会社サンプル",
    )

    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    assert "2018/10" not in services
    assert "STREAMX" in services
    assert "Zoom Phone" in services or "Zoom Phoneの取扱い" in services
    assert "不動産アライアンス" in services


def test_contact_details_are_not_reported_as_services_when_a_real_business_line_exists():
    url = "https://sample.example/company/outline"
    body = (
        "代表者名 代表取締役社長 阿部 俊一\n"
        "電話&FAX TEL:03-1234-5678 FAX:03-1234-5679\n"
        "システム管理Gr 〒284-0042 千葉県四街道市小名木300 TEL 043-432-1169\n"
        "仮設機材事業 各種仮設機材の製造・販売からリースまで行っています。"
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 代表者\n## 主なサービス\n"
        "- TEL：「電話&FAX TEL:03-1234-5678 FAX:03-1234-5679」[出典1]\n"
        "## 顧客・対象市場\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="中央ビルド",
    )
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    assert "TEL" not in services
    assert "システム管理Gr" not in services
    assert "仮設機材" in services


def test_representative_parser_extracts_names_from_flattened_and_multititle_company_rows():
    cases = [
        (
            "社名 LiME 株式会社 本社 東京都港区 役員 代表取締役CEO 古木 数馬 取締役COO 木村 千尋",
            "古木数馬",
        ),
        (
            "事業内容 法人 STREAMX 代表取締役 大村 俊貴 執行役員 石田 浩之",
            "大村俊貴",
        ),
        (
            "代表者 代表取締役社長／CEO／CPO 寺田 親弘 取締役／執行役員 富岡 圭",
            "寺田親弘",
        ),
    ]
    for body, expected_name in cases:
        url = "https://sample.example/company/profile"
        evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
        report = validate_report_citations(
            "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
            "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
            evidence,
            url,
            company_name="株式会社サンプル",
        )
        representative = report.split("## 代表者", 1)[1].split("\n## ", 1)[0]
        assert expected_name in representative
        assert "Chief Executive Officer" not in representative


def test_english_officers_heading_is_not_included_in_representative_name():
    url = "https://www.hennge.com/global/outline/"
    body = "Officers Kazuhiro Ogura, Representative Director, President and CEO"
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="HENNGE株式会社",
    )

    representative = report.split("## 代表者", 1)[1].split("\n## ", 1)[0]
    assert "Kazuhiro Ogura" in representative
    assert "Officers" not in representative


def test_unrelated_customer_page_is_not_used_as_company_business_evidence():
    case_url = "https://www.hennge.com/global/service/tadrill/japanet/"
    profile_url = "https://www.hennge.com/global/outline/"
    page_text = (
        f"【出典番号: 出典1 / URL: {case_url}】\n"
        "Japanet Holding offers data valuation, data consulting, corporate alliance, and business matching.\n\n"
        f"【出典番号: 出典2 / URL: {profile_url}】\n"
        "HENNGE provides cloud security services for companies."
    )
    source_urls = f"{case_url}\n{profile_url}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="HENNGE株式会社",
    )

    business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    assert "data valuation" not in business.lower()
    assert "HENNGE" in business


def test_external_link_accessibility_text_is_not_reported_as_company_business():
    company_url = "https://smarthr.co.jp/company/"
    business_url = "https://smarthr.co.jp/about/business/"
    page_text = (
        f"【出典番号: 出典1 / URL: {company_url}】\n"
        "事業内容SmartHR外部サイトを新しいウィンドウ、またはタブで開きます。\n\n"
        f"【出典番号: 出典2 / URL: {business_url}】\n"
        "SmartHR develops and provides cloud software for human resources and labor management."
    )
    source_urls = f"{company_url}\n{business_url}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="株式会社SmartHR",
    )

    business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    assert "新しいウィンドウ" not in business
    assert "human resources and labor management" in business


def test_lime_long_business_bullet_list_is_used_as_company_business_evidence():
    url = "https://limehair.jp/corp/"
    activity = (
        "美容業務 ・美容IT事業・美容に関するソフトウェア、アプリケーション及び"
        "システムの開発、運営及び配信 ・美容に関する商品の企画、制作、開発及び販売"
        "・美容に関する技術開発 ・美容に関する情報配信、情報処理及びデジタルコンテンツの提供 "
        "・美容に関するセミナー及びイベント企画、開催及び運営・美容室及び美容師の支援"
        "及びコンサルティング ・デジタルコンテンツ及びウェブサイトの企画、制作、開発、"
        "配信及び運営 ・広告及び宣伝業・広告及び宣伝に関する企画及び制作"
    )
    page_text = f"【出典番号: 出典1 / URL: {url}】\n{activity}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        page_text,
        url,
        company_name="株式会社LiME",
    )

    business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    assert "美容業務・美容IT事業" in business
    assert "美容関連ソフトウェア" in business
    assert "根拠:" in business


def test_lime_homepage_app_description_is_not_omitted_when_salon_service_is_listed():
    company_url = "https://limehair.jp/corp/"
    home_url = "https://limehair.jp/"
    page_text = (
        f"【出典番号: 出典1 / URL: {company_url}】\n"
        "社名 LiME株式会社\nLiMEsalon\n"
        "サロン向けサービス【LiMEsalon】で美容室のLiMEアカウントを管理できます。\n\n"
        f"【出典番号: 出典2 / URL: {home_url}】\n"
        "現場のリアルな体験から生まれた美容師や理容師の為のカルテ＆予約管理ができるアプリです。"
    )
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        page_text,
        f"{company_url}\n{home_url}",
        company_name="株式会社LiME",
    )

    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    assert "美容師・理容師向けカルテ／予約管理アプリ" in services
    assert "LiMEsalon" in services


def test_generic_platform_business_label_yields_specific_official_description():
    company_url = "https://corp.moneyforward.com/aboutus/outline/"
    service_url = "https://corp.moneyforward.com/service/"
    business = (
        "会社名 株式会社マネーフォワード\n"
        "事業内容 プラットフォームサービス事業\n"
        "代表者 代表取締役社長 辻庸介"
    )
    description = (
        "マネーフォワードは、個人や企業、金融機関など、さまざまな立場の人々が"
        "抱えるお金の課題を、サービスを通じて解決する会社です。"
    )
    page_text = (
        f"【出典番号: 出典1 / URL: {company_url}】\n{business}\n\n"
        f"【出典番号: 出典2 / URL: {service_url}】\n{description}"
    )
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        page_text,
        f"{company_url}\n{service_url}",
        company_name="株式会社マネーフォワード",
    )

    business_section = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    assert description in business_section
    assert "プラットフォームサービス事業を事業としています" not in business_section


def test_hennge_business_summary_uses_its_cited_service_description_on_english_sites():
    url = "https://www.hennge.com/global/service/one/"
    quote = (
        "They need solutions to help them adopt, deploy, protect, and manage these services, "
        "and HENNGE One supports over 463 services to help companies migrate to SaaS safely and securely."
    )
    page_text = f"【出典番号: 出典1 / URL: {url}】\n{quote}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        page_text,
        url,
        company_name="HENNGE株式会社",
    )

    business_section = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    assert "クラウドセキュリティサービスを提供" in business_section
    assert quote in business_section


def test_official_legal_company_name_is_added_from_labeled_profile_text():
    url = "https://www.chuo-build.co.jp/company/gaiyo/"
    body = "社名（商号）中央ビルト工業株式会社 事業内容土木・建築用仮設機材の製造・販売"
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="中央ビルド",
    )

    business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
    assert "公式ページ記載の会社名:「中央ビルト工業株式会社」" in business
    assert "中央ビルド株式会社" not in business


def test_business_summary_fallback_recovers_smarther_and_cybozu_descriptions():
    cases = [
        (
            "https://smarthr.co.jp/about/business/",
            "その後SmartHRは、労務機能に加え、タレントマネジメント機能のラインナップも豊富に揃えたサービスへと成長し、"
            "現在は情報システム領域をはじめとした他領域への参入も始めています。",
            "株式会社SmartHR",
            ("労務機能に加え", "現在は情報システム領域"),
        ),
        (
            "https://cybozu.co.jp/company/about/",
            "ソフトウェアを軸に、会社や、まちのチームワークを支えています。",
            "サイボウズ株式会社",
            ("ソフトウェアを軸に", "チームワークを支えています"),
        ),
    ]
    for url, body, company_name, expected_phrases in cases:
        evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
        report = validate_report_citations(
            "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
            "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
            "## STREAM Xとの接点",
            evidence,
            url,
            company_name=company_name,
        )
        business = report.split("## 会社の事業", 1)[1].split("\n## ", 1)[0]
        assert all(phrase in business for phrase in expected_phrases)


def test_undated_current_business_expansion_is_reported_without_inventing_a_start_date():
    url = "https://smarthr.co.jp/about/business/"
    quote = "現在は情報システム領域をはじめとした他領域への参入も始めています。"
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{quote}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        evidence,
        url,
        company_name="株式会社SmartHR",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert quote in recent
    assert "開始時期" in recent
    assert "2026年" not in recent


def test_english_generic_section_labels_are_not_kept_as_services():
    url = "https://www.hennge.com/global/service/one/"
    body = "\n".join(
        [
            "HENNGE One is a cloud security service that helps companies use SaaS safely and securely.",
            "SERVICE HENNGE continues to support our customers’ utilization of SaaS solutions.",
            "Additionally, the company offers a reverse assignment system for new graduates.",
            "HENNGE株式会社 has sales and customer success teams in five cities.",
        ]
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n"
        "- HENNGE One:「HENNGE One is a cloud security service that helps companies use SaaS safely and securely.」[出典1]\n"
        "- SERVICE:「SERVICE HENNGE continues to support our customers’ utilization of SaaS solutions.」[出典1]\n"
        "- Additionally:「Additionally, the company offers a reverse assignment system for new graduates.」[出典1]\n"
        "- HENNGE株式会社:「HENNGE株式会社 has sales and customer success teams in five cities.」[出典1]\n"
        "## 顧客・対象市場\n## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="HENNGE株式会社",
    )

    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    assert "HENNGE One" in services
    assert "SERVICE:" not in services
    assert "Additionally:" not in services
    assert "HENNGE株式会社:" not in services


def test_recent_update_repeated_card_cta_is_removed_before_deduplication():
    url = "https://www.hennge.com/global/info/news/"
    title = (
        "2026.12.7 Announcement HENNGE Mesh Network, a Corporate Network Access Control Service, "
        "Introduces New Features for Overseas SaaS Access and Fixed IP Configuration"
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{title}\n{title} Read Now"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="HENNGE株式会社",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert recent.count("HENNGE Mesh Network") == 1
    assert "Read Now" not in recent


def test_recent_update_joins_separate_date_and_title_but_ignores_anniversary_and_survey():
    url = "https://sample.example/company/topics"
    body = (
        "2026.10.30\n"
        "住宅鉄骨事業の吸収分割および親会社による当社株式の譲渡について\n"
        "2025.12.01 サービス提供開始10周年を迎えました。\n"
        "2026.12.08 お金の意識調査2026を5,689名を対象に実施しました。"
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        evidence,
        url,
        company_name="株式会社サンプル",
    )
    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert "吸収分割" in recent
    assert "10周年" not in recent
    assert "お金の意識調査" not in recent


def test_survey_sample_size_is_not_mislabeled_as_customer_adoption():
    url = "https://sample.example/company/news"
    body = (
        "株式会社サンプルは、18歳以上の男女5,689名を対象に、"
        "サービス利用に関する意識調査を実施しました。"
    )
    evidence = f"【出典番号: 出典1 / URL: {url}】\n{body}"
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        url,
        company_name="株式会社サンプル",
    )
    profile = report.split("## 企業規模・導入実績・事業特性", 1)[1].split("\n## ", 1)[0]
    assert "導入実績の数値: 確認したページからは分かりません" in profile
    assert "5,689" not in profile


def test_recent_business_update_can_be_found_on_official_news_page_and_with_date_after_event():
    from datetime import date, timedelta

    published = (date.today() - timedelta(days=20)).strftime("%Y.%m.%d")
    company_pages = [
        "株式会社サンプルは仮設機材を製造・販売しています。",
        f"{published}\n子会社を設立しました。株式会社サンプル新規事業開始",
    ]
    page_text, source_urls = make_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n"
        "## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="株式会社サンプル",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert "子会社を設立" in recent
    assert "[出典2]" in recent


def test_recent_news_skips_date_labels_and_finds_the_following_business_headline():
    from datetime import date, timedelta

    published = (date.today() - timedelta(days=20)).strftime("%Y.%m.%d")
    company_pages = [
        "株式会社サンプルの会社概要です。",
        f"{published}\nお知らせ\n住宅鉄骨事業の吸収分割および株式譲渡について",
    ]
    page_text, source_urls = make_page_text(company_pages)
    _, evidence, numbered_urls = make_prompt(
        "株式会社サンプル", page_text, source_urls
    )
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        numbered_urls,
        company_name="株式会社サンプル",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert "吸収分割" in recent
    assert "お知らせ" in recent
    assert f"[出典2]({source_urls.splitlines()[1]})" in recent


def test_recent_subsidiary_establishment_is_reported_as_entity_fact_not_new_service():
    company_pages = [
        "社名 LiME株式会社 代表取締役CEO 古木数馬\n"
        "社名 LiMEマーケティングコンサルティング株式会社\n"
        "本社 東京都港区 役員 代表取締役CEO 古木数馬 設立2025年12月25日",
    ]
    page_text, source_urls = make_page_text(company_pages)
    _, evidence, numbered_urls = make_prompt(
        "株式会社LiME", page_text, source_urls
    )
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        evidence,
        numbered_urls,
        company_name="株式会社LiME",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert "LiMEマーケティングコンサルティング株式会社" in recent
    assert "新規サービスの開始" in recent


def test_sales_cta_and_generic_headings_are_not_kept_as_services():
    company_pages = [
        "株式会社ストリームの事業内容\n"
        "STREAM X\n企業データベースを検索し、営業リストを作成して提供します。\n"
        "Zoom Phone\nAIを活用したクラウド電話の取扱いと架電体制の構築を支援します。\n"
        "まずは無料の資料でサービス内容や活用イメージをご確認ください。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n"
        "- まずは:「まずは無料の資料で、STREAM Xを詳しくご確認ください」[出典1]\n"
        "- 資料請求はこちら:「資料請求はこちらSTREAM Xのサービス内容や活用イメージをまとめた資料をお送りします。」[出典1]\n"
        "- なくせる:「なくせるをつくり、全社の働き方を変えるBill Oneは、AIとテクノロジーを提供します。」[出典1]\n"
        "## 顧客・対象市場\n## 新規事業・最近の動き\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="株式会社ストリーム",
    )

    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    assert "まずは:" not in services
    assert "資料請求はこちら" not in services
    assert "なくせる:" not in services
    assert "STREAM X" in services
    assert "Zoom Phone" in services


def test_customer_market_extracts_explicit_semiconductor_factory_target_from_service_page():
    company_pages = [
        "第一施設工業株式会社の会社概要です。",
        "半導体工場向け搬送システムの設計・製作・据付・メンテナンスまで一貫対応。",
        "事業情報です。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="第一施設工業株式会社",
    )

    customer_section = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]
    assert "半導体工場向け搬送システム" in customer_section
    assert f"[出典2]({source_urls.splitlines()[1]})" in customer_section


def test_customer_market_merges_repeated_target_and_industry_evidence_from_same_page():
    company_pages = [
        "第一施設工業株式会社の会社概要です。",
        "半導体製造工場の安定稼働を支える高精度搬送システム。"
        "半導体工場向け搬送システムの設計・製作・据付・メンテナンスまで一貫対応。",
        "事業情報です。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="第一施設工業株式会社",
    )

    customer_section = report.split("## 顧客・対象市場", 1)[1].split("\n## ", 1)[0]
    assert customer_section.count("- ") == 1
    assert "半導体工場向け搬送システム" in customer_section
    assert f"[出典2]({source_urls.splitlines()[1]})" in customer_section


def test_stream_x_fit_uses_specific_industry_target_as_cited_evidence():
    company_pages = [
        "第一施設工業株式会社の会社概要です。",
        "半導体工場向け搬送システムの設計・製作・据付・メンテナンスまで一貫対応。",
        "事業情報です。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="第一施設工業株式会社",
    )

    fit_section = report.split("## STREAM Xとの接点", 1)[1]
    assert "推測" in fit_section
    assert "半導体" in fit_section
    assert f"[出典2]({source_urls.splitlines()[1]})" in fit_section
    assert f"[出典4]({STREAM_X_PRODUCT_EVIDENCE[0]['url']})" in fit_section
    assert "実際のニーズは公開情報からは分かりません" in fit_section


def test_profile_reports_results_heading_and_maintenance_record_without_inventing_clients():
    company_pages = [
        "第一施設工業株式会社の会社概要です。",
        "導入実績\n半導体工場向け搬送システムの設計・製作・据付・メンテナンスまで一貫対応。",
        "事業情報です。",
    ]
    company_pages[1] += (
        "\n産業用ロボットの導入支援からティーチング、定期点検、故障対応まで幅広く対応します。"
        "全国対応のサービス体制と豊富な保守実績を活かし、ロボット設備の安定稼働と長期運用を支援します。"
    )
    page_text, source_urls = make_page_text(company_pages)
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 企業規模・導入実績・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="第一施設工業株式会社",
    )

    profile = report.split("## 企業規模・導入実績・事業特性", 1)[1].split("\n## ", 1)[0]
    assert "導入実績の掲載" in profile
    assert "今回取得した本文からは導入先名・案件内容を確認できません" in profile
    assert "豊富な保守実績" in profile
    assert "顧客企業名" not in profile


def test_service_quotes_that_repeat_a_longer_quote_are_deduplicated():
    company_pages = [
        "会社情報です。",
        "工場の自律化。ツールだけを現場に提供するのではなく、工場が変わるために伴走する。",
        "事業情報です。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    repeated_quote = "ツールだけを現場に提供するのではなく、工場が変わるために伴走する。"
    generated_report = (
        "## 会社の事業\n## 主なサービス\n"
        f"- 工場の自律化:「工場の自律化。{repeated_quote}」[出典2]\n"
        f"- 工場への伴走:「{repeated_quote}」[出典2]\n"
        "## 顧客・対象市場\n## 企業規模・事業特性\n## STREAM Xとの接点"
    )
    report = validate_report_citations(
        generated_report,
        page_text,
        source_urls,
        company_name="第一施設工業株式会社",
    )

    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]
    assert services.count(repeated_quote) == 1


def test_uppercase_service_heading_uses_its_japanese_description_as_label():
    company_pages = [
        "会社情報です。",
        "半導体製造工場の安定稼働を支える高精度搬送システム。",
        "DIGITALIZATION IoT・デジタル化支援生産ラインの自動化設備や搬送システム、ロボットシステムを活用し、生産効率の向上と省人化を実現します。",
    ]
    page_text, source_urls = make_page_text(company_pages)
    semi_quote = "半導体製造工場の安定稼働を支える高精度搬送システム。"
    digital_quote = company_pages[2]
    report = validate_report_citations(
        "## 会社の事業\n## 主なサービス\n"
        f"- 半導体製造工場の:「{semi_quote}」[出典2]\n"
        f"- DIGITALIZATION:「{digital_quote}」[出典3]\n"
        "## 顧客・対象市場\n"
        "## 企業規模・事業特性\n## STREAM Xとの接点",
        page_text,
        source_urls,
        company_name="第一施設工業株式会社",
    )
    services = report.split("## 主なサービス", 1)[1].split("\n## ", 1)[0]

    assert "IoT・デジタル化支援:" in services
    assert "DIGITALIZATION:" not in services
    assert "「DIGITALIZATION IoT" not in services
    assert "半導体工場向け搬送システム:" not in services
    assert "半導体製造工場の:" not in services


def test_dated_equity_investment_headline_is_connected_to_its_official_article():
    from datetime import date, timedelta

    published = (date.today() - timedelta(days=20)).strftime("%Y.%m.%d")
    headline = "DAIICHI TECH SINGAPORE PTE.LTD.への出資のお知らせ"
    article = (
        f"{published} {headline}\n"
        "当社は7月7日、シンガポールに本社を置くDAIICHI TECH SINGAPORE PTE.LTD.へ出資したことをお知らせいたします。\n"
        "同社とはこれまで、当社の販売代理店として協力関係を築いてきましたが、資本関係を結ぶことにより連携を強化しつつ、シンガポールをはじめとする東南アジア地域におけるお客様へのサービス体制を向上させてまいります。"
    )
    source_urls = [
        "https://sample.example/about/",
        "https://sample.example/news/",
        "https://sample.example/news/64/",
    ]
    page_text = "\n\n".join(
        f"【出典番号: 出典{index} / URL: {url}】\n{body}"
        for index, (url, body) in enumerate(
            zip(
                source_urls,
                ["株式会社サンプルの会社概要です。", f"{published}\n{headline}", article],
            ),
            start=1,
        )
    )
    generated_report = (
        "## 会社の事業\n## 主なサービス\n## 顧客・対象市場\n"
        "## 新規事業・最近の動き\n## 企業規模・導入実績・事業特性\n## STREAM Xとの接点"
    )
    report = validate_report_citations(
        generated_report,
        page_text,
        "\n".join(source_urls),
        company_name="株式会社サンプル",
    )

    recent = report.split("## 新規事業・最近の動き", 1)[1].split("\n## ", 1)[0]
    assert recent.count("公式ニュース一覧に") == 1
    assert headline in recent
    assert "出資したことをお知らせいたします" in recent
    assert "発表された目的" in recent
    assert "東南アジア地域におけるお客様へのサービス体制を向上" in recent
    assert "発表後の実行状況や効果" in recent
    assert f"[出典2]({source_urls[1]})" in recent
    assert f"[出典3]({source_urls[2]})" in recent
