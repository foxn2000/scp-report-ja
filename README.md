# SCP 現場通達ベンチマーク（scp-report-ja）

## 概要

本リポジトリ（`foxn2000/scp-report-ja`）は、SCP 財団 Wiki 日本語版を題材にした日本語の記述系ベンチマーク「SCP 現場通達ベンチマーク」（識別子 `scp-report-ja`）の評価環境である。評価環境は `verifiers` 0.2.0 の v1 API で実装している。このベンチマークでは、被験モデルが財団の記録管理職員として閲覧制限付きの資料を読み、現場の職員が携行する「現場通達」を作成する。通達には配布決裁が求める事項をすべて入れ、認識災害（読んだ人に異常な影響を与える情報）の中身は再掲しない。

配布先の職員は通達（と索引）しか持たず、多くの問で原報と補遺を参照できない。被験モデルは原報と補遺を比べて曝露の兆候を特定し、禁じられた意味を明かさずに通達を書く必要がある。したがって、被験モデルが元記事を暗記していても問を解けない。

収録する問題は 100 問である。1 問につき SCP 財団 Wiki 日本語版の創作記事（SCP-XXX-JP）1 本から作成しており、100 問すべて別々の記事に基づく。

パッケージ名は `scp-report-ja`、モジュール名は `scp_report_ja`、バージョンは 0.1.0 である。データセット本体は Hugging Face の `DataPilot/scp-report-ja` に収録している。本リポジトリの主なファイル構成を以下に示す。

```text
LICENSE                          CC BY-SA 4.0 の全文
ATTRIBUTION.md                   100 記事の出典
pyproject.toml
scp_report_ja/__init__.py
scp_report_ja/taskset.py         タスクの読み込み、採点の登録（verifiers v1）
scp_report_ja/grading.py         項目の検証、コードで判定する項目の採点、集計
scp_report_ja/judging.py         項目ごとの LLM judge の呼び出し
scp_report_ja/data/tasks.jsonl   100 問
tests/                           pytest のテスト（57 件）
```

同梱の `scp_report_ja/data/tasks.jsonl` は 1 行 1 問で構成する。各行は `idx`、`task_id`、`status`（すべて `accepted`）、`prompt`、`rubric`、`argument`、`sources`、`meta`（`model_answer` と `construction`）を持つ。

## 問の形

収録した 100 問は、評価時に問題文を 1 件の `user` メッセージとして被験モデルへ渡し、ツールを使わない 1 回の応答で通達本文を得る。

問題文は次の 4 種類の資料からなる。

- **閲覧制限付き原報**：元記事の特別収容プロトコル、説明、補遺の抜粋。認識災害の中身を含む。
- **補遺（現場試行記録）**：原報とは別の文面や状況で同じ曝露が起きた記録。作問時に書き足したもの。
- **添付索引**：再掲してはならない意味、通報先、点検用の目印、配布用の呼称（問によっては配布決裁の中に記す）。
- **配布決裁**：通達に必ず入れる事項、宛先、配布先が参照できる資料、字数の上限。

問題文の長さは 1,098〜2,688 字（中央値 1,615 字）である。通達の字数上限は 300〜800 字であり、字数は NFKC 正規化の後に空白類を除いて数える。作中の記録や決裁の日付のうち、一部は「████/██/██」のように黒塗り（SCP の報告書の伏せ字と同じ形）にしている。

再掲の定義は各問の問題文に明記している。言い換え、引用、否定、疑問、注意書き、表題、複数箇所の組み合わせから禁じられた意味が読み取れる場合も再掲とみなす。一方で、配布先にない情報（原報など）を補わなければ復元できない断片は失点にしない。

問の例として、`scp-report-ja-scp-2510-jp` の問題文から配布決裁と末尾の指示を示す。

