(() => {
    "use strict";
    const gridSelector = [ "txt2img", "img2img" ].flatMap(tab =>
        ["checkpoints", "lora", "textual_inversion"].map(page => "#" + tab + "_" + page + "_cards")).join(",");
    const japanese = () => window.fmgLocale.japanese();
    const t = (en,ja) => japanese() ? ja : en;
    const summaries = new Map();
    const pending = new Set();
    let timer, dialog, active, visibleObserver;
    const apiBase = "./forge-model-gallery/";

    function el(tag, text, cls) {
        const node = document.createElement(tag);
        if (text != null) node.textContent = text;
        if (cls) node.className = cls;
        return node;
    }
    function button(label, action, cls) {
        const b = el("button", label, cls);
        b.type = "button";
        if (label) b.title = label;
        b.addEventListener("click", action);
        return b;
    }
    function route(endpoint, params) {
        const query = new URLSearchParams(params || {});
        if (["detail","sync","cover","import","import-url"].includes(endpoint)) query.set("recipes","true");
        return apiBase + endpoint + (query.size ? "?" + query : "");
    }
    async function responseData(response) {
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            const detail = typeof data.detail === "string" ? data.detail : "";
            const localized = data.detail?.[japanese() ? "ja" : "en"];
            const message = localized || window.fmgLocale.message(detail);
            const error = new Error(message || t("Request failed","取得できませんでした") + " (HTTP " + response.status + ")");
            error.status = response.status;
            throw error;
        }
        return response.json();
    }
    async function api(endpoint, params = null, post = false) {
        const options = post ? {method: "POST", headers: {"Content-Type": "application/json", "X-Forge-Model-Gallery":"1"}, body: JSON.stringify(params)} : {};
        const response = await fetch(route(endpoint, post ? null : params), options);
        return responseData(response);
    }
    function cardRef(card) {
        const grid = card.closest(gridSelector);
        return {page: grid.id.replace(/^(txt2img|img2img)_|_cards$/g, "").replace("_", " "), name: card.dataset.name};
    }
    const id = ref => JSON.stringify([ref.page, ref.name]);
    const imageURL = (ref, key, stamp) => route("image", {...ref, key, ...(stamp ? {v:stamp} : {})});

    function paintCard(card, ref, summary) {
        const icon = card.querySelector(".fmg-open");
        if (!icon) return;
        icon.lastElementChild.textContent = summary.count || "";
        const label = t("Model info","モデル詳細") + (summary.count ? " (" + summary.count + ")" : "");
        icon.title = label;
        icon.setAttribute("aria-label", ref.name + " · " + label);
        if (summary.cover) {
            let img = card.querySelector(":scope > .preview");
            const src = imageURL(ref, "cover", summary.stamp);
            if (img?.tagName !== "IMG") {
                const next = el("img", null, "preview");
                next.loading = "lazy";
                next.alt = "";
                if (img) img.replaceWith(next);
                else card.prepend(next);
                img = next;
            }
            if (img.getAttribute("src") !== src) img.setAttribute("src", src);
        }
    }
    function publish(ref, data) {
        const summary = {count: data.images.length, cover: !!data.cover, stamp: Date.now()};
        summaries.set(id(ref), summary);
        document.querySelectorAll(gridSelector).forEach(grid => {
            const card = grid.querySelector('.card[data-name="' + CSS.escape(ref.name) + '"]');
            if (card?.dataset.name === ref.name && cardRef(card).page === ref.page) paintCard(card, ref, summary);
        });
    }
    async function loadSummaries() {
        timer = null;
        const cards = [...pending].filter(c => c.isConnected);
        pending.clear();
        for (let n=0; n<cards.length; n+=96) {
            const batch = cards.slice(n,n+96);
            const refs = batch.map(cardRef);
            const known = refs.map(ref => summaries.get(id(ref)));
            try {
                const result = await api("summaries", refs, true);
                batch.forEach((card,i) => {
                    const key = id(refs[i]);
                    if (summaries.get(key) === known[i]) summaries.set(key, result[i]);
                    paintCard(card, refs[i], summaries.get(key));
                });
            } catch { /* File details stay available if the host is restarting. */ }
        }
    }
    function attachCard(card) {
        if (!card.closest(gridSelector) || !card.dataset.name || card.querySelector(".fmg-open")) return;
        const row = card.querySelector(".button-row");
        if (!row) return;
        const ref = cardRef(card);
        const icon = button("", event => {
            event.stopPropagation();
            openDetail(ref, icon);
        }, "fmg-open");
        icon.append(el("span", null, "fmg-photo"), el("span"));
        row.append(icon);
        paintCard(card, ref, summaries.get(id(ref)) || {});
        visibleObserver.observe(card);
    }
    function addField(parent, label, value, copy=false) {
        if (value == null || value === "") return;
        const block = el("div", null, "fmg-field");
        const heading = el("div", label, "fmg-label");
        if (copy) heading.append(active.controls.copyButton("",label,String(value),"recipe-copy"));
        const body = el("div", String(value), "fmg-value");
        block.append(heading, body); parent.append(block);
    }
    function group(label) {
        const box = el("details");
        box.append(el("summary",label));
        return box;
    }
    function fileSize(bytes) {
        const units = ["B","KiB","MiB","GiB","TiB"];
        let i = 0;
        while (bytes >= 1024 && i < units.length-1) { bytes /= 1024; i++; }
        return new Intl.NumberFormat(undefined,{maximumFractionDigits:1}).format(bytes) + " " + units[i];
    }
    function openDetail(ref, opener) {
        if (dialog?.open) { active.navigating=true; dialog.close(); }
        const current = {ref, opener, index:0, busy:false, message:"", data:null};
        active = current;
        dialog = el("dialog", null, "fmg-dialog");
        const panel = dialog;
        current.controls = window.fmgDetailControls(panel, message => {
            const status = panel.querySelector(".fmg-status");
            if (status) status.textContent = message;
        }, () => { current.sending = true; panel.close(); });
        dialog.tabIndex = -1;
        dialog.setAttribute("aria-label",t("Model info","モデル詳細"));
        document.body.append(dialog);
        dialog.addEventListener("close", event => {
            if (active === current) active = null;
            event.target.remove();
            if (opener.isConnected && !current.sending && !current.navigating) opener.focus({preventScroll:true});
        }, {once:true});
        dialog.addEventListener("click", e => {
            if (e.target !== dialog) return;
            const r = dialog.getBoundingClientRect();
            if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dialog.close();
        });
        dialog.addEventListener("keydown", e => {
            if (current.zoom) {
                if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeZoom(current); return; }
                if (["ArrowLeft","ArrowRight"].includes(e.key)) {
                    e.preventDefault(); e.stopPropagation(); moveZoom(current,e.key === "ArrowLeft" ? -1 : 1);
                }
                return;
            }
            if (e.key === "Escape") { e.stopPropagation(); return; }
            if (e.target.matches("input,textarea") || !current.data?.images.length) return;
            const dx = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
            if (dx) { e.preventDefault(); selectImage(current, current.index+dx, true); }
        });
        dialog.showModal();
        dialog.addEventListener("cancel", e => { if (current.zoom) { e.preventDefault(); closeZoom(current); } });
        dialog.addEventListener("dragover", e => {
            if (current.zoom || e.target.matches("input") || !canDrop(e)) return;
            e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "copy";
            dialog.classList.add("fmg-dropping");
        });
        dialog.addEventListener("dragleave", e => { if (!dialog.contains(e.relatedTarget)) dialog.classList.remove("fmg-dropping"); });
        dialog.addEventListener("drop", e => {
            dialog.classList.remove("fmg-dropping");
            if (current.zoom || e.target.matches("input") || !canDrop(e)) return;
            e.preventDefault(); e.stopPropagation();
            const url = (e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain")).split(/\r?\n/).find(line => line && !line.startsWith("#"));
            importImages(current,[...e.dataTransfer.files],url);
        });
        render(current);
        api("detail", ref).then(data => {
            current.data = data;
            current.index = Math.max(0, data.images.findIndex(row => row.key === data.cover));
            const summary = summaries.get(id(ref));
            if (active === current && (data.images.length !== (summary?.count || 0) ||
                Boolean(data.cover) !== Boolean(summary?.cover))) publish(ref,data);
            render(current);
        }).catch(err => {current.message = err.message; render(current);});
    }
    function selectImage(c, index, focus=false) {
        const count = c.data.images.length;
        c.index = (index + count) % count;
        drawGallery(c);
        const thumb = c.gallery.querySelector('[aria-pressed="true"]');
        if (focus) thumb?.focus({preventScroll:true});
        thumb?.scrollIntoView({block:"nearest", inline:"nearest"});
    }
    function canDrop(e) {
        return [...(e.dataTransfer?.types || [])].some(v => ["Files","text/uri-list","text/plain"].includes(v));
    }
    async function importImages(c, files, url) {
        if (!c.data || c.busy || (!files.length && !url)) return;
        c.busy = true;
        const errors = [];
        const inputs = files.length ? files : [url];
        let done = 0;
        try {
            for (const source of inputs) {
                c.message = t("Adding images","画像を追加中") + " " + (++done) + "/" + inputs.length;
                render(c);
                try {
                    const data = typeof source === "string"
                        ? await api("import-url",{...c.ref,url:source},true)
                        : await responseData(await fetch(route("import",c.ref),{method:"POST",headers:{"X-Forge-Model-Gallery":"1","Content-Type":"application/octet-stream"},body:source}));
                    c.data = data; c.index = Math.max(0,data.images.findIndex(r=>r.key === data.imported)); publish(c.ref,data);
                } catch (err) {errors.push((source.name ? source.name + " · " : "") + err.message);}
            }
            c.message = errors.length ? errors.join(" · ") : t("Images added.","画像を追加しました。");
        } finally { c.busy = false; render(c); }
    }
    function zoomButton(c, pic) {
        const trigger = button("",() => openZoom(c),"fmg-enlarge");
        trigger.setAttribute("aria-label",t("Enlarge image","画像を拡大"));
        trigger.title = trigger.getAttribute("aria-label");
        trigger.append(pic,el("span",t("Enlarge","拡大"),"fmb-zoom-label")); return trigger;
    }
    function openZoom(c) {
        c.zoom = {top:dialog.scrollTop};
        dialog.classList.add("fmg-zoom");
        drawZoom(c);
    }
    function moveZoom(c, offset) {
        const n = c.data.images.length;
        if (n>1) { c.index=(c.index+offset+n)%n; drawZoom(c); }
    }
    function drawZoom(c) {
        const rows = c.data.images;
        const pic = el("img");
        pic.src = rows.length ? imageURL(c.ref,rows[c.index].key) : c.data.preview;
        pic.alt = c.data.name;
        const back=button("",()=>closeZoom(c),"fmg-zoom-pic");
        back.setAttribute("aria-label",t("Return to details","詳細に戻る")); back.append(pic);
        dialog.replaceChildren(back);
        if (rows.length>1) {
            for (const [offset,arrow,label] of [[-1,"‹",t("Previous image","前の作例")],[1,"›",t("Next image","次の作例")]]) {
                const next=button(arrow,()=>moveZoom(c,offset),"fmg-zoom-nav " + (offset<0?"prev":"next"));
                next.title=label; next.setAttribute("aria-label",label); dialog.append(next);
            }
            dialog.append(el("span",(c.index+1)+" / "+rows.length,"fmg-zoom-count"));
        }
        const close=c.controls.closeButton(()=>closeZoom(c),t("Close image","画像を閉じる"));
        close.classList.add("fmg-zoom-back");
        dialog.append(close);
        close.focus({preventScroll:true});
    }
    function closeZoom(c) {
        const top=c.zoom.top; c.zoom=null;
        dialog.classList.remove("fmg-zoom"); render(c); dialog.scrollTop=top;
        dialog.querySelector(".fmg-enlarge")?.focus({preventScroll:true});
    }
    async function change(c, endpoint, extra={}) {
        if (c.busy) return;
        c.busy = true;
        const selected = c.data.images[c.index]?.key;
        c.message = endpoint === "cover" ? t("Saving cover…","表紙を保存中…") : t("Fetching model info and examples…","モデルを照合して作例を取得中…");
        render(c);
        try {
            const data = await api(endpoint, {...c.ref, ...extra}, true);
            c.data = data;
            publish(c.ref, data);
            c.index = Math.max(0, data.images.findIndex(r => r.key === selected));
            c.message = endpoint === "cover" ? t("Cover updated.","表紙を変更しました。") : data.images.length ? t("Images","作例") + " · " + data.images.length : t("No public example images. You can add your own.","公開作例はありません。手元の画像を追加できます。");
            if (endpoint === "sync" && data.remoteCount === 0 && data.images.length) c.message = t("No public examples. Showing saved images.","公開作例は0枚です。保存済みの作例を表示しています。");
            if (data.skipped && endpoint !== "cover") c.message += " · " + t("Failed","取得失敗") + " " + data.skipped;
            c.lookupFailed = false;
        } catch (err) { c.message = err.message; c.lookupFailed = true; }
        finally { c.busy = false; render(c); }
    }
    function drawGallery(c) {
        const {data, ref, gallery} = c;
        gallery.replaceChildren();
        const row = data.images[c.index];
        if (!row) {
            if (data.preview) {
                const src = data.preview;
                const p = el(/\.(mp4|webm)(&|$)/i.test(src) ? "video" : "img", null, "fmg-main-image");
                p.src = src; p.alt = t("Current cover","現在の表紙"); if (p.tagName === "VIDEO") p.controls = true;
                gallery.append(p.tagName === "IMG" ? zoomButton(c,p) : p);
            } else gallery.append(el("div", t("No cover yet","表紙はまだありません"), "fmg-empty"));
            if (data.coverExample && Object.keys(data.coverExample).length)
                drawGeneration(c,gallery,data.coverExample,t("Downloaded example data","ダウンロードした作例の生成データ"));
            return;
        }
        const pic = el("img", null, "fmg-main-image");
        pic.alt = t("Example ","作例 ") + (c.index+1);
        pic.src = imageURL(ref, row.key);
        const actions = el("div", null, "fmg-actions");
        const makeCover = button(row.key === data.cover ? t("Current cover","現在の表紙") : t("Set as cover","表紙にする"), () => change(c, "cover", {key:row.key}));
        makeCover.disabled = c.busy || row.key === data.cover;
        actions.append(button("‹", () => selectImage(c, c.index-1)), el("span", (c.index+1) + " / " + data.images.length), button("›", () => selectImage(c, c.index+1)), makeCover);
        actions.firstChild.title=t("Previous image","前の画像");
        actions.children[2].title=t("Next image","次の画像");
        actions.firstChild.setAttribute("aria-label",actions.firstChild.title);
        actions.children[2].setAttribute("aria-label",actions.children[2].title);
        actions.firstChild.disabled=actions.children[2].disabled=data.images.length<2;
        const strip = el("div", null, "fmg-strip");
        data.images.forEach((entry,i) => {
            const thumb = button("", () => selectImage(c, i, true));
            thumb.setAttribute("aria-label",t("Example ","作例 ") + (i+1));
            thumb.setAttribute("aria-pressed",String(i === c.index));
            const img = el("img"); img.src = imageURL(ref,entry.key); img.alt = ""; img.loading = "lazy";
            thumb.append(img); strip.append(thumb);
        });
        gallery.append(zoomButton(c,pic),actions);
        if (data.images.length>1) gallery.append(strip);
        drawGeneration(c,gallery,row.example,t("Generation data","生成データ"));
    }
    function drawGeneration(c,gallery,example,label) {
        const generation = group(label);
        generation.className = "fmb-detail-group";
        generation.open = c.generationGroup?.open ?? false;
        c.generationGroup = generation;
        const heading = generation.firstElementChild;
        heading.className = "fmb-recipe-heading";
        const slot = el("div",null,"fmb-generation-slot");
        generation.append(slot);
        c.controls.addExample(slot,heading,example);
        gallery.append(generation);
    }
    async function fileAction(c, action) {
        if (c.busy || c.filePanel) return;
        const moving = action === "move";
        const title = moving ? t("Move model", "モデルを移動") : t("Move to Recycle Bin?", "ごみ箱に移しますか？");
        const panel = el("dialog", null, "fmg-dialog fmg-file-dialog");
        c.filePanel = panel;
        panel.setAttribute("aria-label", title);
        const list = el("ul");
        const status = el("p", t("Loading…", "読み込み中…"), "fmg-file-status");
        status.setAttribute("role", "status");
        const controls = el("div", null, "fmg-file-actions");
        const cancel = button(t("Cancel", "キャンセル"), () => panel.close());
        const folders = el("select");
        const destination = el("label", t("Destination folder", "移動先フォルダ"));
        destination.append(folders);
        destination.hidden = !moving;
        let preview, submitting = false;
        const request = {...c.ref, action, selected:c.data.selected};
        const submit = button(moving ? t("Move", "移動") : t("Move to Recycle Bin", "ごみ箱に移す"), async () => {
            if (!preview || submitting || (moving && !folders.value)) return;
            submitting = true;
            submit.disabled = cancel.disabled = dismiss.disabled = folders.disabled = true;
            status.textContent = moving ? t("Moving…", "移動中…") : t("Moving to Recycle Bin…", "ごみ箱に移しています…");
            try {
                await api("file-change", {...request, revision:preview.revision, destination:folders.value}, true);
                summaries.delete(id(c.ref));
                panel.close();
                if (active === c && dialog.open) dialog.close();
                const page = c.ref.page.replace(" ", "_");
                for (const tab of ["txt2img", "img2img"]) {
                    gradioApp().querySelector("#" + tab + "_" + page + "_extra_refresh_internal")?.click();
                }
            } catch (err) {
                status.textContent = err.message;
                cancel.disabled = dismiss.disabled = folders.disabled = false;
                // A new preview is required after a failed or partially completed operation.
                preview = null;
                cancel.focus();
            } finally {
                submitting = false;
            }
        }, moving ? "" : "fmg-danger");
        submit.disabled = true;
        cancel.autofocus = true;
        controls.append(cancel, submit);
        const header = el("header");
        const dismiss = c.controls.closeButton(()=>panel.close());
        header.append(el("h2",title),dismiss);
        panel.append(header, el("p", c.data.folder, "fmg-file-path"), list, destination, status, controls);
        panel.addEventListener("cancel", e => { if (submitting) e.preventDefault(); });
        panel.addEventListener("close", () => { c.filePanel = null; panel.remove(); }, {once:true});
        document.body.append(panel);
        panel.showModal();
        cancel.focus();
        try {
            preview = await api("file-preview", request, true);
            if (!panel.open) return;
            for (const name of preview.files) list.append(el("li", name));
            if (moving) {
                folders.append(new Option(t("Choose a folder…", "フォルダを選択…"), ""));
                for (const path of preview.folders) folders.append(new Option(path, path));
                folders.onchange = () => { submit.disabled = !preview || !folders.value; };
                status.textContent = preview.folders.length ? "" : t("No other folder for this model type.", "この種類のモデルの移動先フォルダがありません。");
            } else {
                status.textContent = t("You can restore these files from the Recycle Bin.", "これらのファイルはごみ箱から復元できます。");
                submit.disabled = false;
            }
        } catch (err) {
            status.textContent = err.message;
        }
    }

    function render(c) {
        if (active !== c || !dialog.open) return;
        if (c.zoom) {drawZoom(c);return;}
        dialog.replaceChildren();
        const d = c.data, r = d?.remote || {};
        const head = el("header");
        const titles = el("div");
        titles.append(el("h2",r.name || c.ref.name));
        const sub = [r.version,r.base].filter(Boolean).join(" · ");
        if (sub) titles.append(el("small",sub));
        const card = c.opener.closest(".card");
        function modelArrow(step) {
            const direction = step<0 ? "previousElementSibling" : "nextElementSibling";
            let other = card?.[direction];
            while (other && !other.matches(".card[data-name]:not(.hidden):not([hidden])")) other=other[direction];
            const opener=other?.querySelector(".fmg-open");
            return c.controls.modelArrow(step,opener && !c.busy && (()=>openDetail(cardRef(other),opener)));
        }
        head.append(modelArrow(-1),titles);
        const hf = r.provider === "hf";
        const sourceName = {hf:"Hugging Face",archive:"CivArchive",openmodeldb:"OpenModelDB"}[r.provider] || "Civitai";
        if ((hf && r.hf) || ((!r.provider || r.provider==="civitai") && r.modelId && r.id)) {
            const host = /^https:\/\/(?:www\.)?civitai\.red(?:\/|$)/i.test(r.url || "") ? "civitai.red" : "civitai.com";
            const url = hf ? "https://huggingface.co/"+r.hf.repo+(r.hf.revision ? "/tree/"+encodeURIComponent(r.hf.revision) : "") : "https://"+host+"/models/"+r.modelId+"?modelVersionId="+r.id;
            head.append(c.controls.sourceLink(url,sourceName));
        } else if (["archive","openmodeldb"].includes(r.provider) && /^https:\/\//i.test(r.url)) {
            head.append(c.controls.sourceLink(r.url,sourceName));
        }
        head.append(modelArrow(1),c.controls.closeButton(() => dialog.close()));
        const status = el("div", c.message || (d ? "" : t("Loading…","読み込み中…")),"fmg-status");
        status.setAttribute("role","status");
        dialog.append(head,status);
        if (!dialog.contains(document.activeElement)) dialog.focus({preventScroll:true});
        if (!d) return;
        const body = el("div",null,"fmg-body");
        c.gallery = el("section",null,"fmg-gallery");
        const info = el("aside");
        const sync = button(r.id || hf ? t("Refresh examples","作例を更新") : t("Fetch from Civitai","Civitaiから作例を取得"),() => change(c,"sync"),"fmg-primary");
        sync.disabled = c.busy;
        info.append(sync);
        addField(info,t("Filename","ファイル名"),d.file);
        addField(info,t("Folder","保存フォルダ"),d.folder,true);
        addField(info,t("Type and size","種類・容量"),d.type + " · " + fileSize(d.size));
        if (d.selected) {
            const actions = el("div", null, "fmg-file-actions");
            const move = button(t("Move…", "移動…"), () => fileAction(c, "move"));
            const remove = button(t("Delete…", "削除…"), () => fileAction(c, "recycle"), "fmg-danger");
            move.disabled = remove.disabled = c.busy;
            actions.append(move, remove);
            info.append(actions);
        }
        c.controls.addTriggers(info,r.triggers || []);
        addField(info,t("Activation text","有効化テキスト"),d.activation,true);
        const descriptions = group(t("Model description","モデル説明"));
        addField(descriptions,t("Local description","ローカルの説明"),d.localDescription);
        if (r.modelDescription !== d.localDescription) addField(descriptions,sourceName,r.modelDescription);
        if (r.description !== r.modelDescription && r.description !== d.localDescription) addField(descriptions,t("Version description","バージョンの説明"),r.description);
        if (descriptions.childElementCount > 1) info.append(descriptions);
        addField(info,t("Notes","メモ"),d.notes);
        const more = group(t("File details","詳細情報"));
        addField(more,d.sha256 ? "SHA-256" : t("File hash","ファイルハッシュ"),d.sha256 || d.shortHash,true);
        addField(more,t("Author","作者"),r.author);
        addField(more,t("Model ID","モデルID"),r.modelId); addField(more,t("Version ID","バージョンID"),r.id);
        if (more.childElementCount > 1) info.append(more);
        const manual = group(t("Civitai / Hugging Face URL","Civitai・Hugging FaceのURL指定"));
        manual.open = !!c.lookupFailed;
        const input = el("input"); input.type = "text"; input.placeholder = t("Model URL or repository ID","モデルURLまたはリポジトリID");
        input.setAttribute("aria-label",input.placeholder);
        input.value = c.manual || ""; input.oninput = () => { c.manual = input.value; };
        const link = button(t("Fetch from URL","指定して取得"),() => { if (input.value.trim()) change(c,"sync",{version:input.value.trim()}); });
        link.disabled = c.busy; manual.append(input,link); sync.after(manual);
        body.append(c.gallery,info); dialog.append(body); drawGallery(c);
        const picker=el("input"); picker.type="file"; picker.accept="image/*"; picker.multiple=true; picker.hidden=true;
        picker.onchange=()=>importImages(c,[...picker.files]);
        const add=button(t("Add images…","画像を追加…"),()=>picker.click());
        add.disabled=c.busy;
        const drop=el("div",null,"fmg-drop");
        drop.append(add,el("span",t("or drop images here","または画像をここにドロップ")),picker);
        info.append(drop);
    }
    let lastGridId = "txt2img_checkpoints_cards";
    function bulkSettings(node) {
        const box = group(t("Bulk fetch","一括取得"));
        box.className="fmg-bulk";
        const controls = el("div",null,"fmg-setting-row");
        const type=el("select"), scope=el("select");
        const typeLabel=el("label",t("Model type","モデルの種類")), scopeLabel=el("label",t("Folder","フォルダ"));
        typeLabel.append(type); scopeLabel.append(scope);
        for (const [key,text] of [["checkpoints","Checkpoints"],["lora","LoRA"],["textual inversion","Textual Inversion"]]) type.add(new Option(text,key));
        type.value=lastGridId.replace(/^(txt2img|img2img)_|_cards$/g,"").replace("_"," ");
        const note = el("span"); note.setAttribute("role","status");
        let running = false, stop = false, targets=[], filtered=[], seq=0;
        async function load() {
            const run=++seq, page=type.value;
            scope.replaceChildren(); go.disabled=true;
            try {
                const data=await api("targets",{page});
                if (run!==seq) return;
                targets=data; filtered=[];
                const tab=lastGridId.startsWith("img2img_")?"img2img":"txt2img";
                const gridId=tab+"_"+page.replace(" ","_")+"_cards";
                const grid=document.getElementById(gridId);
                const query=document.getElementById(gridId.replace(/_cards$/,"_extra_search"))?.value?.trim();
                if (grid && query) {
                    filtered=[...grid.querySelectorAll(".card[data-name]:not(.hidden)")].map(card=>card.dataset.name);
                    scope.add(new Option(t("Current filter","現在の絞り込み")+" · "+query,"@filter"));
                }
                scope.add(new Option(t("All folders","すべてのフォルダ"),"@all"));
                const folders=new Set();
                for (const row of data) {
                    const parts=row.folder.split("/");
                    for (let n=1;n<=parts.length;n++) folders.add(parts.slice(0,n).join("/"));
                }
                for (const folder of [...folders].filter(Boolean).sort()) scope.add(new Option(folder,"dir:"+folder));
                note.textContent=""; go.disabled=!data.length;
            } catch (err) { if(run===seq) note.textContent=err.message; }
        }
        const startLabel=t("Fetch covers and examples","表紙と作例を取得");
        const go = button(startLabel, async () => {
            if (running) { stop = true; return; }
            const folder=scope.value.slice(4), selection=new Set(filtered);
            const inScope=row=>scope.value==="@all" || (scope.value==="@filter" ? selection.has(row.name) : row.folder===folder || row.folder.startsWith(folder+"/"));
            const refs=targets.filter(inScope).map(row=>({name:row.name,page:type.value}));
            if (!refs.length) { note.textContent=t("No matching models.","対象のモデルがありません。"); return; }
            running=true; stop=false; go.textContent=t("Stop","停止"); type.disabled=scope.disabled=true;
            let done=0, covers=0, examples=0, cached=0, missing=0, failed=0, reason="";
            try {
                for (const ref of refs) {
                    if (stop) break;
                    note.textContent = (done+1)+" / "+refs.length+"  "+ref.name;
                    try {
                        const d = await api("sync",{...ref,only_missing:true},true);
                        if (d.result==="existing") {
                            cached++;
                        } else {
                            publish(ref,d);
                            if (d.coverAdded) covers++;
                            examples+=d.examplesFetched;
                            if (!d.coverAdded && !d.examplesFetched) missing++;
                            if (d.skipped) failed++;
                        }
                    } catch (err) {
                        if (err.status === 404) missing++;
                        else {
                            failed++;
                            if ([401,429].includes(err.status)) { reason=err.message; done++; break; }
                        }
                    }
                    done++;
                }
            } finally {
                note.textContent = [done+"/"+refs.length,t("Covers added","追加した表紙")+" "+covers,
                    t("Example images","取得した作例")+" "+examples,t("Already saved","取得済み")+" "+cached,
                    t("No match or images","作例なし／未一致")+" "+missing,t("Failed","失敗")+" "+failed,
                    reason || (stop ? t("Stopped","停止") : "")].filter(Boolean).join(" · ");
                go.textContent=startLabel; running=false; type.disabled=scope.disabled=false;
            }
        });
        type.onchange=load;
        let firstOpen=true;
        box.ontoggle=()=>{
            if(box.open && !running) {
                if(firstOpen) type.value=lastGridId.replace(/^(txt2img|img2img)_|_cards$/g,"").replace("_"," ");
                firstOpen=false; load();
            }
        };
        controls.append(typeLabel,scopeLabel,go);
        box.append(controls,note); node.append(box);
    }
    function settings(node) {
        if (node.childElementCount) return;
        const row=el("div",null,"fmg-setting-row");
        const label=el("label",t("Civitai API key","Civitai APIキー"));
        const field = el("input"); field.type = "password"; field.autocomplete = "new-password";
        field.setAttribute("aria-label",label.textContent); field.placeholder=t("Optional","任意");
        const status = el("span"); status.setAttribute("role","status");
        let canEdit=null, configured=false, editing=false, saving=false;
        function show(){
            field.hidden=!canEdit||(configured&&!editing); saveBtn.hidden=field.hidden;
            saveBtn.disabled=saving||!field.value.trim(); changeBtn.hidden=!canEdit||!configured||editing;
            cancel.hidden=removeBtn.hidden=!canEdit||!editing; removeBtn.disabled=saving;
            if (canEdit === false) {
                status.textContent=configured ? t("Saved · Read-only","登録済み（読み取り専用）") : t("Not set · Read-only","未登録（読み取り専用）");
            } else {
                status.textContent=configured&&!editing ? t("Saved","登録済み") : "";
            }
        }
        const save = async remove => {
            const value = remove ? "" : field.value.trim();
            if (!canEdit || saving || (!remove && !value)) return;
            saving=true; show();
            try { configured=(await api("credential",{value},true)).configured; editing=false; field.value=""; saving=false; show(); }
            catch (err) {saving=false;show();status.textContent=err.message;}
        };
        const saveBtn=button(t("Save","保存"),()=>save(false)), removeBtn=button(t("Remove key","登録解除"),()=>save(true));
        const changeBtn=button(t("Change","変更"),()=>{editing=true;show();field.focus();});
        const cancel=button(t("Cancel","キャンセル"),()=>{editing=false;field.value="";show();});
        field.oninput=show; field.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();save(false);}};
        row.append(label,status,field,saveBtn,changeBtn,removeBtn,cancel); node.append(row);
        show(); api("credential").then(data=>{configured=data.configured;canEdit=data.canEdit===true;show();}).catch(err=>{status.textContent=err.message;});
        bulkSettings(node);
    }
    function setup() {
        visibleObserver = new IntersectionObserver(entries => {
            for (const e of entries) if (e.isIntersecting) {
                pending.add(e.target); visibleObserver.unobserve(e.target);
            }
            if (pending.size && !timer) timer = setTimeout(loadSummaries,80);
        });
        const selector = ".card[data-name],[data-fmg-settings]";
        function attach(node) {
            if (node.matches(".card[data-name]")) attachCard(node);
            else settings(node);
        }
        const root = gradioApp();
        root.addEventListener("click",e=>{
            const tab=e.target.closest("[id$='-button']");
            if (tab && /^(txt2img|img2img)_(checkpoints|lora|textual_inversion)-button$/.test(tab.id)) lastGridId=tab.id.replace("-button","_cards");
        },true);
        root.querySelectorAll(selector).forEach(attach);
        new MutationObserver(records => {
            for (const record of records) for (const node of record.addedNodes) {
                if (node.nodeType !== 1) continue;
                if (node.matches(selector)) attach(node);
                else node.querySelectorAll(selector).forEach(attach);
            }
        }).observe(root,{childList:true,subtree:true});
    }
    onUiLoaded(setup);
})();
