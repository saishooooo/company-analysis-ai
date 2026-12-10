# 企業分析AI

企業の公式サイトを複数ページ確認し、事業・サービス・対象市場・代表者・最近の事業発表を、根拠ページへの引用とともに整理するStreamlitアプリです。固定したSTREAM Xの商品情報との接点も、確認できた事実と推測を分けて表示します。

このリポジトリは実習・ポートフォリオ用の試作品です。会社での利用許可、運用体制、保存期間などが決定済みであることを示すものではありません。

## 主な機能

- 企業URLを直接入力して分析
- 企業名と所在地から公式サイト候補を検索し、ドメインを人が確認してから分析
- 公式サイト内の会社概要、サービス、事業、ニュースなどのページを追加取得（最大10ページ）
- 事業概要、主なサービス、顧客・対象業界、代表者、公開された最近の事業活動を整理
- 各記述に出典ページと短い引用を付け、分からない情報は不明とする
- STREAM Xとの接点を、公開情報からの仮説として事実と分離
- Googleログインと許可メールアドレス制限
- 管理者向けの利用履歴画面（Cloud SQL MySQL／ローカルSQLite）
- URL取得時の公開IP確認、転送先の再検証、取得数・本文サイズ・時間の制限

## 処理の流れ

```mermaid
flowchart LR
    A[企業URL または 企業名と所在地] --> B[公式サイト候補の検索]
    B --> C[候補ドメインを利用者が確認]
    C --> D[公式サイト内の関連ページを取得]
    D --> E[Geminiで引用付き分析]
    E --> F[引用・URLの検査]
    F --> G[事実・推測・不明を表示]
    H[固定STREAM X説明] --> E
```

## Windowsでの起動

Python 3.13を使う例です。PowerShellでプロジェクトフォルダを開いて実行します。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .streamlit\secrets.example.toml .streamlit\secrets.toml
```

`.streamlit/secrets.toml`を開き、Google OAuthとGeminiの値、および利用を許可するメールアドレスを設定します。実際の値をソースコード、README、GitHubへ貼り付けないでください。

```powershell
streamlit run app.py
```

OAuthクライアントには、実行環境に合うリダイレクトURIをGoogle Cloud側でも設定します。ローカル起動の例は `http://localhost:8501/oauth2callback` です。

## 設定項目

`.streamlit/secrets.example.toml`に、以下の項目名だけを記載しています。

- `GEMINI_API_KEY`: Gemini APIキー
- `[auth]`: Google OAuthクライアント、Cookie署名用の秘密値、リダイレクトURI、GoogleのOpenID ConnectメタデータURL
- `[access].allowed_emails`: ログインを許可するメールアドレス
- `[access].admin_emails`: 利用履歴画面を開ける管理者メールアドレス

アプリは秘密値を読み込むだけで、値を画面に表示しません。実環境のシークレットファイルと利用履歴データベースはGit管理対象外です。

## テスト

```powershell
python -m pytest -q
python -m compileall -q app.py analysis_core.py company_search.py site_fetcher.py
```

自動テストは、引用検査、サイト取得の制限、URL候補検索、画面の基本動作などを確認します。CIでは秘密情報や実サイトAPIを使わずにテストを実行します。

実サイトの確認方法と2026年12月9日の検証結果は [`docs/VALIDATION.md`](docs/VALIDATION.md) を参照してください。

## 構成

- `app.py`: Streamlit画面、ログイン制限、分析フロー
- `usage_history.py`: SQLite／MySQLの利用履歴保存、読み出し、90日を超えた履歴の削除
- `site_fetcher.py`: 公式サイト内の関連ページ取得と接続先チェック
- `company_search.py`: 企業名・所在地からの公式サイト候補検索
- `analysis_core.py`: 分析指示、STREAM Xの固定情報、引用の検査
- `tests/`: APIを使わない自動テスト
- `scripts/`: 実サイト検証用スクリプトと対象一覧
- `scripts/verify_cloud_sql.py`: Cloud Run Jobから一時データの書き込み・読み戻し・削除を確認するスクリプト

### 実行構成

- **画面とアプリ処理:** StreamlitとPythonを1つのアプリとして実行します。Reactの別フロントエンドや、独立したREST APIサーバーはありません。
- **公開環境:** DockerコンテナとしてGoogle Cloud Runで動かす構成です。
- **分析:** Pythonアプリが公開Webページを取得し、Gemini APIへ分析を依頼します。
- **利用履歴:** Cloud SQL接続設定があるとPyMySQLでMySQLを使い、設定がなければローカルSQLiteに保存します。保存対象は利用者、企業名・URL、処理結果や所要時間などの履歴情報です。分析レポート本文は履歴テーブルに保存しません。履歴は90日を保持期間とし、許可済み利用者がアプリを開いたときに期限切れ行を削除します。
- **秘密情報:** ローカルでは`.streamlit/secrets.toml`、クラウドでは実行環境の秘密情報設定から読み込む前提です。実際の値はこのリポジトリに含めません。

Cloud SQLへの一時書き込み・読み戻し・削除は、Cloud Run Job `company-ai-sql-verify` から確認できます。実行方法とバックアップ設定は [`docs/CLOUD_SQL_OPERATIONS.md`](docs/CLOUD_SQL_OPERATIONS.md) を参照してください。ローカルSQLiteの履歴はクラウド上の共有データベースではありません。

## 現時点の制約

- JavaScriptで後から描画される本文、ログイン必須ページ、PDFなどは取得できない場合があります。
- 会社名・所在地からの検索結果は候補です。入力情報とドメインの一致を利用者が確認する必要があります。
- 引用が取得本文に存在することを検査しますが、文章全体の意味の正確さを自動で保証するものではありません。出典ページで内容を確認してください。
- 「最近の動き」は公式サイトに掲載された日付付き情報を示すもので、現在も継続中の事業であることを自動的に証明するものではありません。
- 履歴の期限切れ削除はアプリのアクセス時に実行されます。利用がなければ、90日を過ぎた行の物理削除は次回の許可済みアクセスまで遅れます。正確な期限での削除が必要な運用では、Cloud Scheduler等による定期実行を別途設定してください。
- Cloud SQLの自動バックアップは本番データの復旧用であり、90日保持とは別の仕組みです。バックアップ内に削除済み履歴が一定期間残ることがあります。
- 企業利用の許可、API利用条件、個人情報・社内ルールの確認、ホスティング先の選定は別途必要です。
