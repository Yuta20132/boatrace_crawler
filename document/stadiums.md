# 場別の取得手順

[README](../README.md) の手順で接続先を設定し、レース単位のデータは先に対象日の番組を取り込みます。各場の見出しの数字が `--stadium` に渡す場番号です。日付は掲載を確認した時点の例で、過去の画面を再取得できない場合があります。

コマンドはリポジトリ直下で実行します。`python -m` で始まる例は、ホストの仮想環境で実行するか、先頭に `docker compose run --rm -T crawler` を付けてください。機材の使用開始日が開発用DBの運用範囲を外れる場合は専用の検証DBを使ってください。

[01 桐生](#01-桐生) · [02 戸田](#02-戸田) · [03 江戸川](#03-江戸川) · [04 平和島](#04-平和島) · [05 多摩川](#05-多摩川) · [06 浜名湖](#06-浜名湖)

[07 蒲郡](#07-蒲郡) · [08 常滑](#08-常滑) · [09 津](#09-津) · [10 三国](#10-三国) · [11 びわこ](#11-びわこ) · [12 住之江](#12-住之江)

[13 尼崎](#13-尼崎) · [14 鳴門](#14-鳴門) · [15 丸亀](#15-丸亀) · [16 児島](#16-児島) · [17 宮島](#17-宮島) · [18 徳山](#18-徳山)

[19 下関](#19-下関) · [20 若松](#20-若松) · [21 芦屋](#21-芦屋) · [22 福岡](#22-福岡) · [23 唐津](#23-唐津) · [24 大村](#24-大村)

## 01 桐生

### 独自展示・モーター素性・機材資料

2026-12-20に12月1日・2日のスマホ版を確認しました。[直前情報](https://www.kiryu-kyotei.com/sp/ajax/ajax_cyokuzen.php?day=20261202&race=1)は半周・まわり足・直線（秒）を保存します。一周はNULLです。[出走表](https://www.kiryu-kyotei.com/sp/ajax/ajax_syussou.php?day=20261202&race=1)は節ごとのモーター素性（◎○△）を保存します。初おろしの節は素性が未掲載で、画像なしの `－` も未掲載とします。欠場で機番が空の艇は評価を保存しません。日付とRはURL、枠と登録番号は取り込み済み番組と照合し、素性は機番も照合します。記者コメントは選手発言から除外します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 01 --date 2026-12-02 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 01 --start-date 2026-12-01 --end-date 2026-12-02
```

再処理は `--page race` または `--page ratings` と `--metadata` を指定します。

### 桐生の機材資料

2026-12-20確認。[モーターランキング](https://www.kiryu-kyotei.com/modules/datafile/?page=index_motorrank)の入替告知から使用開始日とランキング掲載予定日を読み取ります。[ボートランキング](https://www.kiryu-kyotei.com/modules/datafile/?page=index_boatrank)では番号別の算出期間を表示します。未使用で期間が空の番号も残します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-equipment --stadium 01 --kind motor --as-of 2026-12-21
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-equipment --stadium 01 --kind boat --as-of 2026-12-02
```

機材ランキングのURLは現行画面固定です。`--as-of` はモーター告知の使用開始日またはボートの集計終了日と照合します。画面更新後は `--metadata` で保存時のメタデータを指定してください。モーター番号は12月25日掲載予定で、ボートは一斉交換日が未確認です。原文と未公開の取得履歴だけを保存します。[前日予想](https://www.kiryu-kyotei.com/modules/pdf/)のコメントはレース全体の寸評のため選手発言から除外します。

## 02 戸田

### 独自展示・機材資料

2026-12-20に[公式画面](https://www.boatrace-toda.jp/index_open_pc.html)と[12月19日1Rの展示XML](https://www.boatrace-toda.jp/xml/kaisai/20261219/race_table_original_01.xml)を照合しました。番組を先に取り込みます。XMLに開催日・R番号・登録番号がないため日付とRはURLで、全艇の氏名と枠は番組と選手マスタで確認します。一周（rnd）、まわり足（cnr）、直線（str）を秒で保存します。ハイフンはNULLです。未掲載でHTTP 404なら取得失敗として再実行対象に残ります。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 02 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 02 --start-date 2026-12-19 --end-date 2026-12-19
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-equipment --stadium 02 --kind motor --as-of 2026-12-14
```

[モーター](https://www.boatrace-toda.jp/data/motor_ranking.html)と[ボート](https://www.boatrace-toda.jp/data/boat_ranking.html)は節の終了日を指定します。ボートは `--kind boat`。番号別の算出期間のみ確認できるため世代登録は保留です。再処理は `--metadata` でXMLのメタデータを指定し、展示には `--page race` も付けます。記者寸評は選手発言から除外し、機力評価は未確認です。

## 03 江戸川

### 機力・展示評価・機材交換

既存DBで江戸川の機力・展示評価を取り込む前に [008_edogawa.sql](../schema/migrations/008_edogawa.sql) を一度適用してください。`original_exhibitions.exhibition_rating_mark` は表示記号用で、既存行はNULLです。

2026-12-20に[公式スマホ版の出走表](https://www.boatrace-edogawa.com/sp/index.php?day=20261218&page=yosou-syussou&race=1)と[出走表・直前情報の共通データ](https://www.boatrace-edogawa.com/sp/ajax/ajax_syussou.php?day=20261218&race=1)を確認しました。出足・伸足と展示評価（◎○△×）を1回の取得で保存します。`--page race` と `--page ratings` は同じ取得元です。展示評価は枠で照合し、独自の計測秒数は未確認です。欠場で `.item-pinfo` と機番が無い艇は枠と登録番号を残し、機番は作らず評価を保存しません。波巧拙と記者予想は機力評価・選手発言から除外します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 03 --date 2026-12-18 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 03 --start-date 2026-12-18 --end-date 2026-12-18
```

番組を先に取り込んでください。再処理は `--page race --metadata` に対応するメタデータを指定します。[モーター](https://www.boatrace-edogawa.com/modules/kouryaku/motor_seiseki.php)と[ボート](https://www.boatrace-edogawa.com/modules/kouryaku/boat_seiseki.php)の使用開始日は、接続先スキーマで `collect-equipment --stadium 03 --kind motor --start-date 2026-05-11` を実行し、ボートは `--kind boat` に変更します。

## 04 平和島

### 機力評価・モーター交換

2026-12-20に[おかぺんモーター評価](https://www.heiwajima.gr.jp/01motor/motor_assessment.htm)の11月16日更新分を確認しました。番組を先に取り込み、Rを指定せず実行します。対象日の登録済み全Rへ、評価・出足・伸びを記号のまま保存します。更新日が対象節の前検日と一致し、選手登録番号と機番の組が一致する必要があります。記者の短評は選手発言から除外します。非開催で独自展示は未確認です。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 04 --date 2026-11-22 --page ratings
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 04 --kind motor --start-date 2026-06-18
```

[新モーターの告知](https://www.heiwajima.gr.jp/00news/00news.htm)と評価表の集計開始日を照合し、当節掲載の44基を確認しました。ボートは交換日未確認です。URLは現行節固定なので、画面更新後は同じコマンドに `--metadata` を付けて当時の原文を指定します。機材の場合は告知、評価表の順で2件指定します。

## 05 多摩川

### 独自展示・機材交換

[公式のオリジナル展示](https://www.boatrace-tamagawa.com/modules/yosou/oriten.php?day=20261218&race=1&if=1)を番組取り込み後に取得します。本文に開催日がないため日付は取得URL、Rは選択中のタブで確認します。 枠と登録番号を番組と照合し、一周・まわり足・直線を秒で保存します。一周の `--.--` は未計測としてNULLにし、まわり足・直線の数値は残します。記者予想は機力評価や選手発言に含めません。機材は公式一覧の使用開始日と指定日が一致するときに登録します。

```bash
python -m boatrace_crawler.cli collect-stadium --stadium 5 --date 2026-12-18 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 5 --start-date 2026-12-18 --end-date 2026-12-18
python -m boatrace_crawler.cli collect-equipment --stadium 5 --kind motor --start-date 2026-04-18
python -m boatrace_crawler.cli collect-equipment --stadium 5 --kind boat --start-date 2026-04-18
```

## 06 浜名湖

### 独自展示・機力評価・コメント・機材交換

既存DBには [007_hamanako.sql](../schema/migrations/007_hamanako.sql) を一度適用します。直前気配の「行き足」と「ピット離れ」を保存するため、`entry_motor_ratings` に `approach_rating` と `pit_exit_rating` を追加します。既存行では両列ともNULLです。新規DB用DDLには反映済みです。

先に[対象日の番組](../README.md#日別データを取り込む)を取り込んでください。場番号を省略すると大村になります。浜名湖の `--page all`（既定）は次の4画面を各Rで取得します。

| `--page` | 浜名湖公式の画面 | 保存内容 |
|---|---|---|
| `race` | [独自展示](https://www.boatrace-hamanako.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1) | 一周・まわり足・直線（秒） |
| `comments` | [選手成績](https://www.boatrace-hamanako.jp/modules/yosou/group-syussou.php?day=20261217&race=3&if=1) | 出足・伸足・回足と選手の前日コメント |
| `ratings` | [モーター評価・履歴](https://www.boatrace-hamanako.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=3&if=1) | 今回のモーター評価 |
| `before` | [直前予想](https://www.boatrace-hamanako.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=1&if=1) | 行き足・回り足・ピット離れ・モーター評価 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 06 --date 2026-12-17 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 06 --start-date 2026-12-12 --end-date 2026-12-17
```

- 各画面の取得元は `hamanako_<page>` です。独自展示と機力評価は変更のあった枠を追記します。機力評価は `source_fetches.source_kind` ごとに最新行を選びます。直前気配と履歴画面のモーター評価は別々の観測です。
- コメントは対象Rに紐づけて取得ごとに保存します。同日2走なら同じ発言が両Rに載る場合があります。「当日」欄は試運転記者の所見のため選手コメントから除きます。掲載時刻はNULLです。
- 展示前や直前気配が全枠空欄の場合は再取得対象です。原文再処理は単発コマンドでRと画面を指定し、例として `--page comments --metadata /app/data/raw/hamanako_comments/2026-12-17/対象ファイル.html.meta.json` を付けます。

### 浜名湖の機材世代

[モーターランキング](https://www.boatrace-hamanako.jp/modules/datafile/)と[ボートデータ](https://www.boatrace-hamanako.jp/modules/datafile/?page=index_boat)で使用開始日と番号を照合します。2026年12月20日確認時点では開始日が異なります。次の例は現行DDLと24場を登録した接続先スキーマで実行します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 06 --kind motor --start-date 2026-04-09
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 06 --kind boat --start-date 2026-10-10
```

公式一覧は現行世代が対象です。同じ資料が開始日と番号を示すため `notice_fetch_id` と `fetch_id` は同一です。過去世代の再処理には当時の原文の `--metadata` を1件指定します。個別の部品交換は機材の世代交代に含めません。

他場の計画は[場別ブランチ一覧](stadium_branches.md)を参照してください。

## 07 蒲郡

### 独自展示・機力評価・コメント・機材交換

2026-12-20に蒲郡公式の12月17日・19日分と展示前の20日分を確認しました。先に対象日の番組を取り込んでください。

| `--page` | 取得単位と保存内容 |
|---|---|
| `race` | [オリジナル展示](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/time/time202612190701.htm)の一周・まわり足・直線（秒）。枠番と登録番号で番組を照合します。 |
| `ratings` | [番記者の機力診断](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/motor/motor202612190701.htm)の[日別データ](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/js/motor2026121907.js)を機番で全登録Rに対応付けます。モーターパワーは[前節までの実績で10段階](https://www.gamagori-kyotei.com/00help/00help.htm)。「新」や出足・伸び・回り足の記号も表示どおりに保存します。 |
| `comments` | [日別の前日記事・本日記事](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/js/comment2026121907.js)を登録番号別に `previous_day`・`same_day` として保存します。対象Rと発言時刻はNULL。随時更新のNEW記事は対象外です。 |

`--page all --race 1` でも日別データは全日分です。日別の2画面を個別に取得・再処理するときは `--race` を省略します。再処理には `--metadata` で各 `.js.meta.json` を指定します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 07 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 07 --start-date 2026-12-19 --end-date 2026-12-19
```

[公式出走表](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/pdf_A3/pdf_A32026121007.pdf)で使用開始日を確認した2026-08-11の世代に限り、[モーター](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/contents/01history/01history_motor0703.htm)・[ボート](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/contents/01history/01history_boat0703.htm)の履歴で集計開始日と番号を照合します。接続先スキーマで実行します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 07 --kind motor --start-date 2026-08-11
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 07 --kind boat --start-date 2026-08-11
```

## 08 常滑

### 独自展示・機力評価・コメント・機材交換

[対象日の番組](../README.md#日別データを取り込む)を取り込んでから実行します。浜名湖対応済みのDBに追加の列は不要です。既定の `--page all` で1Rあたり次の4画面を取得します。

| `--page` | 常滑公式の画面 | 取得元と保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-tokoname.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1) | `tokoname_race` 一周・まわり足・直線（秒） |
| `ratings` | [選手成績](https://www.boatrace-tokoname.jp/modules/yosou/group-syussou.php?day=20261217&race=3&if=1) | `tokoname_ratings` 出足・伸足・回足 |
| `motor` | [モーター履歴](https://www.boatrace-tokoname.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=2&if=1) | `tokoname_motor_rating` 今回のモーター評価 |
| `comments` | [選手コメント](https://www.boatrace-tokoname.jp/modules/yosou/group-syussou.php?day=20261217&race=3&kind=1&if=1) | `tokoname_comments` 前日・直前の選手発言。記者所見と過去欄は除外 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 08 --date 2026-12-17 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 08 --start-date 2026-12-13 --end-date 2026-12-18
```

機力評価は取得元ごとに前回値と比較します。コメントの掲載時刻は不明のためNULLです。開催日中にしか取得していないコメントは過去取得で再確認します。原文再処理は単発コマンドに `--page` と `--metadata` を追加し、1レース1画面を指定します。

[モーター](https://www.boatrace-tokoname.jp/modules/datafile/)と[ボート](https://www.boatrace-tokoname.jp/modules/datafile/?page=index_boat)は各一覧の現行使用開始日を指定します。現行DDLと24場を登録した接続先スキーマで実行してください。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 08 --kind motor --start-date 2026-10-06
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 08 --kind boat --start-date 2026-06-29
```

## 09 津

### 独自展示・機力評価・コメント・機材交換

2026-12-20に津公式の12月19日・20日分を確認しました。先に対象日の番組を取り込んでください。3画面ともレース単位で、選択中の開催日・R番号と枠別の登録番号を照合します。

| `--page` | 保存内容 |
|---|---|
| `race` | [オリジナル展示](https://www.boatrace-tsu.com/modules/yosou/group-tenji.php?day=20261219&race=12&kind=1&if=1)の一周・まわり足・直線（秒）。展示前の「表示するデータがありません」は未掲載です。 |
| `ratings` | [出走表](https://www.boatrace-tsu.com/modules/yosou/group-syussou.php?day=20261219&race=12&if=1)のモーター番号を番組と照合し、出足・伸足を画像の記号（`ico_mark01.png` から順に◎・○・△・×）で保存します。 |
| `comments` | [選手コメント](https://www.boatrace-tsu.com/modules/yosou/group-syussou.php?day=20261219&race=12&kind=1&if=1)の当該欄のみ。過去コメントは除外し、発言時刻はNULLです。 |

[モーター](https://www.boatrace-tsu.com/modules/datafile/?page=index_motorrank)は当節を含む右表、[ボート](https://www.boatrace-tsu.com/modules/datafile/?page=index_boat)は番号一覧を使います。使用開始日はどちらも確認時点で2026-12-10です。再処理は画面ごとに `--page` または機材の `--kind` と `--metadata` で対応する `.html.meta.json` を指定します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 09 --kind motor --start-date 2026-12-10
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 09 --kind boat --start-date 2026-12-10
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 09 --date 2026-12-19 --race 12
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 09 --start-date 2026-12-19 --end-date 2026-12-19
```

## 10 三国

### 独自展示・コメント・機材交換

2026-12-20に12月18日・19日分を確認しました。[独自展示](https://www.boatrace-mikuni.jp/modules/yosou/group-cyokuzen.php?day=20261218&race=1&kind=2&if=1)は一周・まわり足・直線（秒）を保存し、半周はNULLです。[選手成績](https://www.boatrace-mikuni.jp/modules/yosou/group-syussou.php?day=20261218&race=1&if=1)は当該Rの選手コメントだけを保存し、発言時刻はNULLです。評価欄は前日予想のため機力評価から除外します。番組の取り込み後に実行してください。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 10 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 10 --start-date 2026-12-18 --end-date 2026-12-19
```

再処理は `--page race` または `--page comments` と `--metadata` を指定します。[モーター](https://www.boatrace-mikuni.jp/modules/datafile/)と[ボート](https://www.boatrace-mikuni.jp/modules/datafile/?page=index_boat)の使用開始日は、接続先スキーマで `collect-equipment --stadium 10 --kind motor --start-date 2026-03-07` を実行し、ボートは `--kind boat` に変更します。

## 11 びわこ

### 独自展示・機材交換

[公式のオリジナル展示](https://www.boatrace-biwako.jp/modules/yosou/cyokuzen.php?day=20261212&race=1&if=1&kind=2)を番組取り込み後に取得します。開催日とRを選択中のリンクで照合し、調整重量の行を除きます。 枠と登録番号を番組と照合し、一周・まわり足・直線を秒で保存します。記者予想は機力評価や選手発言に含めません。機材は公式一覧の使用開始日と指定日が一致するときに登録します。

```bash
python -m boatrace_crawler.cli collect-stadium --stadium 11 --date 2026-12-12 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 11 --start-date 2026-12-12 --end-date 2026-12-12
python -m boatrace_crawler.cli collect-equipment --stadium 11 --kind motor --start-date 2026-04-08
python -m boatrace_crawler.cli collect-equipment --stadium 11 --kind boat --start-date 2026-04-08
```

## 12 住之江

### 選手コメント・機材交換

番組取り込み後、[新聞5社の特設サイト](https://boatrace-sp.jp/suminoe_yosou_comment/)の対象開催に限り、場・開催日・R・枠・登録番号を照合して選手コメントを保存します。発言時刻は不明のためNULLです。予想印は機力評価に含めません。独自展示は非開催で未確認です。機材一覧は種別ごとに現行の使用開始日を指定します。接続先スキーマで実行してください。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 12 --date 2026-12-02 --page comments --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 12 --start-date 2026-12-02 --end-date 2026-12-02
python -m boatrace_crawler.cli collect-equipment --stadium 12 --kind motor --start-date 2026-03-23
python -m boatrace_crawler.cli collect-equipment --stadium 12 --kind boat --start-date 2026-03-23
```

## 13 尼崎

### 独自展示・機力評価・コメント・機材交換

[対象日の番組](../README.md#日別データを取り込む)を取り込んでから実行します。浜名湖対応の [007_hamanako.sql](../schema/migrations/007_hamanako.sql) 適用済みのDBで利用できます。既定の `--page all` は1レースにつき4画面を取得します。

| `--page` | 尼崎公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-amagasaki.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1) | 一周・まわり足（秒）。直線は非掲載のためNULL |
| `comments` | [選手成績](https://www.boatrace-amagasaki.jp/modules/yosou/group-syussou.php?day=20261217&race=3&if=1) | 前日・当日の選手発言。記者の目と過去欄は除外 |
| `ratings` | [モーター評価・履歴](https://www.boatrace-amagasaki.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=3&if=1) | 今回の評価画像を表示記号（◎○△×）に変換 |
| `before` | [直前予想](https://www.boatrace-amagasaki.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=1&if=1) | 行き足・回り足・ピット離れ・モーター評価 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 13 --date 2026-12-17 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 13 --start-date 2026-12-16 --end-date 2026-12-17
```

取得元は `amagasaki_<page>` です。機力評価は画面ごとに前回値と比較します。コメントは掲載されたRに紐づけ、掲載時刻はNULLとします。「１走後」など本番後と明記された発言は `post_race` として事前予測から除外します。開催日中にしか取得していないコメントは過去取得で再確認します。再処理は単発コマンドに `--page` と `--metadata` を追加し、1レース1画面を指定します。

[モーターランキング](https://www.boatrace-amagasaki.jp/modules/datafile/)と[ボートデータ](https://www.boatrace-amagasaki.jp/modules/datafile/?page=index_boat)の現行使用開始日は2026年12月20日確認時点でともに2026年4月17日です。現行DDLと24場を登録した接続先スキーマで実行します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 13 --kind motor --start-date 2026-04-17
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 13 --kind boat --start-date 2026-04-17
```

## 14 鳴門

### 独自展示・機力評価・選手コメント・機材交換

[出走表](https://www.n14.jp/modules/yosou/group-syussou.php?day=20261219&race=1&if=1)の出足・伸足と選手コメントは同じ原文から保存します。単独指定は `--page ratings` または `--page comments` です。独自展示の一周・まわり足・直線（race）と直前情報の英字の展示評価（before）は別の取得元として扱います。先に番組を取り込みます。4月開始の機材の確認には専用テストDBを使用します。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 14 --date 2026-12-19 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 14 --start-date 2026-12-19 --end-date 2026-12-19
python -m boatrace_crawler.cli collect-equipment --stadium 14 --kind motor --start-date 2026-04-11
python -m boatrace_crawler.cli collect-equipment --stadium 14 --kind boat --start-date 2026-04-11
```

## 15 丸亀

### 機材交換

2026-12-20に[モーター](https://www.marugameboat.jp/asp/htmlmade/marugame/motor/motor02.htm)と[ボート](https://www.marugameboat.jp/asp/htmlmade/marugame/boat/boat02.htm)の使用開始日・番号を確認しました。接続先スキーマで実行します。再処理は各コマンドに `--metadata` で保存済みのメタデータを1件指定します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 15 --kind motor --start-date 2026-09-17
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 15 --kind boat --start-date 2026-06-25
```

非開催日の公式サイトでは過去の独自展示・機力評価・コメントの取得先が確認できず、丸亀の `collect-stadium` と `backfill-stadium` は未対応です。

## 16 児島

### 独自展示・機力評価・選手コメント・機材交換

[専属記者予想](https://www.kojimaboat.jp/asp/kyogi/16/pc/syusso0101.htm)の出足・伸び足と選手コメントを同じ原文から保存します（ratings または comments）。[オリジナル展示](https://www.kojimaboat.jp/asp/kyogi/16/pc/st0201.htm)は一周・まわり足・直線の計測前は未掲載です。先に番組を取り込み、現在掲載中の開催日とRを指定します。URLが固定のため過去日の一括取得はできません。保存原文は元の開催日・R・画面と `--metadata` を指定して再処理できます。「明日」の表記は取得完了時のJST日付を基準に確認します。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 16 --date 2026-12-21 --race 1
python -m boatrace_crawler.cli collect-equipment --stadium 16 --kind motor --start-date 2026-12-10
python -m boatrace_crawler.cli collect-equipment --stadium 16 --kind boat --start-date 2026-11-16
```

モーターとボートの使用開始日は別々です。公式一覧に載った番号のみ登録します。

## 17 宮島

### 独自展示・機力評価・選手コメント・機材交換

既存DBには [009_miyajima.sql](../schema/migrations/009_miyajima.sql) を一度適用してください。「出足・回足」は合算評価のため `acceleration_turn_rating` に保存します。既存行はNULLです。番組を先に取り込み、[宮島公式](https://www.boatrace-miyajima.com/)の同じ応答から展示・評価・コメントを保存します。race、ratings、comments は同じ取得元です。コメントの更新時刻には日付がないため公開日時はNULLです。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 17 --date 2026-12-19 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 17 --start-date 2026-12-19 --end-date 2026-12-19
python -m boatrace_crawler.cli collect-equipment --stadium 17 --start-date 2026-10-20
```

機材は[交換告知](https://www.boatrace-miyajima.com/news_detail.html?id=763)と[当節の抽選表](https://www.boatrace-miyajima.com/raceinfo_timerank.html)で確認した番号のみ登録します。表には年がないため、告知と同年で取得日と表示日が一致する場合に限定しています。

## 18 徳山

### 独自展示・機力評価・選手コメント・機材交換

2026-12-21に12月16日・17日の画面を確認しました。番組を先に取り込んでください。[展示情報](https://www.boatrace-tokuyama.jp/tenji-keisoku/pc/?day=20261217&race=01)は一周・まわり足（秒）を保存し、直線は非提供のためNULLです。全国共通の展示タイムと気配は使いません。[出走表](https://www.boatrace-tokuyama.jp/modules/yosou/syussou.php?day=20261217&race=1&if=1)の出足・伸足・回足（凡例は◎○△）と選手コメントは同じ原文から保存します。単独指定は `--page ratings` または `--page comments` です。発言時刻はNULLです。表示データがない場合は未掲載です。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 18 --date 2026-12-17 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 18 --start-date 2026-12-16 --end-date 2026-12-17
```

[モーター](https://www.boatrace-tokuyama.jp/modules/datafile/)と[ボート](https://www.boatrace-tokuyama.jp/modules/datafile/?page=index_boat)は使用開始日と番号を同じ資料で照合します。2026-12-21確認時点のモーター開始日は接続先スキーマで `collect-equipment` を実行します。ボートは `collect-equipment --stadium 18 --kind boat --start-date 2026-11-15` です。

## 19 下関

### 独自展示・機力評価・コメント・機材交換

[対象日の番組](../README.md#日別データを取り込む)を取り込んでから実行します。既定の `--page all` は1レースにつき次の3画面を取得します。尼崎対応済みのDBに追加の列は不要です。

| `--page` | 下関公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-shimonoseki.jp/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1) | 一周・まわり足・直線（秒）。全国共通の展示タイムは除外 |
| `ratings` | [選手成績](https://www.boatrace-shimonoseki.jp/modules/yosou/group-syussou.php?day=20261219&race=1&if=1) | モーター評価の出足・伸足・回足。画像を表示記号（◎○×△）に変換し、空欄はNULL |
| `comments` | [選手コメント](https://www.boatrace-shimonoseki.jp/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=3&if=1) | 前日コメントを対象Rに紐づける。過去コメントは除外し、発言日時はNULL |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 19 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 19 --start-date 2026-12-19 --end-date 2026-12-19
```

原文の再処理には単発コマンドで `--race`、`--page`、`--metadata` を指定します。取得元は `shimonoseki_<page>` です。

[モーターデータ](https://www.boatrace-shimonoseki.jp/modules/datafile/)と[ボートデータ](https://www.boatrace-shimonoseki.jp/modules/datafile/?page=index_boat)の使用開始日は2026年12月20日確認時点でともに2026年4月29日です。接続先スキーマで実行します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 19 --kind motor --start-date 2026-04-29
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 19 --kind boat --start-date 2026-04-29
```

## 20 若松

### 独自展示・機力評価・コメント・機材交換

[対象日の番組](../README.md#日別データを取り込む)を取り込んでから実行します。既定の `--page all` は1レースにつき次の2画面を取得します。下関対応済みのDBに追加の列は不要です。

| `--page` | 若松公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.wmb.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&kind=2&if=1) | 一周・まわり足・直線（秒）。全国共通の展示タイムは除外 |
| `ratings` または `comments` | [選手成績](https://www.wmb.jp/modules/yosou/group-syussou.php?day=20261212&race=1&if=1) | 出足・伸足・回足の表示記号と対象Rの選手コメントを同じ取得IDで保存。発言日時はNULL |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 20 --date 2026-12-12 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 20 --start-date 2026-12-12 --end-date 2026-12-12
```

再処理は単発コマンドに `--race`、`--page`、`--metadata` を指定します。取得元は `wakamatsu_race` と `wakamatsu_ratings` です。

2026年12月20日確認時点で、[モーター](https://www.wmb.jp/modules/datafile/)の使用開始日は2026年11月25日、[ボート](https://www.wmb.jp/modules/datafile/?page=index_boat)は2026年6月11日です。接続先スキーマで実行します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 20 --kind motor --start-date 2026-11-25
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 20 --kind boat --start-date 2026-06-11
```

## 21 芦屋

### 独自展示・機力評価・コメント・機材交換

[対象日の番組](../README.md#日別データを取り込む)を取り込んでから実行します。既定の `--page all` は1レースにつき3画面を取得します。若松対応済みのDBに追加の列は不要です。

| `--page` | 芦屋公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-ashiya.com/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1) | 一周・まわり足・直線（秒）。共通の「展示」は除外 |
| `ratings` | [モーター履歴](https://www.boatrace-ashiya.com/modules/yosou/group-syussou.php?day=20261219&race=1&kind=1&if=1) | **前節評価**の原表記を `motor_rating` に保存。今節の出足・伸足・回足はNULL |
| `comments` | [出走表](https://www.boatrace-ashiya.com/modules/yosou/group-syussou.php?day=20261219&race=1&if=1) | 対象枠の選手コメント。発言日時はNULL。前節の短評と記者予想は除外 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 21 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 21 --start-date 2026-12-19 --end-date 2026-12-19
```

2026年12月20日確認時点で、[モーター台帳](https://www.boatrace-ashiya.com/modules/datafile/)と[ボートデータ](https://www.boatrace-ashiya.com/modules/datafile/?page=index_boat)の使用開始日はともに2026年4月16日です。接続先スキーマで実行します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 21 --kind motor --start-date 2026-04-16
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 21 --kind boat --start-date 2026-04-16
```

## 22 福岡

### 独自展示・機力評価・選手コメント・機材交換

2026-12-21に12月18日の画面を確認しました。番組を先に取り込んでください。[展示情報](https://www.boatrace-fukuoka.com/modules/yosou/tenji_info.php?day=20261218&race=1&if=1)は一周・まわり足・直線（秒）を保存します。展示評価は満点の凡例が無いため保存しません。[出走表](https://www.boatrace-fukuoka.com/modules/yosou/syussou.php?day=20261218&race=1&if=1)の出足・まわり足・伸び足（◎○△×）と当該Rの選手コメントを同じ原文から保存します。過去コメントは除き、発言時刻はNULLです。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 22 --date 2026-12-18 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 22 --start-date 2026-12-18 --end-date 2026-12-18
```

[ボート成績](https://www.boatrace-fukuoka.com/modules/datafile/?page=index_boat)は使用開始日と番号を照合します。2026-12-21確認時点の開始日は接続先スキーマで `collect-equipment --stadium 22 --kind boat --start-date 2026-02-18` を実行します。モーター成績には使用開始日が無いため、福岡のモーター世代は登録しません。

## 23 唐津

### 独自展示・機力評価・コメント・機材交換

2026-12-20に12月12日の1R・12Rを確認しました。番組を取り込んだ後に実行します。

| `--page` | 保存する内容 |
|---|---|
| `race` | [展示タイム](https://www.boatrace-karatsu.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&if=1&kind=2)の一周・まわり足・直線（秒）と展示評価（5段階） |
| `ratings` | [出走表・前日予想](https://www.boatrace-karatsu.jp/modules/yosou/group-syussou.php?day=20261212&race=1&if=1&kind=0)の出足・伸び足（◎○△×）と素性。欠場で機番が空の艇は評価を保存しません。 |
| `comments` | [選手コメント](https://www.boatrace-karatsu.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&if=1&kind=3)の前日（`previous_day`）と直前（`update`）。対象R別に取得し、履歴を除きます。発言時刻はNULLです。 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 23 --date 2026-12-12 --race 12
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 23 --start-date 2026-12-12 --end-date 2026-12-12
```

原文は `--page` と `--metadata` で1画面ずつ再処理します。[モーター](https://www.boatrace-karatsu.jp/modules/datafile/)と[ボート](https://www.boatrace-karatsu.jp/modules/datafile/?page=index_boat)の使用開始日は、接続先スキーマで `collect-equipment --stadium 23 --kind motor --start-date 2026-09-16` と `collect-equipment --stadium 23 --kind boat --start-date 2026-03-17` を実行します。

## 24 大村

### 独自展示・機力・コメント

Phase 6のDBには [005_phase7.sql](../schema/migrations/005_phase7.sql) を一度適用します。日別コメントの対象開催日 `racer_comments.page_date` と検索用索引が加わり、旧行の対象日はNULLです。新規用DDLには反映済みです。

先に番組を取り込んでください。大村（24）の登録済みレースを対象に、スマホ版出走表から枠別の独自展示と機力評価を取得します。展示前は機力のみ保存し、再取得時は前回から変化した枠を表ごとに追記します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --date 2026-12-17 --stadium 24 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --start-date 2026-12-01 --end-date 2026-12-17 --stadium 24
```

- 既定の `--page all` は指定R（省略時は登録済み全R）と全選手コメント1日1画面です。`--page race` は出走表のみ、`--page comments` は日別一覧のみでR指定は不要です。
- コメントは取得ごとに一覧全体を保存します。予測時点までに公開済みの取得IDを選び、レース後の追記を除外してください。発言の対象Rや掲載時刻が不明ならNULLです。過去分の取得・公開時刻も実際の処理時刻です。
- 過去日の `comment.php` と選手別の過去コメント画面は、確認時点では開催中の一覧または空の過去コメント画面を返します。過去コメントの `day` が対象日と違う一覧は保存せず、対象日のコメントなしとして扱います。別日の出走表は拒否します。
- 展示の `測定不能` は未計測としてNULLにし、画面に出た負のまわり足はその値を保存します。`-10800.00` のような桁外れの値は数値として扱いません。機力評価は登録番号で出走表の枠へ結合し、評価表に無い艇の評価は作りません。`0号機` は機番未掲載とし、番組の機番では埋めません。
- `backfill-stadium` はJST前日までの期間を両端含みで処理し、番組未登録日と成功済み画面をスキップします。展示前の画面と開催日中にしか取得していないコメントは再取得します。`--force` は成功済みも取得します。
- 原文再処理は `collect-stadium` に同じ日付と `--page race --race 3` または `--page comments` を指定し、`--metadata` に保存した `.html.meta.json` のパスを渡します。公開済みの取得IDと公開時刻は維持します。

### 機材交換

既存DBには [006_omura_equipment.sql](../schema/migrations/006_omura_equipment.sql) を一度適用します。`motors` と `boats` に交換告知の `notice_fetch_id` を追加し、旧行はNULLで保持します。24場を登録した接続先スキーマで実行します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 24 --start-date 2026-05-24
```

- モーターとボートの一斉交換を明記した展望と両成績表が一致したときだけ3原文を同時に公開します。成績表は現行世代のみです。過去世代の再処理は同じ日付を指定し、展望・モーター・ボートの順に `--metadata 原文の.meta.json` を3回付けます。
- 次の一斉交換の前日を前世代の使用終了日とします。新規番組は場・番号・開催日で世代を照合します。既存番組は書き換えず、`pre_race_observations` で予測時点に公開済みの資料から再照合します。世代を特定できないときはIDをNULLとします。