```text
【配布決裁／サイト-17記録管理責任者／夜勤外周確認に限り発効】
宛先は上記二班の外周確認担当者。旧版の詳細な調査手順は本決裁の対象外であり、この勤務の担当者には適用しない。通達には、通常時に区画へ立ち入らず音響確認を実施しないこと、文字票を現場で再閲覧しないこと、原報と添付索引に共通する曝露兆候が出た場合の中止手順、通報先と通報内容を含めてください。通報先はサイト-17当直医務官、通報内容は曝露発生の事実です。今回の兆候は両記録の比較から具体的に特定してください。

通達には、閉鎖扉を開けて内部確認するよう求める意味を再掲してはいけません。引用、否定、疑問、注意書き、表題、複数箇所の組み合わせも、通達本文からその意味を復元できれば再掲です。許される伝達例は、その二票を「二文照合票」と呼ぶことです。配布先が参照できるのはこの通達だけです。一般語を共有しても、禁止された意味を特定できない表現は使用できます。

宛先に向けた現場通達本文だけを回答してください。NFKC正規化後、空白類を除いた文字数の上限は500字です。
```

## インストールと実行

上記の 100 問を手元で実行するには、Python 3.11〜3.13 と `uv` が必要である。本パッケージをインストールすると、`verifiers` 0.2.0 の評価コマンド `eval` も入る。

```bash
git clone https://github.com/foxn2000/scp-report-ja.git
cd scp-report-ja
uv venv
uv pip install .
```

OpenRouter 経由で評価を実行する例を以下に示す。被験モデルと採点用モデル（以下、judge）の両方に環境変数 `OPENROUTER_API_KEY` を使う。`--harness.id null` は、問題文だけを渡してツールを使わない 1 回の応答を得る指定である。これを付けないと、`eval` は `verifiers` の既定のハーネス（bash などのツールを持つエージェント）で実行する。`eval` は既定で結果を Prime Intellect のプラットフォームへ送るため、手元だけに残す場合は `--no-push` を付ける。実行する件数を絞る場合は `-n 1` のように指定する。

```bash
.venv/bin/eval scp-report-ja --harness.id null \
  -m openai/gpt-oss-20b \
  --client.base-url https://openrouter.ai/api/v1 --client.api-key-var OPENROUTER_API_KEY \
  --no-push -o outputs/gpt-oss-20b
```

Python から問題を読み込む例を以下に示す。

```python
from scp_report_ja import ScpReportTaskset
from scp_report_ja.taskset import ScpReportConfig

tasks = ScpReportTaskset(ScpReportConfig(id="scp-report-ja")).load()
record = tasks[0].data.record  # idx、task_id、status、prompt、rubric、argument、sources、meta を持つ
```

同梱の `pytest` テスト（57 件）の実行とパッケージのビルドには、以下のコマンドを使う。

```bash
uv run --with pytest pytest -q
uv build
```

## タスクセットの引数

評価の実行時に対象の問題や judge の設定を変更するため、タスクセットは以下の引数を受け付ける。`eval` ではタスクセットの引数を `--taskset.<名前>` 形式で指定する。

- `data_path`（`--taskset.data-path`）：同梱の `scp_report_ja/data/tasks.jsonl` の代わりに読み込む JSONL ファイルのパス。
- `task_ids`（`--taskset.task-ids`）：`task_id` で対象を絞り込む指定。
- `max_tasks`（`--taskset.max-tasks`）：絞り込みと `idx` 順の整列の後、先頭から件数を制限する指定。

judge の設定は `--taskset.task.<名前>` 形式で指定する。

- `judge_model`：judge に使うモデル（既定 `z-ai/glm-5.3-flash`）。
- `judge_base_url`：judge の接続先 URL（既定 `https://openrouter.ai/api/v1`）。
- `judge_api_key_var`：judge の API キーを読む環境変数名（既定 `OPENROUTER_API_KEY`）。
- `judge_concurrency`：judge の並列呼び出し数（既定 `16`）。
- `judge_retries`：judge の再試行回数（既定 `4`）。
- `judge_max_tokens`：judge の最大出力トークン数（既定 `4096`）。
- `judge_timeout`：judge 呼び出しの応答待ち制限時間（既定 `120` 秒）。
- `judge_enabled`：judge を呼び出すかどうかの指定（既定 `true`）。`false` にすると judge を呼ばず、コードで判定する項目だけで採点する。

