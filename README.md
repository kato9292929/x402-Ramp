# x402 × Ramp 会計台帳連携 PoC

第1フェーズ（仕訳出力まで）＋ 第2フェーズ P0（差込口化）／P1（x402 実署名・testnet）／P2（Ramp API・sandbox）／P3（会計ソフト・テスト環境）まで実装済み。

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
| `--signer` | `mock` | 署名の差込口（`mock` / `x402`）。第9節参照 |
| `--policy` | `config` | 統制ルールの供給元（`config` / `ramp`） |
| `--ledger` | `file` | 会計台帳の書き出し先（`file` / `freee` / `mf`） |
| `--chain` | `noop` | オンチェーン照合（`noop` / `rpc`） |
| `--env-file` | `.env` | 環境変数ファイル（存在すれば読む。無くてもエラーにしない） |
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
      │  ports: PolicySource（ルール供給）/ SignerPort（署名）/ ChainVerifier（照合）
      ▼
[4 突合 reconcile.py]      月次で誰が・何に・いくら／消化率・違反件数
      │
      ▼
[出力 output.py]           journal.csv / journal.json / reconciliation.csv
         ports: LedgerSink（file / 会計ソフトAPI）
```

外部と接する4点は `src/x402_ramp/ports.py` のインターフェイス（差込口）になっている。
既定は第1フェーズと同じ `mock / config / file / noop`。詳細は第9節。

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
| `out/chain_verification.jsonl` | オンチェーン照合の結果（`--chain noop` 以外のときだけ生成） |
| `out/settlements.jsonl` | 決済の成否（`--signer x402` のときだけ生成。settled / failed / not_attempted） |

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
tests/test_ports.py       ポートの既定実装 / 未設定スタブの NotConfigured / レジストリ
tests/test_cli_adapters.py 差込口フラグ / .env 読み込み / 終了コード
tests/test_phase1_parity.py 既定フラグの run-all が第1フェーズ成果物とバイト一致
tests/test_x402_protocol.py x402 v2 のヘッダ・型・最小単位変換
tests/test_x402_client.py  署名->verify->settle と失敗系の分類（ローカル偽 facilitator）
tests/test_x402_signer.py  blocked で署名器を呼ばない / 失敗時の累計ロールバック
tests/test_settlement.py   tx hash の書き戻しと settlements.jsonl
tests/test_e2e_x402.py     run-all --signer x402 の通し（実鍵なし）
tests/test_ramp_policy.py  Ramp の上限 -> Rules 写像 / キャッシュ・config フォールバック
tests/test_ramp_ledger.py  Ramp への書込・冪等性（再実行で重複しない）・エラー時の再送可能性
tests/test_accounting_ledger.py freee/MF のペイロード・送信単位・再送防止・ファイル退避・丸め警告
```

合否の主指標は「金額の突合一致」と「統制ルールの判定正当性」。件数の多寡は合否条件に入れない。

---

## 9. 差込口（ポート）と、実装していないところ

第2フェーズ P0 で、4つのモック境界を**実装差替え可能なポート**にした。判定ロジック
（統制ルール・仕訳生成・突合）はポート化の対象外で、第1フェーズから一切変更していない。

| ポート | 役割 | 既定実装 | 実接続（未実装スタブ） |
|---|---|---|---|
| `SignerPort` | x402 の署名 | `MockSignerAdapter`（呼び出し回数を数えるだけ） | **`X402Signer`（P1 実装済み・testnet 既定）** |
| `PolicySource` | 統制ルールの供給元 | `ConfigPolicySource`（`config/rules.yaml`） | **`RampPolicySource`（P2 実装済み・sandbox 既定）** |
| `LedgerSink` | 会計台帳の書き出し先 | `FileLedgerSink`（CSV/JSON + 検証） | **`RampLedgerSink`（P2）/ `FreeeLedgerSink`・`MfLedgerSink`（P3）** |
| `ChainVerifier` | オンチェーン照合 | `NoopChainVerifier`（ログの値を信頼） | `RpcChainVerifier` |

