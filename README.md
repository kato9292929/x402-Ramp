# x402 × Ramp 会計台帳連携 PoC（仕訳出力まで）

x402 の per-call 決済イベントを、法人の会計・支出統制のレールに接続する最小構成。
サンプル決済ログから **正規化 → 複式仕訳 → 支出統制（事前ブロック）→ 会計取込CSV/JSON → 月次突合**
までを 1 コマンドで通す。

狙いは「委任の問題B（支出範囲の拘束）」を、決済クライアントの**手前**に置くラッパーで強制する
実装例を 1 本作ること。件数の増加は成果指標にしない。検証しているのは
「決済イベントが正規化され、勘定・cost center・上限つきで仕訳に落ち、月次で突合できるか」だけ。

x402 が担うのは外向きの支払い（外部ベンダーへの per-call 支払い）である。内部自動化の会計は
既存の閉じたレール（法人カード・請求書・社内予算）で回っており、本 PoC はそれを置き換えるのではなく、
x402 の外向き支出をその会計へ**合流させる層**を作っている。

---

## 1. 実行手順（run-all 一発）

```bash
pip install -r requirements.txt

# サンプル決済ログ -> out/ に全成果物を生成
PYTHONPATH=src python3 -m x402_ramp run-all

# テスト（単体 + E2E）
python3 -m pytest
```

ステップ単位でも実行できる（中間ファイルは `out/` に残る）。

```bash
PYTHONPATH=src python3 -m x402_ramp ingest      # 決済ログ(JSONL) -> out/raw_events.jsonl
PYTHONPATH=src python3 -m x402_ramp normalize   # -> out/normalized.jsonl, out/warnings.jsonl
PYTHONPATH=src python3 -m x402_ramp journalize  # -> out/journal_draft.jsonl（借貸検証つき）
PYTHONPATH=src python3 -m x402_ramp control     # -> out/journal.jsonl（control_status を焼き込み）
PYTHONPATH=src python3 -m x402_ramp export      # -> out/journal.csv, out/journal.json
PYTHONPATH=src python3 -m x402_ramp reconcile   # -> out/reconciliation.csv
```

主なオプション:

| オプション | 既定 | 説明 |
|---|---|---|
| `--input, -i` | `samples/sample_payments.jsonl` | 決済ログ（JSONL、複数指定可） |
| `--config, -c` | `config` | 設定ディレクトリ |
| `--out, -o` | `out` | 出力ディレクトリ |
| `--mode` | `rules.yaml` の `on_violation.mode` | `block`（事前拒否）/ `flag`（事後監査） |
| `--lenient` | off | パースエラーを致命扱いにしない |
| `--verbose, -v` | off | ログレベルを DEBUG に上げる（正規化の警告は既定でも標準エラーに出る） |

### run-all の出力例（サンプルログ 99 件）

```
[ingest] 99 events / parse errors: 0 -> out/raw_events.jsonl
[normalize] 98 events (重複除外 1) -> out/normalized.jsonl
[normalize] warnings: {'unknown_vendor': 2, 'unknown_agent': 1, 'missing_tx_ref': 2, 'duplicate_event': 1}
[journalize] 196 lines / debit=226.12 credit=226.12 -> out/journal_draft.jsonl
[control] mode=block {'ok': 93, 'blocked': 5} / signed=93 -> out/journal.jsonl
  ! blocked ... [per_tx] 1決済あたり上限 1.00 を超過（1.01）
  ! blocked ... [per_tx] 1決済あたり上限 5.00 を超過（5.01）
  ! blocked ... [cost_center_monthly] cost_center 'ops' の2026-07累計 155.00 が上限 150.00 を超過
  ! blocked ... [category_monthly] category 'search' の2026-07累計 50.25 が上限 50.00 を超過
[export] csv rows=196 (header/型検証 OK) -> out/journal.csv
[export] json lines=196 (スキーマ検証 OK) -> out/journal.json
[reconcile] 30 rows -> out/reconciliation.csv
  2026-07 cost_center  ops    settled=150.00 blocked=5.00 limit=150.00 消化率=100.00% 違反=1
  2026-07 category     search settled= 49.25 blocked=2.00 limit= 50.00 消化率= 98.50% 違反=2
```

`signed=93` は**モック署名が呼ばれた回数**。blocked の 5 件では署名関数に到達していない（これが問題B の強制点）。

---

## 2. アーキテクチャ

```
[x402 決済ログ JSONL]
      │  ingest.py        パースのみ。金額は Decimal（float を通さない）
      ▼
[1 正規化 normalize.py]   スキーマ整形 / tx_ref 重複排除 / 通貨正規化
      │                   vendor→category・勘定, agent→cost_center 写像
      ▼
[2 仕訳 journalize.py]     借方=費用勘定 / 貸方=USDC出金。借貸一致を検証
      │
      ▼
[3 統制 control.py]        per_tx → cost_center → category の順で上限判定
      │  wrapper.py        事前=署名前に authorize()。blocked なら署名しない
      ▼
[4 突合 reconcile.py]      月次で誰が・何に・いくら／消化率・違反件数
      │
      ▼
[出力 output.py]           journal.csv / journal.json / reconciliation.csv
```

