**| [English](README_en.md) | [简体中文](README.md) | [Español](README_es.md) | 日本語 |**

# AutoEpicSeven

Epic Seven自動化スクリプト | 第2世代Alasフレームワークを基盤とし、[StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot)から改修されています。

![gui](https://raw.githubusercontent.com/Rea1-ms/AutoEpicSeven/refs/heads/master/README.assets/gui_cn.png)

![setting](https://raw.githubusercontent.com/Rea1-ms/AutoEpicSeven/refs/heads/master/README.assets/setting_cn.png)

## 機能

- **周回**：討伐、精霊の祭壇、第4章の触媒とアーディンのクラスチェンジ素材、外伝「聖女」3-7、緊急ミッション。
- **報酬回収**：デイリーミッション、聖域のデイリー・マンスリー資源回収と品質に応じた自動保管、闘技場パス報酬、期限間近のメール、ペットギフトを受け取ります。
- **召喚**：毎日の無料召喚とペット小屋の無料回数を自動で使用します。~~（スクリーンショットの保存と召喚結果の認識はまだ不正確です）~~。
- **闘技場**：闘技場のNPC対戦を周回し、週間対戦報酬を受け取ります。
- **ショップ**：デイリー・ウィークリー商品と継承ショップの商品を自動購入。
- **秘密ショップ**：ショップを自動更新し、誓約の栞と神秘メダルを購入します。
- **ギルド**：ワールドボス、ギルド戦の攻撃検出・通知、花とペンギンの寄付、週間報酬の受け取り、ギルドショップのウィークリー・マンスリー商品の購入を自動化します。
- **バックグラウンド管理**：エミュレーターとゲームを自動起動し、スタミナ消費とデイリーをバックグラウンドで実行、ダッシュボードで資源状況を確認できます。
- **イベント**：時間があるときに更新します。
- **ツール**：次元探査の周回、ペンギン購入、装備サブステータス再抽選などの補助機能。時間があるときに更新します。

## インストール

64 ビット Windows 向けのポータブル版は、[GitHub のリリースページ](https://github.com/Rea1-ms/AutoEpicSeven/releases)からダウンロードできます。ダウンロード、起動、自分でビルドする手順は[デスクトップ版の説明](webapp/README.md)を参照してください。

`uv` をインストールし、プロジェクトのルートディレクトリで次のコマンドを順に実行します。実行に必要なパッケージがインストールされ、ローカルのウェブ画面が起動します。

```shell
uv sync --locked --no-dev
uv run --no-sync gui.py --host 127.0.0.1
```

ターミナルを開いたまま、ブラウザーで[ローカルのウェブ画面](http://127.0.0.1:22669)を開いてください。ポートを変更した場合は、起動ログに表示されるポートを使用してください。

[デバイスサポートガイド](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/Emulator_cn)：Windows、Mac、Linuxおよび様々な実行方法に対応しています。

> **なぜエミュレーターを使うのですか？** デスクトップ版でスクリプトを実行する場合、ゲームウィンドウを前面に保つ必要があります。実行中にマウスやキーボードを使えなくなるのは不便なので、エミュレーターを使用します。

## 開発

- ソースコードとコミット履歴を読むことをおすすめします。
- プルリクエストを歓迎します。興味のある部分を選んで開発してください。
- 専用skillを作成しました。[ALAS-Game-Porting-For-AutoEpicSeven](https://github.com/Rea1-ms/ALAS-Game-Porting-For-AutoEpicSeven)を参照してください。

> **多言語・複数サーバー対応を追加するには？** assetsの対応が必要です。[開発ドキュメントの「Buttonを追加する」](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/4.1.-Detection-objects#%E6%B7%BB%E5%8A%A0%E4%B8%80%E4%B8%AA-button)を参照してください。

## Alasについて

AESは崩壊：スターレイル自動化スクリプトの[StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot)を基に開発されています。
