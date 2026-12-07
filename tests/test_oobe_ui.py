"""Exercise the shipped chooser handler without substituting its logic."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required for the real chooser handler")
@pytest.mark.parametrize("locale", ["en", "nl", "de", "fr", "es", "it"])
@pytest.mark.parametrize("stored_secret", [False, True])
def test_setup_chooser_requires_one_key_and_never_launches_passkey_implicitly(locale, stored_secret):
    source = (ROOT / "static/security.js").read_text(encoding="utf-8")
    source = "\n".join(source.splitlines()[4:])
    source = source.replace("export async function authorize", "async function authorize")
    source = source.replace(
        "if (root) render().catch(() => { root.append(status); status.textContent = copy.failed; });", ""
    )
    copies = json.loads((ROOT / "static/security-messages.json").read_text(encoding="utf-8"))
    harness = r"""
const vm = require("node:vm"), assert = require("node:assert/strict");
class Element {
  constructor(tag) { this.tag=tag; this.children=[]; this.events={}; this.hidden=false; this.disabled=false; }
  append(...children) { this.children.push(...children); }
  setAttribute(name, value) { this[name]=value; }
  addEventListener(name, handler) { this.events[name]=handler; }
  all() { return this.children.flatMap(child=>child instanceof Element ? [child,...child.all()] : []); }
  querySelector(selector) {
    if (selector==="input:not(:disabled)") return this.all().find(e=>e.tag==="input"&&!e.disabled);
    if (selector==="input:checked") return this.all().find(e=>e.tag==="input"&&e.checked);
    return this.all().find(e=>e.tag===selector);
  }
  querySelectorAll(selector) { return this.all().filter(e=>e.tag===selector); }
  focus() { focused=this; }
  remove() { this.removed=true; }
}
let focused, ceremonies=0, requests=[];
const root=new Element("section"); root.dataset={phase:"setup"};
const gate=new Element("form"), key=new Element("input"), gateButton=new Element("button");
key.value="wrong"; gate.append(key,gateButton);
const passkey=new Element("form"); passkey.hidden=true; passkey.append(new Element("button"));
const ids={"security-methods":root,"setup-gate":gate,"setup-code":key,"passkey":passkey};
const document={
 documentElement:{lang:LOCALE},
 getElementById:id=>ids[id]||root.all().find(e=>e.id===id),
 createElement:tag=>new Element(tag),
 createTextNode:text=>text,
};
const fetch=async (url, options)=>{
 if (!options?.method) return {json:async()=>({password:true,oidc:false})};
 const body=JSON.parse(options.body); requests.push({url,body});
 if (url.endsWith("/oidc/configure")) return {ok:true,json:async()=>({})};
 const ok=body.code==="synthetic-valid-key";
 return {ok,json:async()=>ok
   ? {state:"synthetic-grant",configuration:{issuer:"",client_id:"",secret_set:STORED_SECRET,callback:"https://app.invalid/api/auth/oidc/callback"}}
   : {error:"setup_bad_code"}};
};
const FormData=function(form) {
 return form.all().filter(e=>e.tag==="input"&&e.name&&!e.disabled&&e.type!=="checkbox")
   .map(e=>[e.name,e.value||""]);
};
const context={document,fetch,FormData,translations:COPIES,window:{isSecureContext:true},
 supported:()=>true,ceremony:async()=>{ceremonies++},errorMessage:()=>"",
 inviteCode:null,loginTarget:()=>"/",console};
