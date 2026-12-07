const RESOURCE = "public-safety-portal";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const uuid = () => crypto.randomUUID();
const code = () => Array.from(crypto.getRandomValues(new Uint8Array(32)), (x) => x.toString(16).padStart(2,"0")).join("");
const b64 = (bytes) => { let out=""; for(let i=0;i<bytes.length;i+=0x8000) out += String.fromCharCode(...bytes.subarray(i,i+0x8000)); return btoa(out); };

export function mount(host) {
  const guest = host.session?.()?.public?.kind !== "registered";
  const owner = guest ? null : host.session()?.public?.sub;
  const root = document.createElement("main");
  root.className = "window-content public-safety-portal";
  root.innerHTML = `<header><p class="eyebrow">PUBLIC SAFETY</p><h1>Community report</h1><p>Send information to a participating public safety team. Your receipt code is private; save it to check for updates.</p></header>
  <output aria-live="polite" data-role="status"></output>
  <section data-role="entry"><h2>Choose a destination</h2><label>Agency destination<select name="destination" required></select></label>
  <form data-action="submit-intake"><label>What happened?<input name="title" maxlength="160" required></label><label data-role="place-picker" hidden>Mapped place<select name="place"><option value="">Choose a place</option></select></label><label>Where did it happen?<input name="location" maxlength="240"></label><label>Tell us what you know<textarea name="statement" maxlength="4000" rows="5" required></textarea></label>
  <label>Display name (optional)<input name="display_label" maxlength="120"></label><label>Attach a photo or PDF (optional)<input name="attachment" type="file" accept="image/jpeg,image/png,application/pdf"></label><button type="button" data-action="choose-file">Choose from WebOS Files</button><span data-role="picked-file"></span><button type="submit">Send report</button></form></section>
  ${!guest?'<section data-role="share-site" hidden><h2>Share a store location</h2><form data-action="offer-place"><label>Your mapped store<select name="site"></select></label><button>Offer name and coordinates to the selected public destination</button></form></section><section><h2>Your reports</h2><button type="button" data-action="my-intakes">Refresh my reports</button><div data-role="my-intakes"></div></section>':""}
  <section><h2>Check a receipt</h2><form data-action="lookup"><label>Intake ID<input name="intake" required></label><label>Private receipt code<input name="receipt_code" autocomplete="off" required></label><button type="submit">Check status</button></form></section>
  <section data-role="receipt-view" hidden></section>`;
  const status = root.querySelector('[data-role="status"]');
  const destination = root.querySelector('[name="destination"]');
  const form = (selector) => root.querySelector(selector);
  const controller = new AbortController();
  let disposed = false, picked = null, fileContext = null;
  async function request(operation, fields={}) {
    let result;
    if (!guest) {
      const ctx = await host.storage.accountFileContext();
      result = await ctx.files.request(operation, {resource: RESOURCE, ...fields});
      if (disposed || !ctx.valid() || host.session()?.public?.sub !== owner) throw Error("The signed-in workspace changed.");
    } else {
      const response = await fetch("/gateway/public-safety-portal", {method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({operation,...fields}),signal:controller.signal});
      result = await response.json();
      if (!response.ok) throw Error(result?.error || `Request failed (${response.status})`);
    }
    if (result?.error) throw Error(result.error);
    return result;
  }
  let sites=[];
  async function loadPlaces() {
    const dest=destination.value, [exercise,slug]=dest.split("|");
    const picker=form('[data-role="place-picker"]');
    if (!picker) return;
    picker.hidden=true;
    picker.querySelector("select").replaceChildren(new Option("Choose a place",""));
    if (!exercise || !slug) return;
    const rows=await request("places",{exercise,destination:slug});
    if (destination.value!==dest || disposed) return;
    picker.querySelector("select").replaceChildren(new Option("Choose a place",""),...rows.map(p=>new Option(p.label+" · "+p.latitude+", "+p.longitude,p.id)));
    picker.hidden=!rows.length;
  }
  destination.addEventListener("change",()=>loadPlaces().catch(error=>{status.textContent=error.message}),{signal:controller.signal});
  async function loadDestinations() {
    const rows = await request("destinations");
    destination.innerHTML = rows.map((row) => `<option value="${esc(row.exercise)}|${esc(row.slug)}">${esc(row.label)} · ${esc(row.mode)}</option>`).join("");
    if (rows.length) {
      await loadPlaces();
      if (!guest) {
        sites=await request("managed-places");
        const share=form('[data-role="share-site"]');
        share.querySelector("select").replaceChildren(...sites.map((site,i)=>new Option(site.label,i)));
        share.hidden=!sites.length;
      }
    }
    if (!rows.length) { form('[data-role="entry"]').innerHTML = "<h2>No public intake destination is currently available.</h2>"; }
  }
  async function filePayload(file) {
    if (!file) return null;
    const bytes = new Uint8Array(await file.arrayBuffer());
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),x=>x.toString(16).padStart(2,"0")).join("");
    return {name:file.name,mime:file.type,sha256:digest,data:b64(bytes)};
  }
  function renderReceipt(data, codeValue, exercise) {
    const view = form('[data-role="receipt-view"]');
    view.hidden = false;
    view.innerHTML = `<h2>Private receipt</h2><p><strong>Intake ID:</strong> <code data-role="intake-id">${esc(data.id)}</code></p>${codeValue?`<p>Save this private code: <code data-role="receipt-code">${esc(codeValue)}</code></p>`:""}<p><strong>Status:</strong> ${esc(data.state)}</p><p><strong>Submitted:</strong> ${esc(data.submitted_at ?? "just now")}</p>${data.release?`<article data-role="public-release"><h3>Public update</h3><p>${esc(data.release.public_text)}</p></article>`:""}<div data-role="followups">${(data.followups??[]).map((x)=>`<p>${esc(x.body)}</p>`).join("")}</div><form data-action="follow-up"><label>Add information<input name="body" maxlength="2000" required></label><button>Send follow-up</button></form>`;
    view.dataset.exercise=exercise; view.dataset.intake=data.id; view.dataset.code=codeValue??"";
  }
  root.addEventListener("submit", async (event) => {
    const f=event.target; if(!(f instanceof HTMLFormElement)) return;
    event.preventDefault(); status.textContent="";
    try {
      if(f.dataset.action==="offer-place") {
        const [exercise,dest]=destination.value.split("|");
        await request("offer-place",{exercise,destination:dest,...sites[Number(f.elements.site.value)]});
        status.textContent="Store location offered for dispatch review.";
      } else if(f.dataset.action==="submit-intake") {
        const [exercise,dest]=destination.value.split("|");
        let attachment = picked;
        const local = f.elements.attachment.files?.[0]; if(local) attachment=await filePayload(local);
        const mutationKey="portal.pending."+exercise;
        const identity=[dest,f.elements.title.value,f.elements.location.value,f.elements.statement.value,f.elements.display_label.value,attachment?.sha256];
        if (f.elements.place.value) identity.push(f.elements.place.value);
        const fingerprint=JSON.stringify(identity);
        let stored=guest ? JSON.parse(sessionStorage.getItem(mutationKey) || "null") : null;
        if(stored && stored.fingerprint!==fingerprint) stored=null;
        const mutation=stored ? stored.mutation : uuid();
        const receipt_code=guest ? (stored?.receipt_code ?? code()) : undefined;
        if(guest&&!stored) sessionStorage.setItem(mutationKey,JSON.stringify({fingerprint,mutation,receipt_code}));
        const result=await request("submit",{exercise,destination:dest,place:f.elements.place.value,title:f.elements.title.value,location:f.elements.location.value,statement:f.elements.statement.value,display_label:f.elements.display_label.value,mutation,receipt_code,attachment});
        const privateCode=result.receipt_code||receipt_code;
        const data={id:result.id,state:"received",submitted_at:new Date().toISOString(),followups:[]};
        renderReceipt(data,privateCode,exercise); status.textContent="Report received. Save your private receipt code.";
        if(guest) sessionStorage.removeItem(mutationKey);
        f.reset(); picked=null; form('[data-role="picked-file"]').textContent="";
      } else if(f.dataset.action==="lookup") {
        const result=await request("receipt",{intake:f.elements.intake.value,receipt_code:f.elements.receipt_code.value});
        renderReceipt(result,f.elements.receipt_code.value,result.exercise); status.textContent="Receipt updated.";
      } else if(f.dataset.action==="follow-up") {
        const view=form('[data-role="receipt-view"]');
        const result=await request("follow-up",{exercise:view.dataset.exercise,intake:view.dataset.intake,receipt_code:view.dataset.code,body:f.elements.body.value,mutation:uuid()});
        status.textContent="Follow-up sent."; f.reset();
        const refreshed=await request("receipt",{exercise:view.dataset.exercise,intake:view.dataset.intake,receipt_code:view.dataset.code});
        renderReceipt(refreshed,view.dataset.code,view.dataset.exercise);
      }
    } catch(error) { status.textContent=error.message; }
  });
  root.addEventListener("click", async (event)=>{
    if(event.target.closest('[data-action="my-intakes"]')) {
      try {
        const rows=await request("my-intakes");
        const list=form('[data-role="my-intakes"]');
        list.innerHTML=rows.length?rows.map((row)=>`<article><p><strong>${esc(row.title)}</strong> · ${esc(row.state)} · ${esc(row.submitted_at)}</p><button type="button" data-open-intake="${esc(row.id)}" data-exercise="${esc(row.exercise)}">Open receipt</button></article>`).join(""):"<p>No reports submitted from this account.</p>";
      } catch(error) { status.textContent=error.message; }
    }
    const open=event.target.closest('[data-open-intake]');
    if(open) {
      try { const row=await request("receipt",{exercise:open.dataset.exercise,intake:open.dataset.openIntake}); renderReceipt(row,null,open.dataset.exercise); status.textContent="Receipt updated."; }
      catch(error) { status.textContent=error.message; }
    }
    if(event.target.closest('[data-action="choose-file"]')) {
      try {
        if(guest) { status.textContent="Use the attachment picker in the report form."; return; }
        fileContext=await host.storage.workspaceFileContext();
        const path=await host.storage.pickWorkspaceFile({extensions:["jpg","jpeg","png","pdf"],signal:controller.signal});
        if(path==null)return;
        const relative=path.replace(/^\/+/,"");
        const result=await fileContext.files.read(relative,{signal:controller.signal});
        if(disposed||!fileContext.valid()) throw Error("Files session ended.");
        const raw=result.data instanceof Uint8Array?result.data:new Uint8Array(result.data);
        const file=new File([raw],relative.split("/").pop(),{type:result.mimeType||"application/octet-stream"});
        picked=await filePayload(file); picked.sourcePath=relative; picked.sourceSha256=result.sha256;
        form('[data-role="picked-file"]').textContent=` ${file.name} (${raw.byteLength} bytes)`;
      } catch(error) { status.textContent=error.message; }
    }
  });
  const ready=loadDestinations().catch((error)=>{status.textContent=error.message;});
  return {element:root,ready,dispose(){disposed=true;controller.abort();root.remove();}};
}
