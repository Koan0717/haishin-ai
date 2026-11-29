# 配信AI（haishin-ai）

配信アーカイブの URL を貼るだけで、AI が

1. **分析**：どこで盛り上がり、どこで離脱されやすいか。伸びない理由と、具体的な改善点（時刻つき）
2. **編集**：待機画面・離席・長い無音・トラブルなどをカットし、字幕・チャプター・概要欄まで作る
3. **CapCut に渡す**：カット済みのタイムラインと字幕が並んだ **CapCut のプロジェクト**を自動で作る

ところまでやってくれるツールです。YouTube・Twitch のアーカイブ、手元の録画ファイルに対応しています。
Windows 向けで、CapCut は無料版で使えます。

```
URL ─▶ ダウンロード ─▶ 文字起こし ─▶ 音量・無音・コメント数を数値化 ─▶ AI が分析
                                                                     │
        ┌────────────────────────────────────────────────────────────┘
        ▼
  レポート(report.html) ＋ 編集プラン(plan.json)
        │
        ├─▶ 編集済み動画 (edited.mp4)  … ffmpeg で自動書き出し
        ├─▶ CapCut のプロジェクト      … CapCut を開くと一覧に出る
        └─▶ 字幕(.srt)・チャプター・概要欄の文章
```

## できること

| 出てくるもの | 内容 |
|---|---|
| `report.html` | 総評・点数、良い点、改善点（優先度と時刻つき）、離脱しやすい区間、カット案、見どころ、タイトル案、サムネ案、次の配信で試すこと、盛り上がりグラフ |
| `output/edited.mp4` | カット済みで、音量を YouTube の基準（-14 LUFS）にそろえた動画 |
| CapCut のプロジェクト | `AI編集_<タイトル>` という名前で CapCut に出てくる。カット済み、字幕・チャプター見出しのトラックつき |
| `output/edited.srt` | 編集後の時間に合わせた字幕（YouTube にそのままアップロードできる） |
| `output/description.txt` | 概要欄の文章案と、編集後の時間に合わせたチャプター |

AI は **Claude / OpenAI / Gemini** のどれでも使えます。`all` を選ぶと、キーが入っている AI 全部で分析し、レポートで見比べられます。

## いちばん簡単な始め方（exe 版・インストール不要）

