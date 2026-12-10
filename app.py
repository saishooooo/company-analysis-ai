import streamlit as st
import requests
import re
import os
from collections import Counter
from urllib.parse import urlparse
from google import genai
from google.genai import types
import sqlite3
import pymysql
from datetime import datetime
from pathlib import Path
import time
from site_fetcher import fetch_company_pages, fetch_public_page
from analysis_core import (
    STREAM_X_PRODUCT_EVIDENCE,
    STREAM_X_PRODUCT_PROFILE,
    make_prompt,
    validate_report_citations,
)
from company_search import find_official_site_candidates
USAGE_DB_PATH = Path(__file__).with_name("usage_history.db")


def uses_mysql():
    if os.environ.get("COMPANY_AI_DB_INSTANCE"):
        return True
    database_config = st.secrets.get("database", {})
    return bool(database_config.get("instance_connection_name"))


def connect_mysql():
    database_config = st.secrets.get("database", {})
    instance_connection_name = os.environ.get(
        "COMPANY_AI_DB_INSTANCE",
        database_config.get("instance_connection_name", ""),
    )
    return pymysql.connect(
        unix_socket=f"/cloudsql/{instance_connection_name}",
        user=os.environ.get(
            "COMPANY_AI_DB_USER", database_config.get("user", "")
        ),
        password=os.environ.get(
            "COMPANY_AI_DB_PASSWORD", database_config.get("password", "")
        ),
        database=os.environ.get(
            "COMPANY_AI_DB_NAME", database_config.get("name", "")
        ),
        charset="utf8mb4",
        connect_timeout=10,
        read_timeout=10,
        write_timeout=10,
        cursorclass=pymysql.cursors.DictCursor,
    )


def init_usage_db():
    if uses_mysql():
        connection = connect_mysql()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    CREATE TABLE IF NOT EXISTS usage_history (
                        id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                        used_at VARCHAR(40) NOT NULL,
                        user_email VARCHAR(320) NOT NULL,
                        company_name VARCHAR(512),
                        company_url TEXT NOT NULL,
                        status VARCHAR(100) NOT NULL DEFAULT 'unknown',
                        duration_seconds DOUBLE NOT NULL DEFAULT 0,
                        processing_stage VARCHAR(100),
                        error_type VARCHAR(100),
                        fetch_seconds DOUBLE NOT NULL DEFAULT 0,
                        ai_seconds DOUBLE NOT NULL DEFAULT 0,
                        INDEX idx_usage_history_status (status),
                        INDEX idx_usage_history_used_at (used_at)
                    ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
                    """
                )
                cursor.execute("SHOW COLUMNS FROM usage_history")
                columns = {row["Field"] for row in cursor.fetchall()}
                new_columns = {
                    "processing_stage": "VARCHAR(100) NULL",
                    "error_type": "VARCHAR(100) NULL",
                    "fetch_seconds": "DOUBLE NOT NULL DEFAULT 0",
                    "ai_seconds": "DOUBLE NOT NULL DEFAULT 0",
                }
                for column, column_type in new_columns.items():
                    if column not in columns:
                        cursor.execute(
                            f"ALTER TABLE usage_history "
                            f"ADD COLUMN {column} {column_type}"
                        )
            connection.commit()
        finally:
            connection.close()
        return

    with sqlite3.connect(USAGE_DB_PATH) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS usage_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                used_at TEXT NOT NULL,
                user_email TEXT NOT NULL,
                company_name TEXT,
                company_url TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'unknown',
                duration_seconds REAL NOT NULL DEFAULT 0,
                processing_stage TEXT,
                error_type TEXT,
                fetch_seconds REAL NOT NULL DEFAULT 0,
                ai_seconds REAL NOT NULL DEFAULT 0
            )
            """
        )

        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(usage_history)"
            ).fetchall()
        }
        if "status" not in columns:
            connection.execute(
                "ALTER TABLE usage_history "
                "ADD COLUMN status TEXT NOT NULL DEFAULT 'unknown'"
            )
        if "duration_seconds" not in columns:
            connection.execute(
                "ALTER TABLE usage_history "
                "ADD COLUMN duration_seconds REAL NOT NULL DEFAULT 0"
            )
        for column, column_type in {
            "processing_stage": "TEXT",
            "error_type": "TEXT",
            "fetch_seconds": "REAL NOT NULL DEFAULT 0",
            "ai_seconds": "REAL NOT NULL DEFAULT 0",
        }.items():
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE usage_history ADD COLUMN {column} {column_type}"
                )


