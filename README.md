# ComfyUI-H3-MV-SceneEditor

**MiniMax H3 Music Video Studio** 専用のScene Editorと、ComfyUIからプロジェクトを読み込むためのカスタムノードです。

## 主な機能

- プロジェクトの新規作成、保存、読込
- 楽曲の選択と生成範囲の設定
- 1 Partにつき最大7 Clipのシーン設定（REF2VA・24 fps）
- Clip単位のプロンプト、参照画像、Scene Type、Scene Transitionの設定
- Story + Audioの楽曲音量・セリフ／効果音音量の調整
- Partごとの終了秒指定・追加と生成済みPart動画の結合

## 導入方法

ComfyUIを終了します。実際に使用するComfyUIの `custom_nodes` フォルダーでコマンドプロンプトを開き、以下を実行してください。

```bat
git clone https://github.com/fukkun2705-commits/ComfyUI-H3-MV-SceneEditor.git
```

ComfyUIを再起動します。Stability Matrixの場合も、使用するComfyUIパッケージの `custom_nodes` で実行してください。

ワークフロー本体、その他のカスタムノード、モデルの配置は、[MiniMax H3 Music Video Studioの総合手順書](https://github.com/fukkun2705-commits/MiniMax-H3-Music-Video-Studio#readme)を参照してください。

## Scene Editorの基本操作

1. ComfyUIを起動し、ブラウザーで [http://127.0.0.1:8188/api/h3-mv-scene-editor](http://127.0.0.1:8188/api/h3-mv-scene-editor) を開きます。ポート番号が異なる場合は使用中の番号に変更します。既存のブックマークは新しいURLに変更してください。
2. 新しい作品は「プロジェクト名」を入力し、「新規」をクリックします。初回の名前候補は `MV_001` です。既存の作品を開く場合は「保存済みプロジェクト」から選択し「読込」を押します。
3. 「Master Song」、楽曲範囲、必要に応じたPart追加、各Clipの設定を行います。
4. 「プロジェクト保存」を押し、画面下部の「パスをコピー」でプロジェクトのパスを取得します。
5. ComfyUIのワークフローに戻り、`MV PROJECT JSON PATH` に貼り付けます。ワークフローで生成設定を確認し、実行します。

### 複数Partで生成する場合

1. 「曲末まで」をOFFにしてPart 1の終了秒を入力します（小数入力可）。
2. 「次のPartを追加」を押すと、Part 1の終了位置に続くPart 2へ自動で切り替わります。
3. Part 2以降も同じ方法で追加します。終了秒は楽曲の先頭からの位置で指定します。例えばPart 1を20.3秒、Part 2を約10秒としたい場合はPart 2の終了を30.3秒と入力します。
4. 最終Partは「曲末まで」または任意の終了秒に設定します。

追加時は既存Partのシーン設定を保持します。新しいPartは未設定のシーンとなり、終了位置は曲末または開始から60秒後が初期値です。複数Partでは各Part最大60秒（最大64 Part）、開始位置は自動設定され、Part間の境界は音声サンプルと24fpsのフレームの両方に一致する位置へ補正します。補正後の秒数は画面で確認できます。以前のPartの終了秒を変えると次Partの開始秒も連動します。既に生成した範囲を変更した場合は該当するPartを再生成してください。

複数PartではFinal Clip Auto FitをONにします。生成対象Partを切り替えて保存し、順番に生成します。全Partの生成後、Scene Editorで「Part動画を取得」から各Partの対象動画を選び、「全Partを結合」を実行します。

結合時にFFmpegが見つからない場合は、使用中のComfyUI環境でFFmpegまたは `imageio-ffmpeg` が利用できるか確認してください。

## 設定・出力先

通常のComfyUIを基準としたフォルダー構成です。

| 内容 | 保存先 |
| --- | --- |
| プロジェクト設定 | `ComfyUI/input/H3_MV_Projects/<プロジェクト名>/mv_project.json` |
| 楽曲・参照画像 | `ComfyUI/input/H3_MV_Assets/` |
| 生成動画 | `ComfyUI/output/video/MiniMax_H3_MusicVideo/<プロジェクト名>/` |

Stability Matrixでは使用中のComfyUIパッケージに読み替えてください。input/outputの保存先を変更している場合は、その設定に従います。

## ライセンス

Apache License 2.0（[LICENSE](LICENSE)）