統制の置き場所は 2 箇所。

* **事前（enforcement）**: `wrapper.X402PaymentWrapper`。`PAYMENT-SIGNATURE` を返す前に
  `authorize(event)` を評価し、超過なら署名せず 402 を通さない。
* **事後（audit）**: `--mode flag`。仕訳は出力し、突合レポートで違反として集計する。

---

## 3. 設定（コードに写像・しきい値を埋めない）

| ファイル | 内容 |
|---|---|
| `config/rules.yaml` | per-tx 上限（category override）・月次カテゴリ上限・月次 cost center 上限・違反時モード |
| `config/vendor_category.csv` | `vendor → category, account（借方勘定）, account_name` |
| `config/agent_cost_center.csv` | `agent_id → cost_center, monthly_limit`（※ monthly_limit は突合レポート用の参考値。統制の判定は `rules.yaml` が正） |
| `config/accounting_format.yaml` | 会計ソフト取込 CSV の列順・ヘッダ・値の言い換え・日付書式・桁揃え、および貸方／フォールバック勘定 |

`accounting_format.yaml` の `columns` を差し替えれば freee / MF クラウド等の列に合わせられる。
コード側は列名を一切知らない。

---

## 4. スキーマ

正規化イベント（`src/x402_ramp/models.py: NormalizedEvent`）は作業指示書 4 章のフィールドに、
写像結果（`category` / `cost_center` / `debit_account`）と由来（`source` / `seq`、換算レートの出所）を加えたもの。
仕訳行（`JournalLine`）は 1 イベントから借方・貸方の 2 行で、`line_id = event_id + "-D" / "-C"`。

* `memo` は `"{vendor} {endpoint} via {facilitator}"` の定型。
* `tx_ref` は正規化イベントからそのまま継承。
* `control_status` は `ok` / `blocked` / `flagged`（違反時は `control_rule` / `control_reason` も入る）。
* JSON Schema は run-all 時に `out/journal.schema.json` へ書き出す。

入力ログは案1形式（ネスト）と案6形式（フラット）の両方を受ける。フィールド探索パスは
`normalize.FIELD_PATHS` にまとまっており、ログ形状の追加はここだけで済む。

---

## 5. 統制ルールと判定

判定順は **per_tx → cost_center → category**。最初に超過したもので止め、`control_rule` に記録する。

1. `amount > per_tx 上限`（category override 優先）→ 違反
2. `cost_center の当月累計 + amount > cost_center_monthly` → 違反
3. `category の当月累計 + amount > category_monthly` → 違反
4. いずれも満たさなければ `ok`。累計を更新して署名を許可

* 累計は **UTC 月境界**で管理し、決済確定時刻 `ts` の月に帰属させる。
* `blocked` は決済が起きていないので**累計に加算しない**。
* `flagged`（事後監査モード）は決済自体は成立しているので**累計に加算する**。
* 上限が設定されていない category / cost_center は無制限（判定をスキップして累計だけ更新）。

### 仕様の解釈（作業指示書との差分）

* **判定順**: 指示書 5 章の箇条書きは「per_tx → category → cost_center」の順に書かれているが、
  同章の本文と 6 章タスク4 の受け入れ条件は「per_tx → cost_center → category」。
  受け入れ条件側を正として実装した（`control.py` にも同じ注記あり）。
* **flag モードの累計**: 指示書に明記がない。事後監査モードは決済が成立している前提なので
  累計に乗せる実装にした。乗せないと以降の累計と突合が実態からずれるため。
* **突合レポートの `debit_total`**: 受け入れ条件「カテゴリ別合計が仕訳の借方合計と一致」を満たすため、
  `debit_total` は blocked も含む借方合計。上限に対する消化率は「実際に決済された分」で見るべきなので
  `settled`（= ok + flagged）÷ `limit` で計算し、`blocked` は別列に分けている。

---

## 6. 出力の読み方

| ファイル | 内容 |
|---|---|
| `out/journal.csv` | 会計ソフト取込用（UTF-8 BOM 付き、列は `accounting_format.yaml` 準拠） |
| `out/journal.json` | 仕訳行の全フィールド（`schema_version` つき、金額は文字列で精度保持） |
| `out/journal.schema.json` | 上記の JSON Schema |
| `out/reconciliation.csv` | 月次突合（`scope` = category / cost_center / vendor / agent / all） |
| `out/warnings.jsonl` | 正規化の警告（未知 vendor・未知 agent・tx_ref 欠落・重複・未知通貨） |

`reconciliation.csv` の列:

