"""Optional real-site check; --analyze makes one Gemini API request per readable site."""

import argparse
import json
import re
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from google import genai
from google.genai import types

from analysis_core import (
    STREAM_X_PRODUCT_EVIDENCE,
    make_prompt,
    validate_report_citations,
)
from site_fetcher import fetch_company_pages, fetch_public_page


CASES_PATH = ROOT / "scripts" / "live_site_cases.json"
RESULTS_PATH = ROOT / "validation" / "live_site_results.json"
MODEL_NAME = "gemini-3.5-flash-lite"


def _normalize_quote(value):
    value = re.sub(r"\s+", " ", value).strip()
    japanese = r"\u3040-\u30ff\u3400-\u9fff\u3000-\u303f"
    value = re.sub(rf"(?<=[{japanese}])\s+", "", value)
    value = re.sub(rf"\s+(?=[{japanese}])", "", value)
    value = re.sub(
        r"外部サイトを新しいウィンドウ[、,]?またはタブで開きます。?", "", value
    )
    return re.sub(r"新しいウィンドウ[、,]?またはタブで開きます。?", "", value)


def _audit_stream_x_source(page_text, actual_url, expected_source):
    """Check the fetched STREAM X page against its configured source and quotes."""
    page_body = _normalize_quote(page_text or "")
    expected_url = expected_source["url"]
    quote_checks = [
        {
            "quote": quote,
            "exists_on_page": _normalize_quote(quote) in page_body,
        }
        for quote in expected_source["quotes"]
    ]
    return {
        "actual_url": actual_url or None,
        "expected_url": expected_url,
        "url_matches_expected": bool(actual_url)
        and actual_url.rstrip("/") == expected_url.rstrip("/"),
        "quote_checks": quote_checks,
        "all_expected_quotes_found": bool(page_body)
        and all(item["exists_on_page"] for item in quote_checks),
    }


def _source_bodies(evidence_text):
    parts = re.split(r"【出典番号: 出典(\d+) / URL: [^】]+】", evidence_text)
    return {
        int(parts[index]): _normalize_quote(parts[index + 1])
        for index in range(1, len(parts), 2)
        if index + 1 < len(parts)
    }


def _source_page_titles(page_text):
    result = []
    for line in page_text.splitlines():
        if not line.startswith("【出典番号:") or " / URL: " not in line:
            continue
        marker = line.strip("【】")
        _, remainder = marker.split(" / URL: ", 1)
        if " / ページ名: " in remainder:
            url, title = remainder.split(" / ページ名: ", 1)
        else:
            url, title = remainder, ""
        result.append({"url": url, "title": title})
    return result