* 切替は CLI フラグ（`--signer {mock,x402}` / `--policy {config,ramp}` / `--ledger {file,ramp,freee,mf}` / `--chain {noop,rpc}`）。既定は現行どおり。
* 実装は `src/x402_ramp/adapters/`、名前解決は `adapters/registry.py`。
* 鍵・トークンは**環境変数のみ**（`.env.example` を参照。`.env` は `.gitignore` 済み）。
  コードにも `config/` にも秘密情報を書かない。
* 未設定の実接続を選ぶと `NotConfigured` で**即終了**（終了コード 2、不足している環境変数名を表示）。
  設定は揃っているが実装がまだのものは終了コード 3。既定経路には影響しない。
* `--chain noop` 以外を指定したときだけ `out/chain_verification.jsonl` を出力する。

```bash
# 既定（＝第1フェーズと同一の出力）
PYTHONPATH=src python3 -m x402_ramp run-all

# 未設定の実接続を選ぶと、何が足りないかを言って止まる
PYTHONPATH=src python3 -m x402_ramp run-all --signer x402
# error: X402Signer: 必要な設定が未指定です（X402_SIGNER_KEY, X402_NETWORK, X402_FACILITATOR_URL）。...
```

### P1: x402 実署名（testnet）

`--signer x402` で、署名 → facilitator `/verify` → `/settle` までを実行する。
プロトコルは coinbase/x402 の仕様（v2）に対して実装している。

| 項目 | 既定値 | 環境変数 |
|---|---|---|
| ネットワーク | `eip155:84532`（Base Sepolia） | `X402_NETWORK`（`base-sepolia` とも書ける） |
| facilitator | `https://x402.org/facilitator`（公開 testnet・APIキー不要） | `X402_FACILITATOR_URL` |
| 署名鍵 | **必須・既定なし** | `X402_SIGNER_KEY` |

```
[402 応答] PAYMENT-REQUIRED (base64 JSON) から PaymentRequirements を選ぶ
      ▼
[署名]     EIP-3009 transferWithAuthorization を EIP-712 で署名（eth-account）
      ▼    ※ 統制で blocked のイベントはここに到達しない（問題B の強制点）
[/verify]  facilitator が検証（べき等なのでリトライする）
      ▼
[/settle]  facilitator がブロードキャスト（非べき等なのでリトライしない）
      ▼
[書き戻し] 確定した transaction hash を tx_ref に書き戻す（event_id / line_id は変えない）
```

* 金額は `PaymentRequirements.amount`（最小単位）と、統制済みの `event.amount` を突き合わせて
  一致しなければ**署名しない**（`protocol_error`）。
* 実署名には `eth-account` が要る（任意依存: `pip install 'x402-ramp-accounting-poc[x402]'`）。
  未インストールなら `NotConfigured` で止まる。`--signer mock` は依存なしで従来どおり動く。

#### 失敗系の扱い

| 失敗 | `error_kind` | 挙動 |
|---|---|---|
| 署名できない（鍵・HSM・EIP-712 失敗） | `signature_failed` | facilitator を呼ばない |
| 検証で残高不足 | `insufficient_funds` | `/settle` を呼ばない |
| 検証拒否（その他） | `verification_failed` | 同上 |
| 決済が確定しない | `settlement_failed` | tx hash なし |
| タイムアウト | `timeout` | `/settle` はリトライしない（二重決済回避） |
| facilitator の HTTP エラー | `network_error` | 同上 |
| 402 が返らない / ヘッダ不正 / 金額不一致 | `protocol_error` | 署名前に停止 |

決済が成立しなかったイベントは、

1. `out/settlements.jsonl` に `status=failed` と理由を記録し、警告を標準エラーに出す
2. 承認時に足した**当月累計を戻す**（`ControlEngine.rollback`。判定ロジック自体は不変）
3. **仕訳に起票しない**（発生していない取引を台帳に載せないため、その行を除外する）

`control_status` は統制判定の結果（`ok` / `blocked` / `flagged`）のままにしている。
決済の成否は別軸なので `settlements.jsonl` に分けた。第1フェーズの出力形式を変えないための判断でもある。

