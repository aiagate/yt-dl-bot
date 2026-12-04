# yt-dl-bot

YouTube と Twitch の動画を、指定した Discord チャンネルへの URL 投稿からダウンロードする bot です。
データベースは使用せず、動画・メタデータ・サムネイルをファイルとして保存します。

## 前提

- Python 3.12（`>=3.12,<3.13`）
- [uv](https://docs.astral.sh/uv/)
- ローカル実行では `ffmpeg` と `ffprobe` が PATH に必要です。Docker イメージには
  `ffmpeg` が含まれます。
- Discord Developer Portal で作成した bot と、送受信に使用するチャンネルの ID

## セットアップと起動

依存関係をロックファイルどおりにインストールします。

```sh
uv sync --locked
```

環境変数のテンプレートをコピーし、`replace-me` と各チャンネル ID を実際の値へ
置き換えます。

```sh
cp .env.example .env
```

`.env.example` には必須項目と、コメントアウトされた任意項目の既定値があります。uv 起動と
Compose のどちらも同じ `.env` を読みます。

`.env` は Git の管理対象外です。`DISCORD_KEY`（bot トークン）を含むため、
コミットしないでください。インストール済みパッケージは次のコマンドで起動できます。

```sh
uv run yt-dl-bot
```

相対パスの設定は、Python アプリケーションを起動したときのカレントディレクトリを
基準に解決されます。リポジトリ直下から起動すると、既定の `downloads/`、
`logs/`、`cookie/` をそのまま利用できます。

## 設定

### アプリケーションの設定

`Settings` が読み込む必須項目と既定値は次のとおりです。チャンネル ID は Discord の
数値 ID を指定してください。

| 変数 | 必須 | 用途・既定値 |
| --- | --- | --- |
| `DISCORD_KEY` | はい | Discord bot トークン |
| `LOG_CHANNEL` | はい | エラー traceback と管理通知を送るチャンネル |
| `VIDEO_OUTPUT_CHANNEL` | はい | ダウンロード成功通知を送るチャンネル |
| `DOWNLOAD_CHANNEL` | はい | URL 自動ルーティングで動画をダウンロードするチャンネル |
| `SHORT_LINK_HOSTS` | いいえ | 転送をたどる短縮サービスのホスト名の JSON 配列（既定は `[]`） |
| `SAVE_PATH` | いいえ | 動画・メタデータ・サムネイルの保存先（`downloads`） |
| `TMP_PATH` | いいえ | yt-dlp の一時ファイル置き場（`downloads/cache`） |
| `LOG_PATH` | いいえ | ログディレクトリ（`logs`） |
| `INITIAL_EXTENSIONS` | いいえ | 起動時に読み込む Cog の JSON 配列（既定は `maincog` と `systemcog`） |

`INITIAL_EXTENSIONS` は JSON 配列で指定します（例:
`INITIAL_EXTENSIONS=["yt_dl_bot.cogs.maincog","yt_dl_bot.cogs.systemcog"]`）。
通常は `setting.py` の `DEFAULT_INITIAL_EXTENSIONS` を利用してください。

Discord 側では **Bot > Privileged Gateway Intents** の **Message Content Intent** を
有効にする必要があります。コードが有効にする gateway intent のうち、privileged
intent はこれだけです（`guilds`、`guild_messages`、`dm_messages` も利用します）。

アプリケーションは完全な例外 traceback を `LOG_PATH/discord_bot_main.log` に保存します。
Discord のログチャンネルへ送信する報告では、認証情報・Cookie ヘッダー・secret らしい
キーと値・URL のユーザー情報・機密クエリーパラメーター・ローカル絶対パスを一般的な
パターンに基づいてマスクします。これは誤送信を減らすための処理であり、自由形式の
例外メッセージに埋め込まれた任意の秘密情報をすべて検出するものではありません。
例外メッセージへ認証情報を含めないでください。

### Compose 専用の変数

`compose.yaml` は、ホストのディレクトリをコンテナ内の既定パスへマウントするために、
次の Compose 専用変数を使用します。これらはアプリケーションの `Settings` 項目では
ありません。

| 変数 | コンテナ内のマウント先 | 既定のホスト側パス |
| --- | --- | --- |
| `DOWNLOADS_PATH` | `/app/downloads` | `./downloads` |
| `COOKIE_PATH` | `/app/cookie`（読み取り専用） | `./cookie` |

`DOWNLOADS_PATH` と `COOKIE_PATH` は Compose がマウント設定にだけ使用し、アプリケーション
自身は読みません。Twitch のダウンロードで Cookie を使う場合は、
直接起動でも Compose でも `cookie/cookies.txt` が存在すると自動的に読み込まれます。
Compose ではホストの `${COOKIE_PATH}/cookies.txt` が `/app/cookie/cookies.txt` に
対応します。Cookie ファイルは秘密情報として扱ってください。

## アーキテクチャ

Discord の受信処理、ダウンロード、Discord への通知を分離しています。

```text
Discord message
  -> MainCog / MessageRouter
  -> application service
  -> YouTubeDownloader または YtDlpDownloader
  -> 共通の DownloadEngine
  -> yt-dlp とファイルシステム
```

`ApplicationServices.from_settings()` が Cog から利用するユースケースを組み立てます。
アプリケーションサービスは yt-dlp とファイルシステムの失敗をアプリケーション
エラーへ変換します。`DownloadEngine` は共通の yt-dlp 処理をオーケストレーションし、
`DownloadPolicy` がサイトごとの差分を定義します。`ArtifactStore` は保存先の計画、
既存ファイルとの衝突検査、移動、失敗時のロールバックを担当します。

主要な実装箇所は次のとおりです。

- `cogs/`: 管理コマンドと自動 URL ルーティング
- `application_container.py`: アダプターとサービスを接続する composition root
- `application_results.py`: Discord に依存しないユースケースの結果型
- `video_download_service.py`: 動画の事前確認とダウンロードのユースケース
- `download_engine.py`: yt-dlp オプション、再試行、ダウンロードのオーケストレーション
- `artifact_store.py`: 成果物の保存先、衝突検査、移動、ロールバック
- `setting.py`: 環境変数からの設定と、起動時に読み込む Cog の初期一覧

## コマンドと自動ルーティング

動画を取得するには、`DOWNLOAD_CHANNEL` に対応する HTTP(S) URL **だけ**を投稿します。
YouTube と Twitch に対応します。URL の前後の空白は許可しますが、説明文を含む投稿、
対象外のチャンネル、bot の投稿は無視します。動画取得用の `!youtube download` と
`!twitch download` は利用できません。

対応ホストは YouTube の `youtube.com`、`www.youtube.com`、`m.youtube.com`、
`music.youtube.com`、`youtu.be` と、Twitch の `twitch.tv`、`www.twitch.tv`、
`m.twitch.tv`、`clips.twitch.tv` です。認証情報付き URL とポート付き URL は受け付けません。
処理に失敗した場合は投稿元へ返信し、ログチャンネルへマスク済みの詳細を送ります。

短縮サービスを使う場合は、信頼できるサービスのホスト名を
`SHORT_LINK_HOSTS=["short.example.com"]` のように指定します。指定チャンネルに短縮 URL だけを
投稿すると、設定したホストに限って転送を最大5回たどり、対応する YouTube または Twitch の
URL が見つかれば取得します。転送確認のソケットタイムアウトは5秒です。設定したホスト以外に
転送された場合や、対応 URL に到達できなかった場合は投稿を無視します。

コマンドプレフィックスは `!` です。

Botがコマンドを受信できる場所では、利用者は次の管理コマンドを実行できます。

```text
!system close
!cog load <name>
!cog reload <name>
!cog unload <name>
```

Cog コマンドの `<name>` には `all` を指定できます。`all` または `systemcog` を
unload する場合は、意図しない停止を防ぐため `-f` も必要です。

## YouTube・Twitch の処理差分

両サイトのダウンロードは共通の `DownloadEngine` を使い、完了した成果物を一時領域
から保存先へ移動します。サイトごとのポリシーは次のとおりです。

- **YouTube**: yt-dlp の配信状態と公開予定時刻を使ってライブやプレミア公開の開始を待ちます。
  メタデータで開始待ちを判定できない場合は、既知の yt-dlp エラーメッセージも確認します。
  開始待ちの再試行は、回数や累計待機時間に上限を設けません。ライブ配信は開始時点から
  取得します。
- **Twitch**: 汎用 yt-dlp ポリシーを使うため、上記のスケジュール再試行と
  `live_from_start` は行いません。オフラインの配信は専用のメッセージで通知します。
  `cookie/cookies.txt` が存在すると、事前確認とダウンロードの両方で Cookie を使用します。
  yt-dlp には一時コピーを渡し、処理後に削除します。

## 成果物の配置

既定値での配置は次のとおりです。`<timestamp>` は `YYYY-MM-DD-HHMM` 形式です。

```text
downloads/
├── <timestamp>_<video-id>.<video-extension>
├── metadata/
│   └── <timestamp>_<video-id>.<metadata-extension>
├── thumbnail/
│   └── <timestamp>_<video-id>.<image-extension>
└── cache/                 # ダウンロード要求ごとの専用ディレクトリ
logs/
└── discord_bot_main.log
```

動画は `SAVE_PATH` 直下、メタデータとサムネイルはその `metadata/` と `thumbnail/`
に保存されます。YouTube と Twitch のどちらでも、メタデータとサムネイルは生成された
場合に保存します。yt-dlp の出力形式によっては複数生成されます。

yt-dlp がダウンロード済み動画のパスを返した場合は、そのファイルを優先して保存します。
パスをファイル名テンプレートなどから推定する場合は、既知の動画拡張子で判別します。

動画ダウンロードは要求ごとに `TMP_PATH` 内の専用ディレクトリを使います。同じ動画を
同時に要求しても一時ファイルを共有しません。同一 bot プロセス内では、保存先の衝突検査・
移動・失敗時のロールバックをまとめて直列化します。同じ分の同じ動画など、保存先が重なる
要求では先に保存した成果物を保持し、後の保存はエラーとして通知します。
複数の bot プロセスから同じ保存先へ書き込む運用には対応していません。

成功したダウンロードの専用一時ディレクトリは削除します。失敗・キャンセル時の一時ファイルは
調査や復旧のため残すので、不要になったものは運用者が削除してください。

## 拡張方法

Cog を追加する場合は、`src/yt_dl_bot/cogs/` 以下に async な `setup(bot)` 関数を持つ
モジュールを作り、`commands.Cog` にコマンドまたは listener を登録します。そのモジュール
の import path を `setting.py` の `DEFAULT_INITIAL_EXTENSIONS` に追加してください。
コマンドハンドラー内で設定やサービスを直接構築せず、`bot.settings` と `bot.services`
から利用します。

新しいダウンロード元を追加する場合は、まず `url_validation.py` に厳密な URL 識別と検証を
追加します。yt-dlp の処理が適用できるなら `DownloadEngine` と適切な `DownloadPolicy` を
再利用し、安定した結果型とアプリケーションエラーを公開するサービスでラップします。
そのサービスを `ApplicationServices` に追加し、Discord のルーティングに接続します。
ネットワーク、時計、待機、ファイルシステムに依存する処理はコラボレーターを明示的に
受け取る設計にすると、テストで置き換えられます。

## Docker Compose

まずリポジトリ直下に `.env` を用意してから、Compose の設定を検証して起動します。

```sh
docker compose config --quiet
docker compose up -d
```

Compose も `.env` を読み、アプリケーションの `Settings` と同じ名前の値を受け取ります。
`DISCORD_KEY`、`LOG_CHANNEL`、`VIDEO_OUTPUT_CHANNEL`、`DOWNLOAD_CHANNEL` に加えて、
`SAVE_PATH`、`TMP_PATH`、`LOG_PATH`、`INITIAL_EXTENSIONS`、`SHORT_LINK_HOSTS` を指定できます。既定値と
相対パスの解決基準は uv 起動時と同じで、コンテナ内では `/app` がカレントディレクトリに
なります。任意項目の既定値は未設定時にだけ使われ、空文字を指定した場合はそのまま
アプリケーションへ渡されます。

Compose は次のマウントを行います。

- `DOWNLOADS_PATH` -> `/app/downloads`（動画、メタデータ、サムネイル）
- `COOKIE_PATH` -> `/app/cookie`（読み取り専用）
- `./logs` -> `/app/logs`（アプリケーションログ）

`SAVE_PATH`、`TMP_PATH`、`LOG_PATH` はコンテナ内のパスです。既定値はそれぞれ
`/app/downloads`、`/app/downloads/cache`、`/app/logs` に対応します。ホスト側の保存先を
変える場合は `DOWNLOADS_PATH` を変更してください。`SAVE_PATH` などを変更する場合は、
そのパスに対応するボリュームも追加する必要があります。

uv 起動と Compose で同じ `.env` を共有する場合は、`SAVE_PATH`、`TMP_PATH`、`LOG_PATH` を
相対パスのままにしてください。ホスト側の保存先は `DOWNLOADS_PATH` で変更します。

コンテナは外部データベースなしで bot を実行します。ホスト側のディレクトリを変更した
場合でも、アプリケーション内のパスは `/app/downloads`、`/app/cookie`、`/app/logs` の
ままです。設定の補間だけを確認する場合は、CI と同じく次を実行できます。

```sh
docker compose --env-file .env.example config --quiet
```

このコマンドは Discord への接続やチャンネル ID の有効性までは検査しません。

## テストと静的検査

ロック済み依存関係を同期した後、CI と同じ主な検査を実行できます。

```sh
uv run ruff format --check src tests scripts
uv run ruff check src tests scripts
uv run mypy
uv run coverage run -m unittest discover -s tests -v
uv run coverage report
uv run pip-audit
uv lock --check
docker compose --env-file .env.example config --quiet
```

CI は `src/`、`tests/`、`scripts/` に対する Ruff の整形・lint、`src/yt_dl_bot` 全体の
型検査、ブランチカバレッジ 85% 以上を検証します。整形を適用する場合は次を実行します。

```sh
uv run ruff format src tests scripts
```

### ブラックボックス受け入れテスト

`acceptance/` は実装を参照せずに振る舞いを検証するための狭いテスト領域です。
まず `acceptance/contracts/` の契約を読み、テストでは `acceptance/support/` の
アダプターだけを使用してください。ローカルルールは `acceptance/AGENTS.md` にあります。

```sh
./acceptance/run-tests
```

### 外部統合 smoke test

必須ではない **External integration smoke** workflow は、毎週月曜日 04:17 UTC に実行され、
Actions タブの **Run workflow** からも手動起動できます。次の 2 つの境界を個別に検査します。

- メディアをダウンロードしない yt-dlp のメタデータ抽出
- 1 秒の合成音源を使ったローカル `ffmpeg`/`ffprobe` 実行とメタデータ後処理

ffmpeg ジョブは実行前に `ffmpeg` と `ffprobe` をインストールします。通常のユニットテスト
ではこれらの実行ファイルをモックするため、システムのマルチメディアパッケージは不要です。
各ジョブには再試行回数と 5 分のプロセスタイムアウトがあり、レポートは GitHub の step
summary に出力され、JSON artifact として 14 日間保持されます。外部サービスの可用性、
地域・レート制限、動画の削除、YouTube の応答変更による一時的な失敗があり得るため、
この workflow は pull request の CI には含まれません。失敗時は一度再実行してから、
統合側の変更かどうかを判断してください。

既定の対象は公開テスト動画で、認証情報は使用しません。スケジュール実行ではリポジトリ
変数 `YTDLP_SMOKE_URL` で対象を上書きできます。手動実行の
入力がある場合はリポジトリ変数より優先されます。上書き対象も公開アクセス可能である必要が
あり、この workflow が完全なメディアをダウンロードすることはありません。

ffmpeg の決定的な probe はローカルでも実行できます。

```sh
uv run python scripts/external_smoke.py ffmpeg
```

検証ヘルパーは通常のオフラインユニットテストでカバーされています。yt-dlp
の probe は外部メディアサービスへの依存を避けるため、週次・手動 workflow でのみ実行します。

`mypy` は全関数の完全な型注釈、完全なジェネリック型引数とデコレーター、明示的な Optional
型、安全な戻り値、厳密な等価性検査、到達不能コード、未使用設定の検査を要求します。型情報を
持たない外部 API の値は、実行時検証で絞り込むまで入力境界で `object` として扱います。
第三者ライブラリの型情報不足に対する限定的な `ignore_missing_imports` と discord.py
デコレーターの ignore には、それぞれ設定または呼び出し箇所に理由を記載しています。

## ライセンス

MIT License（詳細は [LICENSE](LICENSE) を参照してください）。