def _audit_report(report, evidence_text, source_urls_text):
    bodies = _source_bodies(evidence_text)
    source_urls = source_urls_text.splitlines()
    citations = []
    citation_pattern = re.compile(r"\[出典(\d+)\]\((https?://[^)]+)\)")

    def evidence_quote_before(citation_start):
        """Extract the balanced Japanese quote immediately before a source link.

        Product names and examples can contain their own 「...」 earlier in a
        sentence. Scanning backward from the cited link avoids treating those
        as the evidence quote and supports nested Japanese quote marks.
        """
        cursor = citation_start
        while cursor and report[cursor - 1].isspace():
            cursor -= 1
        if cursor == 0 or report[cursor - 1] != "」":
            return None
        depth = 0
        for index in range(cursor - 1, -1, -1):
            if report[index] == "」":
                depth += 1
            elif report[index] == "「":
                depth -= 1
                if depth == 0:
                    return report[index + 1:cursor - 1]
        return None

    for match in citation_pattern.finditer(report):
        number = int(match.group(1))
        linked_url = match.group(2)
        quote = evidence_quote_before(match.start())
        if quote is None:
            continue
        expected_url = source_urls[number - 1] if 0 < number <= len(source_urls) else None
        body = bodies.get(number, "")
        normalized_quote = _normalize_quote(quote)
        citations.append(
            {
                "source_number": number,
                "url_matches_number": linked_url == expected_url,
                "quote_exists_on_linked_page": bool(normalized_quote and normalized_quote in body),
                "url": linked_url,
                "quote": quote,
            }
        )

    unknown_terms = ("不明", "分かりません", "確認できません", "未確認", "記載がない")
    unknown_line_patterns = (
        re.compile(
            r"^[-*]\s*(?:顧客層|対象|公式ページに記載された対象|"
            r"業界(?:・利用現場)?|企業規模|代表者|新規事業・最近の動き|"
            r"公開導入実績|公開導入事例|導入実績の数値|事業特性|リスト作成ニーズ・ツール利用状況)"
            r"\s*[:：]\s*(?:確認したページからは分かりません|"
            r"公開情報からは分かりません|不明)(?:[。.]|$)"
        ),
        re.compile(
            r"^[-*]\s*(?:確認したページからは|確認した企業ページから|確認した公式ページからは|"
            r"公開情報からは|公開ページからは)"
            r"[^。]*?(?:分かりません|確認できませんでした|判断できませんでした)[。.]?$"
        ),
        re.compile(
            r"^[-*]\s*STREAM Xの公式ページから根拠を取得できなかったため、"
            r"企業との接点は判断できませんでした[。.]?$"
        ),
    )
    uncited_claim_lines = []
    service_quality_issues = []
    in_service_section = False
    generic_service_labels = {
        "within", "together", "through", "each", "both", "for", "in",
        "our", "they", "here", "there", "this", "these", "a", "an", "the",
        "また、", "また", "service", "additionally",
    }
    for line in report.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            if stripped.startswith("## "):
                in_service_section = stripped[3:].strip() == "主なサービス"
            continue
        if in_service_section and re.search(
            r"(?:確認したページからは|公開情報からは).{0,12}(?:分かりません|分からない|不明).{0,100}"
            r"「.*」\[出典\d+\]\(https?://",
            stripped,
        ):
            service_quality_issues.append({"type": "unknown_with_service_quote", "line": stripped})
        if in_service_section and re.search(
            r"新しいウィンドウ|外部サイトを開きます|適応製品かんたんチェック",
            stripped,
        ):
            service_quality_issues.append({"type": "navigation_or_accessibility_text", "line": stripped})
        if in_service_section:
            label_match = re.match(
                r"^\s*[-*]?\s*(?:\d+[.)、]?\s*)?([^:：「」]{1,45})\s*[:：]",
                stripped,
            )
            if label_match:
                label = label_match.group(1).strip(" -*\t.,;:：")
                if (
                    label.lower() in generic_service_labels
                    or re.fullmatch(r"[a-z][a-z,-]*(?:\s+[a-z][a-z,-]*)+", label)
                ):
                    service_quality_issues.append({"type": "generic_service_label", "line": stripped})
        if re.search(
            r"「.*」(?:と記載されています)?\[出典\d+\]\(https?://",
            stripped,
        ):
            continue
        if any(pattern.search(stripped) for pattern in unknown_line_patterns):
            continue
        uncited_claim_lines.append(stripped)

    required_sections = (
        "会社の事業", "代表者", "主なサービス", "顧客・対象市場",
        "新規事業・最近の動き",
        "企業規模・導入実績・事業特性", "STREAM Xとの接点",
    )
    missing_sections = [
        heading for heading in required_sections
        if f"## {heading}" not in report
    ]

    def section_content(title):
        lines = report.splitlines()
        start = next(
            (index for index, line in enumerate(lines) if line.strip() == f"## {title}"),
            None,
        )
        if start is None:
            return []
        end = next(
            (index for index in range(start + 1, len(lines)) if lines[index].strip().startswith("## ")),
            len(lines),
        )
        return [line.strip() for line in lines[start + 1:end] if line.strip()]

    def line_status(line):
        if re.search(r"「.*」(?:と記載されています)?\[出典\d+\]\(https?://[^)]+\)", line):
            return "quoted"
        text = re.sub(r"^[-*]\s*", "", line).strip()
        explicit_unknown = re.match(
            r"^(?:[^:：]{1,35}[:：]\s*)?"
            r"(?:(?:確認したページ|確認した公式ページ|公開情報|公開ページ)からは\s*[,、]?)?"
            r"(?:分かりません|分からない|不明|確認できませんでした|判断できませんでした)"
            r"[。.]?$",
            text,
        )
        unknown_absence_statement = re.match(
            r"^(?:公開情報|公開ページ|確認したページ|確認した企業ページ|確認した公式ページ)からは?\s*[,、].*"
            r"(?:分かりません|分からない|不明|確認できませんでした|判断できませんでした)[。.]?$",
            text,
        )
        deterministic_stream_x_unknown = re.match(
            r"^(?:STREAM Xの公式ページから根拠を取得できなかったため、"
            r"企業との接点は判断できませんでした|"
            r"確認した企業ページから、STREAM Xと結びつく"
            r"事業・対象市場の情報を確認できませんでした)[。.]?$",
            text,
        )
        if explicit_unknown or unknown_absence_statement or deterministic_stream_x_unknown:
            return "explicit_unknown"
        return "missing_or_unsupported"

    def content_status(lines):
        if not lines:
            return "missing_or_unsupported"
        statuses = {line_status(line) for line in lines}
        if len(statuses) == 1:
            return statuses.pop()
        return "mixed_or_unsupported"

    def field_status(section, labels):
        label_pattern = re.compile(
            r"^[-*]?\s*(?:" + "|".join(re.escape(label) for label in labels) + r")\s*[:：]"
        )
        matching_lines = [line for line in section_content(section) if label_pattern.search(line)]
        return content_status(matching_lines)

    field_checks = {
        "company_business": content_status([
            line for line in section_content("会社の事業")
            if "公式ページ記載の会社名" not in line
        ]),
        "representative": field_status("代表者", ("代表者",)),
        "main_services": content_status(section_content("主なサービス")),
        "customer_type": field_status("顧客・対象市場", ("顧客層", "公式ページに記載された対象", "対象顧客")),
        "industry": field_status(
            "顧客・対象市場",
            ("業界", "業界・利用現場", "導入業界・利用現場の記載"),
        ),
        "company_size": field_status("企業規模・導入実績・事業特性", ("企業規模",)),
        "adoption_record": field_status(
            "企業規模・導入実績・事業特性",
            ("公開導入実績", "サービス導入実績", "導入実績の数値"),
        ),
        "adoption_case": field_status(
            "企業規模・導入実績・事業特性",
            ("公開導入事例",),
        ),
        "business_trait": field_status("企業規模・導入実績・事業特性", ("事業特性",)),
        "new_business_activity": content_status(section_content("新規事業・最近の動き")),
        "stream_x_fit": content_status(section_content("STREAM Xとの接点")),
    }
    all_key_fields_supported_or_unknown = all(
        status in {"quoted", "explicit_unknown"}
        for status in field_checks.values()
    )

    service_lines = []
    in_service_section = False
    for line in report.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            in_service_section = stripped[3:].strip() == "主なサービス"
            continue
        if in_service_section and re.match(r"^(?:[-*]|\d+[.)、])\s*", stripped):
            if not re.search(r"分からない|分かりません|確認できません", stripped):
                service_lines.append(stripped)
    if len(service_lines) > 4:
        service_quality_issues.append({
            "type": "too_many_service_items",
            "count": len(service_lines),
        })
    return {
        "citation_count": len(citations),
        "all_citations_link_to_numbered_page": all(item["url_matches_number"] for item in citations),
        "all_quotes_exist_on_linked_page": all(item["quote_exists_on_linked_page"] for item in citations),
        "uncited_claim_lines": uncited_claim_lines,
        "all_claim_lines_cited_or_explicitly_unknown": not uncited_claim_lines,
        "service_quality_issues": service_quality_issues,
        "all_service_lines_pass_basic_quality_checks": not service_quality_issues,
        "service_item_count": len(service_lines),
        "at_most_four_services": len(service_lines) <= 4,
        "missing_required_sections": missing_sections,
        "unknown_information_marked": any(term in report for term in unknown_terms),
        "field_checks": field_checks,
        "all_key_fields_supported_or_unknown": all_key_fields_supported_or_unknown,
        "citations": citations,
    }