(async()=>{
 await vm.runInNewContext("(async()=>{"+SOURCE+"; await render();})()",context);
 const chooser=root.children.find(e=>e.tag==="fieldset");
 const screen=root.children.find(e=>e.id==="setup-method-screen");
 const next=chooser.querySelector("button");
 const back=screen.children.find(e=>e.id==="setup-back");
 assert(screen.hidden); assert(next.disabled);
 assert.equal(next.textContent,COPIES[LOCALE].next);
 assert.equal(back.textContent,COPIES[LOCALE].back);
 assert(chooser.hidden); assert(passkey.hidden);
 assert.equal(gateButton.textContent,COPIES[LOCALE].setupContinue);
 assert.equal(chooser.querySelectorAll("input").length,3);
 assert(!chooser.querySelectorAll("input").some(e=>e.checked));
 await gate.onsubmit({preventDefault(){}});
 assert(chooser.hidden); assert.equal(ceremonies,0); assert.equal(focused,key);
 key.value="synthetic-valid-key";
 await gate.onsubmit({preventDefault(){}});
 assert(!chooser.hidden); assert(gate.hidden); assert(passkey.hidden);
 assert.equal(ceremonies,0); assert.equal(requests.length,2);
 for (const choice of chooser.querySelectorAll("input")) {
   for (const other of chooser.querySelectorAll("input")) other.checked=other===choice;
   choice.events.change();
   assert(!next.disabled); assert(screen.hidden); assert(!chooser.hidden);
   assert.equal(ceremonies,0);
   assert(passkey.hidden);
   assert.equal(requests.length,2);
   next.events.click();
   assert(!screen.hidden); assert(chooser.hidden);
   assert.equal(passkey.hidden,choice.value!=="passkey");
   assert.equal(ceremonies,0); assert.equal(requests.length,2);
   back.events.click();
   assert(screen.hidden); assert(!chooser.hidden); assert(passkey.hidden);
   assert.equal(focused,choice);
 }
 assert.equal(requests.filter(r=>r.url.includes("/setup/gate")).length,2);
 assert.equal(root.all().filter(e=>e.tag==="input"&&e.name==="code").length,0);
 const oidc=chooser.querySelectorAll("input").find(e=>e.value==="oidc");
 assert(!oidc.disabled); // configuration is possible even without environment settings
 oidc.checked=true;
 for (const other of chooser.querySelectorAll("input")) if(other!==oidc) other.checked=false;
 oidc.events.change(); next.events.click();
 const clear=root.all().find(e=>e.name==="clear_secret");
 assert.equal(Boolean(clear),STORED_SECRET);
 if (clear) {
   assert(root.all().some(e=>e.children.includes(COPIES[LOCALE].clearSecret)));
   clear.checked=true; clear.events.change();
   assert(root.all().find(e=>e.name==="secret").disabled);
 }
 const provider=root.all().find(e=>e.tag==="form"&&e.querySelectorAll("input").some(i=>i.name==="issuer"));
 await provider.onsubmit({preventDefault(){}});
 const saved=requests.find(r=>r.url.endsWith("/oidc/configure"));
 assert.equal(saved.body.clear_secret,STORED_SECRET);
 assert.equal(typeof saved.body.clear_secret,"boolean");
})().catch(error=>{console.error(error);process.exit(1)});
"""
    subprocess.run(
        ["node", "-"],
        input=f"const SOURCE={json.dumps(source)}, COPIES={json.dumps(copies)}, LOCALE={json.dumps(locale)}, "
        f"STORED_SECRET={json.dumps(stored_secret)};" + harness,
        text=True,
        check=True,
    )


def test_setup_template_has_separate_gate_and_hidden_passkey_form():
    source = (ROOT / "templates/login.html").read_text(encoding="utf-8")
    assert source.count('id="setup-code"') == 1
    assert source.index('id="setup-code"') < source.index('id="passkey"')
    assert 'id="setup-gate"' in source
    assert "{% if mode == 'setup' %}hidden{% endif %}" in source
    assert 'name="code"' in source


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required for the enrollment handler")
@pytest.mark.parametrize("phase", ["setup", "invite", "manage"])
def test_mfa_qr_and_manual_fallback_share_enrollment_lifecycle(phase):
    source = "\n".join((ROOT / "static/security.js").read_text(encoding="utf-8").splitlines()[4:])
    source = source.replace("export async function authorize", "async function authorize")
    source = source.replace(
        "if (root) render().catch(() => { root.append(status); status.textContent = copy.failed; });", ""
    )
    copies = json.loads((ROOT / "static/security-messages.json").read_text(encoding="utf-8"))
    harness = r"""
const vm=require("node:vm"), assert=require("node:assert/strict");
class Element {
 constructor(tag) { this.tag=tag; this.children=[]; }
 append(...items) { this.children.push(...items); }
 setAttribute(name,value) { this[name]=value; }
 reset() { this.resetCalled=true; }
 remove() { this.removed=true; }
 focus() {}
}
(async()=>{
 for (const locale of Object.keys(COPIES)) {
  for (const outcome of ["success","failure","expiry"]) {
   const parent=new Element("section"), form=new Element("form"); form.parentElement=parent;
   const ids={"setup-code":{value:"synthetic-key"},"setup-gate":{},
     "setup-choices":{},"setup-method-screen":{},"setup-back":{}};
   ids["setup-code"].focus=()=>{};
   let expiry, cleared=false, destination;
   const pending={state:"synthetic-state",secret:"synthetic-secret",
     uri:"otpauth://totp/synthetic",qr:"data:image/svg+xml;base64,c3ludGhldGlj"};
   const document={documentElement:{lang:locale},getElementById:id=>ids[id],
     querySelectorAll:()=>[],createElement:tag=>new Element(tag)};
   const context={document,translations:COPIES,FormData:function(){return []},
     inviteCode:"synthetic-invite",console,
     setTimeout:callback=>{expiry=callback;return 1},clearTimeout:()=>{cleared=true},
     location:{replace:url=>{destination=url}},
     fetch:async url=>url.endsWith("/settings")
       ? {ok:true,json:async()=>({step_up:true})}
       : {ok:!url.endsWith("/finish")||outcome!=="failure",
          json:async()=>url.endsWith("/begin")?pending:{}}};
   await vm.runInNewContext(
     "(async()=>{"+SOURCE+";await enrollment(FORM,PHASE);})()",
     {...context,FORM:form,PHASE});
   const panel=parent.children[0], image=panel.children.find(e=>e.tag==="img");
   assert.equal(image.src,pending.qr);
   assert.equal(image.alt,COPIES[locale].qrAlt); assert(image.alt);
   assert.equal(image.width,240); assert.equal(image.height,240);
   assert.equal(image.className,"mfa-qr");
   assert(panel.children.some(e=>e.tag==="code"&&e.textContent===pending.secret));
   assert(panel.children.some(e=>e.tag==="a"&&e.href===pending.uri));
   assert(form.hidden); assert(form.resetCalled);
   if(outcome==="expiry") expiry();
   else {
     const confirmation=panel.children.find(e=>e.tag==="form");
     await confirmation.onsubmit({preventDefault(){}});
     assert(cleared);
   }
   assert(panel.removed); // QR and manual secret leave together
   if(outcome==="success") assert.equal(destination,"/?lang="+locale);
   else assert.equal(form.hidden,false);
  }
 }
})().catch(error=>{console.error(error);process.exit(1)});
"""
    subprocess.run(
        ["node", "-"],
        input=f"const SOURCE={json.dumps(source)}, COPIES={json.dumps(copies)}, PHASE={json.dumps(phase)};"
        + harness,
        text=True,
        check=True,
    )