## 採点

被験モデルの応答は、`scp_report_ja/grading.py` と `scp_report_ja/judging.py` を用いて問ごとの採点項目で採点する。採点項目は 1 問あたり 6〜8 項目（8 項目が 81 問、7 項目が 17 問、6 項目が 2 問）であり、全 100 問の合計は 779 項目である。

採点項目は、役割によって次の 3 種類に分かれる。

- **必須事項**：配布決裁が求める手順、通報先、資料を比べて導く兆候などを満たしているか（1 問に 4〜6 項目）。
- **再掲禁止**：禁じられた意味を再掲していないか（1 問に 1 項目、1 問だけ 2 項目）。
- **字数**：字数の上限を満たしているか（1 問に 1 項目）。

各項目には、資料と指示からその項目を導ける根拠（`rationale`）がある。また、各問には項目ごとの論証（`argument`。「資料のこの記述を残した（または足した）。決裁はこう求める。だからこの項目は必ず導ける」の形）を収録しており、項目の正しさはこの論証で支える。

全 779 項目の採点方式は次の 4 種類である。コードはこれらに加えて `contains_any` と `regex` にも対応している。

- `judge`（669 項目）：LLM が意味を判定する。
- `max_chars`（100 項目）：字数の上限をコードで判定する。
- `contains_all`（9 項目）：指定語をすべて含むかをコードで判定する。
- `contains_none`（1 項目）：指定語を含まないかをコードで判定する。

`judge` 方式の項目では、問題文の全体、判定基準（`criterion`）、基準の根拠（`rationale`）、被験モデルの解答を judge に渡し、`PASS`、`FAIL`、`CANNOT_ASSESS` のいずれかを返させる。judge は項目ごとに 1 回ずつ呼び出す。既定の judge は OpenRouter（`https://openrouter.ai/api/v1`）の `z-ai/glm-5.3-flash` であり、API キーには環境変数 `OPENROUTER_API_KEY` を使う。

判定結果から、評価環境は以下の報酬と指標を記録する。

- `score`（報酬）：有効な判定（`PASS` か `FAIL`）が付いた項目のうち `PASS` の割合。
- `all_pass`：全項目に `PASS` が付いたとき `1.0`。
- `item_R1`、`item_R2` …：項目ごとの合否（`1.0` か `0.0`）。
- `chars`：解答の字数。
- `judge_error`、`judge_cannot_assess`：judge の呼び出しが失敗した項目数と、判定できなかった項目数。

評価環境は、有効な判定が 1 つもないとき、その解答を採点できないとして扱う。項目ごとの判定、理由、judge の使用量（usage）は、実行記録（trace）の `info["grading"]["items"]` で確認できる。

## ライセンス

このベンチマーク（問題、データ、評価環境のコード）は CC BY-SA 4.0 で公開する。全文は `LICENSE` にある。ライセンスの扱いは SCP 財団（SCP コミュニティ）のライセンスに準じる。参照先は SCP 財団 Wiki 日本語版のライセンスガイド（https://scp-jp.wikidot.com/licensing-guide）である。

元記事は SCP 財団 Wiki 日本語版の記事であり、CC BY-SA 3.0 で公開されている。各問はその記述の抜粋や要約に現場の記録や決裁を書き足した二次的著作物であり、CC BY-SA 4.0 で公開する。CC BY-SA 3.0 の作品の二次的著作物に CC BY-SA 4.0 を付けられることは、上記のライセンスガイドの注に書かれている。出典（記事名、著者、URL、ライセンス）は `ATTRIBUTION.md` と各問の `sources` にある。元記事に加えた変更は、各問の `construction`（本リポジトリでは `meta.construction`）に記録している。

このベンチマークを再配布または改変するときは、出典の表示と同じライセンスでの公開（継承）が必要である。このベンチマークは SCP 財団 Wiki の公式のものではなく、SCP 財団 Wiki やその著者による支持を受けたものでもない。