1. GitHub の [Releases](https://github.com/Koan0717/haishin-ai/releases) から **`HaishinAI-windows.zip`** をダウンロード
   （Releases にまだ無いときは、[Actions](https://github.com/Koan0717/haishin-ai/actions) の最新の
   「Windows exe をビルド」を開き、下の Artifacts からダウンロード。GitHub へのログインが必要です）
2. zip を好きな場所に**展開**する（デスクトップやドキュメントなど。展開せずに中から直接開くと動きません）
3. フォルダの中の **`HaishinAI.exe`** をダブルクリック
4. 右上の **「？」** を押すと、最初にやることと使い方が出ます

Python、ffmpeg などのインストールは不要です（すべて zip に入っています）。
初回だけ、文字起こし用のデータ（約 1.5GB）を自動でダウンロードします。

> Windows の「PC が保護されました」という青い画面が出たら、「詳細情報」→「実行」を押してください
> （個人が作ったアプリには署名が無いために出る表示です）。

## インストール（Python 版・開発者向け）

1. **Python 3.11 か 3.12** を https://www.python.org/ から入れる（インストール画面で「Add python.exe to PATH」に必ずチェック）
2. このフォルダの **`setup.bat` をダブルクリック**
   - ffmpeg と Deno（YouTube のダウンロードに必要）が無ければ自動で入ります
   - 途中で ffmpeg や Deno が入った場合は、いったんウィンドウを閉じてもう一度 `setup.bat` を実行
3. できた **`.env` をメモ帳で開き**、使う AI の API キーを貼り付けて保存
   - Claude: https://console.anthropic.com/
   - OpenAI: https://platform.openai.com/api-keys
   - Gemini: https://aistudio.google.com/apikey
4. CapCut を使う場合は、**CapCut を一度起動して適当なプロジェクトを1つ作っておく**（保存先フォルダができるので）

## 使い方

### GUI 版（おすすめ）
**`HaishinAI.exe`（exe 版）か `gui.bat`（Python 版）をダブルクリック**するとウィンドウが開きます。

1. **設定**タブで API キーを入れて「保存」（最初の1回だけ）
2. **実行**タブで URL を貼る（または「ファイルを選ぶ」）→「開始」
3. 分析が終わると**カットの確認**タブに切り替わります。カット案ごとに「▶ 見る」で該当部分を再生して確かめ、
   要らないカットのチェックを外す（編集後の長さはすぐに計算し直されます）
4. 「この内容で編集する」を押す → 終わったら「結果フォルダ」「レポートを開く」で確認

「やること」を「全部おまかせ」にすると、確認なしで編集まで一気に進みます。

右上の **「？」** を押すと、最初にやることと使い方、困ったときの対処が表示されます。

| 実行 | カットの確認 | 設定 |
|---|---|---|
| ![実行タブ](docs/gui_run.png) | ![カットの確認タブ](docs/gui_cuts.png) | ![設定タブ](docs/gui_settings.png) |

| 「？」の使い方 | 完了したとき |
|---|---|
| ![使い方](docs/gui_help.png) | ![完了](docs/gui_done.png) |

※ 画面写真の動画タイトルやカットの内容はサンプルです。

うまく起動しないときは、このフォルダにできる `gui.log` に原因が書かれています。

### コマンド版（黒い画面）
**`start.bat` をダブルクリック** → URL を貼って Enter。終わると結果の場所が表示されます。

### コマンドで細かく指定する場合
```bash
start.bat run https://www.youtube.com/watch?v=XXXX
```
```bash
start.bat run https://www.twitch.tv/videos/123456789 --ai all --silence 8
```

| オプション | 意味 |
|---|---|
| `--ai claude` / `openai` / `gemini` / `all` / `offline` | 分析に使う AI。`offline` は AI を使わず、無音とコメント数だけで簡易判定（無料） |
| `--silence 8` | 8 秒以上の無音を自動でカット（0 なら無効。既定は無効） |
| `--confidence 高` | AI のカット案のうち、確信度「高」だけを採用（既定は「中」以上） |
| `--no-render` | mp4 を書き出さない（CapCut で仕上げる人向け。速い） |
| `--no-capcut` | CapCut のプロジェクトを作らない |

### おすすめの流れ（カットを自分で確認してから編集）
```bash
start.bat analyze https://www.youtube.com/watch?v=XXXX
```
1. `work\<動画ID>\report.html` を開いて分析結果を見る
2. `work\<動画ID>\plan.json` をメモ帳で開き、要らないカットは `"enabled": true` を `false` に変える
3. 編集だけ実行する
```bash
start.bat edit https://www.youtube.com/watch?v=XXXX
```

途中で止めても、もう一度同じ URL で実行すれば、終わっているところ（ダウンロード・文字起こし）は飛ばして続きから始めます。

## CapCut について

CapCut には外部から操作するための公式の仕組みがありません。このツールは、CapCut のプロジェクトファイルを直接作るライブラリ
[pyCapCut](https://github.com/GuanYixuan/pyCapCut) を使っています。

- CapCut を開くと、ホーム画面のプロジェクト一覧に `AI編集_<タイトル>` が出ます。そこから仕上げと書き出しをしてください
- 書き出し（エクスポート）ボタンを押すところは手動です（無料版の CapCut を外から自動で書き出す方法がないため）。
  手動の作業をなくしたい場合は `output\edited.mp4` をそのまま使えます
- pyCapCut は CapCut 8.2〜9.5 で確認されています。CapCut の大きなアップデートで読み込めなくなる可能性があります。
  その場合は `edited.mp4` と `edited.srt` を CapCut に読み込めば同じ状態から編集できます

## 費用と時間の目安

- **文字起こし**は手元の PC で行うので、API 代はかかりません。NVIDIA の GPU があれば数倍速くなります。
  GPU が無い PC で長い配信を処理する場合は、`.env` の `WHISPER_MODEL=small` がおすすめです
- **AI の分析**は配信 1 本につき 1 回の呼び出しです。長さ・使う AI・モデルによって料金が変わるので、
  最初は短めのアーカイブで試してください。`HAISHIN_FRAMES=0` にすると画面を AI に送らないぶん安くなります
- **書き出し**は配信の長さに比例します。NVIDIA の GPU がある PC は `.env` の `HAISHIN_VIDEO_ENCODER=h264_nvenc` で速くなります

## 注意

- ダウンロードして分析・編集するのは、**自分のチャンネルの動画**（または許可をもらった動画）にしてください
- 配信中（まだアーカイブになっていない）の URL には対応していません。配信終了後に実行してください
- コメントは YouTube（チャットのリプレイ）と Twitch に対応しています。取れない場合はコメント無しで分析を続けます
- AI のカット案は間違えることがあります。公開する前に必ず確認してください

## フォルダ構成

```
haishin_ai/
  fetch.py       URL・ファイルから動画、情報、コメントを取得
  transcribe.py  文字起こし（faster-whisper）
  signals.py     音量・無音・画面の切り出し
  timeline.py    AI に渡す 1 分ごとのタイムラインを作る
  llm.py         Claude / OpenAI / Gemini の呼び出し
  analyze.py     分析の指示文と、結果の形式（JSON スキーマ）
  plan.py        カット区間の整理、編集後の時刻への変換
  render.py      ffmpeg で書き出し
  capcut.py      CapCut のプロジェクト作成
  report.py      HTML レポート
  cli.py         コマンドの入口
  gui.py         GUI 版
app.py           exe 版の入口
build_exe.py     exe を作るスクリプト（python build_exe.py）
.github/workflows/build-exe.yml  GitHub 上で Windows 用 exe を自動で作る設定
```