def _get_api_key():
    secrets_path = ROOT / ".streamlit" / "secrets.toml"
    secrets = tomllib.loads(secrets_path.read_text(encoding="utf-8"))
    api_key = str(secrets.get("GEMINI_API_KEY", "")).strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY was not found in .streamlit/secrets.toml")
    return api_key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=CASES_PATH, help="JSON file with live-site test cases")
    parser.add_argument("--results", type=Path, default=RESULTS_PATH, help="JSON output file for audit results")
    parser.add_argument("--analyze", action="store_true", help="Call Gemini for each readable site")
    parser.add_argument(
        "--audit-existing",
        action="store_true",
        help="Refetch pages and audit saved reports without calling Gemini",
    )
    parser.add_argument(
        "--revalidate-existing",
        action="store_true",
        help="Refetch pages and reapply current report checks to saved Gemini responses",
    )
    args = parser.parse_args()
    if sum((args.analyze, args.audit_existing, args.revalidate_existing)) > 1:
        parser.error("Choose only one of --analyze, --audit-existing, or --revalidate-existing")

    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    stream_x_source_url = STREAM_X_PRODUCT_EVIDENCE[0]["url"]
    try:
        stream_x_page_text, stream_x_source_url, stream_x_page_title = fetch_public_page(
            stream_x_source_url,
            timeout=(3, 5),
        )
        stream_x_source_status = "success" if stream_x_page_text else "no_useful_text"
    except Exception as error:
        stream_x_page_text = ""
        stream_x_page_title = ""
        stream_x_source_status = type(error).__name__
    stream_x_source_audit = _audit_stream_x_source(
        stream_x_page_text,
        stream_x_source_url if stream_x_page_text else None,
        STREAM_X_PRODUCT_EVIDENCE[0],
    )

    existing_results = {}
    if (args.audit_existing or args.revalidate_existing) and args.results.exists():
        if args.results.exists():
            existing_results = {
                (item.get("company"), item.get("url")): item
                for item in json.loads(args.results.read_text(encoding="utf-8"))
            }
    client = None
    if args.analyze:
        client = genai.Client(
            api_key=_get_api_key(),
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(attempts=2)
            ),
        )

    args.results.parent.mkdir(parents=True, exist_ok=True)
    results = []
    for case in cases:
        previous = existing_results.get((case["company"], case["url"]), {})
        item = {**previous, **case, "retrieval": "pending"}
        item["stream_x_source_status"] = stream_x_source_status
        item["stream_x_source_url"] = stream_x_source_url
        item["stream_x_source_title"] = stream_x_page_title
        item["stream_x_source_audit"] = stream_x_source_audit
        started = time.perf_counter()
        try:
            page_text, source_urls = fetch_company_pages(case["url"])
            item["fetch_seconds"] = round(time.perf_counter() - started, 2)
            item["source_urls"] = source_urls.splitlines() if source_urls else []
            item["source_pages"] = _source_page_titles(page_text)
            item["retrieved_chars"] = len(page_text)
            item["retrieval"] = "success" if page_text else "no_useful_text"
            path_groups = case.get("expected_page_path_groups", [])
            item["expected_pages_found"] = all(
                any(
                    term.lower() in page_url.lower()
                    for term in group
                    for page_url in item["source_urls"]
                )
                for group in path_groups
            ) if path_groups else None
            item["missing_expected_page_groups"] = [
                group for group in path_groups
                if not any(
                    term.lower() in page_url.lower()
                    for term in group
                    for page_url in item["source_urls"]
                )
            ]
        except Exception as error:
            item["retrieval"] = "error"
            item["error_type"] = type(error).__name__
            results.append(item)
            args.results.write_text(
                json.dumps(results, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            print(json.dumps({
                "company": case["company"],
                "case": case["case"],
                "retrieval": item["retrieval"],
                "error_type": item.get("error_type"),
            }, ensure_ascii=True))
            continue

        if page_text and args.audit_existing:
            if item.get("report"):
                _, evidence_text, numbered_urls = make_prompt(
                    case["company"],
                    page_text,
                    source_urls,
                    stream_x_page_text=stream_x_page_text,
                    stream_x_source_url=stream_x_source_url,
                    company_address=case.get("address", ""),
                )
                item["audit"] = _audit_report(
                    item["report"], evidence_text, numbered_urls
                )
            else:
                item["audit"] = {}
        elif page_text and args.revalidate_existing:
            if item.get("raw_report"):
                _, evidence_text, numbered_urls = make_prompt(
                    case["company"],
                    page_text,
                    source_urls,
                    stream_x_page_text=stream_x_page_text,
                    stream_x_source_url=stream_x_source_url,
                    company_address=case.get("address", ""),
                )
                item["report"] = validate_report_citations(
                    item["raw_report"], evidence_text, numbered_urls,
                    company_name=case["company"],
                )
                item["audit"] = _audit_report(
                    item["report"], evidence_text, numbered_urls
                )
            else:
                item["audit"] = {}
        elif page_text and client:
            try:
                prompt, evidence_text, numbered_urls = make_prompt(
                    case["company"],
                    page_text,
                    source_urls,
                    stream_x_page_text=stream_x_page_text,
                    stream_x_source_url=stream_x_source_url,
                    company_address=case.get("address", ""),
                )
                analysis_started = time.perf_counter()
                response = client.models.generate_content(
                    model=MODEL_NAME,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        max_output_tokens=900,
                        temperature=0,
                    ),
                )
                raw_report = response.text or ""
                final_report = validate_report_citations(
                    raw_report, evidence_text, numbered_urls,
                    company_name=case["company"],
                )
                item["analysis_seconds"] = round(time.perf_counter() - analysis_started, 2)
                item["raw_report"] = raw_report
                item["report"] = final_report
                item["audit"] = _audit_report(final_report, evidence_text, numbered_urls)
            except Exception as error:
                item["analysis_error_type"] = type(error).__name__
        results.append(item)
        args.results.write_text(
            json.dumps(results, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(json.dumps({
            "company": case["company"],
            "case": case["case"],
            "retrieval": item["retrieval"],
            "fetch_seconds": item.get("fetch_seconds"),
            "pages": item.get("source_urls", []),
            "page_titles": item.get("source_pages", []),
            "expected_pages_found": item.get("expected_pages_found"),
            "missing_expected_page_groups": item.get("missing_expected_page_groups", []),
            "retrieved_chars": item.get("retrieved_chars"),
            "analysis_seconds": item.get("analysis_seconds"),
            "audit": {
                key: value
                for key, value in item.get("audit", {}).items()
                if key != "citations"
            },
            "error_type": item.get("error_type"),
            "analysis_error_type": item.get("analysis_error_type"),
            "stream_x_source_status": item.get("stream_x_source_status"),
            "stream_x_source_audit": item.get("stream_x_source_audit"),
        }, ensure_ascii=True))


if __name__ == "__main__":
    main()
