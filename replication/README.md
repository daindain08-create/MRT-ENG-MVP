# MRT-ENG-MVP v0.1.2 — 固定合成回帰の再現パッケージ

版: **0.1.2**。対象別の正式ライセンスと帰属表示は `LICENSE-SCOPE.md` を参照してください。
関連報告書: [MRT Technical Report Version 1.0](https://doi.org/10.5281/zenodo.24750985)。
このパッケージのファイルセットは OP52 保全ZIPそのものではありません。エンジン4点を無変更で収録し、合成入力・期待値は非公開参照だけを除去した公開用コピーです。

## 1. パッケージと環境

- `src/`: 無変更の v0.1.2 エンジン4点。エントリーポイントは `mrt_eng_mvp.py`。
- `inputs/`: v2 は主入力、v1 は旧欠損 D02 の負対照、v3 は追加登録対照。**CLIの引数順は v2、v1、v3**。v3 は単独で使えません。入力ファイルのベース名を変更しないでください。
- `expected/`: 開発回帰用の照合鍵 v1/v2/v3。ランナーに渡さない。v1 が D/F41、v2 が D02 と L02、v3 が診断の親欄/原因欄、登録対照、固定内容と評価ビューの照合を補います。
- 実行環境は **CPython 3.12.16、標準ライブラリのみ**。基準は Linux x86_64（linux/amd64）、UTF-8 を利用できる端末。Lean、pip追加依存、ネット接続、Drive認証は不要。OP52 の実ランタイムのバイナリは配布しません。
- [Python公式配布](https://www.python.org/downloads/release/python-31216/)のほか、Docker 利用者には [公式 Python イメージ一覧](https://github.com/docker-library/official-images/blob/master/library/python) の `python:3.12.16-slim-bookworm` が任意の候補です。使用する場合は linux/amd64 のイメージと digest を記録してください。当該イメージでのMRT実行とdigestの固定は未実施。Dockerは必須ではありません。

## 2. 実行手順（利用可能な版のパッケージのルートで）

まず `sha256sum -c SHA256SUMS.txt` で全収録ファイルの整合を確認し、OS・アーキテクチャ、`python3 --version`、実行日時を記録します。照合鍵は照合者が別に保有し、ランナーの作業領域に置く必要はありません。次は一例としてGNU timeoutのあるLinuxでの固定手順です。

```sh
timeout 30s python3 -I -B src/mrt_eng_mvp.py \
  inputs/MRT-ENG-INPUT-v2.json \
  inputs/MRT-ENG-INPUT-v1.json \
  inputs/MRT-ENG-INPUT-v3.json \
  > replay.stdout.json 2> replay.stderr.txt
rc=$?
printf '%s\n' "$rc" > replay.exit_code.txt
```

出力・標準エラー・終了コードは未加工で保存します。stdout内の `runtime`、`input_sha256`（v2）、`overlay_sha256`（v3）を版と照合表で確認します。終了コード0は合格ではありません。出力の `acceptance=NOT_ADJUDICATED` を上書きせず、次の照合結果を別記します。

## 3. 実行後の照合（開発用期待値と照合。独立な科学評価ではない）

| 範囲 | 照合先と観測項目 |
|---|---|
| D01〜D07、X0/X1 | 鍵v1の `D` を `fixture_id`、`snapshot_id`、対象・範囲・資料版・規則版で対応させる。`results[].evaluation_trace.X0/X1.judgment` の `V/Q`、`axes`、`valid_paths` を比較。X1では成立責任とcoverageを別に確認し、`typed_delta` と `invalidation.paths/upstream_claims` を別に照合。根拠は支持経路と義務の記録も読む。鍵の要約理由は文章の逐字一致ではなく、根拠の対応で確認する。 |
| D02とD06/D07 | 鍵v2のD02指定に対し `normalized_IR` の型付き参照を確認し、未証明をUのまま保持する。D06/D07の未評価項目を新たな成立済み義務にせずCompletenessのcoverageに保持する。 |
| F41-01/02 | 鍵v1の `F41` と `F41[].cases` を照合。F41-01はD02/D03/D05の実際の支持経路状態（適合性・証拠状態・経路状態を分離）と出力中の未改変/変異結果を確認する。F41-02はD02/D03の `observations` のm1受理、m2〜m6拒否を確認し、型・ID・版の比較と変更集合の範囲を保つ。 |
| L02 | 鍵v2の `L02` を `L02_controls` のIDで対応。正1件の受理、負20件の構造FAIL、負例の正式Judgment非発行と `diagnostic.field_path` を確認。L02-18は鍵v3で `cause_path` も個別照合。正対照の構造受理はJudgment発行を意味しない。旧D02負対照を含む。 |
| 固定内容 / 登録対照 | 鍵v3の `shared` と `added_controls`。各ケースの `normalized_IR.X0/X1.records` と `fixed_registration` を型・ID・版で突合。共有キーの全内容を比較し、X0の履歴参照を最新版に付け替えず登録内容と照合する。値の変化がある `evaluation_views` は別に確認し、変更集合に混ぜない。R01は4件の照会と現行採否、R02/R03は衝突キー・位置・原記録保持・Judgment非発行。集計一致のみで個別照合を省略しない。 |

旧記録は当時の集計（7ケース合計で共有キー50、X0固定記録66）とも照合できますが、照合単位は同一ケース内の型・ID・版であり、ケースをまたぐ同名キーは合算して同一視しません。
元のOP52 stdoutとは**バイト同一を要求しません**。リンク除去で入力v2/v3のハッシュが変わり、入力由来のハッシュが Evidence や履歴内の派生ハッシュにも伝播します。ハッシュ値は無視せず、公開コピーに対して整合するかを別途確認します。D/F41/L02/Rの期待判定は変更していません。未照合、不一致、異なる環境は区別して記録してください。

## 4. 単回再現検証の結果

- CPython 3.12.16 / Linux x86_64、標準ライブラリのみ。旧実行から分離したチーム内環境で、エンジンを一度だけ実行。照合鍵は実行側に渡していません。
- 一次結果 **REPLAY_MATCH**、SERAによる独立採点 **PASS**、統合裁定 **REPLAY_ACCEPTED**。適用範囲は固定合成回帰のみです。
- 旧OP52出力との差分 **99/99** はハッシュ欄に所在を説明済みです（上位の入力ハッシュ2、Evidenceの入力由来ハッシュ71、固定Evidenceの派生ハッシュ19、内部履歴投影ハッシュ7）。内部履歴投影について、SENA一次検査は差分の所在と生成経路の確認までで、投影ハッシュを独立再計算していません。SERA最終静的監査では、保存投影から旧版・公開版の投影ハッシュをそれぞれ再計算し、両版とも **7/7一致**しました。これはエンジンの追加追試ではありません。旧固定レコード66件の解決と内容はSENAが別に個別照合しました。判定内容に差は観測されていません。
- 外部第三者による再現、一般入力対応、完全なG2適合、科学的有効性は未実証です。

## 5. 配布範囲

対象は固定合成回帰のみです。元の保全ZIP、実行の生出力・環境ログ、内部採点記録、非公開研究資料、別検証のコードは含めません。ライセンスの対象範囲と帰属表示は `LICENSE-SCOPE.md` を参照してください。

**English summary:** This package provides fixed synthetic regression materials. Four Python source files, three inputs and three expected-result files are byte-identical to the replay candidate. One replay in a separate team environment (CPython 3.12.16 on Linux x86_64) matched the fixed expectations and passed separate SERA scoring. All 99 differences from the earlier output were localized to hash fields; SENA’s initial inspection did not recompute the seven internal historical projection hashes. In the final static audit, SERA recomputed them from stored projections and matched 7/7 for each of the original and release versions, without another engine run. No external third-party replay, general-input support or scientific validity has been demonstrated. The Python sources are MIT-licensed; the synthetic inputs, expected results, and original documentation are CC BY 4.0. Attribution: dinastand.
