"""Read-only transcript with local KaTeX and safe, clickable research cards."""
import json
import time
import os
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

# All source text is inserted using textContent. Website JavaScript or HTML is
# never loaded in this transcript, and image bytes are bounded local previews.
_HTML=r"""<!doctype html>
<html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' file:; style-src 'unsafe-inline' file:; font-src file: data:; img-src data:;">
<link rel="stylesheet" href="katex/katex.min.css">
<script src="katex/katex.min.js"></script>
<script src="katex/contrib/auto-render.min.js"></script>
<script src="katex/contrib/mhchem.min.js"></script>
<style>
:root{--background:#0a111b;--panel:#111d2d;--card:#19293a;--border:#2b4054;--accent:#91e7e3}
*{box-sizing:border-box}html,body{margin:0;background:var(--background);color:#eaf1f6;font-family:"Segoe UI",Arial,sans-serif;font-size:14px}
#transcript{padding:15px 17px 22px}article{padding:14px 16px;border:1px solid var(--border);border-radius:15px;background:var(--panel);margin:0 0 14px}
article.user{background:var(--card);margin-left:24px}header{color:var(--accent);font-size:11px;text-transform:uppercase;letter-spacing:.09em;font-weight:600;margin-bottom:9px}
.message{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.55}
.sources{margin:12px 0 0;border-top:1px solid var(--border);padding-top:12px}
.source-heading{font-size:13px;font-weight:650;margin-bottom:3px}.source-subtitle{font-size:11px;color:#a3b2c2;margin-bottom:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:9px}
.source{display:block;border:1px solid var(--border);border-radius:13px;background:var(--card);color:#eaf1f6;text-decoration:none;overflow:hidden}
.source:hover{border-color:var(--accent)}.preview{height:86px;background:var(--background);display:flex;align-items:center;justify-content:center;color:var(--accent);font-size:21px;font-weight:650}
.preview img{width:100%;height:100%;object-fit:cover}.preview.icon img{width:42px;height:42px;object-fit:contain}
.meta{padding:9px 10px;min-height:89px}.domain{font-size:10px;color:#adbecd;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
.title{font-size:13px;font-weight:650;line-height:1.35;margin:5px 0 7px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.badge{font-size:10px;color:var(--accent);padding:3px 6px;border:1px solid var(--border);border-radius:6px}
::-webkit-scrollbar{width:7px}::-webkit-scrollbar-thumb{background:var(--border);border-radius:8px}
@media(max-width:430px){.cards{grid-template-columns:1fr}.preview{height:100px}}
</style></head><body><main id="transcript"></main><script>
const root=document.getElementById("transcript");
function node(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e}
function bottom(){window.scrollTo(0,document.body.scrollHeight)}
function addMessage(speaker,text,stamp){
  const entry=node("article",speaker==="YOU"?"user":"");
  entry.append(node("header","",speaker+"  /  "+stamp));
  const message=node("div","message",text);entry.append(message);root.append(entry);
  if(typeof renderMathInElement==="function"){try{renderMathInElement(message,{delimiters:[
    {left:"\\(",right:"\\)",display:false},{left:"\\[",right:"\\]",display:true},
    {left:"$$",right:"$$",display:true}],throwOnError:false});}catch(e){}}
  while(root.children.length>100)root.firstChild.remove();bottom();
}
function addSources(sources){
  if(!Array.isArray(sources)||!sources.length)return;
  const target=root.lastElementChild;if(!target)return;
  const section=node("section","sources");
  const read=sources.filter(c=>c.status==="Page read").length;
  section.append(node("div","source-heading","Research sources"));
  section.append(node("div","source-subtitle",read+" of "+sources.length+" pages read • click a source to open it"));
  const cards=node("div","cards");
  sources.slice(0,5).forEach((c,i)=>{
    let url;try{url=new URL(c.url);if(!["https:","http:"].includes(url.protocol)||url.username||url.password)return}catch(e){return}
    const link=node("a","source");link.href=url.href;link.target="_self";link.rel="noopener noreferrer";
    const preview=node("div","preview"+(c.image_kind==="Site icon"?" icon":""));
    if(typeof c.image==="string"&&/^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(c.image)&&c.image.length<650000){
      const img=node("img");img.src=c.image;img.alt="Website-provided preview";preview.append(img);
    }else preview.textContent=String(c.domain||"Web").slice(0,2).toUpperCase();
    link.append(preview);
    const meta=node("div","meta");meta.append(node("div","domain","["+String(i+1)+"]  "+String(c.domain||"Public website")));
    meta.append(node("div","title",String(c.title||"Source")));meta.append(node("span","badge",String(c.status||"Source")));
    link.append(meta);cards.append(link);
  });
  section.append(cards);target.append(section);bottom();
}
function setTint(colors){for(const k of ["background","panel","card","border","accent"]){if(/^#[0-9a-f]{6}$/i.test(colors[k]||""))document.documentElement.style.setProperty("--"+k,colors[k]);}}
function clearChat(){root.replaceChildren()}
</script></body></html>"""


class _LocalPage(QWebEnginePage):
    def acceptNavigationRequest(self,url,navigation_type,is_main_frame):
        if navigation_type==QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            if url.scheme().lower() in ("http","https") and url.host():
                QDesktopServices.openUrl(url)
            return False
        return url.scheme().lower() in ("data","file","about","qrc")


class MathChat(QWebEngineView):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.loaded=False
        self.pending=[]
        self.tint=None
        self.setPage(_LocalPage(self))
        self.page().setBackgroundColor(QColor("#0a111b"))
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,False)
        self.loadFinished.connect(self.on_loaded)
        assets=Path(__file__).resolve().parent/"assets"
        self.setHtml(_HTML,QUrl.fromLocalFile(str(assets)+os.sep))

    def on_loaded(self,success):
        self.loaded=bool(success)
        if not success:
            print("[INTEL:TRANSCRIPT] Renderer failed to load.")
            return
        if self.tint:
            self.set_tint(self.tint)
        for command,args in self.pending:
            self._dispatch(command,*args)
        self.pending.clear()

    def _dispatch(self,command,*args):
        if not self.loaded:
            self.pending.append((command,args))
            return
        script=command+"("+",".join(json.dumps(a,ensure_ascii=True) for a in args)+");"
        self.page().runJavaScript(script)

    def add_message(self,speaker,text):
        self._dispatch("addMessage",str(speaker),str(text),time.strftime("%H:%M:%S"))

    def add_sources(self,sources):
        self._dispatch("addSources",list(sources or [])[:5])

    def set_tint(self,colors):
        self.tint=dict(colors)
        if self.loaded:
            self._dispatch("setTint",self.tint)

    def clear(self):
        self.pending.clear()
        if self.loaded:
            self._dispatch("clearChat")
