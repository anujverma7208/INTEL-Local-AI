"""Typed-only Deep Research workspace and local KaTeX PDF exporter.
The report renderer escapes model and webpage text; it never executes it.
"""
from datetime import datetime
from html import escape
from pathlib import Path
import os
import re
import shutil
import threading
import time
import uuid

from PySide6.QtCore import Qt, Signal, QTimer, QUrl, QMarginsF
from PySide6.QtGui import QDesktopServices, QPageSize, QPageLayout, QColor
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QComboBox, QProgressBar, QFileDialog, QMessageBox, QSplitter
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings

ROOT=Path(__file__).resolve().parent
ASSETS=ROOT/"assets"
REPORTS=ROOT/"data"/"research_reports"
_MATH=re.compile(r"\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|(?<![\\$])\$(?!\$)(?:\\.|[^$\n])+?(?<!\\)\$(?!\$)")
_CITE=re.compile(r"\[(\d{1,3})\]")

def render_body(text,source_ids):
    """Small Markdown subset: headings, paragraphs, lists, inline emphasis,
    code and tables. Protect LaTeX before markup parsing. No raw HTML/images
    or arbitrary model-created web links are interpreted.
    """
    text=str(text or "").replace("\r\n","\n")
    prefix="INTELMATH"+uuid.uuid4().hex
    maths={}
    def preserve(m):
        token=prefix+str(len(maths))+"END"
        raw=m.group()
        display=raw.startswith(("$$","\\["))
        maths[token]=(raw,display)
        return "\n\n"+token+"\n\n" if display else token
    # Fenced code is kept literal, even if it contains a dollar sign.
    parts=re.split(r"(?ms)(^\s*```[^\n]*\n.*?^\s*```\s*$)",text)
    out=[];paragraph=[];listing=None
    def inline(value):
        value=escape(value)
        value=re.sub(r"\*\*([^*\n]+)\*\*",r"<strong>\1</strong>",value)
        value=re.sub(r"`([^`\n]+)`",r"<code>\1</code>",value)
        value=_CITE.sub(lambda m:f'<a class="citation" href="#source-{int(m.group(1))}">[{int(m.group(1))}]</a>'
                        if int(m.group(1)) in source_ids else '<span class="missing">[unverified citation]</span>',value)
        for token,(raw,display) in maths.items():
            value=value.replace(token,escape(raw))
        return value
    def flush():
        if paragraph:
            out.append("<p>"+inline(" ".join(paragraph))+"</p>");paragraph.clear()
    def close_list():
        nonlocal listing
        if listing:out.append("</"+listing+">");listing=None
    for part in parts:
        if not part:continue
        if part.lstrip().startswith("```") and part.rstrip().endswith("```"):
            flush();close_list()
            code="\n".join(part.strip().splitlines()[1:-1])
            out.append("<pre><code>"+escape(code)+"</code></pre>")
            continue
        part=_MATH.sub(preserve,part)
        lines=part.splitlines();i=0
        while i<len(lines):
            line=lines[i].strip();i+=1
            if not line:
                flush();close_list();continue
            if line in maths and maths[line][1]:
                flush();close_list()
                out.append('<div class="display-math">'+escape(maths[line][0])+'</div>');continue
            if line.startswith("|") and i<len(lines) and re.match(r"^\s*\|?\s*:?-{3,}",lines[i]):
                flush();close_list()
                cols=[x.strip() for x in line.strip("|").split("|")]
                if len(cols)>6:paragraph.append(line);continue
                i+=1;rows=[]
                while i<len(lines) and lines[i].strip().startswith("|"):
                    row=[x.strip() for x in lines[i].strip().strip("|").split("|")];i+=1
                    if len(row)==len(cols):rows.append(row)
                out.append('<table><thead><tr>'+''.join('<th>'+inline(c)+'</th>' for c in cols)+'</tr></thead><tbody>'+
                           ''.join('<tr>'+''.join('<td>'+inline(c)+'</td>' for c in row)+'</tr>' for row in rows)+'</tbody></table>')
                continue
            head=re.match(r"^#{1,6}\s+(.+)$",line)
            if head:
                flush();close_list();out.append("<h3>"+inline(head.group(1))+"</h3>");continue
            item=re.match(r"^([-*+] |\d+[.)]\s+)(.+)$",line)
            if item:
                flush();kind="ol" if item.group(1)[0].isdigit() else "ul"
                if listing!=kind:close_list();listing=kind;out.append("<"+kind+">")
                out.append("<li>"+inline(item.group(2))+"</li>");continue
            if re.fullmatch(r"[-*_]{3,}",line):
                flush();close_list();continue
            close_list();paragraph.append(line)
        flush();close_list()
    return "".join(out)

