[日本語の説明へ](#japanese)

# Civitai Model Info 0.9.2 for Forge Neo and reForge

![Model Browser with LoRA and MOSS Image filters applied](docs/images/model-browser.webp)

Browse models, download a specific version, and reuse prompts from example images inside Forge Neo or reForge. The **Model Browser** tab searches online catalogs. The **Model info** button on your local model cards opens the files and examples already on your PC.

**A Civitai API key is strongly recommended.** You can browse public models without one. Adding a key enables your Civitai account’s download history and lets Forge authenticate downloads that require sign-in. Access still depends on the permissions of your Civitai account.

## Install

1. In Forge Neo or reForge, open **Extensions → Install from URL**.
2. Paste `https://github.com/ukr8b3g-cmyk/Forge-Neo-Civitai-Model-Info` into **GitHub Repository URL** and select **Install**.
3. Restart the WebUI and open **Model Browser** in the top tab bar.

For the interface language, open **Settings → Civitai Model Info → Language / 言語**. **Auto** uses Japanese when Forge is set to Japanese and English otherwise. You can also choose **English** or **日本語** directly, apply the setting, and reload the UI.

## Connect your Civitai account

1. Sign in to Civitai and create an API key in your [Civitai account settings](https://civitai.com/user/account).
2. Open **Model Browser → Options** in Forge. Paste the key into **Civitai API key** and select **Save**.
3. Once **Saved** appears, the online browser and local gallery share the same key. Use **Change** to replace or remove it.

![Civitai API key field with Save, Remove key, and Cancel](docs/images/api-key.webp)

Forge stores the key on the machine running Forge, in a per-installation file under the operating system user’s application data. The panel shows the saved status. To change the key, open Forge on that PC or sign in to an authenticated Forge server. If the server has frozen its settings, the key is read-only.

## Find and download a model

Choose **Civitai**, **Hugging Face**, **CivArchive**, or **OpenModelDB**. CivArchive searches archived model records. OpenModelDB lists upscalers. On Civitai, search by name or paste a model URL. A URL containing `modelVersionId` selects that version.

Open **Filters** to select a model type, search for a base model, or narrow the results by file format. Select **Apply filters**. Active filters stay visible above the cards and are remembered for each source. The example below shows LoRAs for MOSS Image. Available filters depend on the catalog. Some Civitai filters, including the publication date range, open the corresponding search on Civitai.

![Filters with LoRA selected and a searchable Base Model section](docs/images/search-filters.webp)

The default page size is 16. Enter your own number in **Results** or choose a preset. The thumbnail slider changes card size. Use the star to mark a favorite and the adjacent color selector to label it independently.

Click a card, choose the **Version**, **File**, and **Destination**, then select **Download**. **Other folder / New folder** lets you choose or create a folder when accessing Forge from the same PC. The progress bar shows the transfer. Use the arrows in the header to move through models in the current list. On wide screens, details stay visible as you scroll the list.

Civitai versions marked **Early Access** show the scheduled end time and time remaining when available. Download availability depends on your Civitai account.

![Version, file, destination, and download button alongside the selected example](docs/images/model-detail.webp)

The browser saves the weights and a matching `.metadata.json` file in the destination folder. The JSON includes the selected version, trigger words, SHA-256 hash, and any generation data published with the cover example. The cover is saved as `.preview.webp` when available. When the browser receives a gallery for the selected version, it also saves example images up to the configured example limit. Existing covers and metadata are preserved.

To use the model in another installation, copy the weights, the matching `.preview.webp` and `.metadata.json` files, and the `<model filename>.examples/` folder together. Each example is a WebP image at quality 80. The folder also holds `gallery.json`, which associates the images with their generation data. The WebP files can be opened directly, and this extension reads the examples and prompts from the copied folder.

The image above shows **Generation data** and **Model information** expanded. Both start collapsed. Select an example to see the prompt and settings shared with that image. Use **Copy all** to copy the prompt and available generation settings in Forge/A1111 infotext format. The prompt, negative prompt, trigger words, and individual values such as the seed can also be copied separately. **Send to txt2img** and **Send to img2img** fill the prompt fields. Click the main image to fit it to the window and use the arrows to browse examples.

### Reopen a download

Open **Downloads → Civitai account** from Forge on the same PC. Each entry includes the download date when Civitai supplies it. Click the model name to reopen the recorded version if it is still available. An entry can remain in account history after its file is deleted. The local status tells you whether the file is present, missing from the configured model folders, or still unverified. **Downloads → This PC** shows recent transfers and local files the browser has matched to a model version.

## Manage local models and examples

In **txt2img** or **img2img**, open the **Model info** icon on a checkpoint, LoRA, or textual inversion card. **Refresh examples** fetches examples for the linked model. You can also enter its Civitai or Hugging Face URL, drop your own images into the panel, or select an example as the cover.

Refreshing examples, adding an image, or selecting a cover copies any examples from the older installation-specific gallery into the model’s `.examples` folder. These actions require write access to the model folder.

![Local Moss-QT model with its filename, folder, cover, and example strip](docs/images/local-gallery.webp)

For a whole folder, open **Model Browser → Options → Bulk fetch**, choose the model type and folder, and select **Fetch covers and examples**. Cached thumbnails use WebP quality 80. **Clear thumbnail cache** removes the browser’s cached thumbnails. Use it to free disk space used by browsing previews.

![Options showing the saved key, bulk fetch controls, and thumbnail cache confirmation](docs/images/browser-options.webp)

<a id="japanese"></a>

## 日本語

![モデルブラウザでLoRAとMOSS Imageを絞り込んだ一覧](docs/images/model-browser.webp)

**Civitai Model Info** （0.9.2）は、Forge NeoとreForgeでモデルを探し、バージョンを選んでダウンロードし、作例のプロンプトを再利用できる拡張機能です。オンラインのモデルは上部の「モデルブラウザ」から、PCにあるモデルは各カードの「モデル詳細」から開きます。

**Civitai APIキーの登録を強くおすすめします。** 公開モデルの検索はキーなしでも使えます。キーを登録すると、Civitaiアカウントのダウンロード履歴を表示でき、ログインが必要なモデルもアカウントの権限の範囲でダウンロードできます。

### インストール

1. Forge NeoまたはreForgeの **Extensions → Install from URL** を開きます。
2. **GitHub Repository URL** に `https://github.com/ukr8b3g-cmyk/Forge-Neo-Civitai-Model-Info` を貼り付け、**Install** を押します。
3. WebUIを再起動し、画面上部の「モデルブラウザ」を開きます。

表示言語は **Settings → Civitai Model Info → Language / 言語** で変更できます。初期値の「Auto」では、Forgeが日本語設定なら日本語、それ以外なら英語で表示します。「English」「日本語」を直接選ぶこともできます。変更後は設定を適用し、UIを再読み込みしてください。

### Civitai APIキーを登録する

1. Civitaiにログインし、アカウント設定でAPIキーを発行します。[Civitaiのアカウント設定](https://civitai.com/user/account)
2. Forgeで **モデルブラウザ → オプション** を開き、「Civitai APIキー」に貼り付けて「保存」を押します。
3. 「登録済み」が表示されたら、オンライン検索とローカルモデルの作例取得で同じキーを使えます。「変更」から差し替えや登録解除ができます。

![Civitai APIキーの入力欄と保存ボタン](docs/images/api-key.webp)

キーはForgeを動かすPCのユーザー用アプリデータに、導入環境ごとのファイルとして保存されます。画面には登録状態が表示されます。変更するときは、そのPCでForgeを開くか、認証を設定したForgeサーバーにログインしてください。サーバーの設定が固定されている場合は読み取り専用になります。

### モデルを探してダウンロードする

取得元は **Civitai、Hugging Face、CivArchive、OpenModelDB** から選べます。CivArchiveはアーカイブされたモデルの検索、OpenModelDBはアップスケーラーの検索に使います。Civitaiはモデル名でもURLでも検索できます。`modelVersionId` を含むURLなら、そのバージョンを開けます。

「フィルター」でモデルタイプやファイル形式を選び、使いたいベースモデルを検索して「フィルターを適用」を押します。適用した条件はパネルを閉じても一覧の上部に表示され、取得元ごとに記憶されます。掲載例は「LoRA」と「MOSS Image」を選んだ状態です。使える条件は取得元によって異なります。公開日の範囲など、一部の条件ではCivitaiの検索ページを開けます。

![モデルタイプとベースモデルのフィルター](docs/images/search-filters.webp)

一覧は初期状態で16件ずつ表示します。「表示件数」は直接入力または候補から変更できます。サムネイルの大きさはスライダーで調整できます。カードの星でお気に入りに登録し、隣のボタンで色を付けられます。

カードをクリックし、**バージョン・ファイル・保存先**を選んで「ダウンロード」を押します。同じPCからForgeを開いている場合は「別のフォルダー・新規フォルダー」も使えます。進み具合はプログレスバーで確認できます。上部の矢印で、一覧の前後のモデルに移動します。画面幅に余裕がある場合は、一覧をスクロールしても右側に詳細を表示します。

対象バージョンには **Early Access** と表示します。Civitaiから期限を取得できる場合は、終了予定日時と残り時間も確認できます。ダウンロードできるかどうかはCivitaiアカウントの利用権限に従います。

![バージョン、ファイル、保存先を選ぶモデル詳細画面](docs/images/model-detail.webp)

保存先にはモデル本体と同じ名前の `.metadata.json` が作成されます。選んだバージョン、トリガーワード、SHA-256、表紙の作例に公開されている生成データが入ります。表紙がある場合は `.preview.webp` も保存します。選んだバージョンの作例一覧を取得できた場合は、設定した枚数まで保存します。既存の表紙やメタデータは保持されます。

別の環境で使うときは、モデル本体と、対応する `.preview.webp`、`.metadata.json`、`<モデルのファイル名>.examples/` フォルダーをまとめてコピーします。作例はWebP品質80の画像として直接開けます。この拡張の「モデル詳細」では、同じフォルダーの `gallery.json` を使って各画像のプロンプトなども表示します。

「生成データ」と「モデル情報」は初期状態では閉じています。見たい作例を選んで「生成データ」を開くと、その画像に記録されたプロンプトや設定を確認できます。「すべてコピー」では、プロンプトと取得できた生成設定をForge／A1111の形式でコピーできます。プロンプト、ネガティブプロンプト、トリガーワード、シードなどは個別にもコピーできます。「txt2imgへ送る」「img2imgへ送る」でプロンプト欄に転送できます。メイン画像をクリックすると画面内に収まる大きさで拡大され、矢印で次の作例に進めます。

### ダウンロード履歴から開き直す

Forgeを動かしているPCで **ダウンロード履歴 → Civitaiアカウント** を開きます。履歴には、Civitaiが記録したダウンロード日時が表示されます。モデル名をクリックすると、そのときにダウンロードしたバージョンの詳細を開けます。配布を終了したバージョンは開けない場合があります。手元のファイルを削除してもアカウントの履歴は残ることがあります。「このPCに保存済み」「保存先に該当ファイルなし」「このPCのファイルは未照合」で現在の状態を確認できます。「このPC」には、最近のダウンロードと、このブラウザで配布版との一致を確認したローカルファイルが表示されます。

### PCにあるモデルと作例を管理する

**txt2img** または **img2img** で、チェックポイント、LoRA、Textual Inversionのカードにある「モデル詳細」アイコンを開きます。「作例を更新」で配布元の作例を取得できます。Civitai・Hugging FaceのURLを指定する、手元の画像をドロップして追加する、作例から表紙を選ぶ、といった操作もできます。

旧版で保存した作例は、「作例を更新」、画像の追加、表紙の選択を行ったときにモデルの `.examples` フォルダーへコピーされます。これらの操作にはモデルフォルダーへの書き込み権限が必要です。

![ローカルモデルの表紙、保存先、作例一覧](docs/images/local-gallery.webp)

フォルダ単位で作例を取得するには、**モデルブラウザ → オプション → 一括取得** でモデルの種類とフォルダを選び、「表紙と作例を取得」を押します。ブラウザのサムネイルはWebP品質80でキャッシュされます。「サムネイルをすべて削除」で消去する対象は、このブラウザのキャッシュです。一覧のプレビューが占めるディスク容量を空けたいときに使えます。

![一括取得とサムネイルキャッシュ削除の設定](docs/images/browser-options.webp)