def save_usage_history(
    user_email,
    company_name,
    company_url,
    status,
    duration_seconds,
    processing_stage,
    error_type,
    fetch_seconds,
    ai_seconds,
):
    used_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    values = (
        used_at,
        user_email,
        (company_name or "").strip(),
        (company_url or "").strip(),
        status,
        round(duration_seconds, 2),
        processing_stage,
        error_type,
        round(fetch_seconds, 2),
        round(ai_seconds, 2),
    )

    if uses_mysql():
        connection = connect_mysql()
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO usage_history (
                        used_at, user_email, company_name, company_url, status,
                        duration_seconds, processing_stage, error_type,
                        fetch_seconds, ai_seconds
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    values,
                )
            connection.commit()
        finally:
            connection.close()
        return

    with sqlite3.connect(USAGE_DB_PATH) as connection:
        connection.execute(
            """
            INSERT INTO usage_history
                (used_at, user_email, company_name, company_url, status,
                 duration_seconds, processing_stage, error_type,
                 fetch_seconds, ai_seconds)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )


def get_usage_history():
    query = """
        SELECT used_at, user_email, company_name, company_url, status,
               duration_seconds, processing_stage, error_type,
               fetch_seconds, ai_seconds
        FROM usage_history
        ORDER BY id DESC
        LIMIT 500
    """

    if uses_mysql():
        connection = connect_mysql()
        try:
            with connection.cursor() as cursor:
                cursor.execute(query)
                rows = cursor.fetchall()
        finally:
            connection.close()

        return [
            {
                "利用日時": row["used_at"],
                "利用者": row["user_email"],
                "企業名": row["company_name"],
                "企業URL": row["company_url"],
                "結果": row["status"],
                "処理時間（秒）": row["duration_seconds"],
                "処理段階": row["processing_stage"],
                "エラー種別": row["error_type"],
                "ページ取得（秒）": row["fetch_seconds"],
                "AI分析（秒）": row["ai_seconds"],
            }
            for row in rows
        ]

    with sqlite3.connect(USAGE_DB_PATH) as connection:
        rows = connection.execute(query).fetchall()

    return [
        {
            "利用日時": row[0],
            "利用者": row[1],
            "企業名": row[2],
            "企業URL": row[3],
            "結果": row[4],
            "処理時間（秒）": row[5],
            "処理段階": row[6],
            "エラー種別": row[7],
            "ページ取得（秒）": row[8],
            "AI分析（秒）": row[9],
        }
        for row in rows
    ]


# Googleログインしていない場合は、ログイン画面を表示する
if not st.user.is_logged_in:
    st.title("企業分析AI")
    if st.button("Googleでログイン"):
        st.login()
    st.stop()

# 許可されたメールアドレスか確認する
allowed_emails = {
    str(email).strip().lower()
    for email in st.secrets["access"]["allowed_emails"]
}
user_email = str(st.user.email).strip().lower()

if user_email not in allowed_emails:
    st.error("このGoogleアカウントは利用を許可されていません。")
    if st.button("ログアウトして別のアカウントに切り替える"):
        st.logout()
    st.stop()

# 利用履歴を見られる管理者アカウント
admin_emails = {
    str(email).strip().lower()
    for email in st.secrets["access"].get("admin_emails", [])
}

init_usage_db()
selected_page = "企業分析"

with st.sidebar:
    st.caption(f"ログイン中: {user_email}")
    if st.button("ログアウト"):
        st.logout()

    if user_email in admin_emails:
        selected_page = st.radio(
            "画面",
            ["企業分析", "利用履歴"],
        )

if selected_page == "利用履歴":
    st.title("利用履歴")
    history = get_usage_history()
    if history:
        success_count = sum(row["結果"] == "成功" for row in history)
        failure_count = len(history) - success_count
        average_seconds = sum(
            float(row["処理時間（秒）"] or 0) for row in history
        ) / len(history)
        average_fetch_seconds = sum(
            float(row["ページ取得（秒）"] or 0) for row in history
        ) / len(history)
        average_ai_seconds = sum(
            float(row["AI分析（秒）"] or 0) for row in history
        ) / len(history)

        metric_columns = st.columns(5)
        metric_columns[0].metric("直近500件の分析数", len(history))
        metric_columns[1].metric(
            "成功率",
            f"{success_count / len(history) * 100:.1f}%",
        )
        metric_columns[2].metric("平均合計", f"{average_seconds:.2f}秒")
        metric_columns[3].metric("平均ページ取得", f"{average_fetch_seconds:.2f}秒")
        metric_columns[4].metric("平均AI分析", f"{average_ai_seconds:.2f}秒")
        st.caption(
            "ページ取得とAI分析の時間差から、調査すべき工程の候補を見つけられます。"
            "平均値だけで原因は断定できないため、失敗内訳や個別ケースも確認してください。"
        )

        failures = [row for row in history if row["結果"] != "成功"]
        if failures:
            st.subheader("エラー・未完了の内訳")
            failure_counts = Counter(
                (
                    row["結果"],
                    row["処理段階"] or "記録なし",
                    row["エラー種別"] or "記録なし",
                )
                for row in failures
            )
            st.dataframe(
                [
                    {
                        "結果": result,
                        "処理段階": stage,
                        "エラー種別": error_type,
                        "件数": count,
                    }
                    for (result, stage, error_type), count
                    in failure_counts.most_common()
                ],
                hide_index=True,
                width="stretch",
            )

        st.dataframe(history, hide_index=True, width="stretch")
    else:
        st.info("まだ利用履歴はありません。")
    st.stop()

MODEL_NAME = "gemini-3.5-flash-lite"



st.title("企業分析AI")
st.write(
    "企業URL、または企業名と所在地から公式サイトを探し、"
    "事業内容や商品・サービス、STREAM Xとの接点を整理します。"
)
st.caption("企業の事実、公開情報からの適合性の推測、分からないことを分けて表示します。")
st.caption("名前・所在地検索では候補URLを表示します。会社名とドメインを確認してから分析してください。")

with st.expander("登録中の自社商材：STREAM X", expanded=True):
    st.markdown(STREAM_X_PRODUCT_PROFILE)
    st.caption("この説明は画面上では編集できません。")
    st.markdown(
        "公式情報: [営業リスト作成サービス](https://stream-data.co.jp/lp/c)"
    )

with st.form("company_lookup_form"):
    company_name = st.text_input("企業名（URLがない場合は入力）", key="company_name_input")
    company_url = st.text_input(
        "企業URL（分かる場合）",
        key="company_url_input",
        placeholder="https://example.co.jp/",
        help="入力があれば公式サイト検索を省略して直接分析します。",
    )
    company_address = st.text_input(
        "企業所在地（任意・同名企業の識別用）",
        key="company_address_input",
        placeholder="例：東京都千代田区",
        help="企業名から公式サイト候補を探すときに照合に使います。住所を事実として出力する場合は公式ページの根拠を確認します。",
    )
    lookup_submitted = st.form_submit_button(
        "公式サイトを探す／入力URLで分析",
        type="primary",
        width="stretch",
    )


FETCHER_CACHE_VERSION = 9
STREAM_X_PAGE_CACHE_VERSION = 1


@st.cache_data(ttl="1h", max_entries=100)
def get_page_text(url, fetcher_cache_version):
    return fetch_company_pages(url)


@st.cache_data(ttl="1h", max_entries=2)
def get_stream_x_page_text(source_url, cache_version):
    try:
        return fetch_public_page(source_url, timeout=(3, 5))
    except requests.RequestException:
        return "", source_url, ""


@st.cache_resource
def get_genai_client(api_key):
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=3)
        ),
    )


analysis_url = ""
analysis_requested = False
if lookup_submitted:
    st.session_state["company_search_candidates"] = []
    if company_url.strip():
        analysis_url = company_url.strip()
        analysis_requested = True
    elif not company_name.strip():
        st.warning("企業名または企業URLを入力してください。")
    else:
        api_key = st.secrets.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            st.error("APIキーが設定されていません。")
        else:
            try:
                with st.spinner("企業名と所在地から公式サイト候補を検索しています..."):
                    search_candidates = find_official_site_candidates(
                        get_genai_client(api_key),
                        company_name,
                        company_address,
                    )
                st.session_state["company_search_candidates"] = search_candidates
                st.session_state["company_search_name"] = company_name.strip()
                st.session_state["company_search_address"] = company_address.strip()
                if search_candidates:
                    st.success("公式サイト候補が見つかりました。会社名・ドメインを確認してください。")
                else:
                    st.info("引用元を確認できる公式サイト候補が見つかりませんでした。URLを直接入力してください。")
            except Exception as error:
                st.error("公式サイトを検索できませんでした。企業URLを直接入力してお試しください。")
                st.caption(f"エラーの種類：{type(error).__name__}")

search_candidates = st.session_state.get("company_search_candidates", [])
if search_candidates:
    selected_candidate = st.selectbox(
        "分析する公式サイト候補を選択",
        search_candidates,
        format_func=lambda item: f"{item['title']} — {item['url']}",
        key="selected_company_site_candidate",
    )
    st.caption("検索結果から取得した候補です。入力した企業名・所在地と一致することを確認してください。")
    st.markdown(f"候補ページ: [{selected_candidate['url']}]({selected_candidate['url']})")
    if st.button("選択した候補を分析", key="analyze_selected_candidate", type="primary"):
        analysis_url = selected_candidate["url"]
        company_name = st.session_state.get("company_search_name", company_name).strip()
        company_address = st.session_state.get("company_search_address", company_address).strip()
        analysis_requested = True


if analysis_requested:
    company_url = analysis_url
    started_at = time.perf_counter()
    status = "入力エラー"
    processing_stage = "入力確認"
    error_type = ""
    fetch_seconds = 0.0
    gemini_seconds = 0.0
    fetch_started_at = None
    gemini_started_at = None

    try:
        if not company_name and not company_url:
            st.warning("企業名か企業URLを入力してください。")

        else:
            parsed_url = urlparse(company_url.strip())

            if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                status = "URL形式エラー"
                st.warning("URLは https:// または http:// から入力してください。")

            else:
                try:
                    processing_stage = "企業サイトの取得"
                    fetch_started_at = time.perf_counter()
                    page_text, source_urls = get_page_text(
                        company_url.strip(),
                        FETCHER_CACHE_VERSION,
                    )
                    if page_text and STREAM_X_PRODUCT_EVIDENCE:
                        processing_stage = "STREAM X情報の取得"
                        product_page_text, product_page_url, _ = get_stream_x_page_text(
                            STREAM_X_PRODUCT_EVIDENCE[0]["url"],
                            STREAM_X_PAGE_CACHE_VERSION,
                        )
                    else:
                        product_page_text, product_page_url = "", ""
                    fetch_seconds = time.perf_counter() - fetch_started_at

                    st.subheader("取得した公開情報")

                    if page_text:
                        with st.expander("取得した本文を確認"):
                            st.text(page_text)

                        st.caption(f"企業情報の出典URL：\n{source_urls}")
                        st.caption(
                            "STREAM X公式情報の出典URL：\n"
                            f"{product_page_url or STREAM_X_PRODUCT_EVIDENCE[0]['url']}"
                        )
                        if not product_page_text:
                            st.caption(
                                "STREAM X公式ページを取得できなかったため、"
                                "商材との接点は引用付きで判断できない場合があります。"
                            )
                    else:
                        status = "本文取得なし"
                        st.warning("ページから文章を取得できませんでした。")

                    if page_text:
                        api_key = st.secrets.get("GEMINI_API_KEY", "").strip()

                        if not api_key:
                            status = "APIキー未設定"
                            st.error("APIキーが設定されていません。")
                        else:
                            processing_stage = "分析用データの準備"
                            prompt, evidence_text, report_source_urls = make_prompt(
                                company_name,
                                page_text,
                                source_urls,
                                stream_x_page_text=product_page_text,
                                stream_x_source_url=product_page_url,
                                company_address=company_address,
                            )

                            try:
                                processing_stage = "Gemini分析"
                                gemini_started_at = time.perf_counter()
                                with st.spinner("Geminiが企業情報を分析しています..."):
                                    client = get_genai_client(api_key)
                                    result = client.models.generate_content(
                                        model=MODEL_NAME,
                                        contents=prompt,
                                        config=types.GenerateContentConfig(max_output_tokens=1000),
                                    )
                                gemini_seconds = time.perf_counter() - gemini_started_at

                                st.subheader(
                                    f"{company_name.strip() or '入力URLの企業'}の分析"
                                )
                                report_text = ""

                                if result.text:
                                    report_text = validate_report_citations(
                                        result.text,
                                        evidence_text,
                                        report_source_urls,
                                        company_name=company_name,
                                    )
                                    if report_text:
                                        status = "成功"
                                        st.markdown(report_text)
                                    else:
                                        status = "根拠確認できる記述なし"
                                        st.warning(
                                            "取得情報と出典を照合できる分析結果がありませんでした。"
                                            "別の公式ページで再度お試しください。"
                                        )
                                else:
                                    status = "AI結果なし"
                                    st.warning("AIから文章を受け取れませんでした。")

                                if report_text and "推測" in report_text:
                                    st.caption("推測を含みます。根拠と出典を確認してください。")
                                st.caption(
                                    f"ページ取得：{fetch_seconds:.2f}秒 / "
                                    f"AI分析：{gemini_seconds:.2f}秒"
                                )

                            except Exception as error:
                                status = "Gemini APIエラー"
                                error_type = type(error).__name__
                                if gemini_started_at is not None:
                                    gemini_seconds = (
                                        time.perf_counter() - gemini_started_at
                                    )
                                st.error(
                                    "Gemini APIを呼び出せませんでした。時間をおいて再試行してください。"
                                )
                                st.caption(f"エラーの種類：{type(error).__name__}")

                except requests.RequestException as error:
                    status = "ページ取得エラー"
                    error_type = type(error).__name__
                    if fetch_started_at is not None:
                        fetch_seconds = time.perf_counter() - fetch_started_at
                    st.warning(
                        "ページを取得できませんでした。"
                        "URLやサイトのアクセス制限を確認してください。"
                    )

    except Exception as error:
        status = "予期しないエラー"
        error_type = type(error).__name__
        st.error("分析処理中にエラーが発生しました。")
        st.caption(
            f"処理段階：{processing_stage} / "
            f"エラーの種類：{type(error).__name__}"
        )

    finally:
        duration_seconds = time.perf_counter() - started_at
        try:
            save_usage_history(
                user_email,
                company_name,
                company_url,
                status,
                duration_seconds,
                processing_stage,
                error_type,
                fetch_seconds,
                gemini_seconds,
            )
        except (sqlite3.Error, pymysql.MySQLError):
            st.warning("利用履歴を保存できませんでした。")
