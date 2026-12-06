"""Exercise the shipped chooser handler without substituting its logic."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required for the real chooser handler")
@pytest.mark.parametrize("locale", ["en", "nl", "de", "fr", "es", "it"])
def test_setup_chooser_requires_one_key_and_never_launches_passkey_implicitly(locale):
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
 getElementById:id=>ids[id],
 createElement:tag=>new Element(tag),
 createTextNode:text=>text,
};
const fetch=async (url, options)=>{
 if (!options?.method) return {json:async()=>({password:true,oidc:false})};
 const body=JSON.parse(options.body); requests.push({url,body});
 const ok=body.code==="synthetic-valid-key";
 return {ok,json:async()=>ok
   ? {state:"synthetic-grant",configuration:{issuer:"",client_id:"",callback:"https://app.invalid/api/auth/oidc/callback"}}
   : {error:"setup_bad_code"}};
};
const context={document,fetch,translations:COPIES,window:{isSecureContext:true},
 supported:()=>true,ceremony:async()=>{ceremonies++},errorMessage:()=>"",
 inviteCode:null,loginTarget:()=>"/",console};
(async()=>{
 await vm.runInNewContext("(async()=>{"+SOURCE+"; await render();})()",context);
 const chooser=root.children.find(e=>e.tag==="fieldset");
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
   choice.events.change();
   assert.equal(ceremonies,0);
   assert.equal(passkey.hidden,choice.value!=="passkey");
 }
 assert.equal(requests.filter(r=>r.url.includes("/setup/gate")).length,2);
 assert.equal(root.all().filter(e=>e.tag==="input"&&e.name==="code").length,0);
 const oidc=chooser.querySelectorAll("input").find(e=>e.value==="oidc");
 assert(!oidc.disabled); // configuration is possible even without environment settings
})().catch(error=>{console.error(error);process.exit(1)});
"""
    subprocess.run(
        ["node", "-"],
        input=f"const SOURCE={json.dumps(source)}, COPIES={json.dumps(copies)}, LOCALE={json.dumps(locale)};"
        + harness,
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
