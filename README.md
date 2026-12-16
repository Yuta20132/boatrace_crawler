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

作成したいテーブルを `schema/` 内の Python ファイルに記述します。[`schema/example.py`](schema/example.py) をコピーして、テーブル名やカラムを編集できます。複数のテーブルを作る場合は、同じ `metadata` にそれぞれの `Table` を定義します。

Docker Desktop で MySQL の `3307` ポートを公開し、`boatrace` データベースを用意した状態で、リポジトリ直下から実行します。

```sh
docker compose run --build --rm init-db example.py
```

既定の接続先は `host.docker.internal:3307`、ユーザーは `root`、データベースは `boatrace` です。パスワードは実行時に入力します。接続先を変える場合は Compose の `run` に `-e DB_HOST=...` などを渡せます。非対話実行ではホストで `DB_PASSWORD` を設定し、`run -e DB_PASSWORD` でコンテナに渡します。

指定したファイルの定義から、まだ存在しないテーブルを作成します。既存テーブルのカラムを変更する場合は別途マイグレーションが必要です。
