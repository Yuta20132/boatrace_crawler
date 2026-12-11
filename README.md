# boatrace_crawler

Docker Compose で Python クローラーを実行し、Boatrace Open API の日別 JSON を取得します。Mac と Ubuntu Server で同じコマンドを使用できます。

## 初回起動

Docker と Compose が利用できる環境で、リポジトリ直下から実行します。

```sh
docker compose build crawler
docker compose run --rm crawler --date 2026-12-08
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