_STYLE=r"""
*{box-sizing:border-box}html,body{margin:0;color:#182435;background:#e7ecf2;font-family:"Segoe UI",Arial,sans-serif}
main{max-width:850px;margin:24px auto;background:#fff;padding:38px 48px 42px;box-shadow:0 4px 28px #0002}
.report-head{border-top:6px solid #136e77;padding-top:17px;padding-bottom:18px;border-bottom:1px solid #d7e2e5}
.signature{font-size:10pt;letter-spacing:.14em;font-weight:700;color:#146c74;margin-bottom:12px}
h1{font-size:27pt;line-height:1.12;letter-spacing:-.025em;margin:0 0 12px;overflow-wrap:anywhere;color:#10273f}
.meta{font-size:9pt;color:#53697c;line-height:1.45}
.metrics{display:flex;gap:20px;margin:17px 0 6px;flex-wrap:wrap}
.metric{min-width:100px;color:#435768;font-size:9pt}
.metric strong{display:block;font-size:19pt;line-height:1.15;color:#126d76}
.summary{background:#eff7f7;border-left:4px solid #16818a;padding:15px 18px;margin:21px 0;break-inside:auto}
.summary h2{margin-top:0}
h2{color:#17374e;font-size:16pt;line-height:1.22;margin:26px 0 10px;border-bottom:1px solid #cddbe2;padding-bottom:7px;break-after:avoid}
h3{font-size:12pt;color:#24586a;line-height:1.35;margin:15px 0 5px;break-after:avoid}
p,li,td,th{font-size:10.9pt;line-height:1.53}p{margin:6px 0 12px;orphans:3;widows:3;overflow-wrap:anywhere}
ul,ol{margin:5px 0 12px;padding-left:24px}li{margin:3px 0;orphans:2;widows:2}
a{color:#08737c;text-decoration:none}.citation{font-size:.88em;font-weight:650;white-space:nowrap}
.contents{padding:0 0 12px;border-bottom:1px solid #dce5e8}.contents a{display:block;font-size:10.5pt;margin:4px 0}
.display-math{margin:10px 0;max-width:100%;overflow:auto;break-inside:avoid}
.katex-display{margin:.65em 0!important;overflow-x:auto;overflow-y:hidden}
.katex{font-size:1.02em}.katex-display>.katex{white-space:normal}
table{width:100%;border-collapse:collapse;margin:12px 0;table-layout:fixed}
thead{display:table-header-group}tr{break-inside:avoid}th,td{padding:8px;border:1px solid #d2dfe3;text-align:left;vertical-align:top;overflow-wrap:anywhere;font-size:9.5pt}
th{background:#e5f1f2;color:#17374e}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:9pt;background:#eef1f5;padding:12px;border-radius:6px;break-inside:auto}
code{font-family:Consolas,monospace;background:#eef1f5;font-size:.92em}
.note{font-size:9pt;color:#657381;background:#f2f5f6;padding:8px 12px;margin:8px 0 12px}
.warning{font-size:9pt;color:#834200;background:#fff2d8;padding:8px 12px;margin:8px 0 12px}
.source{border-bottom:1px solid #e1e8eb;padding:12px 0;break-inside:avoid;overflow-wrap:anywhere}
.source-title{font-weight:650;font-size:10.7pt;line-height:1.4}.source-url{font-size:9pt;word-break:break-all}.source-status{font-size:9pt;color:#52697b;margin-top:3px}
footer{border-top:2px solid #cbdcdf;margin-top:26px;padding-top:12px;color:#52697b;font-size:9pt;line-height:1.45}
.missing{color:#9b4c13;font-size:.9em}
@page{size:A4;margin:16mm}
@media print{html,body{background:white}main{max-width:none;padding:0;margin:0;box-shadow:none}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}.display-math,.katex-display{overflow:visible}}
@media(max-width:660px){main{margin:0;padding:23px 19px}h1{font-size:22pt}}
"""

