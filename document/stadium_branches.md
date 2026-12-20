# Phase 10　各場公式データの取得計画

大村以外の23場は **1場につき1ブランチ・1 PR** で追加する。最初の対応は[浜名湖（06）の4項目](../README.md#浜名湖の独自展示機力評価コメント機材交換phase-10)。

対象は各場公式の独自展示、機力評価、選手コメント、機材交換。Open APIの日別取得、全国公式オッズ、相対風向は既存の共通処理を使う。現時点で `collect-stadium`、`backfill-stadium`、`collect-equipment` は江戸川（03）・平和島（04）・多摩川（05）・浜名湖（06）・蒲郡（07）・常滑（08）・津（09）・三国（10）・びわこ（11）・住之江（12）・尼崎（13）・鳴門（14）・宮島（17）・徳山（18）・下関（19）・若松（20）・芦屋（21）・福岡（22）・唐津（23）・大村（24）に対応。戸田（02）は独自展示と機材資料の確認、桐生（01）は独自展示・モーター素性・機材資料の確認、丸亀（15）は `collect-equipment` のみ。児島（16）は `collect-stadium` と `collect-equipment` に対応。福岡（22）の `collect-equipment` はボートのみ。

## ブランチ一覧と着手順

[実装手順書のPhase 10](boatrace_crawler_implementation.md#phase-10他場への独自データ収集の展開)に沿った着手順の案。未着手の場は無い。「掲載調査」は4項目の有無と過去日を指定できるかの確認から始める。

| 順 | 場番号 | 場名 | ブランチ | 最初に調べる項目 |
|---:|:---:|---|---|---|
| 1 | 06 | 浜名湖 | `codex/phase10-06-hamanako` | 独自展示・機力評価・選手コメント・機材交換を実装済み（2026-12-20確認） |
| 2 | 08 | 常滑 | `codex/phase10-08-tokoname` | [独自展示・機力評価・選手コメント・機材交換を実装済み](../README.md#常滑の独自展示機力評価コメント機材交換phase-10) |
| 3 | 13 | 尼崎 | `codex/phase10-13-amagasaki` | [独自展示・機力評価・選手コメント・機材交換を実装済み](../README.md#尼崎の独自展示機力評価コメント機材交換phase-10) |
| 4 | 19 | 下関 | `codex/phase10-19-shimonoseki` | [独自展示・機力評価・選手コメント・機材交換を実装済み](../README.md#下関の独自展示機力評価コメント機材交換phase-10) |
| 5 | 20 | 若松 | `codex/phase10-20-wakamatsu` | [独自展示・機力評価・選手コメント・機材交換を実装済み](../README.md#若松の独自展示機力評価コメント機材交換phase-10) |
| 6 | 21 | 芦屋 | `codex/phase10-21-ashiya` | [独自展示・機力評価（前節）・選手コメント・機材交換を実装済み](../README.md#芦屋の独自展示機力評価コメント機材交換phase-10) |
| 7 | 07 | 蒲郡 | `codex/phase10-07-gamagori` | [独自展示・機力評価・コメント・機材交換を実装済み](../README.md#蒲郡の独自展示機力評価コメント機材交換phase-10) |
| 8 | 09 | 津 | `codex/phase10-09-tsu` | [独自展示・機力評価・コメント・機材交換を実装済み](../README.md#津の独自展示機力評価コメント機材交換phase-10) |
| 9 | 10 | 三国 | `codex/phase10-10-mikuni` | [独自展示・コメント・機材交換を実装済み](../README.md#三国の独自展示コメント機材交換phase-10)。機力評価は未確認。[PR #20](https://github.com/Yuta20132/boatrace_crawler/pull/20) |
| 10 | 15 | 丸亀 | `codex/phase10-15-marugame` | [機材交換のみ対応](../README.md#丸亀の機材交換phase-10)。独自展示・機力評価・コメントは未確認。[PR #21](https://github.com/Yuta20132/boatrace_crawler/pull/21) |
| 11 | 23 | 唐津 | `codex/phase10-23-karatsu` | [独自展示・機力評価・コメント・機材交換を実装済み](../README.md#唐津の独自展示機力評価コメント機材交換phase-10) |
| 12 | 01 | 桐生 | `codex/phase10-01-kiryu` | [独自展示・モーター素性・機材資料の確認](../README.md#桐生の独自展示モーター素性機材資料phase-10)。世代登録・選手発言は未対応。[PR #24](https://github.com/Yuta20132/boatrace_crawler/pull/24) |
| 13 | 02 | 戸田 | `codex/phase10-02-toda` | [独自展示・機材資料の確認](../README.md#戸田の独自展示機材資料phase-10)。機力評価・選手発言・世代登録は未対応。[PR #25](https://github.com/Yuta20132/boatrace_crawler/pull/25) |
| 14 | 03 | 江戸川 | `codex/phase10-03-edogawa` | [機力・展示評価・機材交換](../README.md#江戸川の機力展示評価機材交換phase-10)。独自計測秒数・選手発言は未確認。[PR #26](https://github.com/Yuta20132/boatrace_crawler/pull/26) |
| 15 | 04 | 平和島 | `codex/phase10-04-heiwajima` | [機力評価・モーター交換](../README.md#平和島の機力評価モーター交換phase-10)。展示・選手発言・ボート交換は未確認 |
| 16 | 05 | 多摩川 | `codex/phase10-05-tamagawa` | [独自展示・機材交換](../README.md#多摩川の独自展示機材交換phase-10)。機力評価・選手発言は未確認 |
| 17 | 11 | びわこ | `codex/phase10-11-biwako` | [独自展示・機材交換](../README.md#びわこの独自展示機材交換phase-10)。機力評価・選手発言は未確認 |
| 18 | 12 | 住之江 | `codex/phase10-12-suminoe` | [選手コメント・機材交換](../README.md#住之江の選手コメント機材交換phase-10) |
| 19 | 14 | 鳴門 | `codex/phase10-14-naruto` | [独自展示・機力評価・選手コメント・機材交換](../README.md#鳴門の独自展示機力評価選手コメント機材交換phase-10) |
| 20 | 16 | 児島 | `codex/phase10-16-kojima` | [独自展示・機力評価・選手コメント・機材交換](../README.md#児島の独自展示機力評価選手コメント機材交換phase-10) |
| 21 | 17 | 宮島 | `codex/phase10-17-miyajima` | [独自展示・機力評価・選手コメント・機材交換](../README.md#宮島の独自展示機力評価選手コメント機材交換phase-10) |
| 22 | 18 | 徳山 | `codex/phase10-18-tokuyama` | [独自展示・機力評価・選手コメント・機材交換](../README.md#徳山の独自展示機力評価選手コメント機材交換phase-10)。直線は非提供。展示評価は未確認。[PR #36](https://github.com/Yuta20132/boatrace_crawler/pull/36) |
| 23 | 22 | 福岡 | `codex/phase10-22-fukuoka` | [独自展示・機力評価・選手コメント・ボート交換](../README.md#福岡の独自展示機力評価選手コメント機材交換phase-10)。モーター交換と展示評価は未確認。[PR #37](https://github.com/Yuta20132/boatrace_crawler/pull/37) |
| 済 | 24 | 大村 | `codex/phase7-omura` | [実装済みの4項目](../README.md#大村の独自展示機力コメントphase-7173)を回帰確認 |

## 進め方

1. 最新の `master` から着手する場だけを切る。浜名湖の例は以下のとおり。次の場は前のPRをマージしてから同じ手順で始める。

   ```sh
   git switch master
   git pull --ff-only origin master
   git switch -c codex/phase10-06-hamanako
   ```

2. 各場公式の対象URLと確認日を記録し、4項目それぞれを「対応」「非提供」「未確認」「見送り（理由）」に分けてPRに記載する。展示前や非開催日の空欄だけで非提供と判断しない。取得できる項目がなければ調査結果のみを残し、対応済みの場には加えない。
3. 浜名湖のPRで、必要な範囲から大村固定の処理を共通化する。後続の場は原文で同じ構造を確認できた部分を再利用する。場固有のURL、列名、単位、評価の凡例はその場のテストと一緒に追加する。
4. PRには実行したCLI、対象日・R、保存件数、テスト結果を添える。マージ時にこの表の該当行を対応項目とPRリンクに更新し、READMEに利用例を追加する。

## 実装時の確認箇所

| 箇所（`src/boatrace_crawler/` 配下） | 確認すること |
|---|---|
| `cli.py` | 場ごとの対応画面を選ぶ。`--page all` は対応画面だけを取得し、未対応の場・画面の明示指定は通信前にエラーにする |
| `clients/official.py`、`services/official.py` | 場と画面からURL・パーサー・`source_kind` を選ぶ。大村の `omura_race`、`omura_comments` は既存原文の再処理用に維持する |
| `parsers/omura.py`、`repositories/stadium.py` | レース・開催節検索とコメント保存の場番号24固定を確認する。前回値は対象場の取得元で比較する |
| `services/equipment.py`、`repositories/equipment.py` | 一斉交換日と機材番号を裏付ける資料がある場だけ対応する。世代不明なら番号を残し、世代IDはNULLにする |

## 場ごとの完了チェック

- [ ] 小さな原文fixtureで、正常時、未掲載、別日・別場・別Rへの遷移を検証する。行順が変わっても枠番で番組と照合する。
- [ ] 独自展示は `original_exhibitions` の一周・半周・まわり足・直線を区別する。機力評価は `entry_motor_ratings` に元の表記を残す。コメントは `racer_comments` に保存し、発言時刻や対象Rを推測しない。
- [ ] 専用テストDBに対象場と大村の同日・同Rの番組を用意し、取得結果と成功済み判定が混ざらないことを確認する。
- [ ] 対応画面をCLIから取得し、同じ原文を `--metadata` で再処理しても件数・取得ID・公開時刻が変わらないことを確認する。過去日対応なら `backfill-stadium` の再開と成功済みスキップも検証する。
- [ ] `uv run pytest` で新しい場と大村の回帰テストを実行し、[MySQL統合テスト](../README.md#ローカルでの確認)の実施有無を明記する。
