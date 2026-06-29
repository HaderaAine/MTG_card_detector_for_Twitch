# MTGO_card_detector_for_Twitch
A tool that integrates with a Twitch Extension, allowing viewers to click on a card image during a Twitch stream to display an enlarged version of the card.  Twitch のExtensionと連携して、Twitch配信中に視聴者がカード画像をクリックしたら拡大画像を表示できるようにするツールです。

Please download the file from the Booth page below/ファイルは以下のboothからダウンロードしてください
https://haderaaine.booth.pm/items/7998797

June 24 – Additional Data for MSH (Marvel Super Heroes)

Additional data for MSH (Marvel Super Heroes) is now available.

File: additional_data_append_data_MSH.zip

Extract the archive and copy the following three files into the folder where the main application is installed, overwriting the existing files when prompted:

card_meta.json
card_vectors.faiss
card_full_vectors.npy
March 11 – Version 003 Update
New Features
Added image recognition support for TMT (Teenage Mutant Turtles) cards.
Since image recognition processing can consume a significant amount of CPU resources, a new parameter called batch_size has been added.

By reducing this value, the application becomes lighter on CPU usage, although card detection may become slightly less responsive in real time.

Please adjust this setting according to your system's CPU performance.

Test Environment:

AMD Ryzen 9 3900 12-Core Processor @ 3.10GHz

To enable SOS support, you must first install Version 003 and then apply the additional SOS data package.

Extension Side (Version 002)
Card text is now displayed alongside card images.
Some cards whose images are only available in English on Scryfall may still display Japanese card text when available.
User Guide

Please refer to the following documentation:

https://docs.google.com/presentation/d/1nl8WdJHuP6NqM_5WTAHJLH1y-jMGLxcY7qGE7QXUPFs/edit?usp=sharing

Notes
In addition to MTGO, cards can also be recognized from web browsers or other sources, provided they are displayed upright and clearly arranged.
MTGA is not supported. We recommend using Untapped, which provides similar functionality.
Whenever new cards are released, this application must be updated to support them.
This feature is designed for Twitch on desktop browsers and is not officially supported on mobile devices. However, it can be used on mobile by opening Twitch in desktop-site mode.
Because this application relies on image recognition, recognition accuracy has limitations.
Accuracy depends on card image size.
Special cases such as tapped cards, Saga cards, and full-art cards may not be detected reliably.
This application is currently in beta. It may not function correctly in all environments, and distribution may be discontinued if development issues arise.
Please understand that we cannot accept responsibility for any inconvenience or issues resulting from the use of this application.
Questions / Feedback

For questions, suggestions, or feedback, please contact:

https://x.com/hadera_2

6/24 MSH（マーベルスーパーヒーローズ）対応の追加データを用意しました
（追加データ_append_data_MSH.zip）
中に入っている3つのファイルを、本体のアプリのあるフォルダに移動させ
既に存在しているものに対し、上書き保存してください
card_meta.json
card_vectors.faiss
card_full_vectors.npy

3/11 ver003アップデート
・TMT（タートルズ）の画像認識に対応しました
・画像認識処理にCPU使用率をかなり使うため
→1度に行う画像処理を調節できるパラメーターbatch_sizeを追加しました
多少カード検出のリアルタイム性は落ちますが、この値を減らせば軽くなります
CPU稼働率にあわせてご調整ください
動作確認環境：AMD Ryzen 9 3900 12-Core Processor 3.10GHz
SOS対応のためには本ver003を展開した後、SOS用の追加データも必要となります

・エクステンション側ver002
画像の他、カードテキストも同時に表示するようにしました
一部Scryfallに画像が英語のみしかないカードも、テキストを日本語で表示できる場合があります。

ご利用方法は以下の説明書をご覧ください。
https://docs.google.com/presentation/d/1nl8WdJHuP6NqM_5WTAHJLH1y-jMGLxcY7qGE7QXUPFs/edit?usp=sharing

※注意
・MTGOの他、ちゃんと縦向きに並んだカードであればブラウザなどからも取得できます。
・MTGAには対応しておりません、同様の機能があるUntappedをお勧めします。

・新カードがリリースされるたび、そのカードに対応するために本アプリをアップデートする必要があります。
・本機能はTwitchのPCブラウザ用の機能ですので、モバイル版には対応していません（モバイル版でもデスクトップ用サイトのTwitchを開けば使用可能です。）
・画像認識を使っている都合上、認識精度には限界がございます。
（画像の大きさに左右され、また召喚酔い/英雄譚/フルアートなどの特殊な場合には検出できない場合が多々あります。）
・本アプリはβ版です、動作しない場合があります他、開発上に問題が生じた場合に公開を中止する場合がございます。
・その他、ご利用に関する不都合は責任を負いかねますのでご了承ください。

質問/ご意見などはこちらまで
https://x.com/hadera_2