_REPORT_JS=r"""
window.__intelReportStatus={ready:false,katex:false,errors:0,wide:0};
(async function(){
 const status=window.__intelReportStatus;
 try{
  const css=document.querySelector('link[rel="stylesheet"]');
  if(typeof renderMathInElement==="function" && typeof katex==="object" && css && css.sheet){
   status.katex=true;
   renderMathInElement(document.querySelector("main"),{
    delimiters:[{left:"$$",right:"$$",display:true},{left:"\\[",right:"\\]",display:true},
                {left:"\\(",right:"\\)",display:false},{left:"$",right:"$",display:false}],
    throwOnError:false,trust:false,strict:"warn",ignoredTags:["script","noscript","style","textarea","pre","code"],
    errorCallback:function(){status.errors++}
   });
   status.errors+=document.querySelectorAll(".katex-error").length;
  }
  if(document.fonts && document.fonts.ready)await document.fonts.ready;
  // Scale display equations that would exceed an A4 text column. Do not
  // force a horizontal scrollbar into the printed report.
  document.querySelectorAll(".katex-display > .katex").forEach(function(el){
    const host=el.parentElement;
    const available=Math.min(host.clientWidth,650);
    const need=el.scrollWidth;
    if(need>available && available>0){
      const factor=Math.max(.64,available/need);
      el.style.fontSize=factor+"em";
      if(need*factor>available+4)status.wide++;
    }
  });
 }catch(e){status.errors++}
 status.ready=true;
 const warning=document.getElementById("math-warning");
 if(warning){
  if(!status.katex){warning.hidden=false;warning.textContent="Local KaTeX assets were unavailable. Mathematical notation may remain as LaTeX.";}
  else if(status.errors||status.wide){warning.hidden=false;warning.textContent="Some equations could not be rendered or may exceed the print width. Verify notation and layout.";}
  else warning.hidden=true;
 }
})()
"""

