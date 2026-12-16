# boatrace_crawler

Docker Compose で Python クローラーを実行し、Boatrace Open API の日別 JSON を取得します。Mac と Ubuntu Server で同じコマンドを使用できます。

## 初回起動

Docker と Compose が利用できる環境で、リポジトリ直下から実行します。

```sh
docker compose build crawler
docker compose run --rm crawler python crawler.py --date 2026-12-08
```

## 当日分の取得

```sh
docker compose run --rm crawler
```

開催日の既定値は日本時間の当日です。ホスト側の `data/raw/open_api/YYYY-MM-DD/` に取得時刻（UTC）をファイル名とする `.json.gz` を保存します。同日の再取得では新しいスナップショットを追加します。

```sh
ls -lh data/raw/open_api/2026-12-08/
```

取得・検証エラーは標準エラーに表示し、終了コード 1 を返します。取得対象期間は[配信元の案内](https://boatraceopenapi.github.io/)を参照してください。

## MySQL テーブルの作成

設計書に対応する26テーブルは [`schema/boatrace.sql`](schema/boatrace.sql) に定義しています。MySQL 8.0.16 以降で、テーブルやビューがない空のデータベースを用意して実行します。

Docker Desktop で MySQL の `3307` ポートを公開し、`boatrace` データベースを用意した状態で、リポジトリ直下から実行します。

```sh
docker compose run --build --rm init-db boatrace.sql
```

既定の接続先は `host.docker.internal:3307`、ユーザーは `root`、データベースは `boatrace` です。パスワードは実行時に入力します。接続先を変える場合は Compose の `run` に `-e DB_HOST=...` などを渡せます。非対話実行ではホストで `DB_PASSWORD` を設定し、`run -e DB_PASSWORD` でコンテナに渡します。

SQL 定義は空のデータベースにのみ適用できます。MySQL のテーブル作成は途中で失敗すると、それまでに作成されたテーブルが残る場合があります。状態を確認してから復旧してください。既存テーブルの変更やデータ移行は行いません。

別のテーブルを Python で定義する場合は [`schema/example.py`](schema/example.py) を参考に、同じ `metadata` に定義して `docker compose run --build --rm init-db example.py` で実行できます。この場合は存在しないテーブルのみ作成します。