#### 出力

`--signer mock`（既定）では `settlements.jsonl` は生成されず、出力は第1フェーズと完全に同一。

```bash
X402_SIGNER_KEY=0x... PYTHONPATH=src python3 -m x402_ramp run-all --signer x402
# [control] settlements {'settled': 2, 'failed': 1, 'not_attempted': 1} -> out/settlements.jsonl
# [control] 決済不成立 1件 / 仕訳から除外した行 2
```

### P2: Ramp API 連携（sandbox / 契約ベース）

**先に結論**: Ramp API が日本の事業者で使えるかは**確認できていない**（下記）。よって本 PoC は
**sandbox と契約ベースの実装まで**とし、本番接続はしない。

#### 提供地域の確認結果

| 項目 | 結果 |
|---|---|
| 一次情報の確認 | **できなかった**。`ramp.com` / `docs.ramp.com` / `support.ramp.com` はこの開発環境の egress から到達不可 |
| 二次情報（2026年時点の複数のレビュー記事） | 一致して「**米国で登記された法人**（LLC / C-corp / S-corp / LP）」を要件としている。米国内での事業実体・米国の事業用銀行口座・米国の物理住所を求める記述もある。カナダ法人も対象とする記述あり |
| 日本法人向けの提供 | 言及している情報は見つからなかった |
| 判断 | **日本法人が本番利用できる見込みは低い。未確認のまま本番接続はしない。** Ramp の担当者に直接確認するまでは sandbox 止まり |

もう1つ確認できたこと: **Ramp API に「外部の決済トランザクションを直接作成する」公開エンドポイントは確認できなかった。**
Accounting ガイドで確認できる書込系は accounting fields / vendors / GL accounts / syncs で、
transactions は Ramp カード決済に由来する読み取り対象として説明されている。
そのため書込先のパスは `config/ramp_api.yaml` の `transactions.write_path` に外出しし、
実エンドポイントが判明したら差し替えるだけにしてある。

#### 実装

確認できた契約（sandbox `https://demo-api.ramp.com` / 本番 `https://api.ramp.com`、
OAuth2 client_credentials、`POST /developer/v1/token`、Bearer トークン、`/developer/v1/...`）に対して実装:

* `ramp_client.py` — トークン取得（Basic 認証 + form）とキャッシュ（`expires_in` から 5 分の安全マージン）、
  ページング、GET のみリトライ、書込はリトライしない
* `RampPolicySource` — 上限を取得して `Rules` に写像。`config/ramp_mapping.csv`（Ramp ID → 社内キー）で対応付け、
  写像に無い ID は警告して無視。Ramp が返さない項目（per-tx の既定値・違反時モード）は
  `config/rules.yaml` の値を保つ。月次以外の interval は取り込まない
* `RampLedgerSink` — 成立した支出を1決済＝1リクエストで送る（借方行のみ、blocked は送らない）

#### 取得失敗時のフォールバック（確定）

`config/ramp_api.yaml` の `policy.on_failure` で決める。**既定は `cache_then_config`＝決済を止めない。**

| 設定 | 挙動 |
|---|---|
| `cache_then_config`（既定） | 直近に取得できたルール（`out/ramp_policy_cache.json`）→ 無ければ `config/rules.yaml`。いずれも警告を出す |
| `config` | 常に `config/rules.yaml` へフォールバック |
| `fail` | 例外で実行を止める |

ポリシー取得の失敗で全決済がブロックされる方が事故が大きいと判断した。ただし
「上限が古いまま決済が通る」リスクは残るので、警告の検知は運用側で必要。

#### 冪等性（二重書込の防止）

1. **ローカル送信台帳** `out/ramp_sent.jsonl` — `tx_ref`（無ければ `event_id`）をキーに、送信済みは再実行でも送らない
2. **`Idempotency-Key` ヘッダ** — 台帳が失われた場合の保険

API エラーのときは送信済みにせず、次回の実行で再送できる状態のまま残す。

### P3: 会計ソフト連携（freee / MF・テスト環境のみ）

