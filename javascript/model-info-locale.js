(() => {
    "use strict";

    function japanese() {
        const root = document.querySelector("[data-fmg-browser][lang]");
        if (root) return root.lang === "ja";
        const config = typeof opts === "undefined" ? {} : opts;
        const selected = config.fmg_locale || "Auto";
        return selected === "日本語" || (selected === "Auto" &&
            /^(?:ja(?:$|[-_ (])|japanese(?:$|[-_ (])|日本語)/i.test(String(config.localization || "").trim()));
    }

    const englishErrors = {
        "フォルダー名を確認してください。":"Check the folder name.",
        "同名のフォルダーまたはファイルがあります。":"A file or folder with that name already exists.",
        "既存フォルダーの絶対パスを指定してください。":"Enter the absolute path to an existing folder.",
        "フォルダーが見つかりません。":"Folder not found.",
        "フォルダーの選択にはローカル接続が必要です。":"Folder browsing requires a local connection.",
        "APIキーを確認してください。":"Check your Civitai API key.",
        "Civitaiから情報を取得できませんでした。":"Could not retrieve information from Civitai.",
        "Civitaiから有効な情報が返りませんでした。":"Civitai returned an invalid response.",
        "Civitaiで一致するバージョンが見つかりません。":"No matching version on Civitai.",
        "CivitaiのバージョンURLまたはバージョンIDを入力してください。":"Enter a Civitai version URL or ID, or a Hugging Face repository.",
        "Civitaiの応答を読み取れませんでした。":"Could not read the Civitai response.",
        "Civitaiの利用制限に達しました。時間を置いて再試行してください。":"Civitai rate limit reached. Try again later.",
        "URLにバージョンIDがありません。Civitaiで対象バージョンを選んでください。":"Select a version on Civitai and copy its URL.",
        "このモデルの情報を取得する権限がありません。":"Access to this model is restricted.",
        "この画像は静止画として保存できません。":"This image cannot be saved as a still image.",
        "画像の取得先を確認できませんでした。":"Could not resolve the image URL.",
        "作例のファイルが大きすぎます。":"The image exceeds the 64 MiB limit.",
        "作例画像を取得できませんでした。時間を置いて再試行してください。":"Could not fetch the images. Try again later.",
        "対応していない作例URLです。":"Unsupported image URL.",
        "Hugging FaceのモデルURLを指定してください。":"Enter a Hugging Face model repository or file URL.",
        "Hugging Faceのモデル情報を取得できませんでした。":"Could not read the Hugging Face model information.",
        "公開モデルを確認できません。Hugging FaceのURLを確認してください。":"Public repository unavailable. Check the Hugging Face URL.",
        "作例を特定できません。":"Unknown example image.",
        "APIキーの形式を確認してください。":"Check the API key format.",
        "Civitaiのバージョン情報が不完全です。":"Incomplete Civitai version information.",
        "ハッシュ計算が無効です。CivitaiのバージョンURLを指定してください。":"Hashing is disabled. Enter a model URL.",
        "ファイルを読み書きできません。保存先の空き容量や権限を確認してください。":"Cannot access the file. Check disk space and permissions.",
        "モデルファイルが見つかりません。":"Model file not found.",
        "一覧を更新して、モデルを選び直してください。":"Refresh the model list and select the model again.",
        "画像を取得できません。画像ファイルを追加してください。":"Could not fetch this image. Drop an image file instead.",
        "作例が見つかりません。":"Example image not found.",
        "取得元に接続できませんでした。時間を置いて再試行してください。":"Could not connect to the source. Try again later.",
        "取得中にモデルが変更されました。一覧を更新してください。":"The model changed during the request. Refresh the model list.",
        "設定変更が無効です。":"Settings are locked.",
        "対応する静止画を選択してください。":"Choose a supported still image.",
        "CivArchiveのモデルURLを確認してください。": "Check the CivArchive model URL.",
        "CivArchiveのモデルURLを入力してください。": "Enter a CivArchive model URL.",
        "CivArchiveの公開データを読み取れません。": "Could not read the public CivArchive data.",
        "CivArchiveの転送先を確認できません。": "Could not verify the CivArchive redirect.",
        "Civitai URLのバージョンIDを確認してください。": "Check the version ID in the Civitai URL.",
        "CivitaiのモデルまたはバージョンのURLを指定してください。": "Enter a Civitai model or version URL.",
        "Civitaiの並べ替え項目を選んでください。": "Choose a Civitai sort order.",
        "Forgeに登録された保存先を選んでください。": "Choose a model folder registered in Forge.",
        "Hugging Faceからモデル情報を取得できませんでした。": "Could not retrieve the model from Hugging Face.",
        "Hugging Faceでは検索語、作者、タグ、並べ替えを指定できます。": "Hugging Face supports keywords, authors, tags and sorting.",
        "Hugging Faceのモデルが見つかりません。": "Model not found on Hugging Face.",
        "Hugging Faceのリビジョンを確認してください。": "Check the Hugging Face revision.",
        "Hugging Faceのリポジトリ名を確認してください。": "Check the Hugging Face repository name.",
        "Hugging Faceの並べ替え項目を選んでください。": "Choose a Hugging Face sort order.",
        "Hugging Faceの利用制限に達しました。時間を置いて再試行してください。": "Hugging Face rate limit reached. Try again later.",
        "OpenModelDBに該当するモデルがありません。": "Model not found on OpenModelDB.",
        "OpenModelDBのモデルURLを入力してください。": "Enter an OpenModelDB model URL.",
        "OpenModelDBの一覧を読み取れません。": "Could not read the OpenModelDB catalog.",
        "SHA-256が配布情報と一致しません。ファイルを保存できませんでした。": "SHA-256 mismatch. The file was not saved.",
        "アーカイブにモデル情報がありません。": "The archive has no information for this model.",
        "ここまでの結果に一致はありません。次の結果を読み込めます。": "No matches on these pages. Load more results to continue.",
        "このHugging Faceリポジトリにはアクセス権が必要です。": "This Hugging Face repository requires access.",
        "このURLはCivitaiのモデルです。取得元でCivitaiを選んでください。": "Select Civitai as the source for this URL.",
        "このURLはHugging Faceのモデルです。取得元でHugging Faceを選んでください。": "Select Hugging Face as the source for this URL.",
        "このファイルはモデルの保存対象ではありません。": "This file is not a supported model file.",
        "このモデルのバージョンが見つかりません。": "Model version not found.",
        "この条件はCivitaiのモデル一覧で確認できます。": "Open Civitai to view models with these filters.",
        "この条件はCivitaiのモデル一覧で確認できます。 リンク先に引き継げるカテゴリ・タグは先頭の1件です。": "Open Civitai to view these filters. The link includes only the first category or tag.",
        "この配布先からはダウンロードできません。": "This download host is not supported.",
        "ダウンロードが見つかりません。": "Download not found.",
        "ダウンロードが途中で終了しました。": "The download ended before it was complete.",
        "ダウンロードする権限がありません。配布元ページを確認してください。": "Permission denied. Check access on the model page.",
        "バージョン情報が選択中のモデルと一致しません。": "This version does not belong to the selected model.",
        "ファイルが見つかりません。配布元で公開状況を確認してください。": "File not found. Check availability on the model page.",
        "ファイルのGitハッシュが配布情報と一致しません。": "The Git hash does not match the published file.",
        "ファイルのサイズが配布情報と一致しません。": "The file size differs from the published size.",
        "ページ番号を確認してください。": "Check the page number.",
        "モデルIDを確認してください。": "Check the model ID.",
        "モデルが変更されました。詳細を開き直してください。": "The model has changed. Reopen its details.",
        "モデルの検索結果を取得できませんでした。時間を置いて再試行してください。": "Could not retrieve search results. Try again later.",
        "モデルの取得元を選んでください。": "Select a model source.",
        "モデルの詳細を取得できませんでした。時間を置いて再試行してください。": "Could not retrieve model details. Try again later.",
        "モデル情報が変更されました。詳細を開き直してください。": "The model information has changed. Reopen its details.",
        "画像URLが長すぎます。": "The image URL is too long.",
        "共有サーバーでファイルを保存するには認証を設定してください。": "Enable authentication to save files on a shared server.",
        "指定した条件または配布元の応答を確認できません。": "Invalid filters or unexpected response from the source.",
        "指定のアーカイブ版が見つかりません。": "The selected archive version was not found.",
        "取得元の利用制限に達しました。時間を置いて再試行してください。": "Rate limit reached. Try again later.",
        "取得元または保存先にアクセスできません。": "Could not access the source or destination.",
        "選択したバージョンが見つかりません。": "Selected version not found.",
        "選択したファイルが見つかりません。": "Selected file not found.",
        "対応していない取得元です。": "Unsupported source.",
        "対応していない配布先です。配布元ページを確認してください。": "Unsupported download host. Check the source page.",
        "認証が必要です。取得元のアクセス条件を確認してください。": "Authentication required. Check the source's access requirements.",
        "配布元がモデルファイルを返しませんでした。": "The source did not return a model file.",
        "配布元からファイルを取得できませんでした。": "Could not download the file from the source.",
        "配布元のSHA-256が不正です。": "The published SHA-256 is invalid.",
        "配布先の情報を確認できませんでした。": "Could not verify the download location.",
        "配布先を確認できませんでした。": "Could not verify the download host.",
        "保存できませんでした。保存先の権限と空き容量を確認してください。": "Could not save the file. Check permissions and free space.",
        "保存先が変更されました。フォルダを選び直してください。": "The destination has changed. Select the folder again.",
        "保存先に同名のファイルがあります。": "A file with this name already exists.",
        "保存先に同名のファイルがあります。別の保存先を選んでください。": "A file with this name already exists. Select another folder.",
        "保存先の空き容量が不足しています。": "Not enough free space at the destination.",
        "保存先フォルダを確認してください。": "Check the destination folder."
    };

    function message(text) {
        return !text || japanese() ? text : englishErrors[text] || text;
    }
    window.fmgLocale = {japanese, message};

    // Forge translates new nodes as well as the initial page. Keep the extension's
    // language and original model metadata within its own controls.
    const owned = "[data-fmg-browser], [data-fmg-launch], [data-fmg-settings], .fmg-dialog, .fmg-open, #tab_fmg_model_browser-button, #setting_fmg_locale, #setting_fmg_quality, #setting_fmg_limit";
    if (typeof hasLocalization === "function" && hasLocalization() &&
        typeof canBeTranslated === "function" && typeof processNode === "function") {
        const originalCanTranslate = canBeTranslated;
        canBeTranslated = function(node, text) {
            return !node.parentElement?.closest(owned) && originalCanTranslate(node, text);
        };
        const originalProcess = processNode;
        processNode = function(node) {
            if (!node.closest?.(owned)) originalProcess(node);
        };
    }
})();