`month, scope, key, currency, tx_count, debit_total, settled, blocked, flagged, limit, utilization, violations`

* `settled` = ok + flagged（上限の消化に効いた金額）
* `blocked` = 事前ブロックで決済されなかった金額
* `utilization` = `settled ÷ limit`（上限未設定のスコープは空欄）
* `tx_count` は内訳として出すだけで、主指標は金額・消化率・違反件数

---

## 7. 検証データ

`samples/sample_payments.jsonl`（99 件）に以下を含む。

| ケース | 内容 |
|---|---|
| 正常 | 各カテゴリの少額決済 |
| 上限直下 | `1.00`（per_tx 既定）、`5.00`（compute override） |
| 上限超過 | `1.01`、`5.01` → `per_tx` で blocked |
| 月次 cost center 超過 | ops の compute 5.00 × 30 = 150.00 の直後の 1 件 → `cost_center_monthly` で blocked |
| 月次 category 超過 | growth の search 1.00 バースト → 累計 50.00 到達後 → `category_monthly` で blocked |
| 未知 vendor | `mystery-labs-api` → `uncategorized` + 警告 |
| 未知 agent | `agent-unknown-99` → `unassigned` + 警告 |
| tx_ref 欠落 | 2 件 → `event_id` を `source+seq` から生成し、理由を警告に記録 |
| 重複 | 同一 tx_hash の再送 1 件 → 除外 |
| 月境界 | `2026-06-30T23:59:59Z` の 1 件（7 月の累計に混ざらないこと） |
| ログ形状 | 案1（ネスト）／案6（フラット）が混在、通貨表記も `USDC` / `usdc` / `USDC.e` 混在 |

---

## 8. テスト

```
tests/test_ingest.py      パースエラー0件・件数一致・float を通さない
tests/test_normalize.py   重複排除 / 未知vendor / 未知agent / tx_ref欠落 / 通貨正規化 / 月境界
tests/test_journalize.py  借貸一致・memo 定型・tx_ref 継承・不一致で例外
tests/test_control.py     境界値（上限=ok, 上限+ε=blocked）/ 判定順 / blocked 非加算 / 月次リセット
tests/test_wrapper.py     blocked のとき mock_sign 未呼び出し（呼び出し回数0）
tests/test_output.py      CSVヘッダ検証・列マッピング・JSONスキーマ検証
tests/test_reconcile.py   カテゴリ別合計＝借方合計 / 消化率 / 違反件数
tests/test_e2e.py         run-all 一発通し + 突合一致 + フォーマット検証 + flag モード
```

合否の主指標は「金額の突合一致」と「統制ルールの判定正当性」。件数の多寡は合否条件に入れない。

---

## 9. モック境界（実装していないところ）

* **Ramp 本体 API**: 取引の書き込み・ポリシーの読み取りは一切行っていない。
  Ramp の支出統制モデル（カテゴリ / cost center / 上限）を `config/` に写しただけ。
  境界は `wrapper.X402PaymentWrapper` と `config/` の 2 点で、実 API を足すならここに差し込む。
* **x402 の実署名**: `wrapper.MockSigner` が呼び出し回数を数えるだけ。実際の
  `PAYMENT-SIGNATURE` 生成・402 応答の処理は行わない。
* **会計ソフトへの実連携**: CSV / JSON をファイルに書くところまで。API 取込はしない。
* **オンチェーン読取**: ログの `amount` を信頼する。RPC は叩かない。
* **LLM**: 呼び出し 0 回（設計上ゼロ）。分類は写像表、判定はルール。金額判定と仕訳生成に
  モデルのぶれを入れない。ランニングコストは実質 $0（ローカル実行・ファイル入出力のみ）。

## 10. リスク・未確認

* **Ramp API 連携**: 本体 API への取引書き込み／ポリシー読取の可否は未確認。提供地域（日本での利用可否）も未確認。
  告知段階として扱い、本 PoC はモック境界で止めている。
* **税務的妥当性**: 生成した仕訳の勘定科目・課税区分の税務的妥当性は未確認。
  `config/vendor_category.csv` と `accounting_format.yaml` の勘定はスキーマ検証用のサンプル。税務判定はしない。
* **通貨・換算**: USDC→JPY は参考値。レート出所（`fx_rate_source`）と取得時刻（`fx_fetched_at`）を
  イベントに併記するだけで、正式な記帳レートは会計側の運用に従う（本 PoC では確定しない）。
* **オンチェーン確定性**: ログの `amount` を信頼する設計。再org や facilitator 差替で値がずれる余地がある。
  突合はその検出手段だが、オンチェーン照合そのものは本 PoC の範囲外。
* **問題C・D**: 判断の責任（C）と与信・後払い（D）は範囲外。扱うのは支出範囲の拘束（B）のみ。
* **範囲外**: マルチテナント・権限管理・UI（CLI とファイル出力のみ）。