freee と MF の両方を実装してある（採用の選択は後回しでよい）。**送信先はテスト環境のみ。**
勘定科目・課税区分の税務的妥当性は未確認なので、**本番連携の前に税理士確認が要る**。

| | freee 会計 | MF クラウド会計Plus |
|---|---|---|
| フラグ | `--ledger freee` | `--ledger mf` |
| 契約 | `POST /api/1/manual_journals`（振替伝票）。Bearer トークン | `POST {journal_path}`（**公式仕様が非公開のため暫定**） |
| 環境変数 | `FREEE_API_TOKEN` / `FREEE_COMPANY_ID` | `MF_API_TOKEN` / `MF_OFFICE_ID` |
| 明細 | `details[]`（`entry_side` / `account_item_code` / `tax_code` / `amount`） | `items[]`（`side` / `account_code` / `tax_category` / `amount`） |

freee は 2026年5月の仕様変更で `account_item_id` が必須ではなくなり、コード指定ができる。
本 PoC は `config/vendor_category.csv` の勘定コードをそのまま `account_item_code` に載せている
（`config/accounting_api.yaml` の `account_field` で ID 指定に切り替え可能）。

MF は API 自体は提供されているが**仕様書が利用者向けの提供で公開されていない**ため、
パスと項目名は `config/accounting_api.yaml` で差し替える前提の暫定値にしてある。

#### 送信単位・再送防止・フォールバック

| 項目 | 実装 |
|---|---|
| 送信単位 | `send_unit: per_event`（1決済=1仕訳、既定）/ `daily_batch`（発生日ごとに1仕訳） |
| 再送防止 | `out/ledger_sent.jsonl` に送信済みキー（`tx_ref` → 無ければ `event_id`、日次なら日付）を積む。sink ごとに独立 |
| 冪等キー | `idempotency_header` が設定されていればヘッダに載せる（MF は設定済み、freee は公開の冪等キーを確認できず空） |
| blocked | 送らない（決済が成立していないため） |
| API エラー | `out/journal.csv` / `journal.json` に**退避**し、未送信分を `out/ledger_unsent.jsonl` に記録。送信済みにはしないので復旧後に再送できる |
| リトライ | しない（重複起票の回避） |

#### 金額の扱い（未解決の論点）

送るのは仕訳行の**元通貨（USDC）**の金額。円換算の記帳レートは第1フェーズから一貫して
「会計側の運用に従う」としており、本 PoC では確定しない。
`amount_decimals` を 0（円建て想定）にすると端数が落ちるが、**黙って落とさない**：
丸めが発生した行は警告に出す（`rounding_warnings`）。円建てで起票するなら、
レート源・端数処理・`amount_decimals` をセットで決める必要がある。

### まだ実装していないこと
* **x402 の本番接続**: 実際の testnet 決済は、鍵・ネットワーク・facilitator を差せば動く状態にしてある。
  ただし**この開発環境の egress からは `https://x402.org/facilitator` に到達できない**ため、
  テストは同一 HTTP 契約のローカル偽 facilitator（`tests/fake_x402.py`）で行っている。
  実 testnet での1件成立は、外に出られる環境＋testnet USDC を入れた鍵で確認する必要がある。
* **Ramp 本体 API（P2）**: ポリシー読取・取引書込ともに未実装。
  **日本の事業者で利用可能かの確認が前提**で、それまでは `--policy config` のまま。
* **会計ソフトの本番連携（P3）**: 実装はテスト環境向けの契約ベースまで。
  勘定科目・課税区分の税務確認が済むまで本番には出さない。MF は公式仕様が非公開のため暫定。
* **オンチェーン照合**: RPC は叩かない。ログの `amount` を信頼する。
* **LLM**: 呼び出し 0 回（設計上ゼロ）。分類は写像表、判定はルール。金額判定と仕訳生成に
  モデルのぶれを入れない。ランニングコストは実質 $0（ローカル実行・ファイル入出力のみ）。

## 10. リスク・未確認

