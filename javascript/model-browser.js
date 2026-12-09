(() => {
    "use strict";

    const prefix = "./forge-model-gallery/browser/";
    let thumbnailRevision = "";
    const language = () => window.fmgLocale.japanese();
    const t = (en, ja) => language() ? ja : en;
    function tabButton(surface, name) {
        const id = "tab_" + name;
        const button = surface.getElementById(id + "-button");
        if (button) return button;
        // Gradio 3 renders its top-level tab buttons in panel order, without IDs.
        const tabs = surface.getElementById("tabs");
        if (!tabs) return null;
        const panels = [...tabs.querySelectorAll(":scope > .tabitem")];
        const index = panels.indexOf(surface.getElementById(id));
        return tabs.querySelectorAll(":scope > .tab-nav > button")[index] || null;
    }
    const categories = ["Character", "Style", "Concept", "Clothing", "Base Model", "Background", "Tool", "Poses", "Assets", "Vehicle", "Buildings", "Objects", "Animal", "Action", "Celebrity"];
    const typeNames = {LORA: "LoRA", TextualInversion: "Embedding", LoCon: "LyCORIS", MotionModule: "Motion", Upscaler: "Upscaler", AestheticGradient: "Aesthetic Gradient", Controlnet: "ControlNet", TextEncoder: "Text Encoder", CLIPVision: "CLIP Vision", VisionLanguage: "VLM", ComfyWorkflows: "ComfyUI Workflows", VAE: "VAE", UNet: "UNet"};
    const sources = {civitai: "Civitai", hf: "Hugging Face", archive: "CivArchive", openmodeldb: "OpenModelDB"};
    const markColors = {
        red:["Red","赤"], orange:["Orange","オレンジ"], yellow:["Yellow","黄"],
        green:["Green","緑"], blue:["Blue","青"], purple:["Purple","紫"]
    };
    const fieldNames = {
        q: ["Search", "検索"], sort: ["Sort", "並べ替え"], types: ["Model Type", "モデルタイプ"],
        bases: ["Base Model", "ベースモデル"], checkpoint: ["Checkpoint Type", "Checkpointタイプ"],
        formats: ["File Format", "ファイル形式"], category: ["Category", "カテゴリ"], period: ["Period", "期間"],
        username: ["Users", "作者"], tags: ["Tags", "タグ"], status: ["Model Status", "公開状態"],
        mature: ["Mature content", "成人向けコンテンツ"],
        from: ["From", "開始日"], to: ["To", "終了日"], library: ["Library", "ダウンロード状態"]
    };
    const localLabels = {all: ["All", "すべて"], installed: ["Downloaded", "ダウンロード済み"], missing: ["Not downloaded", "未ダウンロード"]};
    const matureLabels = {include: ["Include", "含める"], exclude: ["Exclude", "除外する"]};
    const jobLabels = {
        saving_assets: ["Saving model info and images", "モデル情報と画像を保存中"],
        queued: ["Queued", "待機中"], downloading: ["Downloading", "ダウンロード中"], completed: ["Downloaded", "ダウンロード済み"],
        cancelled: ["Cancelled", "キャンセル済み"], failed: ["Failed", "失敗"]
    };
    function el(tag, cls, text) {
        const n = document.createElement(tag);
        if (cls) n.className = "fmb-" + cls;
        if (text != null) n.textContent = text;
        if (tag === "summary" && text) n.title = text;
        return n;
    }
    function button(text, act, cls) {
        const n = el("button", cls, text);
        n.type = "button";
        if (text) n.title = text;
        n.addEventListener("click", act);
        return n;
    }
    function select(values, value, label, onChange) {
        const n = el("select"); n.setAttribute("aria-label", label); n.title = label;
        for (const item of values) {
            const [id, name] = Array.isArray(item) ? item : [item, item];
            const opt = el("option", null, name); opt.value = id; n.append(opt);
        }
        n.value = value || "";
        if (onChange) n.addEventListener("change", () => onChange(n.value));
        return n;
    }
    function httpURL(raw) {
        try {
            const url = new URL(raw);
            return url.protocol === "https:" && !url.username && !url.password ? url.href : "";
        } catch { return ""; }
    }
    function link(raw, name) {
        const url = httpURL(raw);
        if (!url) return document.createTextNode("");
        const n = el("a", null, name); n.href = url; n.target = "_blank"; n.rel = "noopener noreferrer";
        n.title = name;
        return n;
    }
    function image(raw, alt, source) {
        const url = httpURL(raw);
        const frame = el("div", "cover");
        if (url) {
            const img = el("img"); img.alt = alt; img.loading = "lazy"; img.decoding = "async";
            img.src = prefix + "thumbnail?" + new URLSearchParams({url, rev:thumbnailRevision});
            img.addEventListener("error", () => img.remove(), {once: true});
            frame.append(img);
        }
        return frame;
    }
    function bytes(n) {
        if (typeof n !== "number" || !Number.isFinite(n) || n <= 0) return "";
        const units = ["B", "KB", "MB", "GB", "TB"];
        const i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024)));
        return (n / 1024 ** i).toLocaleString(undefined, {maximumFractionDigits: i < 2 ? 0 : 1}) + " " + units[i];
    }
    function status(node, message) { node.textContent = message || ""; }
    function region(name) {
        const n = el("div", name);
        n.setAttribute("role", "status"); n.setAttribute("aria-live", "polite"); return n;
    }
    async function api(path, values, post = false) {
        const url = prefix + path + ((!post && values) ? "?" + new URLSearchParams(values) : "");
        const options = post ? {method: "POST", headers: {"Content-Type":"application/json", "X-Forge-Model-Gallery":"1"}, body: JSON.stringify(values)} : {headers: {"X-Forge-Model-Gallery":"1"}};
        if (path === "preferences" || path === "marks") options.keepalive = true;
        const res = await fetch(url, options);
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            const detail = data.detail;
            const message = typeof detail === "string" ? window.fmgLocale.message(detail) : detail?.[language() ? "ja":"en"];
            const error = new Error(message || t("Request failed","取得できませんでした") + " (HTTP " + res.status + ")");
            error.status = res.status;
            throw error;
        }
        return data;
    }
    function normalizeFilters(f) {
        return Object.fromEntries(Object.entries(f).filter(([,value]) => Array.isArray(value) ? value.length : !!value));
    }
    function clone(value) { return JSON.parse(JSON.stringify(value)); }
    const sourceKey = "fmg.browser.source";
    const civitaiSiteKey = "fmg.browser.civitaiSite";
    const preferencesKey = source => "fmg.browser.preferences." + source;
    const multiValueFilters = new Set(["types","bases","formats","tags","status"]);
    function getSaved(key) {
        try { return localStorage.getItem(key); } catch { return null; }
    }
    function save(key, value) {
        try { localStorage.setItem(key,value); } catch { /* Browsing still works with storage disabled. */ }
    }
    function validPreferences(data) {
        const filters = {};
        for (const key of Object.keys(fieldNames)) {
            if (key === "library") continue;
            const value = data?.filters?.[key];
            if (multiValueFilters.has(key)) {
                if (Array.isArray(value)) filters[key] = value.filter(item=>typeof item==="string" && item);
            } else if (typeof value==="string" && value) filters[key] = value;
        }
        const library = Object.hasOwn(localLabels,data?.library) ? data.library : "all";
        return {filters,library};
    }
    function savedPreferences(source) {
        try { return validPreferences(JSON.parse(getSaved(preferencesKey(source)))); }
        catch { return validPreferences(null); }
    }
    const japaneseTerms = {
        Hot:"注目順", "Highest Rated":"評価が高い順", "Most Downloaded":"ダウンロード数順",
        "Most Liked":"いいね数順", "Most Discussed":"コメント数順", "Most Collected":"コレクション数順",
        "Most Images":"作例数順", Newest:"新しい順", Oldest:"古い順", Relevancy:"関連度順",
        Trending:"トレンド順", "Recently Updated":"更新が新しい順", Top:"人気順", Name:"名前順",
        Day:"1日", Week:"1週間", Month:"1か月", Year:"1年", Trained:"学習済み", Merge:"マージ",
        "Paid Access":"有料", "On Sale":"セール中", "Hide Paid":"有料を非表示",
        "On-site Generation":"サイト内生成可", "Made On-site":"サイト内で作成", Featured:"注目モデル", Hidden:"非表示",
        Character:"キャラクター", Style:"スタイル", Concept:"コンセプト", Clothing:"衣装", "Base Model":"ベースモデル",
        Background:"背景", Tool:"ツール", Poses:"ポーズ", Assets:"素材", Vehicle:"乗り物", Buildings:"建物",
        Objects:"オブジェクト", Animal:"動物", Action:"アクション", Celebrity:"著名人"
    };
    function display(key, value) {
        if (key === "types") return typeNames[value] || value;
        if (key === "library") return t(...localLabels[value]);
        if (key === "mature") return matureLabels[value] ? t(...matureLabels[value]) : value;
        if (["category","sort","period","checkpoint","status"].includes(key) && language()) return japaneseTerms[value] || value;
        return value;
    }

    function closeButton(onClose, label = t("Close","閉じる")) {
        const control = button("×",onClose,"close");
        control.title = label;
        control.setAttribute("aria-label",label);
        return control;
    }
    function modelArrow(step, action) {
        const label=step<0?t("Previous model","前のモデル"):t("Next model","次のモデル");
        const arrow=button(step<0?"←":"→",action || (()=>{}),"model-arrow");
        arrow.title=label;
        arrow.setAttribute("aria-label",label);
        arrow.dataset.step=String(step);
        arrow.disabled=!action;
        return arrow;
    }
    function detailControls(side, detailNote, beforeSend) {
        const collapsedPrompts = new Set();
        function sourceLink(url, provider) {
            const anchor = link(url,t("Open on "+provider,provider+"で開く"));
            if (anchor.tagName === "A") {
                anchor.className="fmb-source-link";
                const icon=el("span",null,"↗");
                icon.setAttribute("aria-hidden","true");
                anchor.prepend(icon);
                anchor.title=anchor.href;
            }
            return anchor;
        }
        function copyButton(text,label,value,cls,field) {
            const control=button(text,async()=>{
                let copied=false;
                try {await navigator.clipboard.writeText(value);copied=true;}
                catch {
                    const selection=field || el("textarea");
                    if (!field) {
                        selection.value=value;selection.readOnly=true;
                        selection.style.cssText="position:fixed;top:0;left:0;opacity:0;pointer-events:none";
                        side.append(selection);
                    }
                    try {selection.focus({preventScroll:true});selection.select();copied=document.execCommand("copy");}
                    catch {copied=false;}
                    finally {
                        if(!field)selection.remove();
                        if(copied || !field)control.focus({preventScroll:true});
                    }
                }
                if(!copied) {
                    detailNote(field ? t("Press Ctrl+C to copy the selected text.","選択したテキストを Ctrl+C でコピーしてください。") :
                        t("Clipboard access is unavailable.","クリップボードにアクセスできません。"));
                    return;
                }
                control.dataset.copied="true";
                setTimeout(()=>delete control.dataset.copied,900);
                const feedback=t("Copied","コピーしました")+" · "+label;
                const recipeStatus=control.closest(".fmb-detail-group")?.querySelector(".fmb-recipe-status");
                if(recipeStatus)recipeStatus.textContent=feedback;else detailNote(feedback);
            },cls);
            const action=t("Copy ","コピー · ")+label;
            control.title=action;
            control.setAttribute("aria-label",action);
            return control;
        }
        function formatInfotext(recipe) {
            const settings = {...recipe.settings};
            const size = String(settings.Size ?? "").trim().match(/^(\d+)\s*[x×]\s*(\d+)$/i);
            const dimensions = size?.slice(1) ?? [settings.Width, settings.Height];
            if (dimensions.every(value => /^[1-9]\d*$/.test(value))) {
                settings.Size = dimensions.join("x");
                delete settings.Width;
                delete settings.Height;
            }
            const params = Object.entries(settings).filter(([, value]) => value != null && String(value).trim());
            const lines = [
                recipe.prompt,
                recipe.negativePrompt && "Negative prompt: " + recipe.negativePrompt
            ].filter(Boolean);
            // Forge/A1111 treats a final line with fewer than three settings as prompt text.
            // Partial settings are still available from the generation settings copy buttons.
            if (params.length >= 3) {
                lines.push(params.map(([key, value]) => {
                    const text = String(value);
                    return key + ": " + (/[,:"\r\n]/.test(text) ? JSON.stringify(text) : text);
                }).join(", "));
            }
            return lines.join("\n");
        }
        function addExample(info, heading, recipe) {
            heading.querySelector("button")?.remove();
            if (!recipe || !Object.keys(recipe).length) {
                info.append(el("p","muted",t("No generation data was provided for this image.","この作例には生成データがありません。")));
                return;
            }
            const section = el("section","recipe");
            const resources=recipe.resources||[], params=Object.entries(recipe.settings || {});
            const allParams=params.map(([key,value])=>key+": "+value).join(", ");
            const allData = formatInfotext(recipe);
            if (allData) {
                const copyAll = copyButton(t("Copy all","すべてコピー"),t("all generation data","生成データすべて"),allData,"recipe-copy");
                copyAll.addEventListener("click",event=>{event.preventDefault();event.stopPropagation();});
                heading.append(copyAll);
            }
            if(resources.length){
                const list=el("ul","recipe-resources");
                for(const resource of resources){
                    const row=el("li");
                    if(httpURL(resource.url))row.append(link(resource.url,resource.name));
                    else row.append(el("span",null,resource.name));
                    if(resource.type)row.append(el("span","resource-type",resource.type));
                    const meta=[resource.version,resource.weight].filter(Boolean);
                    if(meta.length)row.append(el("small","resource-version",meta.join(" · ")));
                    list.append(row);
                }
                section.append(el("strong",null,t("Resources used","使用リソース")),list);
            }
            function copyField(label, value) {
                if (!value) return;
                const group = el("details","recipe-field");
                group.open = !collapsedPrompts.has(label);
                group.addEventListener("toggle",()=>{
                    if (!group.isConnected) return;
                    if (group.open) collapsedPrompts.delete(label);
                    else collapsedPrompts.add(label);
                });
                const bar = el("summary","recipe-bar");
                const copy = copyButton("",label,value,"recipe-copy");
                copy.addEventListener("click",event=>{event.preventDefault();event.stopPropagation();});
                bar.append(el("strong",null,label),copy);
                const line=value.replace(/\s+/gu," ").trim();
                const excerpt=Array.from(line).slice(0,220).join("");
                const truncated=excerpt.length<line.length;
                const preview=truncated?excerpt.trimEnd()+"…":line;
                const text=el("p","prompt-excerpt"), body=document.createTextNode(preview);
                const more=button(t("Show more","全文を表示"),()=>{
                    const expanded=text.classList.toggle("fmb-expanded");
                    body.data=expanded?value:preview;
                    more.textContent=expanded?t("Show less","折りたたむ"):t("Show more","全文を表示");
                    more.title=more.textContent;more.setAttribute("aria-expanded",String(expanded));
                },"recipe-more");
                more.setAttribute("aria-expanded","false");
                more.hidden=!truncated;
                text.append(body," ",more);
                group.append(bar,text); section.append(group);
            }
            copyField(t("Prompt","プロンプト"),recipe.prompt);
            copyField(t("Negative prompt","ネガティブプロンプト"),recipe.negativePrompt);
            if(!recipe.prompt && !recipe.negativePrompt)
                section.append(el("p","muted",t("No prompt was provided for this image.","この作例にはプロンプトがありません。")));
            if (recipe.prompt || recipe.negativePrompt) {
                const actions = el("div","recipe-actions");
                for (const tab of ["txt2img","img2img"]) {
                    actions.append(button(t("Send to " + tab,tab + "へ送る"), () => {
                        const app = gradioApp(), target = tabButton(app, tab);
                        const pairs = [["prompt",recipe.prompt],["neg_prompt",recipe.negativePrompt]]
                            .filter(([,value])=>value).map(([key,value])=>[app.querySelector("#"+tab+"_"+key+" textarea"),value]);
                        if (!target || pairs.some(([field])=>!field)) {
                            detailNote(t("The prompt fields are unavailable.","送信先のプロンプト欄が見つかりません。")); return;
                        }
                        for (const [field,value] of pairs) { field.value = value; updateInput(field); }
                        beforeSend?.();
                        target.click(); pairs[0][0].focus();
                    }));
                }
                section.append(actions);
            }
            if (params.length) {
                const settings = el("div","recipe-settings"), bar=el("div","recipe-bar");
                bar.append(el("strong",null,t("Generation settings","生成設定")),copyButton("",
                    t("all generation settings","生成設定すべて"),allParams,"recipe-copy"));
                const values = el("div","settings-values");
                for(const [key,value] of params){
                    const row=copyButton("",key,String(value),"setting-value");
                    row.append(el("span","muted",key),el("span",null,String(value)));
                    values.append(row);
                }
                settings.append(bar,values);
                section.append(settings);
            }
            info.append(section);
            info.append(region("recipe-status"));
        }
        function addTriggers(info, words) {
            if(words.length){
                const group=el("details","detail-group"), wrap=el("div","triggers");
                group.open=true;group.append(el("summary",null,t("Trigger words","トリガーワード")),wrap);
                const longer=[];
                for(const w of words){
                    if(w.length>64 || w.split(/[,，]/).length>4)longer.push(w);
                    else wrap.append(copyButton(w,w,w,"word"));
                }
                if(longer.length){
                    const entries=el("details","long-words");
                    entries.append(el("summary",null,t("Long entries","長い登録文")+" ("+longer.length+")"));
                    for(const w of longer)entries.append(copyButton(w,w,w,"word"));
                    group.append(entries);
                }
                info.append(group);
            }
        }
        return {copyButton,addExample,addTriggers,sourceLink,closeButton,modelArrow};
    }
    window.fmgDetailControls = detailControls;

    function mount(node) {
        if (node.dataset.fmbReady) return;
        node.dataset.fmbReady = "true";
        const previousSource = getSaved(sourceKey);
        let source = Object.hasOwn(sources,previousSource) ? previousSource : "civitai";
        let civitaiSite = getSaved(civitaiSiteKey) === "com" ? "com" : "red";
        const providerChoice = () => source === "civitai" && civitaiSite === "com" ? "civitai-com" : source;
        let {filters,library} = savedPreferences(source);
        let draft = {}, cursor = null, options = {}, records = [], page = 1, totalResults = null;
        let chosen = null, currentVersion = null, currentFile = null, destination = "", destinations = [], canChooseFolder = false;
        let historyEntry=null, historyMode="account", historyScroll=0, accountPage=null, accountError=null, accountLoading=false;
        let previewIndex=0, previewPage=0;
        const detailSource=()=>historyEntry?.source || source;
        const pageSizes = [16,32,48,64,80,96,128,160,192,240];
        const validCount = value => Number.isSafeInteger(value) && value > 0;
        let pageSize = pageSizes[0];
        try {const saved=Number(localStorage.getItem("fmg.browser.pageSize"));if(validCount(saved))pageSize=saved;} catch {}
        let searchSerial = 0, detailSerial = 0, destSerial = 0, searching = false, starting = false;
        let pendingDestination = null;
        let jobs = [], jobPolling = false, pollRequested = false, pollTimer = 0, panel = "", trigger = null;
        const sessionPreferences = new Map();
        const marks = new Map(), markViews = new Map();
        const confirmedMarks = new Map(), pendingMarks = new Map();
        let markWrites = Promise.resolve();
        function markKey(provider, id) {
            return provider+":"+(provider==="archive"?String(id).split("/")[0]:String(id));
        }
        function restoreMarks(saved) {
            let entries=saved;
            if(!Array.isArray(entries)){
                try{entries=JSON.parse(getSaved("fmg.browser.marks"));}
                catch{entries=null;}
            }
            for(const item of Array.isArray(entries)?entries:[]){
                if(item && Object.hasOwn(sources,item.source) && typeof item.modelId==="string"){
                    const key=markKey(item.source,item.modelId);
                    const mark={source:item.source,modelId:item.modelId,
                        favorite:item.favorite===true,color:Object.hasOwn(markColors,item.color)?item.color:""};
                    marks.set(key,mark);
                    if(Array.isArray(saved))confirmedMarks.set(key,mark);
                }
            }
        }
        function paintMark(key,mark) {
            if(mark?.favorite || mark?.color)marks.set(key,mark);else marks.delete(key);
            for(const paint of markViews.get(key) || [])paint();
        }
        let sharedPreferences = null, writes = Promise.resolve();
        const pendingPreferences = {};
        function saveShared(values) {
            if (sharedPreferences === null) {
                Object.assign(pendingPreferences,values);
            } else if (sharedPreferences) {
                writes = writes.then(()=>api("preferences",values,true)).catch(()=>{});
            }
        }
        function remember() {
            const state = {filters:clone(normalizeFilters(filters)),library};
            sessionPreferences.set(source,state);
            save(preferencesKey(source),JSON.stringify(state));
            saveShared({[source]:state});
        }
        const title = el("h2", "title", t("Model Browser","モデルブラウザ"));
        const toolbar = el("div","toolbar"), searchForm = el("form", "search");
        const sourceName = key => key === "archive" ? t("CivArchive (archive)","CivArchive（アーカイブ）") :
            key === "openmodeldb" ? t("OpenModelDB (upscalers)","OpenModelDB（アップスケーラー）") : sources[key];
        const sourceChoices = [["civitai","Civitai Red"],["civitai-com","Civitai.com"],
            ...Object.keys(sources).filter(key=>key!=="civitai").map(key=>[key,sourceName(key)])];
        const sourceControl = select(sourceChoices, providerChoice(), t("Source","取得元"), value => {
            if (value === "civitai" || value === "civitai-com") {
                civitaiSite = value === "civitai-com" ? "com" : "red";
                save(civitaiSiteKey,civitaiSite);
            }
            source = value === "civitai-com" ? "civitai" : value;
            ({filters,library} = clone(sessionPreferences.get(source) || savedPreferences(source)));
            save(sourceKey,source);
            saveShared({source});
            searchInput.value = filters.q || ""; closePanel(false); syncControls(); search();
        });
        const searchInput = el("input"); searchInput.type = "search";
        searchInput.value = filters.q || "";
        searchInput.placeholder = t("Search models by name","モデル名で検索");
        searchInput.setAttribute("aria-label", searchInput.placeholder);
        searchInput.title = t("Search by model name","モデル名で検索します");
        const searchButton = el("button",null,t("Search","検索")); searchButton.type = "submit";
        searchButton.title = t("Search using the selected filters","選択中のフィルターで検索します");
        const reload = button("↻",()=>{
            if (searchInput.value.trim() !== (filters.q || "")) {
                searchForm.requestSubmit();
            } else {
                search(page);
            }
        },"reload");
        reload.title = t("Reload results","検索結果を再読み込み");
        reload.setAttribute("aria-label",reload.title);
        searchForm.append(sourceControl,searchInput,searchButton,reload);
        searchForm.onsubmit = e => {
            e.preventDefault();
            filters.q = searchInput.value.trim();
            remember();closePanel(false);syncControls();search();
        };
        const sizeLabel = el("label","resize",t("Thumbnails","サムネイル")), size = el("input");
        size.type = "range"; size.min = "132"; size.max = "292"; size.step = "8"; size.value = "196";
        try { const v = Number(localStorage.getItem("fmg.browser.cardSize")); if (v >= 132 && v <= 292) size.value = String(v); } catch {}
        size.setAttribute("aria-label", t("Thumbnail size","サムネイルサイズ"));
        size.title = t("Change the width of the model cards","モデルカードの幅を変えます");
        const setSize = () => node.style.setProperty("--fmb-card", size.value + "px");
        setSize(); size.oninput = setSize;
        size.onchange = () => { save("fmg.browser.cardSize",size.value); saveShared({cardSize:Number(size.value)}); };
        sizeLabel.append(size);
        const sortSlot = el("div","sort-slot");
        const filterButton = button(t("Filters","フィルター"),() => panel === "filters" ? closePanel() : showFilters(), "filter-button");
        filterButton.setAttribute("aria-label",t("Filters","フィルター"));
        const queueButton = button(t("Downloads","ダウンロード履歴"), () => {
            if (panel === "jobs") { closePanel(); return; }
            openHistory();
        }, "queue-button");
        filterButton.title = t("Filter by base model, model type and more","ベースモデルやモデルタイプなどで絞り込みます");
        queueButton.title = t("Show active downloads and saved files","ダウンロードの進捗と保存済みファイルを表示します");
        const countLabel = el("div","page-size"), countInput=el("input");
        countInput.type="number";countInput.min="1";countInput.step="1";countInput.value=String(pageSize);
        countInput.title=t("Number of models per page","1ページに表示するモデルの件数です");
        const countText=el("label",null,t("Results","表示件数"));
        countText.append(countInput);
        const presets=select([["",t("Presets","候補")],...pageSizes.map(String)],"",
            t("Preset result counts","表示件数の候補"),value=>{if(value){setCount(Number(value));presets.value="";}});
        function setCount(value) {
            if(!validCount(value)){countInput.reportValidity();countInput.value=String(pageSize);return;}
            countInput.value=String(value);
            if(value===pageSize)return;
            pageSize=value;
            try{localStorage.setItem("fmg.browser.pageSize",String(value));}catch{}
            saveShared({pageSize:value});
            closePanel(false);
            search(1,searching || !records.length);
        }
        countInput.addEventListener("change",()=>setCount(countInput.valueAsNumber));
        countInput.addEventListener("keydown",event=>{
            if(event.key==="Enter"){event.preventDefault();setCount(countInput.valueAsNumber);}
        });
        countLabel.append(countText,presets);
        const prefs = el("details","options"), prefsSummary=el("summary",null,t("⚙ Options","⚙ オプション"));
        prefsSummary.title=t("Civitai API key, bulk fetch and thumbnail cache","Civitai APIキー・一括取得・サムネイルキャッシュの設定");
        prefs.append(prefsSummary);
        prefs.addEventListener("toggle",()=>{
            if(!prefs.open || prefs.querySelector(".fmb-options-sheet"))return;
            const sheet=el("div","options-sheet"), settings=el("div");
            settings.dataset.fmgSettings="";
            const cache=el("div","cache-options"), notice=region("cache-status");
            const clear=button(t("Clear thumbnail cache","サムネイルをすべて削除"),()=>{confirm.hidden=false;clear.hidden=true;accept.focus();});
            clear.title=t("Delete the cached thumbnails from this browser tab","モデルブラウザ用のサムネイルキャッシュを削除します");
            const confirm=el("div","cache-confirm");
            const accept=button(t("Clear cache","キャッシュを削除"),async()=>{
                accept.disabled=true;
                try{
                    const data=await api("thumbnails/clear",{},true);
                    thumbnailRevision=data.revision;
                    status(notice,t("Thumbnails removed: ","削除したサムネイル ") + data.removed +
                        t(". They will be fetched again when displayed."," 件。次回の表示時に再取得します。"));
                    confirm.hidden=true;clear.hidden=false;clear.focus();
                }catch(error){status(notice,error.message);}
                finally{accept.disabled=false;}
            });
            const cancel=button(t("Cancel","キャンセル"),()=>{confirm.hidden=true;clear.hidden=false;clear.focus();});
            confirm.hidden=true;
            accept.classList.add("fmb-danger");
            confirm.append(el("span",null,t("Clear all cached thumbnails?","サムネイルキャッシュをすべて削除しますか？")),cancel,accept);
            cache.append(clear,confirm,notice);
            sheet.append(settings,cache);prefs.append(sheet);
        });
        const heading=el("div","browser-heading");heading.append(title,prefs);
        function appendCredentialAction(node, provider, statusCode) {
            if (!node || provider !== "civitai" || ![401,403].includes(statusCode)) return;
            node.append(button(t("Civitai API key settings","Civitai APIキー設定"),()=>{
                prefs.open = true;
                prefsSummary.scrollIntoView({block:"nearest"});
                prefsSummary.focus({preventScroll:true});
            }));
        }
        toolbar.append(searchForm,sizeLabel,countLabel,sortSlot,filterButton,queueButton);
        const applied = el("div","applied"), layout = el("div","layout"), results = el("div","results");
        const rail = el("div","rail"), cats = el("div","categories");
        const own = select(Object.entries(localLabels).map(([id,label])=>[id,t(...label)]), library, t("Library status","所持状態"), value => {
            library = value; remember(); drawApplied(); search(1,searching || !records.length);
        });
        own.title=t("Show all models or filter by download status","すべて・ダウンロード済み・未ダウンロードで絞り込みます");
        const ownLabel = el("label","owned-label",t("Library","所持状態")); ownLabel.append(own);
        rail.append(cats,ownLabel);
        const notice = region("notice"), grid = el("div","grid");
        const pagingTop = createPaging(true), pagingBottom = createPaging(false);
        results.append(rail,pagingTop.nav,notice,grid,pagingBottom.nav);
        const side = el("section","side"); side.hidden = true;
        const {copyButton,addExample,addTriggers,sourceLink} = detailControls(side,detailNote);
        side.addEventListener("wheel",event=>{
            if(panel!=="detail" || event.ctrlKey || event.metaKey || !event.deltaY || event.defaultPrevented)return;
            const nested=event.target.closest?.("textarea,.fmb-description,.fmb-folder-list,.fmb-hf-files");
            const forward=event.deltaY>0;
            const canScroll=element=>forward ?
                element.scrollTop+element.clientHeight<element.scrollHeight-1 : element.scrollTop>1;
            if(nested && canScroll(nested))return;
            if(!canScroll(side))return;
            const unit=event.deltaMode===1 ? 16 : event.deltaMode===2 ? side.clientHeight : 1;
            side.scrollTop+=event.deltaY*unit;
            event.preventDefault();
        },{capture:true,passive:false});
        layout.append(results,side); node.append(heading,toolbar,applied,layout);
        function supported(key) {
            const caps = options.capabilities?.[source];
            return Array.isArray(caps) ? caps.includes(key) : false;
        }
        function selectedButton(label, active, click) {
            const b = button(label,click,"chip"); b.setAttribute("aria-pressed",String(active)); return b;
        }
        function drawCategories() {
            cats.replaceChildren(); cats.hidden = !supported("category");
            if (cats.hidden) return;
            cats.title=t("Filter using the Civitai tag with this category name.","Civitaiのカテゴリ名と同じタグで絞り込みます。");
            for (const value of ["",...(options.categories || categories)]) {
                const raw = typeof value === "object" ? value.name : value;
                const b = selectedButton(raw ? (language() ? display("category",raw) : raw.toUpperCase()) : t("ALL","すべて"),(filters.category || "") === raw,() => {
                    filters.category = raw; remember(); closePanel(false); syncControls(); search();
                });
                cats.append(b);
            }
        }
        function drawApplied() {
            applied.replaceChildren();
            const labels = [];
            for (const [key, val] of Object.entries(normalizeFilters(filters))) {
                if (["q","sort"].includes(key) || !fieldNames[key]) continue;
                if (key === "mature" && source === "civitai") continue;
                for (const item of (Array.isArray(val) ? val : [val])) labels.push([key,item]);
            }
            if (library !== "all") labels.push(["library",library]);
            filterButton.textContent = t("Filters","フィルター") + (labels.length ? " ("+labels.length+")" : "");
            applied.hidden = !labels.length;
            if (!labels.length) return;
            applied.append(el("span","applied-label",t("Active filters","適用中")));
            for (const [key, value] of labels) {
                const label = t(...fieldNames[key]) + " · " + display(key,value);
                const b = button(label+" ×",() => {
                    if (key === "library") library = "all";
                    else if (Array.isArray(filters[key])) filters[key] = filters[key].filter(v=>v!==value);
                    else delete filters[key];
                    remember();syncControls(); if (panel === "filters") {draft=clone(filters);drawFilters();}
                    if (key === "library") search(1,searching || !records.length); else search();
                },"active-chip"); b.setAttribute("aria-label", t("Remove","解除") + " " + label); applied.append(b);
            }
            applied.append(button(t("Clear all","すべて解除"),() => {
                filters = normalizeFilters({q:filters.q,sort:filters.sort}); library="all";
                remember();syncControls(); if(panel==="filters"){draft=clone(filters);drawFilters();} search();
            },"text-button"));
        }
        function sortValue() {
            const sorts=options.sorts?.[source] || [];
            if(filters.sort && sorts.includes(filters.sort))return filters.sort;
            if(filters.q && sorts.includes("Relevancy"))return "Relevancy";
            return sorts.find(s=>s!=="Relevancy") || sorts[0] || "";
        }
        function syncControls() {
            const sorts = options.sorts?.[source] || [];
            const s = select(sorts.map(value=>[value,display("sort",value)]),sortValue(),t("Sort models by","並べ替え"), value => {
                filters.sort = value; remember(); if (panel === "filters") draft.sort = value; search();
            });
            s.hidden = !sorts.length; sortSlot.replaceChildren(s);
            own.value = library; drawCategories(); drawApplied();
        }
        function keepCardVisible(opener) {
            const card=opener?.closest(".fmb-card");
            if(!card?.isConnected)return;
            const bounds=card.getBoundingClientRect();
            if(bounds.bottom<=0 || bounds.top>=window.innerHeight)card.scrollIntoView({block:"nearest",inline:"nearest"});
        }
        function closePanel(focus = true) {
            if (!panel) return;
            const wasDetail=panel==="detail";
            panel = ""; chosen = null; historyEntry=null; detailSerial++; destSerial++;
            side.hidden = true; side.replaceChildren(); delete layout.dataset.panel;
            side.removeAttribute("tabindex");
            filterButton.setAttribute("aria-expanded","false"); queueButton.setAttribute("aria-expanded","false");
            for (const b of grid.querySelectorAll("[aria-expanded='true']")) b.setAttribute("aria-expanded","false");
            if (focus && trigger?.isConnected) {
                if(wasDetail)keepCardVisible(trigger);
                trigger.focus({preventScroll:true});
            }
            trigger = null;
        }
        function openPanel(name, opener) {
            closePanel(false); panel = name; trigger = opener; layout.dataset.panel = name; side.hidden = false;
            const title = {filters:t("Filters","フィルター"),detail:t("Model details","モデル詳細"),jobs:t("Downloads","ダウンロード履歴")}[name];
            side.setAttribute("aria-label",title);
            if(name==="detail")side.tabIndex=0;
            filterButton.setAttribute("aria-expanded",String(name==="filters")); queueButton.setAttribute("aria-expanded",String(name==="jobs"));
            if (opener && opener.isConnected && opener.hasAttribute("aria-expanded")) opener.setAttribute("aria-expanded","true");
        }
        node.addEventListener("keydown",e=>{if(e.key==="Escape" && panel){e.stopPropagation();closePanel();}});
        function addModelArrows(bar, controls) {
            if (historyEntry) {
                const rows=historyMode==="account" ? accountPage?.items || [] : jobs;
                const index=rows.indexOf(historyEntry.originalEntry);
                for (const step of [-1,1]) {
                    const row=index>=0 ? rows[index+step] : null;
                    const arrow=modelArrow(step,row && (()=>openHistoryEntry(row,historyId(row))));
                    if (step<0) bar.prepend(arrow); else controls.append(arrow);
                }
                return;
            }
            const items=matchingRecords();
            const id=trigger?.closest(".fmb-card")?.dataset.id || pageId(chosen);
            const index=items.findIndex(item=>pageId(item)===id);
            for(const step of [-1,1]) {
                const position=index+step;
                const available=index>=0 && position>=0 && (position<items.length || !!cursor);
                const arrow=modelArrow(step,available && (async()=>{
                    const serial=detailSerial;
                    const target=Math.floor(position/pageSize)+1;
                    if(target!==page || position>=items.length) {
                        for(const control of bar.querySelectorAll(".fmb-model-arrow"))control.disabled=true;
                        await search(target,false);
                        if(serial!==detailSerial)return;
                    }
                    const item=matchingRecords()[position];
                    if(!item) {
                        bar.replaceWith(header(chosen.name));
                        detailNote(notice.textContent);
                        return;
                    }
                    const card=grid.querySelector('article[data-id="'+CSS.escape(pageId(item))+'"] .fmb-card-open');
                    await openModel(item,card);
                    if(panel==="detail" && trigger===card)side.querySelector('.fmb-model-arrow[data-step="'+step+'"]:enabled, .fmb-close')?.focus({preventScroll:true});
                }));
                if(step<0)bar.prepend(arrow);else controls.append(arrow);
            }
        }
        function header(title) {
            const bar = el("div","panel-header"); bar.append(el("h3",null,title));
            const controls=el("div","header-controls");
            if(panel==="detail" && historyEntry)controls.append(button(t("‹ History","‹ 履歴"),()=>openHistory(historyEntry.id)));
            if(panel==="detail" && chosen)addModelArrows(bar,controls);
            controls.append(closeButton(()=>closePanel()));bar.append(controls);
            return bar;
        }
        function showFilters() {
            openPanel("filters",filterButton); draft = clone(filters); drawFilters();
            side.scrollTop=0;
            side.querySelector("button")?.focus({preventScroll:true});
        }
        function group(parent, label, expanded = true) {
            const field = el("details","field"), summary = el("summary",null,label);
            summary.title = t("Show or hide ","開閉 · ") + label;
            field.open = expanded; field.append(summary); parent.append(field);
            return field;
        }
        function drawFilters() {
            side.replaceChildren(header(t("Filters","フィルター")));
            function actions(top) {
                const row=el("div","panel-actions");
                if(top)row.classList.add("fmb-panel-actions-top");
                const reset=button(t("Reset","リセット"),()=>{draft=clone(filters);drawFilters();});
                reset.title=t("Restore the currently applied settings","編集内容を適用中の条件に戻します");
                const apply=button(t("Apply filters","フィルターを適用"),()=>{
                    filters=normalizeFilters({...draft,q:filters.q,sort:filters.sort});
                    remember();closePanel();syncControls();search();
                },"primary");
                apply.title=t("Search with these filters and remember them","選択した条件を保存し、検索結果を更新します");
                row.append(reset,apply);
                return row;
            }
            const body = el("div","filter-body"); side.append(actions(true),body);
            const addChips = (key, values, multi, allLabel) => {
                if (!supported(key) || !values?.length) return;
                const field = group(body,t(...fieldNames[key]));
                const valuesShown = multi ? values : ["", ...values];
                for (const value of valuesShown) {
                    const b = selectedButton(value ? display(key,value) : (allLabel||t("All","すべて")),false,() => {
                        if (multi) {
                            const old = draft[key] || [];
                            draft[key] = old.includes(value) ? old.filter(v=>v!==value) : [...old,value];
                        } else draft[key] = value;
                        sync();
                    });
                    b.dataset.choice = value; field.append(b);
                }
                function sync() {
                    for (const b of field.querySelectorAll("button")) {
                        const val=b.dataset.choice;
                        b.setAttribute("aria-pressed",String(multi ? (draft[key]||[]).includes(val) : (draft[key]||"") === val));
                    }
                }
                sync();
            };
            addChips("period",(options.periods || ["Day","Week","Month","Year","AllTime"]).filter(v=>v!=="AllTime"),false,t("All Time","全期間"));
            addChips("mature",Object.keys(matureLabels),false,t("Source default","取得元の既定"));
            if (supported("from") || supported("to")) {
                const field=group(body,t("Published","公開日"),false);
                for (const key of ["from","to"].filter(supported)) {
                    const input=el("input");input.type="date";input.value=draft[key]||"";
                    input.title=t(...fieldNames[key]);
                    const label=el("label",null,t(...fieldNames[key]));label.append(input);field.append(label);
                    input.onchange=()=>{draft[key]=input.value;};
                }
            }
            addChips("status",options.statuses,true);
            addChips("types",options.types,true);
            addChips("checkpoint",["Trained","Merge"],false);
            addChips("formats",options.formats,true);
            if (supported("bases")) {
                const field = group(body,t(...fieldNames.bases)), input = el("input"), choices = el("div","base-list");
                input.type="search";input.placeholder=t("Search base models","ベースモデルを検索");input.setAttribute("aria-label",input.placeholder);input.title=input.placeholder;
                const selected=el("div","selected-bases");field.append(input,selected,choices);
                function populate() {
                    choices.replaceChildren(); selected.replaceChildren();
                    for(const v of draft.bases || []) selected.append(button(v+" ×",()=>toggle(v),"active-chip"));
                    const query=input.value.trim().toLowerCase();
                    let matches = 0;
                    for (const g of options.bases || []) {
                        const matchesGroup = (g.group||"").toLowerCase().includes(query);
                        const vals=g.items.filter(v=>matchesGroup || v.toLowerCase().includes(query));
                        if (!vals.length) continue;
                        if(g.group) choices.append(el("div","base-family",g.group));
                        for(const v of vals){choices.append(selectedButton(v,(draft.bases||[]).includes(v),()=>toggle(v)));matches++;}
                    }
                    if (!matches) choices.append(el("span","muted",t("No matching base models","一致するベースモデルがありません")));
                }
                function toggle(v) {
                    const old=draft.bases||[];draft.bases=old.includes(v)?old.filter(i=>i!==v):[...old,v];
                    const top=choices.scrollTop;populate();choices.scrollTop=top;
                }
                input.oninput=populate;populate();
            }
            for(const key of ["username","tags"].filter(supported)) {
                const field=group(body,t(...fieldNames[key])), input=el("input"); input.type="text";
                input.value=key==="tags"?(draft.tags||[]).join(", "):draft.username||"";
                input.setAttribute("aria-label",t(...fieldNames[key]));
                input.title=t(...fieldNames[key]);
                input.oninput=()=>{draft[key]=key==="tags"?input.value.split(",").map(v=>v.trim()).filter(Boolean):input.value.trim();};
                field.append(input);
            }
            side.append(actions(false));
        }

        const installLabels = {
            installed:["Downloaded","ダウンロード済み"], other_file:["Another file downloaded","別ファイルを所持"],
            other_version:["Another version downloaded","別バージョンを所持"], other_base:["Another base model downloaded","別ベースモデルを所持"],
            update_available:["Update available","アップデートあり"], pending:["Checking","確認中"], checking:["Checking","確認中"], unknown:["Unverified","未照合"]
        };
        function modelState(item) {
            return installLabels[item.installState] ? item.installState : (item.installed ? "installed" : "");
        }
        function badge(item) {
            const state=modelState(item);
            if (!state) return null;
            const n=el("span","owned",t(...installLabels[state]));n.dataset.state=state;return n;
        }
        function earlyAccessActive(version) {
            const ends=Date.parse(version?.earlyAccessUntil);
            return Number.isFinite(ends) ? ends>Date.now() : version?.earlyAccess===true;
        }
        function earlyAccessBadge() {
            return el("span","early-access","Early Access");
        }
        function earlyAccessSchedule(until) {
            const ends=downloadDate(until);
            if(!ends)return "";
            const deadline=t("Scheduled to end","終了予定")+" "+ends;
            const remaining=Date.parse(until)-Date.now();
            if(remaining<=0)return deadline;
            const minutes=Math.ceil(remaining/60000);
            const days=Math.floor(minutes/1440), hours=Math.floor(minutes/60)%24;
            const parts=days ? [["day",days],["hour",hours]] : [["hour",hours],["minute",minutes%60]];
            const locale=language()?"ja-JP":"en-US";
            const duration=parts.filter(([,value])=>value).map(([unit,value])=>
                new Intl.NumberFormat(locale,{style:"unit",unit,unitDisplay:"narrow"}).format(value)).join(" ");
            return deadline+" · "+t(duration+" remaining","残り "+duration);
        }
        function earlyAccessStatus(until) {
            const row=el("div","early-access-status");
            row.append(earlyAccessBadge());
            const schedule=earlyAccessSchedule(until);
            if(schedule)row.append(el("span","muted",schedule));
            return row;
        }
        function pageId(item) { return String(item.id); }
        let externalFallback = null;
        function createPaging(top) {
            const nav = el("nav","paging");
            nav.setAttribute("aria-label",top ? t("Pages above results","一覧上部のページ送り") : t("Pages below results","一覧下部のページ送り"));
            nav.hidden = true;
            const label = el("span","page-number");
            label.setAttribute("aria-live","polite");
            label.tabIndex = -1;
            async function move(step) {
                closePanel(false);
                const previousPage = page;
                await search(page + step,false);
                if (!top && page !== previousPage) {
                    pagingTop.nav.scrollIntoView({block:"start"});
                    pagingTop.label.focus({preventScroll:true});
                }
            }
            const previous = button(t("‹ Previous","‹ 前へ"),()=>move(-1));
            const next = button(t("Next ›","次へ ›"),()=>move(1));
            nav.append(previous,label,next);
            return {nav,label,previous,next};
        }
        function matchesLibrary(item) {
            if (library === "installed") return item.installed === true;
            if (library === "missing") return item.installed === false && !["pending","checking","unknown"].includes(item.installState);
            return true;
        }
        function matchingRecords() {
            return library === "all" ? records : records.filter(matchesLibrary);
        }
        function representativeVersion(item) {
            return item.versions?.find(version=>String(version.id)===String(item.preferredVersion)) || item.versions?.[0];
        }
        function paintOwnership(card,item) {
            const rep=representativeVersion(item);
            const chips=card.querySelector(".fmb-badges"), text=card.querySelector(".fmb-card-text");
            chips.querySelector(".fmb-updated")?.remove();
            const published=Date.parse(rep?.publishedAt), age=Date.now()-published;
            if(item.installState!=="update_available" && age>=0 && age<7*86400000 &&
                item.versions.some(v=>Date.parse(v.publishedAt)<published && v.base===rep.base)){
                const flag=el("span","updated",t("Updated","更新"));
                flag.title=new Date(published).toLocaleDateString();
                chips.prepend(flag);
            }
            text.querySelector(".fmb-owned")?.remove();
            const state=badge(rep?.installed ? rep : item);
            if(state)text.append(state);
        }
        function reflectDetailOwnership(model,provider) {
            if(provider!==source || (model.source && model.source!==provider) || typeof model.installed!=="boolean")return;
            const versions=new Map((model.versions || []).map(v=>[String(v.id),v]));
            let refilter=false;
            for(const item of records){
                if(!sameModelId(provider,item.id,model.id))continue;
                const rep=representativeVersion(item);
                const checked=rep && versions.get(String(rep.id));
                const wasVisible=matchesLibrary(item);
                let state=checked?.installState || model.installState;
                if(model.installed && rep && !checked?.installed && ["unknown","not_installed","installed"].includes(state))state="other_version";
                const changed=item.installState!==state || item.installed!==model.installed || (checked && rep.installed!==checked.installed);
                item.installed=model.installed;
                item.installState=state;
                if(checked){rep.installed=checked.installed;rep.installState=checked.installState;}
                if(wasVisible!==matchesLibrary(item)){refilter=true;continue;}
                if(!changed)continue;
                const card=grid.querySelector('article[data-id="'+CSS.escape(pageId(item))+'"]');
                if(card)paintOwnership(card,item);
            }
            if(refilter)drawCards();
        }
        function addCardMarks(card,item) {
            const provider=source, modelId=String(item.id), key=markKey(provider,modelId);
            const flags=el("div","card-flags"), colors=el("details","color-picker");
            const color=el("summary","color-current");
            const colorText=t("Color label","色ラベル");
            color.setAttribute("aria-label",colorText);
            const choices=el("div","color-choices");
            function change(patch) {
                const previous=marks.get(key) || {source:provider,modelId,favorite:false,color:""};
                const updated={...previous,...patch};
                paintMark(key,updated);
                if(Array.isArray(options.marks)){
                    pendingMarks.set(key,updated);
                    markWrites=markWrites.then(async()=>{
                        const result=await api("marks",{source:provider,modelId,...patch},true);
                        if(result.favorite || result.color){
                            confirmedMarks.set(key,{source:provider,modelId,favorite:result.favorite,color:result.color});
                        }else confirmedMarks.delete(key);
                    }).catch(error=>{
                        status(notice,error.message);
                    }).then(()=>{
                        if(pendingMarks.get(key)!==updated)return;
                        pendingMarks.delete(key);
                        paintMark(key,confirmedMarks.get(key));
                    });
                }else{
                    save("fmg.browser.marks",JSON.stringify([...marks.values()]));
                }
            }
            const favorite=button("",()=>change({favorite:!marks.get(key)?.favorite}),"favorite");
            colors.append(color,choices);
            colors.addEventListener("toggle",()=>{
                if(!colors.open)return;
                if(!choices.childElementCount){
                    for(const [value,name] of [["",["No color","色なし"]],...Object.entries(markColors)]){
                        const label=t(...name);
                        const choice=button(value?"":"×",()=>{change({color:value});colors.open=false;color.focus({preventScroll:true});});
                        choice.dataset.markColor=value;choice.title=label;choice.setAttribute("aria-label",label);
                        choices.append(choice);
                    }
                    paint();
                }
                for(const picker of grid.querySelectorAll(".fmb-color-picker[open]")){
                    if(picker!==colors)picker.open=false;
                }
            });
            colors.addEventListener("keydown",event=>{
                if(event.key==="Escape" && colors.open){event.stopPropagation();colors.open=false;color.focus();}
            });
            flags.append(favorite,colors);card.append(flags);
            function paint() {
                const selected=marks.get(key);
                const active=!!selected?.favorite, value=selected?.color || "";
                const action=active?t("Remove from favorites","お気に入りから外す"):t("Add to favorites","お気に入りに追加");
                favorite.textContent=active?"✓":"☆";
                favorite.title=action;
                favorite.setAttribute("aria-label",action);
                favorite.setAttribute("aria-pressed",String(active));
                color.title=colorText+(value?" · "+t(...markColors[value]):"");
                color.dataset.markColor=value;card.dataset.markColor=value;
                for(const choice of choices.children)choice.setAttribute("aria-pressed",String(choice.dataset.markColor===value));
            }
            if(!markViews.has(key))markViews.set(key,[]);
            markViews.get(key).push(paint);
            paint();
        }
        function drawPaging(resultCount) {
            const pages = Math.ceil((cursor && library === "all" && totalResults !== null ?
                Math.max(resultCount,totalResults) : resultCount) / pageSize);
            const last = cursor && (totalResults === null || library !== "all") ? "?" : Math.max(1,pages);
            for (const {nav,label,previous,next} of [pagingTop,pagingBottom]) {
                nav.hidden = Boolean(externalFallback) || (!resultCount && !cursor);
                label.textContent = page + " / " + last;
                label.title = last === "?" ? t("Total pages unavailable","総ページ数は未確定") : "";
                previous.disabled = searching || page <= 1;
                next.disabled = searching || (!cursor && resultCount <= page*pageSize);
            }
        }
        function drawCards() {
            const focused=grid.contains(document.activeElement)?document.activeElement?.closest("article")?.dataset.id:null;
            const openerCard=grid.contains(trigger) ? trigger.closest("article") : null;
            const cards=document.createDocumentFragment();
            markViews.clear();
            const show = matchingRecords();
            page = Math.min(page,Math.max(1,Math.ceil(show.length/pageSize)));
            for(const item of show.slice((page-1)*pageSize,page*pageSize)) {
                const card=el("article","card");card.dataset.id=pageId(item);
                const open=button("",()=>openModel(item,open),"card-open");
                open.setAttribute("aria-label",t("Model details","モデル詳細")+" · "+item.name);
                open.title=t("Open model details","モデルの詳細を開く")+" · "+item.name;
                open.setAttribute("aria-expanded",String(panel==="detail" && detailSource()===source && chosen && pageId(chosen)===pageId(item)));
                const pic=image(item.image,item.name,source);
                const chips=el("div","badges");
                const representative=representativeVersion(item);
                for(const value of [typeNames[item.type]||item.type,representative?.base || item.base]) {
                    if(value) chips.append(el("span",null,value));
                }
                if(earlyAccessActive(representative)){
                    const access=earlyAccessBadge();
                    access.title=earlyAccessSchedule(representative.earlyAccessUntil) || access.textContent;
                    chips.prepend(access);
                }
                const text=el("div","card-text");text.append(el("strong",null,item.name));
                if(item.author) text.append(el("span","author",item.author));
                open.append(pic,chips,text);card.append(open);
                paintOwnership(card,item);
                const quick=button("↓",()=>openModel(item,quick,true),"quick");
                quick.setAttribute("aria-label",t("Download","ダウンロード")+" · "+item.name);
                quick.title=t("Download","ダウンロード");card.append(quick);addCardMarks(card,item);cards.append(card);
            }
            grid.replaceChildren(cards);
            if(openerCard){
                const target=trigger.classList.contains("fmb-quick") ? ".fmb-quick" : ".fmb-card-open";
                trigger=grid.querySelector('article[data-id="'+CSS.escape(openerCard.dataset.id)+'"] '+target) ||
                    grid.querySelector(".fmb-card-open") || own;
            }
            if(focused) Array.from(grid.querySelectorAll("article")).find(n=>n.dataset.id===focused)?.querySelector("button")?.focus({preventScroll:true});
            drawPaging(show.length);
            if (externalFallback) {
                notice.replaceChildren(document.createTextNode(window.fmgLocale.message(externalFallback.notice) || t("These filters are available on the source site.","この条件は取得元サイトで確認できます。")),
                    document.createTextNode(" "),link(externalFallback.nativeUrl,t("Open on source site","取得元サイトで開く")));
            } else if (!searching) {
                status(notice,show.length ? "" : (records.length ? t("No matching ownership status in the loaded results.","読み込み済みの検索結果に、この所持状態のモデルはありません。") : t("No matching models.","一致するモデルがありません。")));
            }
        }
        async function search(target = 1, reset = true) {
            const serial=++searchSerial;
            const requested = target*pageSize;
            if (reset) {
                page=1; records=[]; cursor=null; totalResults=null; externalFallback=null; grid.replaceChildren();
            } else if (!cursor || matchingRecords().length >= requested || target < page) {
                page=target; drawCards(); return;
            }
            searching=true;
            grid.setAttribute("aria-busy","true");
            status(notice,t("Searching…","検索中…"));
            drawPaging(matchingRecords().length);
            try {
                const unique=new Map(records.map(i=>[pageId(i),i]));
                const requestedCursors = new Set();
                // Ownership filtering is local. Bound each action when matches are sparse.
                const maxBatches = Math.max(2,Math.ceil(pageSize/24));
                let data, needMore;
                do {
                    requestedCursors.add(cursor);
                    const query=normalizeFilters({...filters,sort:sortValue()});
                    if(source==="civitai") {
                        delete query.mature;
                        query.site=civitaiSite;
                    }
                    data=await api("search",{source,filters:query,cursor},true);
                    if(serial!==searchSerial)return;
                    for(const item of data.items||[]) unique.set(pageId(item),item);
                    records=Array.from(unique.values());
                    cursor=data.next && !requestedCursors.has(data.next) ? data.next : null;
                    if(Number.isSafeInteger(data.total) && data.total>=0)totalResults=data.total;
                    needMore=cursor && data.items?.length && matchingRecords().length<requested &&
                        (library==="all" || requestedCursors.size<maxBatches);
                    if(reset && needMore && records.length && !grid.childElementCount)drawCards();
                } while(needMore);
                const found = matchingRecords().length;
                const hasPage = found>(target-1)*pageSize;
                if(hasPage || target===1)page=target;
                else if(reset)page=Math.max(1,Math.ceil(found/pageSize));
                externalFallback=data.nativeOnly ? data : null;
                searching=false;
                drawCards();
                if(data.notice && !externalFallback) status(notice,window.fmgLocale.message(data.notice));
                else if(!hasPage && cursor)status(notice,t("No matches in this batch. Select Next to keep searching.","この範囲に一致する候補がありません。「次へ」で検索を続けられます。"));
            } catch(err) {
                if(serial!==searchSerial)return;
                searching=false; drawCards(); status(notice,err.message+" ");
                notice.append(button(t("Retry","再試行"),()=>search(target,reset && !cursor),"text-button"));
            } finally {if(serial===searchSerial)grid.removeAttribute("aria-busy");}
        }
        function detailNote(message) {
            const n=side.querySelector(".fmb-detail-status");
            if(n)status(n,message);
        }
        function matchesSelectedFormat(file) {
            return filters.formats.includes(file.format) || (filters.formats.includes("Pt") && /\.pt$/i.test(file.name || ""));
        }
        function preferredVersion(model, suggested) {
            const versions=model.versions || [];
            if(source==="civitai"){
                let explicit="";
                try {
                    const url=new URL(filters.q);
                    if(/^civitai\.(?:com|red|green)$/i.test(url.hostname.replace(/^www\./,"")))
                        explicit=url.searchParams.get("modelVersionId") || url.pathname.match(/\/model-versions\/(\d+)/i)?.[1] || "";
                } catch { /* A text search is the normal case. */ }
                if(explicit)return versions.find(v=>String(v.id)===explicit) || null;
                const valid=versions.filter(v=>(!filters.bases?.length || filters.bases.includes(v.base)) &&
                    (!filters.formats?.length || v.files?.some(matchesSelectedFormat)));
                if(suggested || filters.bases?.length || filters.formats?.length)
                    return valid.find(v=>String(v.id)===String(suggested)) || valid[0] || null;
            }
            return versions.find(v=>v.detailLoaded) || versions.find(v=>!v.detailId) || versions[0] || null;
        }
        async function openModel(item, opener, quick=false, entry=null) {
            const previousTrigger=opener || trigger;
            openPanel("detail",previousTrigger);
            historyEntry=entry;previewIndex=previewPage=0;
            const provider=detailSource();
            chosen=item;const serial=++detailSerial;
            side.replaceChildren(header(item.name),el("p","muted",t("Loading details…","詳細を読み込み中…")));
            side.scrollTop=0;
            if(!entry && opener?.closest(".fmb-card"))keepCardVisible(opener);
            const headingBounds=side.firstElementChild.getBoundingClientRect();
            if(headingBounds.top<0 || headingBounds.bottom>window.innerHeight)side.scrollIntoView({block:"start",inline:"nearest"});
            side.querySelector("button")?.focus({preventScroll:true});
            try {
                const params={source:provider,id:item.id};
                if(entry && provider==="archive")params.id=String(item.id).split("/")[0]+"/"+entry.versionId;
                if(entry && ["civitai","hf"].includes(provider))params.version=entry.versionId;
                if(provider==="civitai" && item.site)params.site=item.site;
                if(!entry && provider==="civitai" && item.preferredVersion)params.version=item.preferredVersion;
                let data=await api("detail",params);
                if(serial!==detailSerial)return;
                let version=entry ? data.versions?.find(v=>String(v.id)===String(entry.versionId)) : preferredVersion(data,item.preferredVersion);
                if(entry && !version)throw new Error(t("The recorded version is unavailable.","履歴のバージョンを取得できません。"));
                if(!entry && provider==="civitai" && version && !version.detailLoaded) {
                    const id=String(version.id);
                    data=await api("detail",{...params,version:id});
                    if(serial!==detailSerial)return;
                    version=data.versions?.find(v=>String(v.id)===id) || null;
                }
                chosen=data;currentVersion=version;
                reflectDetailOwnership(data,provider);
                currentFile=entry?.fileId ? version.files?.find(f=>String(f.id)===String(entry.fileId)) || null : defaultFile();
                destination="";destinations=[];canChooseFolder=false;starting=false;
                if(entry?.originalEntry && entry.downloadedAt) {
                    if(entry.fileId && currentFile)entry.originalEntry.localState=currentFile.installed ? "installed" :
                        currentFile.installState==="unknown" ? "unknown" : "missing";
                    else if(!entry.fileId && version.installed)entry.originalEntry.localState="installed";
                }
                drawDetail();
                if(!version && chosen.versions?.length)detailNote(t("Choose a version to continue. No version matched the selection.","条件に合うバージョンがありません。使用するバージョンを選択してください。"));
                if(entry?.fileId && !currentFile)detailNote(t("The recorded file is no longer listed for this version.","記録されたファイルは、このバージョンの配布一覧にありません。"));
                const ready=await loadDestinations(serial);
                if(quick && ready && serial===detailSerial && !sourceNeedsFileChoice() && !currentFile?.installed && destination && (chosen.versions||[]).length===1 && (currentVersion?.files||[]).length===1)
                    await startDownload();
            } catch(err) {
                if(serial!==detailSerial)return;
                const problem=el("p","error",err.message);problem.setAttribute("role","alert");
                side.replaceChildren(header(item.name),problem,button(t("Retry","再試行"),()=>openModel(item,previousTrigger,quick,entry)),link(item.url,t("Open source page","配布ページを開く")));
            }
        }
        function sourceNeedsFileChoice() {return detailSource()==="hf" && (currentVersion?.files||[]).length>1;}
        function defaultFile() {
            const valid=currentVersion?.files||[];
            if(!historyEntry && detailSource()==="civitai" && filters.formats?.length){
                const matching=valid.filter(matchesSelectedFormat);
                return matching.find(f=>f.primary) || matching[0] || null;
            }
            return valid.find(f=>f.primary)||valid[0]||null;
        }
        function destinationType(file) {
            return file?.type === "VAE" ? file.type : (chosen?.type || "");
        }
        async function loadDestinations(serial) {
            const kind=destinationType(currentFile);
            if (!currentFile || currentFile.installed) {
                destSerial++;
                pendingDestination=null;
                return false;
            }
            if(pendingDestination?.serial===serial && pendingDestination.kind===kind)return false;
            const request=++destSerial;
            const pending={serial,kind};
            pendingDestination=pending;
            try {
                const data=await api("destinations",{type:kind});
                if(serial!==detailSerial || request!==destSerial)return false;
                destinations=data.items||[];canChooseFolder=!!data.canChooseFolder;destination=destinations.find(d=>d.id===data.preferred)?.id || (destinations.length===1?destinations[0].id:"");
                if(!destinations.length)detailNote(t("No Forge destination is available for this file type.","このファイル形式に対応するForgeの保存先がありません。"));
                updateFileActions();return true;
            } catch(err) {
                if(serial===detailSerial && request===destSerial)detailNote(err.message);
                return false;
            } finally {
                if(pendingDestination===pending)pendingDestination=null;
            }
        }
        async function setVersion(id) {
            const v=chosen.versions.find(v=>String(v.id)===id);
            if(!v)return;
            const serial=++detailSerial;
            let next=v;
            const provider=detailSource();
            if(v.detailId || (provider==="civitai" && !v.detailLoaded)) {
                detailNote(t("Loading version…","バージョンを読み込み中…"));
                starting=true;updateFileActions();
                try {
                    const params=provider==="archive"?{source:provider,id:v.detailId}:{source:provider,id:chosen.id,version:id};
                    if(provider==="civitai" && chosen.site)params.site=chosen.site;
                    const model=await api("detail",params);
                    if(serial!==detailSerial)return;
                    next=model.versions?.find(ver=>String(ver.id)===id) || model.versions?.find(ver=>ver.detailLoaded) || model.versions?.[0];
                    if(!next)throw new Error(t("Version information unavailable.","バージョン情報を取得できません。"));
                    chosen=model;
                    reflectDetailOwnership(model,provider);
                } catch(err) {
                    if(serial===detailSerial){starting=false;drawDetail();detailNote(err.message);}
                    return;
                }
            }
            if(serial!==detailSerial)return;
            previewIndex=previewPage=0;
            starting=false;currentVersion=next; currentFile=defaultFile();destination="";destinations=[];canChooseFolder=false;
            drawDetail();loadDestinations(detailSerial);
        }
        function chooseFile(id) {
            const previous=currentFile; currentFile=(currentVersion?.files || []).find(f=>String(f.id)===id) || null;
            if(destinationType(previous)!==destinationType(currentFile)){
                destination="";destinations=[];canChooseFolder=false;
                loadDestinations(detailSerial);
            } else if(previous?.installed && !currentFile?.installed && !destinations.length) {
                loadDestinations(detailSerial);
            }
            drawFileSelection();drawFileIdentifiers();updateFileActions();drawTransfer();
        }
        function fileText(f) {
            const name=detailSource()==="hf" && String(f.id).includes("/") ? f.id : f.name;
            return [name,[f.format,f.precision,bytes(f.size)].filter(Boolean).join(" · "), f.installed?t("Downloaded","ダウンロード済み"):""].filter(Boolean).join(" — ");
        }
        function drawFileSelection() {
            const slot=side.querySelector(".fmb-file-pick");if(!slot)return;slot.replaceChildren();
            const files=currentVersion?.files||[];
            if(!files.length){slot.append(el("p","muted",t("No files available for download.","ダウンロードできるファイルがありません。")));return;}
            if(detailSource()==="hf") {
                const list=el("div","hf-files");list.setAttribute("role","group");list.setAttribute("aria-label",t("File to download","ダウンロードするファイル"));
                list.append(el("strong",null,t("File to download","ダウンロードするファイル")));
                const other=el("details","remaining-files"),summary=el("summary",null,t("Other files","その他のファイル")+" ("+(files.length-1)+")");
                other.append(summary);
                for(const [index,f] of files.entries()) {
                    const label=el("label","file-choice"), input=el("input");input.type="radio";input.name="fmb-file-"+node.dataset.fmbInstance;
                    input.checked=f===currentFile;input.onchange=()=>chooseFile(String(f.id));
                    label.append(input,document.createTextNode(fileText(f)));
                    if(index===0)list.append(label);else{other.append(label);if(input.checked)other.open=true;}
                }
                if(files.length>1)list.append(other);
                slot.append(list);return;
            }
            const label=el("label","line",t("File","ファイル"));
            const choices=files.map(f=>[String(f.id),fileText(f)]);
            if(!currentFile)choices.unshift(["",t("Choose a file","ファイルを選択")]);
            label.append(select(choices,String(currentFile?.id??""),t("File","ファイル"),chooseFile));
            slot.append(label);
        }
        function externalSourceURL() {
            if (detailSource()==="civitai" && chosen?.url && currentVersion?.id) {
                const url=new URL(chosen.url);
                url.searchParams.set("modelVersionId",currentVersion.id);
                return url.href;
            }
            return currentVersion?.url || chosen.url || "";
        }
        function addFact(rows,label,value) {
            if(value==null || value==="")return;
            const row=el("div","fact");
            row.append(el("span","muted",label),typeof value==="object"?value:el("span",null,String(value)));
            rows.append(row);
        }
        function drawFileIdentifiers() {
            const rows=side.querySelector(".fmb-file-identifiers");
            if (!rows) return;
            rows.replaceChildren();
            function addIdentifier(label,value,text) {
                const control=copyButton("",label,value);
                control.append(el("span","muted",label),el("span",null,text));
                control.title+=" · "+value;
                rows.append(control);
            }
            for (const [label,hash] of [["AutoV2",currentFile?.autoV2],["SHA-256",currentFile?.sha256]]) {
                if (hash) addIdentifier(label,hash,hash.length>14?hash.slice(0,12)+"…":hash);
            }
            if(currentVersion?.air) {
                const air = currentVersion.air;
                const label = air.match(/civitai:\d+@\d+$/)?.[0] || air;
                addIdentifier("AIR",air,label.length>28?label.slice(0,26)+"…":label);
            }
            rows.parentElement.hidden=!rows.childElementCount;
        }
        function openOriginal(samples,index,name,onClose) {
            const dialog=el("dialog","original-dialog");
            dialog.setAttribute("aria-label",t("Image preview","画像の拡大表示"));
            const top=el("div","original-bar"), dimensions=region("original-dimensions");
            const actions=el("div","header-controls");
            const view=el("div","original-view"), message=region("original-status"), position=region("original-position");
            const multiple=samples.length>1;
            let img;
            function show(indexToShow){
                index=(indexToShow+samples.length)%samples.length;
                if(img){img.onload=img.onerror=null;img.removeAttribute("src");img.remove();}
                img=el("img");img.alt=name;img.hidden=true;
                img.onload=()=>{
                    img.hidden=false;message.hidden=true;
                    dimensions.textContent=img.naturalWidth+" × "+img.naturalHeight;
                };
                img.onerror=()=>{message.textContent=t("Could not load this image.","この画像を取得できませんでした。");};
                dimensions.textContent="";
                position.textContent=(index+1)+" / "+samples.length;
                message.textContent=t("Loading image…","画像を読み込み中…");message.hidden=false;
                view.prepend(img);
                img.src=prefix+"original-preview?"+new URLSearchParams({url:samples[index].url,rev:thumbnailRevision});
            }
            const close=closeButton(()=>dialog.close(),t("Close image","画像を閉じる"));
            if(multiple){
                actions.append(position);
                for(const [step,glyph,label] of [[-1,"‹",t("Previous image","前の画像")],[1,"›",t("Next image","次の画像")]]){
                    const arrow=button(glyph,()=>show(index+step),"image-arrow");
                    arrow.dataset.step=String(step);arrow.title=label;arrow.setAttribute("aria-label",label);view.append(arrow);
                }
            }
            actions.append(close);
            top.append(el("strong",null,name),dimensions,actions);
            view.append(message);
            dialog.append(top,view);
            dialog.addEventListener("keydown",event=>{
                if(event.key==="Escape")event.stopPropagation();
                if(multiple && (event.key==="ArrowLeft" || event.key==="ArrowRight")){
                    event.preventDefault();event.stopPropagation();show(index+(event.key==="ArrowLeft"?-1:1));
                }
            });
            dialog.addEventListener("click",event=>{if(event.target===view || event.target===dialog)dialog.close();});
            dialog.addEventListener("close",()=>{
                img.onload=img.onerror=null;img.removeAttribute("src");dialog.remove();onClose(index);
            },{once:true});
            node.append(dialog);
            dialog.showModal();close.focus();
            show(index);
        }
        function drawDetail() {
            if(!chosen || panel!=="detail")return;
            const generationOpen=side.querySelector(".fmb-recipe-heading")?.parentElement.open ?? false;
            const factsOpen=side.querySelector(".fmb-facts")?.parentElement.open ?? false;
            side.replaceChildren(header(chosen.name));
            const provider=detailSource();
            const content=el("div","detail-content");
            const samples=currentVersion?.previews || [];
            let revealGallerySelection;
            const overview=el("div","detail-overview"), preview=el("div","main-preview");
            const generation=el("div","generation-slot");
            const generationGroup=el("details","detail-group");
            const generationHeading=el("summary","recipe-heading",t("Generation data","生成データ"));
            generationGroup.open=generationOpen;
            generationGroup.append(generationHeading,generation);
            function renderPreview(){
                const sample=samples[previewIndex];
                const url=sample?.url || (currentVersion ? currentVersion.image : chosen.image);
                preview.hidden=!url;
                preview.replaceChildren();
                if(url){
                    const zoom=button("",()=>openOriginal(samples.length?samples:[{url}],previewIndex,chosen.name,index=>{
                        if(!preview.isConnected)return;
                        if(index!==previewIndex){
                            previewIndex=index;renderPreview();revealGallerySelection?.();
                        }
                        preview.querySelector("button")?.focus({preventScroll:true});
                    }),"preview-zoom");
                    zoom.title=t("Enlarge image","画像を拡大");
                    zoom.setAttribute("aria-label",zoom.title);
                    zoom.append(image(url,chosen.name,provider),el("span","zoom-label",t("Enlarge","拡大")));
                    preview.append(zoom);
                }
                generation.replaceChildren();
                addExample(generation,generationHeading,sample ? sample.example : currentVersion?.example);
                generationGroup.hidden=!url && !currentVersion?.example;
            }
            overview.append(preview);content.append(overview);
            const info=el("div","details");
            const meta=el("div","byline");
            if(chosen.author)meta.append(el("span",null,chosen.author));
            if(meta.childElementCount)overview.append(meta);
            side.querySelector(".fmb-header-controls").prepend(sourceLink(externalSourceURL(),sources[provider]));
            const known=badge(currentVersion?.installState ? currentVersion : chosen);if(known)overview.append(known);
            const facts=el("div","facts");
            for(const [label,value] of [[t("Type","モデルタイプ"),typeNames[chosen.type] || chosen.type],[t("Base model","ベースモデル"),currentVersion?.base],[t("License","ライセンス"),chosen.license]]) {
                addFact(facts,label,value);
            }
            if(provider==="civitai" && currentVersion?.publishedAt) {
                const published=new Date(currentVersion.publishedAt);
                if(Number.isFinite(published.getTime()))addFact(facts,t("Published","公開日"),published.toLocaleDateString(language()?"ja-JP":"en-US",{dateStyle:"medium"}));
            }
            const counts=new Intl.NumberFormat(language()?"ja-JP":"en-US");
            for(const [key,versionLabel,modelLabel] of [
                ["downloads",t("Downloads","ダウンロード数"),t("Downloads (model)","モデル全体のダウンロード数")],
                ["likes",t("Recommendations","おすすめ数"),t("Likes (model)","モデル全体のいいね数")]
            ]){
                if(Number.isFinite(currentVersion?.[key]))addFact(facts,versionLabel,counts.format(currentVersion[key]));
                else if(Number.isFinite(chosen[key]))addFact(facts,modelLabel,counts.format(chosen[key]));
            }
            if(provider==="civitai" && currentVersion) {
                const reviews=currentVersion.reviews, rating=currentVersion.rating;
                const review=Number.isFinite(reviews)?[
                    reviews>0 && Number.isFinite(rating) ? counts.format(rating)+"/5" : "",
                    counts.format(reviews)+t(" reviews"," 件")
                ].filter(Boolean).join(" · "):link(externalSourceURL(),t("View on Civitai","Civitaiで見る"));
                addFact(facts,t("Reviews","レビュー"),review);
                if(Number.isFinite(currentVersion.strength))addFact(facts,t("Recommended strength","推奨強度"),currentVersion.strength);
            }
            if(historyEntry?.downloadedAt && String(currentVersion?.id)===String(historyEntry.versionId))
                addFact(facts,t("Downloaded","取得日時"),downloadDate(historyEntry.downloadedAt));
            if(facts.childElementCount){
                const group=el("details","detail-group");
                group.open=factsOpen;group.append(el("summary",null,t("Model information","モデル情報")),facts);overview.append(group);
            }
            const notes = document.createDocumentFragment();
            const descriptions = [[t("Model description","モデル説明"),chosen.description,false],
                [t("Version notes","バージョン説明"),currentVersion?.description,true]];
            const shown = new Set();
            for(const [label,value,expanded] of descriptions) {
                if(!value || shown.has(value)) continue;
                shown.add(value);
                const more = el("details","notes");
                more.open=expanded;
                more.append(el("summary",null,label),el("div","description",value)); notes.append(more);
            }
            addTriggers(info,currentVersion?.triggers || []);
            const filesGroup=el("details","detail-group"), filesBody=el("div","file-section");
            filesGroup.open=true;filesGroup.append(el("summary",null,t("Files and download","ファイルとダウンロード")),filesBody);
            const versions=chosen.versions || [];
            if(versions.length){
                const text=provider==="hf"?t("Revision","リビジョン"):t("Version","バージョン");
                const names=versions.map(v=>[String(v.id),v.name || String(v.id)]);
                if(!currentVersion)names.unshift(["",t("Choose a version","バージョンを選択")]);
                const label=el("label","line",text);label.append(select(names,String(currentVersion?.id??""),text,setVersion));filesBody.append(label);
            }
            if(earlyAccessActive(currentVersion))filesBody.append(earlyAccessStatus(currentVersion.earlyAccessUntil));
            const filePick=el("div","file-pick"), fileActions=el("div","download-actions"), note=region("detail-status");
            filesBody.append(filePick,fileActions,el("div","transfer"),note);
            const identifiers=el("details","detail-group");
            identifiers.append(el("summary",null,t("Identifiers","識別子")),el("div","file-identifiers"));
            overview.append(identifiers);
            info.append(filesGroup,notes,generationGroup);content.append(info);side.append(content);
            renderPreview();
            if(samples.length>1)revealGallerySelection=drawGallery(samples,renderPreview);
            drawFileSelection();drawFileIdentifiers();updateFileActions();drawTransfer();
        }
        function drawGallery(samples,selectPreview) {
            const gallery=el("details","preview-gallery");
            gallery.open=true;
            const title=t("Example images","作例画像"), body=el("div");
            gallery.append(el("summary",null,title+" ("+samples.length+")"),body);
            const pageSize=6, pages=Math.ceil(samples.length/pageSize);
            const controls=el("div","history-nav"), strip=el("div","preview-strip"), rail=el("div","preview-rail");
            const pageLabel=el("span");
            let renderedPage=-1;
            function choose(index){
                if(index!==previewIndex){previewIndex=index;selectPreview();}
                previewPage=Math.floor(index/pageSize);render();
            }
            function step(delta){
                if(Math.floor(previewIndex/pageSize)===previewPage){
                    choose((previewIndex+delta+samples.length)%samples.length);
                }else{
                    choose(delta>0?previewPage*pageSize:Math.min(samples.length,(previewPage+1)*pageSize)-1);
                }
            }
            function pageStep(delta){
                previewPage+=delta;render();
                if(previous.disabled)next.focus({preventScroll:true});
                else if(next.disabled)previous.focus({preventScroll:true});
            }
            const previous=button(t("‹ Previous","‹ 前へ"),()=>pageStep(-1));
            const next=button(t("Next ›","次へ ›"),()=>pageStep(1));
            controls.append(previous,pageLabel,next);controls.hidden=pages<=1;
            const back=button("‹",()=>step(-1),"strip-arrow"), forward=button("›",()=>step(1),"strip-arrow");
            back.title=t("Previous image","前の画像");forward.title=t("Next image","次の画像");
            for(const arrow of [back,forward])arrow.setAttribute("aria-label",arrow.title);
            rail.append(back,strip,forward);body.append(controls,rail);
            function render(){
                previous.disabled=previewPage===0;next.disabled=previewPage>=pages-1;
                if(renderedPage!==previewPage){
                    const cards=document.createDocumentFragment();
                    for(const [offset,sample] of samples.slice(previewPage*pageSize,(previewPage+1)*pageSize).entries()){
                        const index=previewPage*pageSize+offset, name=title+" "+(index+1);
                        const card=selectedButton("",previewIndex===index,()=>choose(index));
                        card.title=name;card.setAttribute("aria-label",name);
                        card.append(image(sample.url,"",detailSource()));cards.append(card);
                    }
                    strip.replaceChildren(cards);renderedPage=previewPage;
                    pageLabel.textContent=(previewPage+1)+" / "+pages;
                }
                Array.from(strip.children).forEach((card,i)=>card.setAttribute("aria-pressed",String(previewPage*pageSize+i===previewIndex)));
            }
            side.append(gallery);render();
            return ()=>{previewPage=Math.floor(previewIndex/pageSize);render();};
        }
        function activeJobForFile() {
            return jobs.find(j=>matchesDetailJob(j) && ["queued","downloading","saving_assets"].includes(j.status));
        }
        function sameModelId(provider,a,b) {
            return provider==="archive" ? String(a).split("/")[0]===String(b).split("/")[0] : String(a)===String(b);
        }
        function matchesJobModel(job,item,provider) {
            return !!item && job.source===provider && sameModelId(provider,job.modelId,item.id);
        }
        function matchesDetailJob(job) {
            return matchesJobModel(job,chosen,detailSource()) && String(job.versionId)===String(currentVersion?.id) &&
                String(job.fileId)===String(currentFile?.id);
        }
        function showAssetWarnings(node,job) {
            const messages={
                metadata:t("Model info could not be added.","モデル情報を追加できませんでした。"),
                image:t("The cover could not be saved.","表紙画像を保存できませんでした。"),
                no_image:t("This version has no cover image.","このバージョンには表紙画像がありません。"),
                examples:t("Some example images could not be saved.","一部の作例画像を保存できませんでした。"),
                incomplete:t("Model info or images could not be saved.","モデル情報または画像を保存できませんでした。")
            };
            for(const key of job.assetWarnings || []) if(messages[key]) node.append(el("span","muted",messages[key]));
        }
        function drawTransfer() {
            const slot=side.querySelector(".fmb-transfer");
            if(!slot)return;
            slot.replaceChildren();
            const job=jobs.find(matchesDetailJob);
            if(!job)return;
            const active=["queued","downloading","saving_assets"].includes(job.status);
            const bar=el("progress"), received=Math.max(0,job.received||0),total=job.total||0;
            bar.setAttribute("aria-label",t("Download progress","ダウンロードの進捗"));
            let label=t(...(jobLabels[job.status]||[job.status,job.status]));
            if(total>0 && (job.status==="downloading"||job.status==="completed")){
                bar.max=total;bar.value=Math.min(total,received);
                label+=" · "+Math.floor(100*bar.value/total)+"%";
            }
            if(active || job.status==="completed")slot.append(bar);
            slot.append(el("span",null,[label,jobProgress(job)].filter(Boolean).join(" · ")));
            showAssetWarnings(slot,job);
            showJobError(slot,job);
        }
        function showJobError(node,job) {
            if(job.errorReason==="earlyAccess"){
                node.append(earlyAccessStatus(job.earlyAccessUntil));
                return;
            }
            if(job.error)node.append(el("span","error",window.fmgLocale.message(job.error)));
            appendCredentialAction(node,job.errorProvider ?? job.source,job.errorStatus);
        }
        function folderPicker(actions) {
            const box=el("details","folder-picker"), summary=el("summary",null,t("Other folder / New folder","別のフォルダー・新規フォルダー"));
            const path=el("input"), name=el("input"), list=el("div","folder-list"), drives=el("div","folder-drives"), message=region("folder-status");
            path.type=name.type="text";
            path.placeholder=t("Absolute folder path","フォルダーの絶対パス");path.setAttribute("aria-label",path.placeholder);
            name.placeholder=t("New folder name","新規フォルダー名");name.setAttribute("aria-label",name.placeholder);
            path.value=(destinations.find(d=>d.id===destination)||destinations[0])?.label||"";
            const kind=destinationType(currentFile);
            let request=0,saving=false;
            async function browse(value) {
                if(!value)return;
                const ticket=++request;path.value=value;
                list.replaceChildren();message.textContent=t("Loading…","読み込み中…");
                try {
                    const data=await api("folders/list",{path:value},true);
                    if(ticket!==request || !box.isConnected || path.value!==value)return;
                    path.value=data.path;message.textContent="";drives.replaceChildren();
                    if(data.parent && data.parent!==data.path)drives.append(button(t("↑ Parent","↑ 上へ"),()=>browse(data.parent)));
                    if(data.drives.length)drives.append(select([["",t("Drives","ドライブ")],...data.drives.map(d=>[d,d])],"",t("Drives","ドライブ"),d=>{if(d)browse(d);}));
                    for(const child of data.children)list.append(button(child,()=>browse(data.path.replace(/[\\/]$/,"")+"/"+child)));
                } catch(err){if(ticket===request)message.textContent=err.message;}
            }
            async function choose(create) {
                if(saving || !path.value.trim() || (create && !name.value.trim()))return;
                saving=true;
                try {
                    const data=await api("folders/select",{kind,path:path.value.trim(),child:create?name.value.trim():""},true);
                    if(!box.isConnected)return;
                    destinations=data.items;destination=data.preferred;
                    box.open=false;updateFileActions();
                } catch(err){message.textContent=err.message;} finally{saving=false;}
            }
            const open=button(t("Browse","参照"),()=>browse(path.value.trim()));
            const selectHere=button(t("Use this folder","ここに保存"),()=>choose(false));
            const create=button(t("Create and select","作成して選択"),()=>choose(true));
            const row=el("div","folder-row"),newRow=el("div","folder-row");
            row.classList.add("fmb-folder-path");row.append(path,open,selectHere);newRow.append(name,create);
            box.append(summary,row,drives,list,newRow,message);actions.append(box);
            box.ontoggle=()=>{if(box.open)browse(path.value);};
        }
        function updateFileActions() {
            const actions=side.querySelector(".fmb-download-actions");if(!actions)return;actions.replaceChildren();
            if(!currentFile)return;
            if(currentFile.installed){
                const n=el("p","local-path",t("Downloaded","ダウンロード済み")+(currentFile.localPath?" · "+currentFile.localPath:""));actions.append(n);return;
            }
            const label=el("label","line",t("Destination","保存先"));
            const items=[["",t("Choose destination","保存先を選択")],...destinations.map(d=>[d.id,d.label])];
            const control=select(items,destination,t("Destination","保存先"),v=>{destination=v;updateFileActions();});
            control.title=destinations.find(item=>item.id===destination)?.label || t("Choose the download folder","ダウンロード先のフォルダーを選びます");
            label.append(control);actions.append(label);
            if(canChooseFolder)folderPicker(actions);
            actions.append(button("",startDownload,"primary"));
            updateDownloadButton();
        }
        function updateDownloadButton() {
            const dl=side.querySelector(".fmb-download-actions > .fmb-primary");
            if(!dl || !currentFile)return;
            const job=activeJobForFile();
            const label=currentFile.installed ? t("Downloaded","ダウンロード済み") :
                job ? t(...jobLabels[job.status]) : [t("Download","ダウンロード"),bytes(currentFile.size)].filter(Boolean).join("  ");
            dl.textContent=label;
            dl.title=currentFile.installed ? label : destination ?
                t("Download the selected file to this folder","選択したファイルをこのフォルダーに保存します") :
                t("Choose a destination to download","ダウンロードするには保存先を選びます");
            dl.disabled=currentFile.installed || !destination || starting || !!job;
        }
        async function startDownload() {
            if(starting || !currentFile || currentFile.installed || !destination)return;
            const serial=detailSerial;
            const provider=detailSource();
            const payload={source:provider,modelId:chosen.id,versionId:currentVersion.id,fileId:currentFile.id,destination};
            if(provider==="civitai" && chosen.site)payload.site=chosen.site;
            starting=true;updateDownloadButton();
            try {
                const job=await api("download",payload,true);
                jobs=[job,...jobs.filter(j=>j.id!==job.id)];
                if(serial===detailSerial){detailNote("");drawTransfer();}
                poll();
            } catch(err){
                if(serial===detailSerial){
                    detailNote(err.message);
                    appendCredentialAction(side.querySelector(".fmb-detail-status"),provider,err.status);
                }
            }
            finally{if(serial===detailSerial){starting=false;updateDownloadButton();}}
        }

        function jobProgress(job) {
            const received=bytes(job.received),total=bytes(job.total);
            return total ? (received || "0 B")+" / "+total : received;
        }
        function downloadDate(value) {
            const date=new Date(value);
            if(!value || !Number.isFinite(date.getTime()))return "";
            return date.toLocaleString(language()?"ja-JP":"en-US",{dateStyle:"medium",timeStyle:"short"});
        }
        function openHistory(returnId="") {
            openPanel("jobs",queueButton);
            if(!options.accountHistory)historyMode="local";
            drawJobs();
            side.scrollTop=returnId ? historyScroll : 0;
            if(returnId)Array.from(side.querySelectorAll("[data-action]")).find(element=>element.dataset.action===returnId)?.focus({preventScroll:true});
            if(historyMode==="account" && (!accountPage || !returnId))loadAccount(accountPage?.offset || 0);
            poll();
        }
        async function loadAccount(offset,refresh=false) {
            if(accountLoading)return;
            accountLoading=true;accountError=null;
            if(panel==="jobs" && historyMode==="account")drawJobs();
            try{
                const data=await api("account-downloads",{offset,refresh});
                if(offset>=data.total && offset>0){
                    accountLoading=false;
                    await loadAccount(0);
                    return;
                }
                accountPage={...data,offset};
            }catch(error){accountError=error;}
            finally{
                accountLoading=false;
                if(panel==="jobs" && historyMode==="account")drawJobs();
            }
        }
        function historyId(entry) {
            return historyMode==="account" ? "account:"+[entry.modelId,entry.versionId,entry.fileId].join("/") : "local:"+entry.id;
        }
        function openHistoryEntry(entry,actionId) {
            if(panel==="jobs") historyScroll=side.scrollTop;
            const id=entry.modelId;
            const domain=entry.site==="com" ? "civitai.com" : "civitai.red";
            const url=entry.source==="civitai" ? "https://"+domain+"/models/"+encodeURIComponent(id)+"?modelVersionId="+encodeURIComponent(entry.versionId) : "";
            openModel({id,name:entry.name || entry.filename,url,site:entry.site},queueButton,false,{...entry,id:actionId,originalEntry:entry});
        }
        function historyTitle(entry,actionId) {
            const label=entry.name || entry.filename || String(entry.modelId || entry.id);
            const name=button(label,()=>openHistoryEntry(entry,actionId),"history-title");
            name.title=t("Open the recorded version","記録されたバージョンの詳細を開く");
            name.dataset.action=actionId;
            return name;
        }
        function drawAccount(body) {
            const pageData=accountPage;
            const controls=el("div","history-nav");
            const offset=pageData?.offset || 0, size=pageData?.pageSize || 20;
            const counter=el("span",null,pageData?.total ? (Math.floor(offset/size)+1)+" / "+Math.ceil(pageData.total/size) : "");
            const previous=button(t("‹ Previous","‹ 前へ"),()=>loadAccount(offset-size));
            const next=button(t("Next ›","次へ ›"),()=>loadAccount(offset+size));
            const reload=button("↻",()=>loadAccount(offset,true));
            reload.title=t("Refresh account history","アカウント履歴を更新");
            reload.setAttribute("aria-label",reload.title);
            previous.disabled=accountLoading || offset<=0;
            next.disabled=accountLoading || !pageData || offset+size>=pageData.total;
            reload.disabled=accountLoading;
            controls.append(previous,counter,next,reload);
            body.append(controls);
            if(accountLoading){body.append(el("p","muted",t("Loading account history…","アカウント履歴を取得中…")));return;}
            if(accountError){
                body.append(el("p","error",accountError.message));
                appendCredentialAction(body,"civitai",accountError.status);
                return;
            }
            if(!pageData?.items?.length){body.append(el("p","muted",t("No account downloads.","アカウントにダウンロード履歴がありません。")));return;}
            const states={
                installed:[t("Saved on this PC","このPCに保存済み"),"installed"],
                missing:[t("File not found in model folders","保存先に該当ファイルなし"),"missing"],
                unknown:[t("Local file unverified","このPCのファイルは未照合"),"unknown"]
            };
            for(const entry of pageData.items){
                const row=el("article","job"), meta=el("div","history-meta");
                const actionId=historyId(entry);
                row.append(historyTitle(entry,actionId));
                meta.append(el("span","muted",[entry.versionName,entry.base].filter(Boolean).join(" · ")));
                const label=states[entry.localState] || states.unknown;
                const state=el("span","owned",label[0]);state.dataset.state=label[1];
                meta.append(state);row.append(meta);
                if(entry.filename)row.append(el("span","muted",entry.filename));
                const date=downloadDate(entry.downloadedAt);
                if(date){const time=el("time","muted",date);time.dateTime=entry.downloadedAt;row.append(time);}
                body.append(row);
            }
        }
        async function jobAction(job, action) {
            try {
                if(action==="cancel") await api("cancel",{id:job.id},true);
                else await api("download",{source:job.source,modelId:job.modelId,versionId:job.versionId,fileId:job.fileId,destination:job.destination,site:job.site},true);
                await poll();
            } catch(err) {
                const note=side.querySelector(".fmb-job-note");if(note)status(note,err.message);
            }
        }
        function drawJobs() {
            if(panel!=="jobs")return;
            const restore=side.contains(document.activeElement)?document.activeElement?.dataset.action:null;
            side.replaceChildren(header(t("Downloads","ダウンロード履歴")));
            if(options.accountHistory) {
                const views=el("div","history-views");
                for(const [key,label] of [["account",t("Civitai account","Civitaiアカウント")],["local",t("This PC","このPC")]]){
                    views.append(selectedButton(label,historyMode===key,()=>{
                        historyMode=key;side.scrollTop=0;drawJobs();
                        if(key==="account")loadAccount(accountPage?.offset || 0);
                        else poll();
                    }));
                }
                side.append(views);
            }
            const body=el("div","job-list");side.append(body);
            if(historyMode==="account"){drawAccount(body);return;}
            if(!jobs.length)body.append(el("p","muted",t("No downloads yet.","ダウンロード履歴はありません。")));
            for(const job of jobs){
                const row=el("article","job"), line=el("div","job-line");
                const name=historyTitle(job,historyId(job));
                row.append(name);
                if(job.filename && job.filename!==job.name && name.textContent!==job.filename)row.append(el("span","muted",job.filename));
                const state=jobLabels[job.status]||[job.status,job.status];
                line.append(el("span",null,t(...state)),el("span","muted",jobProgress(job)));row.append(line);
                if(job.status==="downloading"){
                    const bar=el("progress");bar.setAttribute("aria-label",t("Download progress","ダウンロードの進行状況"));
                    if(job.total>0){bar.max=job.total;bar.value=job.received || 0;}row.append(bar);
                }
                showAssetWarnings(row,job);
                showJobError(row,job);
                const active=["queued","downloading","saving_assets"].includes(job.status);
                if((active && job.status!=="saving_assets") || ["failed","cancelled"].includes(job.status)){
                    const action=active?"cancel":"retry";
                    const cmd=button(active?t("Cancel","キャンセル"):t("Retry","再試行"),async()=>{cmd.disabled=true;await jobAction(job,action);cmd.disabled=false;});
                    cmd.dataset.action=action+"-"+job.id;row.append(cmd);
                }
                body.append(row);
            }
            side.append(region("job-note"));if(restore)Array.from(side.querySelectorAll("[data-action]")).find(b=>b.dataset.action===restore)?.focus({preventScroll:true});
        }
        function jobPath(job) {
            return job.destination && job.filename
                ? job.destination.replace(/[\\/]+$/,"")+(job.destination.includes("\\")?"\\":"/")+job.filename
                : "";
        }
        function applyCompleted(job) {
            function apply(item,provider) {
                if(!matchesJobModel(job,item,provider))return false;
                const ver=item.versions?.find(v=>String(v.id)===String(job.versionId));
                const file=ver?.files?.find(f=>String(f.id)===String(job.fileId));
                item.installed=true;
                if(ver){ver.installed=true;ver.installState="installed";}
                if(ver===representativeVersion(item) || !modelState(item) || item.installState==="unknown")item.installState="installed";
                if(file){file.installed=true;file.installState="installed";file.localPath ||= jobPath(job);}
                return true;
            }
            let dirty=false;for(const item of records)dirty=apply(item,source)||dirty;
            apply(chosen,detailSource());if(dirty)drawCards();
        }
        async function poll() {
            clearTimeout(pollTimer);
            if(!node.isConnected)return;
            if(jobPolling){
                pollRequested=true;
                return;
            }
            jobPolling=true;
            pollRequested=false;
            try {
                const data=await api("jobs",{includeSaved:panel==="jobs" && historyMode==="local"});
                // A newer request can follow a download accepted after this snapshot was taken.
                if(pollRequested || !node.isConnected)return;
                const previous=new Map(jobs.map(j=>[j.id,j.status]));
                const next=data.items||[];
                const changed=JSON.stringify(next)!==JSON.stringify(jobs);
                for(const job of next)if(job.status==="completed" && previous.has(job.id) && previous.get(job.id)!=="completed")applyCompleted(job);
                jobs=next;
                if(panel==="detail")drawTransfer();
                const running=jobs.filter(j=>["queued","downloading","saving_assets"].includes(j.status)).length;
                queueButton.textContent=t("Downloads","ダウンロード履歴")+(running?" ("+running+")":"");
                if(panel==="jobs" && historyMode==="local" && changed)drawJobs();
                else if(panel==="detail"){
                    if(side.querySelector(".fmb-folder-picker[open]") || side.contains(document.activeElement?.closest("select")))updateDownloadButton();
                    else updateFileActions();
                }
            } catch(err) {
                if(!pollRequested){
                    const note=side.querySelector(".fmb-job-note");if(note)status(note,err.message);
                }
            } finally {
                jobPolling=false;
                const active=jobs.some(j=>["queued","downloading","saving_assets"].includes(j.status));
                if(node.isConnected){
                    if(pollRequested)poll();
                    else if(active || (panel==="jobs" && historyMode==="local"))pollTimer=setTimeout(poll,active?1800:15000);
                }
            }
        }
        function restoreSharedPreferences(values) {
            sharedPreferences = values != null;
            if (!sharedPreferences) return;
            const missing = {};
            for (const key of Object.keys(sources)) {
                if (Object.hasOwn(pendingPreferences,key)) continue;
                if (Object.hasOwn(values,key)) {
                    const state = validPreferences(values[key]);
                    sessionPreferences.set(key,state);
                    save(preferencesKey(key),JSON.stringify(state));
                } else if (getSaved(preferencesKey(key))) missing[key] = savedPreferences(key);
            }
            if (Object.hasOwn(sources,values.source) && !pendingPreferences.source) {
                source = values.source;
                sourceControl.value = providerChoice();
                save(sourceKey,source);
            } else if (!values.source && getSaved(sourceKey)) missing.source = source;
            ({filters,library} = clone(sessionPreferences.get(source) || savedPreferences(source)));
            searchInput.value = filters.q || "";
            if (validCount(values.pageSize) && !pendingPreferences.pageSize) {
                pageSize = values.pageSize;
                countInput.value = String(pageSize);
                save("fmg.browser.pageSize",countInput.value);
            } else if (!values.pageSize && validCount(Number(getSaved("fmg.browser.pageSize")))) missing.pageSize = pageSize;
            if (values.cardSize && !pendingPreferences.cardSize) {
                size.value = String(values.cardSize);
                setSize();
                save("fmg.browser.cardSize",size.value);
            } else if (!values.cardSize && getSaved("fmg.browser.cardSize")) missing.cardSize = Number(size.value);
            const updates = {...missing,...pendingPreferences};
            if (Object.keys(updates).length) saveShared(updates);
        }
        async function initialize() {
            try {
                options=await api("options");if(!node.isConnected)return;
                thumbnailRevision=options.thumbnailRevision || "";
                restoreSharedPreferences(options.preferences);
                restoreMarks(options.marks);
                syncControls();search();poll();
            } catch(err) {
                status(notice,err.message+" ");notice.append(button(t("Retry","再試行"),()=>{status(notice,"");initialize();}));
            }
        }
        initialize();
    }
    function setup() {
        const surface=typeof gradioApp==="function"?gradioApp():document;
        const tab = tabButton(surface, "fmg_model_browser");
        if (tab) tab.textContent = t("Model Browser","モデルブラウザ");
        surface.addEventListener("click", event => {
            if (event.target.closest?.("[data-fmg-launch]")) {
                const target = tabButton(surface, "fmg_model_browser");
                target?.click();
                target?.focus();
            }
        });
        let ids=0;
        const observer=new IntersectionObserver(entries=>{
            for(const entry of entries)if(entry.isIntersecting){
                observer.unobserve(entry.target);mount(entry.target);
            }
        });
        const watch=n=>{
            if(n.dataset.fmbInstance)return;
            n.dataset.fmbInstance=String(++ids);observer.observe(n);
        };
        const selector="[data-fmg-browser]";
        surface.querySelectorAll(selector).forEach(watch);
        new MutationObserver(records=>{
            for(const record of records)for(const n of record.addedNodes)if(n.nodeType===1){
                if(n.matches(selector))watch(n);else n.querySelectorAll(selector).forEach(watch);
            }
        }).observe(surface,{childList:true,subtree:true});
    }
    if(typeof onUiLoaded==="function")onUiLoaded(setup);
    else if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",setup,{once:true});
    else setup();
})();