def report_html(report):
    sources=report["sources"];sections=report["sections"];ids={int(c["id"]) for c in sources}
    topic=escape(report["topic"]);stamp=escape(report["created"].replace("T"," "))
    body=['<main><header class="report-head"><div class="signature">INTEL / DEEP RESEARCH</div>',
          f'<h1>{topic}</h1><div class="meta">Local 4B synthesis · Public web evidence · {stamp}</div>',
          f'<div class="metrics"><div class="metric"><strong>{len(sources)}</strong>Source records</div><div class="metric"><strong>{report["read_count"]}</strong>Pages / PDF excerpts read</div><div class="metric"><strong>{len(sections)}</strong>Research sections</div></div></header>',
          '<section class="summary"><h2>Executive summary</h2>',
          render_body(report["summary"],ids)]
    if report.get("summary_invalid") or not report.get("summary_cited"):
        body.append('<p class="note">Summary citations need review against the source list.</p>')
    body.append('</section><nav class="contents"><h3>Contents</h3>')
    for i,section in enumerate(sections,1):
        body.append(f'<a href="#section-{i}">{i}. {escape(section["title"])}</a>')
    body.append('<a href="#method">Research method and limitations</a><a href="#sources">References</a></nav>')
    for i,section in enumerate(sections,1):
        body.append(f'<section id="section-{i}"><h2>{i}. {escape(section["title"])}</h2>')
        body.append(render_body(section["body"],ids))
        if not section.get("cited") or section.get("invalid"):
            body.append('<p class="note">Evidence note: the model did not supply fully validated citation identifiers for this section. Check claims manually.</p>')
        body.append('</section>')
    body.append('<section id="method"><h2>Research method and limitations</h2>')
    body.append(f'<p>INTEL planned {len(sections)} research sections, ran {len(report["queries"])} public search queries and analyzed bounded excerpts from {len(sources)} sources. {report["read_count"]} pages or public PDF excerpts could be read; the remaining records use search snippets. The model synthesized sections locally and checked citation identifiers. This does not independently verify every claim or constitute a systematic literature review.</p>')
    body.append('<p>Search coverage may be incomplete; paywalls, unavailable pages, PDF extraction limits and model errors can affect conclusions. Check linked primary sources before relying on numerical results, equations or consequential claims.</p>')
    body.append('<h3>Search queries</h3><ul>'+''.join('<li>'+escape(q)+'</li>' for q in report["queries"])+'</ul></section>')
    body.append('<section id="sources"><h2>References</h2>')
    for c in sources:
        url=str(c["url"])
        if not url.startswith(("https://","http://")):continue
        body.append(f'<div class="source" id="source-{c["id"]}"><div class="source-title">[{c["id"]}] {escape(c["title"])}</div>'
                    f'<a class="source-url" href="{escape(url,quote=True)}">{escape(url)}</a>'
                    f'<div class="source-status">{escape(c["domain"])} · {escape(c["status"])}</div></div>')
    body.append('</section><p class="warning" id="math-warning" hidden></p><footer>Generated by INTEL. Review the cited literature and verify any mathematical derivations before academic use.</footer></main>')
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\' file:; style-src \'unsafe-inline\' file:; font-src file: data:; img-src data:;">'
            '<link rel="stylesheet" href="katex/katex.min.css"><script src="katex/katex.min.js"></script>'
            '<script src="katex/contrib/mhchem.min.js"></script><script src="katex/contrib/auto-render.min.js"></script>'
            '<style>'+_STYLE+'</style></head><body>'+''.join(body)+'<script>'+_REPORT_JS+'</script></body></html>')

class _ReportPage(QWebEnginePage):
    def acceptNavigationRequest(self,url,navigation_type,is_main_frame):
        if navigation_type==QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            if url.scheme() in ("https","http") and url.host():
                QDesktopServices.openUrl(url);return False
            if re.fullmatch(r"(?:source-\d+|section-\d+|sources|method)",url.fragment()):
                return True
            return False
        return url.scheme() in ("data","file","about","qrc")