* **Ramp API 連携**: 提供地域（日本の事業者が使えるか）は**未確認**。二次情報では米国（一部カナダ）登記法人が
  要件とされており、日本法人での本番利用は見込み薄。外部決済トランザクションを書き込む公開エンドポイントも
  確認できていない。よって sandbox・契約ベースの実装に留め、本番接続はしていない（第9節に詳細）。
* **税務的妥当性**: 生成した仕訳の勘定科目・課税区分の税務的妥当性は未確認。
  `config/vendor_category.csv` と `accounting_format.yaml` の勘定はスキーマ検証用のサンプル。税務判定はしない。
* **通貨・換算**: USDC→JPY は参考値。レート出所（`fx_rate_source`）と取得時刻（`fx_fetched_at`）を
  イベントに併記するだけで、正式な記帳レートは会計側の運用に従う（本 PoC では確定しない）。
* **オンチェーン確定性**: ログの `amount` を信頼する設計。再org や facilitator 差替で値がずれる余地がある。
  突合はその検出手段だが、オンチェーン照合そのものは本 PoC の範囲外。
* **問題C・D**: 判断の責任（C）と与信・後払い（D）は範囲外。扱うのは支出範囲の拘束（B）のみ。
* **範囲外**: マルチテナント・権限管理・UI（CLI とファイル出力のみ）。

---

## 11. LIVE 化に必要な残作業

コード側は「本番の資格情報を差すだけ」の状態まで来ている。残りは**鍵・エンドポイント・確認**の3種類。

### P1: x402（実署名）

| 残作業 | 内容 |
|---|---|
| testnet 鍵 | `X402_SIGNER_KEY`（Base Sepolia、testnet USDC を入れた使い捨てアカウント） |
| 疎通 | `https://x402.org/facilitator` に到達できる環境で `GET /supported` を確認 |
| 実決済1件 | testnet で少額決済を1件成立させ、tx hash が突合レポートに出ることを確認 |
| 本番移行 | 本番ネットワーク（`eip155:8453`）と本番 facilitator の選定、鍵管理（HSM/KMS）の設計 |
| 監視 | `settlements.jsonl` の `failed` を検知する運用（現状は警告出力のみ） |

### P2: Ramp

| 残作業 | 内容 |
|---|---|
| **提供地域** | 日本の事業者で利用可能かの確認（第10節参照）。不可なら本番接続はしない |
| 資格情報 | `RAMP_API_KEY`（client_id）/ `RAMP_API_SECRET`（client_secret）。既定の接続先は sandbox `https://demo-api.ramp.com` |
| sandbox の払い出し | Ramp のアカウントマネージャに sandbox 環境を依頼（顧客向け・要請ベース） |
| 写像の確定 | `config/ramp_mapping.csv` の `ramp_id` を sandbox の実 ID に差し替え |
| 応答フィールドの確認 | `config/ramp_api.yaml` の `policy.paths` / `policy.fields` を実際の応答に合わせる |
| 書込先の確定 | `transactions.write_path`。外部決済を書き込む公開エンドポイントは未確認（第9節） |
| 本番移行 | `RAMP_API_BASE=https://api.ramp.com`。ただし**提供地域の確認が先** |

### P3: 会計ソフト

| 残作業 | 内容 |
|---|---|
| **税務確認** | 勘定科目・課税区分の妥当性を税理士に確認（未確認のまま本番連携しない） |
| 採用の選択 | freee か MF クラウドか（両方実装済みなのでフラグの切り替えだけ） |
| 資格情報 | freee: `FREEE_API_TOKEN` / `FREEE_COMPANY_ID`、MF: `MF_API_TOKEN` / `MF_OFFICE_ID`（いずれもテスト環境） |
| MF の仕様入手 | MF クラウド会計Plus の API 仕様は利用者向け提供。入手して `config/accounting_api.yaml` の `journal_path` と項目名を確定 |
| マスタ突合 | 勘定科目コード・税区分コードを実環境の値に合わせる（`config/vendor_category.csv` / `accounting_api.yaml`） |
| **円換算の確定** | 記帳を円建てにするなら、レート源・取得時刻・端数処理・`amount_decimals` をセットで決める |
| 未送信の監視 | `out/ledger_unsent.jsonl` を検知する運用 |
