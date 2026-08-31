# x402 Accounting Bridge — PoC

> **English (short):** A proof-of-concept that turns x402 per-call stablecoin payments into a company's accounting rails: normalize → pre-spend control (block over-limit before signing) → double-entry journal → accounting-import CSV/JSON → monthly reconciliation. **Runs on bundled sample data only. Not a live integration.**

x402 の per-call 決済（エージェントがAPI利用ごとに USDC で少額を払う）を、法人の**会計と支出統制のレール**に接続する最小構成の PoC です。サンプル決済ログから **正規化 → 支出統制（事前ブロック）→ 複式仕訳 → 会計取込CSV/JSON → 月次突合** までを 1 コマンドで通します。

---

## ⚠️ ステータス（最初に読んでください）

これは **概念実証（PoC）** です。次を正しく理解した上で使ってください。

- **同梱のサンプルデータ上でだけ動きます。** 実際のブロックチェーン決済・会計ソフト・カード発行会社には**接続していません**。
- **「動くプロダクト」ではありません。** 一連の会計処理フロー（統制→仕訳→出力→突合）を、サンプル入力で再現・検証するためのものです。
- 外部サービス連携（x402実署名 / 会計ソフト / オンチェーン照合）は**差込口（アダプタ）と参照実装**まで。実接続には各自の鍵と、下記の未確認事項の解決が必要です。
- **税務的な正しさは保証しません。** 生成される勘定科目・課税区分はスキーマ検証用のサンプルです。実運用の前に会計・税務の専門家に確認してください。

---

## できること / できないこと

| | 状態 |
|---|---|
| 決済ログの正規化・重複排除・通貨正規化 | ✅ 動作（サンプル上） |
| 支出統制（1決済・カテゴリ月次・コストセンター月次の上限、事前ブロック） | ✅ 動作 |
| 複式仕訳の生成（借貸一致検証つき） | ✅ 動作 |
| 会計取込用 CSV / JSON の出力 | ✅ 動作（ファイル出力まで） |
| 月次突合レポート（消化率・違反件数） | ✅ 動作 |
| x402 実署名・実決済 | 🧪 参照実装のみ（testnet鍵が必要、未接続） |
| freee / MF クラウド連携 | 🧪 参照実装のみ（APIトークンが必要、未接続。MFは仕様非公開のため暫定） |
| **Ramp 連携** | ❌ **非対応**（下記参照。参照実装として残置） |
| オンチェーン照合（RPC） | 🧪 任意・参照実装のみ |

### Ramp について（重要）

当初は支出上限ルールの供給元として Ramp を想定していましたが、調査の結果 **2つの理由で本連携は行いません**。

1. **提供地域**：Ramp の口座保有（顧客）対象は米国・カナダ・英国・EU/EEA が中心で、**日本法人が口座を開設できることは公開情報から確認できませんでした**（JPY建てのカード発行や海外送金は、米英等の既存Ramp顧客向けの機能）。
2. **API**：Ramp Developer API の `/v1/transactions` は**読み取り専用**で、**外部（x402）決済を取引として書き込む公開エンドポイントは存在しません**。

このため `RampPolicySource` 等は**契約リファレンス（動かない設計参考）としてのみ残置**しています。本 PoC の支出統制は、`config/` に定義したルールで完結します。

---

## クイックスタート

```bash
pip install -r requirements.txt

# サンプル決済ログ -> out/ に全成果物を生成
PYTHONPATH=src python3 -m x402_ramp run-all

# テスト（単体 + E2E）
python3 -m pytest
```

### 出力例（サンプルログ 99 件）

```
[ingest] 99 events / parse errors: 0
[normalize] 98 events (重複除外 1) warnings: {unknown_vendor:2, unknown_agent:1, missing_tx_ref:2, duplicate_event:1}
[journalize] 196 lines / debit=226.12 credit=226.12
[control] mode=block {'ok': 93, 'blocked': 5} / signed=93
[export] csv rows=196 (header/型検証 OK) / json lines=196 (スキーマ検証 OK)
[reconcile] 30 rows
```

`signed=93` は**モック署名が呼ばれた回数**（実署名ではありません）。blocked の 5 件では署名関数に到達しません（＝支出範囲を決済の手前で拘束する、というこの PoC の主眼）。

---

## パイプライン

```
[x402 決済ログ JSONL]
   │ ingest        パースのみ。金額は Decimal（float を通さない）
   ▼
[正規化]           スキーマ整形 / tx_ref 重複排除 / 通貨正規化
   │               vendor→category・勘定, agent→cost_center 写像
   ▼
[仕訳]             借方=費用勘定 / 貸方=USDC出金。借貸一致を検証
   ▼
[統制]             per_tx → cost_center → category の順で上限判定
   │               事前=署名前に authorize()。blocked なら署名しない
   ▼
[出力]             journal.csv / journal.json（会計取込用）
   ▼
[突合]             月次で誰が・何に・いくら / 消化率・違反件数
```

外部連携は「ポート（差込口）」として抽象化されており、既定はすべてローカル実装です。

```
--signer {mock,x402}     署名（既定 mock）
--policy {config,ramp}   支出統制ルールの供給元（既定 config）
--ledger {file,freee,mf} 会計台帳の出力先（既定 file）
--chain  {noop,rpc}      オンチェーン照合（既定 noop）
```

実接続用の実装（`x402`/`freee`/`mf`/`rpc`）は、必要な環境変数が未設定なら**通信せず即エラー**で止まります（`.env.example` 参照）。鍵・トークンはコードにも `config/` にも置かず、環境変数で渡します。

---

## 設定（写像・しきい値はコードに埋めない）

| ファイル | 内容 |
|---|---|
| `config/rules.yaml` | per-tx 上限・月次カテゴリ上限・月次 cost center 上限・違反時モード |
| `config/vendor_category.csv` | `vendor → category, 借方勘定` |
| `config/agent_cost_center.csv` | `agent_id → cost_center` |
| `config/accounting_format.yaml` | 取込CSVの列順・ヘッダ・書式（freee/MF 等に合わせて差替え可能） |

---

## 範囲外・未確認

- **税務的妥当性**：勘定科目・課税区分は未確認のサンプル。実運用前に専門家確認が必要。
- **通貨換算**：USDC→JPY は参考値。正式な記帳レートは会計側の運用に従う（本 PoC では確定しない）。
- **オンチェーン確定性**：ログの `amount` を信頼する設計。オンチェーン照合は範囲外（任意アダプタ）。
- **LLM 呼び出しは 0**：分類は写像表、判定はルール。金額判定にモデルのぶれを入れない。
- マルチテナント・権限管理・UI は範囲外（CLI とファイル入出力のみ）。

## ランディングページ

公開用のランディングページ（英語）を `site/` に置いています。React + Vite の静的サイトで、
`npm run build` の出力先は `docs/` です（GitHub Pages の "Deploy from a branch → main / /docs" でそのまま公開できます）。

```bash
cd site && npm install && npm run build
```

背景動画・ロゴ・図はすべて本プロジェクト用に生成／作図したもので、フォントは SIL OFL の
Archivo / Inter を同梱しています。詳細は [`site/README.md`](./site/README.md) を参照してください。

---

## ライセンス

[MIT](./LICENSE) で公開しています。

---

*This is a proof-of-concept built against public specifications (x402, freee API). It is not affiliated with, endorsed by, or connected to Ramp, freee, Money Forward, or Coinbase.*