class ResearchDialog(QDialog):
    start_requested=Signal(str,str,object)
    state_changed=Signal(bool)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setWindowTitle("INTEL | Deep Research")
        self.resize(1230,790);self.setMinimumSize(800,570)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.running=False;self.rendering=False;self.cancel_event=None
        self.report=None;self.pdf_path=None;self._pending_pdf=None;self._render_started=0.
        self._pdf_started=0.
        self._build()
        self._poll=QTimer(self);self._poll.setInterval(220);self._poll.timeout.connect(self._check_render)
        self._clock=QTimer(self);self._clock.setInterval(1000);self._clock.timeout.connect(self._update_clock)
        self._started=0.
        self.setStyleSheet("""
          QDialog{background:#0c1420;color:#e5eef5} QWidget#Tools{background:#121f2e;border-radius:12px}
          QLabel{color:#dceaf0;font-family:'Segoe UI';font-size:13px}
          QLabel#ResearchTitle{font-size:27px;font-weight:650;color:#a1e7e1}
          QLabel#ResearchMuted{color:#a9becd}
          QPlainTextEdit,QComboBox{background:#0b1621;color:#eef5fb;border:1px solid #304a5a;border-radius:8px;padding:8px;font-size:13px}
          QPushButton{background:#203747;color:#eaf6fa;border:1px solid #3c5968;border-radius:8px;padding:10px;font-weight:600}
          QPushButton:hover{border-color:#7fdbd5} QPushButton#ResearchStart{background:#82e1d5;color:#10232b}
          QPushButton:disabled{background:#182530;color:#718491;border-color:#263848}
          QProgressBar{border:0;background:#243a49;border-radius:4px;color:#e6f8f6;text-align:center;height:8px}
          QProgressBar::chunk{background:#74dfd1;border-radius:4px}
        """)

    def _build(self):
        outer=QVBoxLayout(self);outer.setContentsMargins(16,13,16,16);outer.setSpacing(11)
        top=QHBoxLayout();head=QVBoxLayout()
        title=QLabel("Deep Research");title.setObjectName("ResearchTitle");head.addWidget(title)
        subtitle=QLabel("Typed research only · microphone and spoken replies paused");subtitle.setObjectName("ResearchMuted");head.addWidget(subtitle)
        top.addLayout(head);top.addStretch()
        close=QPushButton("Back to INTEL");close.clicked.connect(self.close);top.addWidget(close);outer.addLayout(top)
        split=QSplitter(Qt.Orientation.Horizontal);outer.addWidget(split,1)
        controls=QWidget();controls.setObjectName("Tools");layout=QVBoxLayout(controls);layout.setContentsMargins(14,15,14,15);layout.setSpacing(9)
        label=QLabel("Research question");layout.addWidget(label)
        self.topic=QPlainTextEdit();self.topic.setPlaceholderText("e.g. Explain density functional theory, derive the Kohn–Sham equations, and discuss applications in computational chemistry.")
        self.topic.setAccessibleName("Public research question");self.topic.setMinimumHeight(112);self.topic.setMaximumHeight(154);layout.addWidget(self.topic)
        depth_label=QLabel("Research depth");layout.addWidget(depth_label)
        self.depth=QComboBox();self.depth.addItem("Deep · 5 sections / up to 12 sources","deep");self.depth.addItem("Focused · 3 sections / up to 7 sources","focused");layout.addWidget(self.depth)
        disclaimer=QLabel("Only the typed public topic and generated search phrases are sent to the search provider. Reports are generated locally.");disclaimer.setWordWrap(True);disclaimer.setObjectName("ResearchMuted");layout.addWidget(disclaimer)
        row=QHBoxLayout()
        self.start_button=QPushButton("Start research");self.start_button.setObjectName("ResearchStart");self.start_button.clicked.connect(self.start)
        self.cancel_button=QPushButton("Cancel");self.cancel_button.setEnabled(False);self.cancel_button.clicked.connect(self.cancel)
        row.addWidget(self.start_button,1);row.addWidget(self.cancel_button);layout.addLayout(row)
        self.progress=QProgressBar();self.progress.setRange(0,100);self.progress.setTextVisible(False);layout.addWidget(self.progress)
        self.status=QLabel("Ready for a research question.");self.status.setWordWrap(True);layout.addWidget(self.status)
        self.clock=QLabel("Elapsed: —");self.clock.setObjectName("ResearchMuted");layout.addWidget(self.clock)
        self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setPlaceholderText("Research activity appears here.");self.log.document().setMaximumBlockCount(90);layout.addWidget(self.log,1)
        self.open_button=QPushButton("Open generated PDF");self.open_button.setEnabled(False);self.open_button.clicked.connect(self.open_pdf);layout.addWidget(self.open_button)
        self.copy_button=QPushButton("Save PDF copy…");self.copy_button.setEnabled(False);self.copy_button.clicked.connect(self.save_copy);layout.addWidget(self.copy_button)
        self.retry_button=QPushButton("Retry PDF export");self.retry_button.setEnabled(False);self.retry_button.clicked.connect(self.retry_pdf);layout.addWidget(self.retry_button)
        split.addWidget(controls)
        self.preview=QWebEngineView();self.preview.setPage(_ReportPage(self.preview))
        self.preview.page().setBackgroundColor(QColor("#e7ecf2"))
        self.preview.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,False)
        self.preview.loadFinished.connect(self._loaded)
        self.preview.pdfPrintingFinished.connect(self._printed)
        self.preview.setHtml('<!doctype html><html><body style="background:#e7ecf2;font-family:Segoe UI,Arial;color:#42596d;padding:45px"><h2>Research report</h2><p>Your completed report, rendered equations and references will appear here.</p></body></html>')
        split.addWidget(self.preview);split.setStretchFactor(0,0);split.setStretchFactor(1,1);split.setSizes([350,850])

    def _set_busy(self,value):
        self.running=bool(value);self.start_button.setEnabled(not value and not self.rendering)
        self.topic.setEnabled(not value);self.depth.setEnabled(not value)
        self.cancel_button.setEnabled(value)
        self.state_changed.emit(value)

    def start(self):
        if self.running or self.rendering:return
        topic=self.topic.toPlainText().strip()
        if not 5<=len(topic)<=800:
            self.status.setText("Enter a public topic between 5 and 800 characters.");return
        self.report=None;self.pdf_path=None;self._pending_pdf=None
        self.open_button.setEnabled(False);self.copy_button.setEnabled(False);self.retry_button.setEnabled(False)
        self.log.clear();self.log.appendPlainText("YOU · "+topic)
        self.progress.setValue(0);self.status.setText("Planning research…")
        self._started=time.monotonic();self._clock.start()
        self.cancel_event=threading.Event();self._set_busy(True)
        self.start_requested.emit(topic,str(self.depth.currentData()),self.cancel_event)

    def cancel(self):
        if self.running and self.cancel_event:
            self.cancel_event.set();self.cancel_button.setEnabled(False)
            self.status.setText("Cancelling after the current search or model step…")

    def _update_clock(self):
        if self._started:
            seconds=int(time.monotonic()-self._started)
            self.clock.setText(f"Elapsed: {seconds//60:02d}:{seconds%60:02d}")
        if self.rendering:
            if self._pending_pdf is not None and time.monotonic()-self._pdf_started>90:
                self._export_failed("PDF export timed out. A delayed file may still appear in the reports folder; retry export if needed.")
            elif self._pending_pdf is None and time.monotonic()-self._render_started>25:
                self._export_failed("Report rendering timed out. Retry PDF export.")

    def on_progress(self,data):
        if not self.running:return
        total=max(1,int(data.get("total",1)));done=int(data.get("done",0))
        self.progress.setValue(min(100,round(done/total*100)))
        detail=str(data.get("detail",""))
        if not self.cancel_event.is_set():
            self.status.setText(str(data.get("stage","Working"))+" · "+detail)
        self.log.appendPlainText(str(data.get("stage","Working"))+" · "+detail)

    def on_result(self,report):
        if not self.running:return
        if self.cancel_event and self.cancel_event.is_set():self.on_cancelled();return
        self.report=report;self.rendering=True;self._set_busy(False)
        self.progress.setValue(100);self.status.setText("Rendering report and equations…")
        self.log.appendPlainText("INTEL · Research synthesis complete. Preparing PDF.")
        self._render_started=time.monotonic()
        self.preview.setHtml(report_html(report),QUrl.fromLocalFile(str(ASSETS)+os.sep))

    def on_failed(self,message):
        self._set_busy(False);self.rendering=False;self.start_button.setEnabled(True)
        self._clock.stop();self.status.setText(str(message));self.log.appendPlainText("Research stopped · "+str(message))

    def on_cancelled(self):
        self.on_failed("Research cancelled. No incomplete PDF was created.")

    def _loaded(self,ok):
        if not self.rendering or not self.report:return
        if not ok:
            self._export_failed("Report view failed to load. Retry export.");return
        self._poll.start()

    def _check_render(self):
        if not self.rendering or self._pending_pdf is not None:return
        if time.monotonic()-self._render_started>18:
            self._poll.stop();self._export_failed("Report rendering timed out. Retry PDF export.");return
        self.preview.page().runJavaScript("JSON.stringify(window.__intelReportStatus || {})",self._render_status)

    def _render_status(self,raw):
        if not self.rendering or self._pending_pdf is not None:return
        import json
        try:status=json.loads(raw or "{}")
        except (TypeError,ValueError):return
        if not status.get("ready"):return
        self._poll.stop()
        if not status.get("katex"):
            self.log.appendPlainText("KaTeX unavailable: PDF may contain raw notation. Check assets/katex.")
        elif status.get("errors") or status.get("wide"):
            self.log.appendPlainText("Some equations require manual review.")
        self._begin_pdf()

    def _begin_pdf(self):
        try:
            REPORTS.mkdir(parents=True,exist_ok=True)
            slug=re.sub(r"[^a-zA-Z0-9]+","_",str(self.report["topic"])).strip("_")[:72] or "Research"
            date=datetime.now().strftime("%Y%m%d_%H%M%S")
            path=REPORTS/f"INTEL_{slug}_{date}_{uuid.uuid4().hex[:5]}.pdf"
            self._pending_pdf=path;self._pdf_started=time.monotonic()
            self.status.setText("Exporting A4 PDF…")
            page=QPageLayout(QPageSize(QPageSize.PageSizeId.A4),QPageLayout.Orientation.Portrait,
                             QMarginsF(16,16,16,16),QPageLayout.Unit.Millimeter)
            self.preview.printToPdf(str(path),page)
        except Exception as exc:
            self._export_failed("PDF export failed: "+str(exc))

    def _printed(self,path,success):
        if self._pending_pdf is None:return
        if os.path.normcase(os.path.abspath(path))!=os.path.normcase(os.path.abspath(self._pending_pdf)):return
        target=self._pending_pdf;self._pending_pdf=None
        if not success or not target.is_file() or target.stat().st_size<100:
            try:target.unlink(missing_ok=True)
            except OSError:pass
            self._export_failed("PDF export did not complete. Retry PDF export.");return
        self.pdf_path=target;self.rendering=False;self._clock.stop()
        self.status.setText("Research completed · PDF saved.")
        self.log.appendPlainText("PDF: "+str(target))
        self.open_button.setEnabled(True);self.copy_button.setEnabled(True);self.start_button.setEnabled(True)

    def _export_failed(self,message):
        self._poll.stop();self._clock.stop()
        self.rendering=False;self._pending_pdf=None;self.start_button.setEnabled(True)
        self.retry_button.setEnabled(self.report is not None)
        self.status.setText(message);self.log.appendPlainText(message)

    def retry_pdf(self):
        if self.running or self.rendering or not self.report:return
        self.retry_button.setEnabled(False);self.start_button.setEnabled(False)
        self.rendering=True;self._render_started=time.monotonic()
        self._clock.start()
        self.preview.setHtml(report_html(self.report),QUrl.fromLocalFile(str(ASSETS)+os.sep))

    def open_pdf(self):
        if self.pdf_path and self.pdf_path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.pdf_path)))

    def save_copy(self):
        if not self.pdf_path or not self.pdf_path.is_file():return
        path,_=QFileDialog.getSaveFileName(self,"Save research PDF",str(self.pdf_path),"PDF document (*.pdf)")
        if path:
            if not path.lower().endswith(".pdf"):path+=".pdf"
            try:
                if Path(path).resolve()!=self.pdf_path.resolve():shutil.copy2(self.pdf_path,path)
                self.status.setText("PDF copy saved.")
            except OSError as exc:QMessageBox.warning(self,"Save failed",str(exc))

    def closeEvent(self,event):
        if self.running:
            if QMessageBox.question(self,"Cancel research?","Cancel the research? The current search or model step must finish first.",
                  QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
                self.cancel()
            event.ignore();return
        if self.rendering:
            self.status.setText("Wait for PDF export to finish before closing this workspace.")
            event.ignore();return
        super().closeEvent(event)

    def reject(self):
        # Escape follows the same cancellation/printing rules as the close X.
        if self.running:self.cancel();return
        if self.rendering:return
        super().reject()
