/* research_brain: slides (```slides blocks; app/slides.py and app/slides_design.py make them).
 *
 * The AI (any agent) writes a short JSON outline; the server plans the deck (a key number becomes a big-number
 * slide, steps a process, rows a table, a long list two slides; a title, agenda, references and closing slide are
 * added when missing) and draws every slide as primitives in the chosen theme. This page draws the same
 * primitives, so the preview is the file: Lab, Conference, Minimal and Paper themes, or your own PowerPoint
 * template (then the deck is made from the template file and each slide read back from that .pptx: drawFromFile).
 *
 * Click a slide to edit the outline slide it came from (title, points, layout, notes); slides the app added say so
 * and follow the deck. Edits are kept in the answer (rb:block-repaired, static/app.js). "Revise with AI" asks the
 * user's AI agent; "Download .pptx" saves a real PowerPoint file with the answer's figures in it. Export saves the
 * deck as a PDF (one slide per page) or as a handout (app/slides_pdf.py draws both from the same primitives).
 *
 * Presenter view: a second window (static/present.html) for the speaker, with the current slide, the next one, the
 * speaker notes, a timer and a countdown against the talk's time; the window with the deck shows the slides and
 * follows. The two windows talk over a BroadcastChannel (or the window handle), never the network. Where a second
 * window can't be opened (the Mac and Windows app windows, a blocked pop-up) the presenter view is shown in the one
 * window, with the slide beside the notes.
 */
(() => {
  'use strict';
  const B = () => window.RBBlocks || null;
  if (!B()) return;

  const KINDS = [['title', 'Title'], ['section', 'Section'], ['bullets', 'Bullets'], ['two-column', 'Two columns'],
    ['figure', 'Figure'], ['stat', 'Big number'], ['table', 'Table'], ['process', 'Process'],
    ['timeline', 'Timeline (dated)'], ['matrix', 'Comparison matrix'],
    ['image', 'Full-slide picture'], ['quote', 'Quote'], ['agenda', 'Agenda'], ['references', 'References'], ['closing', 'Closing'],
    ['backup', 'Backup divider']];
  // how a figure slide is arranged (app/slides_design.py figure_layout); left to the app unless the user picks one
  const FIG_LAYOUTS = [['full', 'Figure over the whole slide'], ['takeaway', 'Figure and its takeaway (70 / 30)'],
    ['assertion', 'Assertion and evidence'], ['callouts', 'Figure with points beside it']];
  const AUTO = { title: 'a title slide', agenda: 'an agenda', references: 'the references', closing: 'a closing slide', backup: 'the backup divider' };
  const PT = 100 / 960;  // a 16:9 slide is 960 pt wide: 1 pt in container width units

  const CSS = `
.sl-box{font:13px/1.4 var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);width:100%}
.sl-bar{display:flex;flex-wrap:nowrap;align-items:center;gap:6px;margin:0 0 8px}
.sl-bar .sl-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:32px;box-sizing:border-box;flex:none;white-space:nowrap}
.sl-bar .sl-btn svg{flex:none}
.sl-bar .sl-n{flex:none;white-space:nowrap;margin-right:4px}
.sl-bar .sl-look{flex:0 1 auto;min-width:0}
.sl-bar .sl-look .sl-lbl{overflow:hidden;text-overflow:ellipsis;min-width:0}
.sl-bar .sl-look .chev{opacity:.6}
.sl-bar.w1 .sl-act .sl-lbl{display:none}
.sl-bar.w1 .sl-act{width:32px;padding:0}
.sl-bar.w2 .sl-why{display:none}
.sl-bar.w3 .sl-n,.sl-bar.w3 .sl-pre{display:none}
.sl-bar .sl-n{color:var(--ink-2,#61676C)}
.sl-bar select,.sl-ed select,.sl-ed input,.sl-ed textarea,.sl-rev input{font:13px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 6px;box-sizing:border-box}
.sl-bar .sl-sp{flex:1}
.sl-btn{font:12.5px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:none;border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 9px;cursor:pointer}
.sl-btn:hover{background:color-mix(in srgb,var(--ink,#15181B) 6%,transparent)}
.sl-btn[disabled]{opacity:.5;cursor:default}
.sl-btn.sl-main{background:var(--ink,#15181B);color:var(--sheet,#F7F7F4);border-color:var(--ink,#15181B)}
.sl-strip{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:12px 10px;padding:2px 2px 8px}
.sl-more{grid-column:1/-1;justify-self:start;font:12.5px/1.4 var(--sans,system-ui,sans-serif);color:var(--machine,#4A6487);background:none;border:0;padding:4px 2px;cursor:pointer;border-radius:4px}
.sl-more:hover{text-decoration:underline}
.sl-more:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:2px}
.sl-th{min-width:0;cursor:pointer;position:relative;border-radius:4px;outline-offset:2px}
.sl-th.on{outline:2px solid var(--machine,#4A6487)}
.sl-th.sub{outline:1px dashed var(--machine,#4A6487)}
.sl-th .sl-num{display:block;margin-top:3px;font:11px var(--sans,system-ui,sans-serif);color:var(--ink-2,#61676C);font-variant-numeric:tabular-nums}
.sl-th .sl-num i{font-style:normal;opacity:.75}
.sl-slide{position:relative;width:100%;overflow:hidden;container-type:inline-size;border:1px solid var(--rule,#D5D7D1);border-radius:3px;background:#fff;box-sizing:border-box;box-shadow:0 1px 2px rgba(0,0,0,.06)}
.sl-slide .sl-bg{position:absolute;inset:0;background-size:cover;background-position:center}
.sl-slide .sl-pic{position:absolute;object-fit:contain}
.sl-slide .sl-t,.sl-slide .sl-b{position:absolute;overflow:hidden;box-sizing:border-box;z-index:2}
.sl-slide .sl-t{font-weight:600;line-height:1.1;display:flex;align-items:center;font-size:4.6cqw}
.sl-slide .sl-t.center{justify-content:center;text-align:center;font-size:6.4cqw}
.sl-slide .sl-b{font-size:2.5cqw;line-height:1.3}
.sl-slide .sl-b ul{margin:0;padding-left:1.2em}
.sl-slide .sl-b li{margin:0 0 .35em}
.sl-slide .sl-b li li{font-size:.86em;margin:.2em 0}
.sl-slide .sl-b .sl-colh{font-weight:600;margin:0 0 .3em}
.sl-slide .sl-sub{text-align:center;font-size:3cqw;opacity:.85}
.sl-slide .sl-quote{font-size:3.6cqw;font-style:italic;display:flex;flex-direction:column;justify-content:center;text-align:center}
.sl-slide .sl-quote .by{font-style:normal;font-size:2.4cqw;margin-top:.6em;opacity:.8}
.sl-slide .sl-fig{display:flex;align-items:center;justify-content:center;border:1px dashed currentColor;opacity:.75;font-size:2.4cqw}
.sl-slide .sl-fig img{max-width:100%;max-height:100%;object-fit:contain}
.sl-slide .sl-cap{position:absolute;font-size:1.9cqw;font-style:italic;text-align:center;z-index:2}
.sl-slide .sl-cite{position:absolute;left:7%;right:7%;bottom:2%;font-size:1.5cqw;opacity:.7;z-index:2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sl-slide .sp{position:absolute;box-sizing:border-box;z-index:1}
.sl-slide .sp-t{display:flex;flex-direction:column;overflow:visible;z-index:1}
.sl-slide .sp-t.m{justify-content:center}.sl-slide .sp-t.b{justify-content:flex-end}
.sl-slide .sp-p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font-kerning:normal;text-rendering:geometricPrecision}
.sl-slide .sp-p.bul{display:grid;grid-template-columns:var(--hang) 1fr}
.sl-slide .sp-p.bul>span:first-child{white-space:nowrap}
.sl-slide .sl-math{white-space:nowrap;text-rendering:auto}
.sl-slide .sl-math .katex{font-size:1.1em;line-height:1;white-space:nowrap}
.sl-slide .sl-math .katex-display{margin:0;display:inline-block}
.sl-slide .sl-math .katex svg{max-width:none;height:inherit;margin:0}
.sl-slide .sp-p.eq{display:flex;align-items:center;justify-content:center;white-space:nowrap}
.sl-slide .sp-p.eq.l{justify-content:flex-start}.sl-slide .sp-p.eq.r{justify-content:flex-end}
.sl-slide .sp-line{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible;z-index:1}
.sl-slide .sp-pic{display:flex;align-items:center;justify-content:center;z-index:1}
.sl-slide .sp-pic img{max-width:100%;max-height:100%;object-fit:contain;margin:0;border:0;border-radius:0}
.sl-slide .sp-t.ov{overflow:visible}
.sl-slide .sp-t.nw .sp-p{white-space:pre}
.sl-slide .sp-p.ox{overflow-wrap:break-word}
.sl-slide .sp-p.ox .ox-bu{display:inline-block;text-indent:0;white-space:pre;line-height:0}
/* PowerPoint joins no letters ("ti", "fi" stay two letters), so text read from a template's file doesn't either */
.sl-slide .sp-p.ox{font-variant-ligatures:none}
.sl-slide .sp-pic.ox{overflow:hidden;display:block}
.sl-slide .sp-pic.ox img{position:absolute;max-width:none;max-height:none;object-fit:fill}
.sl-slide .sp-pic.sl-fig.ox{display:flex;border:0;opacity:1}
.sl-slide .sp-pic.sl-fig.ox img{position:static;width:100%;height:100%;max-width:100%;max-height:100%;object-fit:contain}
.sl-fontnote{font-size:12px;color:var(--ink-2,#61676C);margin:0 0 8px}
.sl-slide table.sp-tab{position:absolute;border-collapse:collapse;table-layout:fixed;z-index:1}
.sl-slide table.sp-tab td,.sl-slide table.sp-tab th{padding:.35em .7em;text-align:left;vertical-align:middle;overflow:hidden;overflow-wrap:anywhere}
.sl-slide table.sp-tab.m{line-height:1.2;margin:0;display:table}
.sl-slide table.sp-tab.m td,.sl-slide table.sp-tab.m th{border:0}
.sl-slide table.sp-tab.m td,.sl-slide table.sp-tab.m th{padding:0 .8333cqw;overflow-wrap:break-word}
.sl-slide table.sp-tab td.r,.sl-slide table.sp-tab th.r{text-align:right;font-variant-numeric:tabular-nums}
.sl-th .sl-num{display:flex;align-items:center;gap:4px;overflow-wrap:normal;word-break:normal}
.sl-q{all:unset;box-sizing:border-box;margin-left:auto;display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;border-radius:50%;cursor:pointer;flex:none}
.sl-q::before{content:'';width:7px;height:7px;border-radius:50%;background:#3E8E5A;opacity:.55}
.sl-q.fair::before{background:#C08A1E;opacity:1}
.sl-q.poor::before{background:#BD3A2C;opacity:1}
.sl-q:hover{background:color-mix(in srgb,var(--ink,#15181B) 8%,transparent)}
.sl-q:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:1px}
.sl-qpop{position:absolute;z-index:5;right:0;top:100%;margin-top:2px;width:max(100%,220px);max-width:280px;box-sizing:border-box;background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:7px 9px;font:12px/1.4 var(--sans,system-ui,sans-serif);box-shadow:0 4px 14px rgba(0,0,0,.12);cursor:default}
.sl-qpop b{font-weight:600}
.sl-qpop ul{margin:4px 0 0;padding-left:1.1em}
.sl-qpop li{margin:0 0 2px}
.sl-qpop .sl-more{display:block;padding:2px 0 0}
.sl-qnote{font-size:12px;color:var(--ink-2,#61676C);margin:0 0 8px}
.sl-big{margin:4px 0 8px;max-width:720px}
.sl-auto{font-size:12px;color:var(--ink-2,#61676C);margin:0 0 8px}
.sl-ed{display:grid;grid-template-columns:110px 1fr;gap:6px 10px;align-items:start;max-width:720px;margin:0 0 6px}
.sl-ed label{color:var(--ink-2,#61676C);padding-top:5px}
.sl-ed textarea{min-height:64px;resize:vertical;width:100%}
.sl-ed input{width:100%}
.sl-acts{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 4px}
.sl-pfrow{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;min-height:28px}
.sl-pfrow .sl-pfname{font-weight:600}
.sl-pfrow .sl-pfwhy{flex-basis:100%;color:var(--red,#BD3A2C);font-size:12.5px}
.sl-pf{grid-column:1/-1;border:1px solid var(--rule,#D5D7D1);border-radius:8px;padding:10px 12px;margin:2px 0 6px;background:color-mix(in srgb,var(--ink,#15181B) 3%,transparent)}
.sl-pf h4{margin:0 0 6px;font:600 13px var(--sans,system-ui,sans-serif)}
.sl-pf .sl-pfsearch{display:flex;gap:6px;align-items:center;margin:0 0 6px}
.sl-pf .sl-pfsearch input{flex:1;min-width:0}
.sl-pf .sl-pflist{display:flex;flex-direction:column;gap:2px;max-height:190px;overflow:auto;margin:0 0 6px}
.sl-pf .sl-pflist button{all:unset;box-sizing:border-box;cursor:pointer;padding:5px 7px;border-radius:5px;font:13px var(--sans,system-ui,sans-serif)}
.sl-pf .sl-pflist button small{color:var(--ink-2,#61676C);margin-left:6px}
.sl-pf .sl-pflist button:hover,.sl-pf .sl-pflist button:focus-visible{background:color-mix(in srgb,var(--ink,#15181B) 8%,transparent)}
.sl-pf .sl-pflist button:focus-visible,.sl-pf .sl-pfthumb:focus-visible,.sl-pf .sl-pfcrop:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:1px}
.sl-pf .sl-pfgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin:0 0 8px}
.sl-pf .sl-pfthumb{all:unset;box-sizing:border-box;cursor:pointer;border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:6px;background:#fff;color:#15181B;display:flex;flex-direction:column;gap:4px;font:12px var(--sans,system-ui,sans-serif)}
.sl-pf .sl-pfthumb.on{border-color:var(--machine,#4A6487);box-shadow:0 0 0 1px var(--machine,#4A6487)}
.sl-pf .sl-pfthumb img{display:block;width:100%;height:96px;object-fit:contain}
.sl-pf .sl-pfthumb b{font-weight:600}
.sl-pf .sl-pfthumb span{color:#61676C;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.sl-pf .sl-pfnote{font-size:12.5px;color:var(--ink-2,#61676C);margin:4px 0}
.sl-pf .sl-pfpage{position:relative;display:block;width:min(100%,460px);margin:4px 0 8px;border:1px solid var(--rule,#D5D7D1);background:#fff;touch-action:none;user-select:none;-webkit-user-select:none}
.sl-pf .sl-pfpage img{display:block;width:100%;height:auto;pointer-events:none}
.sl-pf .sl-pfcrop{position:absolute;box-sizing:border-box;border:2px solid #1F5FAD;background:rgba(31,95,173,.10);cursor:move;box-shadow:0 0 0 2000px rgba(0,0,0,.28)}
.sl-pf .sl-pfpage{overflow:hidden}
.sl-pf .sl-pfcrop i{position:absolute;width:14px;height:14px;background:#fff;border:2px solid #1F5FAD;border-radius:3px;box-sizing:border-box}
.sl-pf .sl-pfcrop i[data-h=nw]{left:-8px;top:-8px;cursor:nwse-resize}.sl-pf .sl-pfcrop i[data-h=ne]{right:-8px;top:-8px;cursor:nesw-resize}
.sl-pf .sl-pfcrop i[data-h=sw]{left:-8px;bottom:-8px;cursor:nesw-resize}.sl-pf .sl-pfcrop i[data-h=se]{right:-8px;bottom:-8px;cursor:nwse-resize}
.sl-pf .sl-pfline{display:flex;flex-wrap:wrap;gap:6px 8px;align-items:center;margin:4px 0}
.sl-pf .sl-pfline input[type=text]{flex:1;min-width:180px}
.sl-pf .sl-pfline select{width:auto}
.sl-rev{display:flex;gap:6px;margin:6px 0;max-width:720px}
.sl-rev input{flex:1}
.sl-textbox{margin:0 0 8px;max-width:720px}
.sl-text-hint{font-size:12px;color:var(--ink-2,#61676C);margin:2px 0 0}
.sl-text-grid{display:grid;grid-template-columns:minmax(64px,auto) minmax(96px,1fr) 66px 78px;gap:6px 8px;align-items:center;margin:8px 0 6px}
.sl-text-h{font-size:11.5px;color:var(--ink-2,#61676C)}
.sl-text-k{color:var(--ink-2,#61676C)}
.sl-text-grid select,.sl-text-grid input{font:13px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 6px;box-sizing:border-box;min-width:0;width:100%}
.sl-text-font{display:flex;flex-direction:column;gap:4px;min-width:0}
.sl-text-size{display:flex;align-items:center;gap:4px}
.sl-text-size input{width:46px;padding:4px 4px;font-size:12.5px}
.sl-text-pt{font-size:12px;color:var(--ink-2,#61676C)}
.sl-text-note{font-size:12px;color:#9A4A12;min-height:1em}
.sl-long{font-weight:500;color:#9A4A12}
.sl-text-grid select{padding:4px 3px}
.sl-msg{color:var(--ink-2,#61676C);font-size:12px;margin:4px 0}
.sl-msg.err{color:var(--red,#BD3A2C)}
.sl-present{position:fixed;inset:0;z-index:2147483000;background:#0B0C0E;display:flex;flex-direction:column;align-items:center;justify-content:center;outline:none}
.sl-present .sl-stage{position:relative;box-shadow:0 10px 40px rgba(0,0,0,.5)}
.sl-present .sl-stage .sl-slide{width:100%;border:0;border-radius:0;cursor:pointer}
.sl-present .sl-pbar{position:absolute;left:0;right:0;bottom:0;display:flex;align-items:center;justify-content:center;gap:8px;padding:10px;color:#C9CDD2;font:13px system-ui,sans-serif;opacity:.35;transition:opacity .2s}
.sl-present .sl-pbar:hover,.sl-present .sl-pbar:focus-within{opacity:1}
.sl-present .sl-pbar button{all:unset;cursor:pointer;padding:6px 10px;border-radius:6px;background:rgba(255,255,255,.08);color:#E8EAED}
.sl-present .sl-pbar button:focus-visible{outline:2px solid #8FB3E0}
.sl-look{max-width:100%;overflow:hidden;white-space:nowrap}
.sl-menuwrap{position:relative;display:inline-flex;flex:none}
.sl-bar.w1 .sl-act .chev{display:none}
.sl-bar.w4 .sl-presbtn,.sl-bar.w4 .sl-openbtn{display:none}
.sl-menu{position:absolute;right:0;top:calc(100% + 4px);z-index:20;min-width:230px;box-sizing:border-box;background:var(--sheet,#F7F7F4);color:var(--ink,#15181B);border:1px solid var(--rule,#D5D7D1);border-radius:8px;padding:4px;box-shadow:0 6px 20px rgba(0,0,0,.14);display:flex;flex-direction:column}
.sl-menu[hidden]{display:none}
.sl-menu button{all:unset;box-sizing:border-box;display:block;width:100%;padding:7px 10px;border-radius:5px;cursor:pointer;font:13px var(--sans,system-ui,sans-serif);white-space:nowrap}
.sl-menu button small{display:block;font-size:11.5px;color:var(--ink-2,#61676C)}
.sl-menu button:hover,.sl-menu button:focus-visible{background:color-mix(in srgb,var(--ink,#15181B) 8%,transparent)}
.sl-menu button:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:-2px}
.sl-hand{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;border:1px solid var(--rule,#D5D7D1);border-radius:8px;padding:10px;margin:0 0 10px;background:var(--sheet,#F7F7F4);max-width:720px;box-sizing:border-box}
.sl-hand[hidden]{display:none}
.sl-hand b{font-weight:600;flex-basis:100%}
.sl-hand label{display:inline-flex;align-items:center;gap:6px;color:var(--ink-2,#61676C);white-space:nowrap}
.sl-hand select{font:13px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 6px}
.sl-hand .sl-hand-acts{display:flex;flex-wrap:nowrap;gap:6px;margin-left:auto}
.sl-hand .sl-hand-acts .sl-btn{white-space:nowrap;height:30px;box-sizing:border-box}
.sl-present .sl-black{position:absolute;inset:0;background:#000;z-index:3}
.sl-pv{position:fixed;inset:0;z-index:2147483000;background:#101214;color:#E8EAED;font:15px/1.4 "Source Sans 3",system-ui,sans-serif;display:grid;grid-template-rows:auto minmax(0,1fr) auto;outline:none;--pv-accent:#8FB3E0}
.sl-pv-top{display:flex;align-items:center;gap:8px 16px;padding:10px 16px;border-bottom:1px solid #2A2E33;min-width:0;flex-wrap:wrap}
.sl-pv-pos{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
.sl-pv-pos small{font-size:14px;font-weight:400;color:#9AA1A9;margin-left:6px}
.sl-pv-time{font-size:20px;font-variant-numeric:tabular-nums;white-space:nowrap;color:#C9CDD2}
.sl-pv-time small,.sl-pv-left small{font-size:12.5px;color:#9AA1A9;margin-right:6px;font-weight:400}
.sl-pv-left{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap;padding:1px 10px;border-radius:6px}
.sl-pv-left.amber{background:#D9A32B;color:#15181B}.sl-pv-left.amber small{color:#3A2E0C}
.sl-pv-left.red{background:#C93F30;color:#fff}.sl-pv-left.red small{color:#FBE3DF}
.sl-pv-goto{font-size:14px;color:var(--pv-accent);white-space:nowrap}
.sl-pv-sp{flex:1}
.sl-pv button{all:unset;box-sizing:border-box;cursor:pointer;padding:5px 11px;border-radius:6px;background:rgba(255,255,255,.08);color:#E8EAED;font-size:13px;white-space:nowrap}
.sl-pv button:hover{background:rgba(255,255,255,.16)}
.sl-pv button:focus-visible{outline:2px solid var(--pv-accent)}
.sl-pv button[aria-pressed="true"]{background:var(--pv-accent);color:#101214}
.sl-pv-main{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:18px;padding:16px;min-height:0}
.sl-pv-cur{min-width:0;min-height:0;display:flex;flex-direction:column;gap:6px}
.sl-pv-fit{flex:1;min-height:0;display:flex;align-items:flex-start;justify-content:center}
.sl-pv-stage{position:relative;box-shadow:0 6px 24px rgba(0,0,0,.45)}
.sl-pv .sl-slide{width:100%;border:0;border-radius:3px}
.sl-pv-stage.black::after{content:"Black screen";position:absolute;inset:0;background:#000;color:#6B727A;display:flex;align-items:center;justify-content:center;font-size:15px;border-radius:3px;z-index:3}
.sl-pv-side{display:flex;flex-direction:column;gap:12px;min-height:0;min-width:0}
.sl-pv-h{display:flex;align-items:center;gap:8px;font-size:12px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:#9AA1A9;margin:0}
.sl-pv-h button{text-transform:none;letter-spacing:0;font-weight:400;font-size:12px;padding:2px 8px}
.sl-pv-next{width:62%;min-width:160px;max-width:100%;opacity:.92}
.sl-pv-next .end{aspect-ratio:16/9;display:flex;align-items:center;justify-content:center;border:1px dashed #3A3F45;border-radius:3px;color:#9AA1A9}
.sl-pv-notes{flex:1;min-height:0;overflow:auto;font-size:var(--pv-notes,22px);line-height:1.45;white-space:pre-wrap;background:#181B1F;border-radius:8px;padding:12px 16px;color:#F1F3F5}
.sl-pv-notes.none{color:#8A9199;font-size:15px}
.sl-pv-foot{padding:7px 16px;color:#9AA1A9;font-size:12.5px;border-top:1px solid #2A2E33;display:flex;flex-wrap:wrap;gap:4px 18px}
.sl-pv-foot .why{color:#E3C272}
@media (max-width:760px){.sl-pv-main{grid-template-columns:1fr;grid-template-rows:minmax(0,1fr) minmax(0,1fr)}}
.sl-gal{border:1px solid var(--rule,#D5D7D1);border-radius:8px;padding:10px;margin:0 0 10px;background:var(--sheet,#F7F7F4)}
.sl-gal-h{display:flex;align-items:center;gap:8px;margin:0 0 8px;font-weight:600}
.sl-gal-h .sl-sp{flex:1}
.sl-gal-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:10px 8px}
.sl-gc{all:unset;box-sizing:border-box;display:flex;flex-direction:column;gap:4px;cursor:pointer;border-radius:6px;padding:4px;min-width:0}
.sl-gc:hover{background:color-mix(in srgb,var(--ink,#15181B) 5%,transparent)}
.sl-gc:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:1px}
.sl-gc[aria-checked="true"] .sl-slide{outline:2px solid var(--machine,#4A6487);outline-offset:1px}
.sl-gc .gn{font-size:12.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sl-gc .gw{font-size:11.5px;color:var(--ink-2,#61676C);line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.sl-gc .gw b{color:var(--machine,#4A6487);font-weight:600}
.sl-gc .sl-plus{aspect-ratio:16/9;border:1px dashed var(--rule,#D5D7D1);border-radius:3px;display:flex;align-items:center;justify-content:center;font-size:22px;color:var(--ink-2,#61676C)}
.sl-style{border:1px solid var(--rule,#D5D7D1);border-radius:8px;padding:10px;margin:0 0 10px}
.sl-style .sl-ed{margin:0}
.sl-style .sl-logo{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.sl-style .sl-logo img{max-height:36px;max-width:140px;object-fit:contain;background:#fff;border:1px solid var(--rule,#D5D7D1);border-radius:4px;padding:2px}
.sl-style input[type=color]{width:44px;height:28px;padding:1px}
.sl-style .sl-chk{display:flex;align-items:center;gap:6px;grid-column:1/-1}
.sl-ed .sl-chk{display:flex;align-items:center;gap:6px;grid-column:1/-1;padding-top:0;color:var(--ink,#15181B)}
.sl-ed .sl-chk input{width:auto}
.sl-ed .sl-chk i{font-style:normal;color:var(--ink-2,#61676C)}
.sl-talksum{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin:0 0 8px;font-size:12.5px;color:var(--ink-2,#61676C)}
.sl-talksum .sl-tk-open{all:unset;box-sizing:border-box;cursor:pointer;color:var(--ink,#15181B);border-radius:4px;display:inline-flex;flex-wrap:wrap;align-items:center;gap:2px 8px}
.sl-talksum .sl-tk-open:hover b{text-decoration:underline}
.sl-talksum .sl-tk-open:focus-visible{outline:2px solid var(--machine,#4A6487);outline-offset:2px}
.sl-talksum b{font-weight:600}
.sl-talksum .bad{color:#9A4A12}
.sl-talk{border:1px solid var(--rule,#D5D7D1);border-radius:8px;padding:10px;margin:0 0 10px;background:var(--sheet,#F7F7F4);max-width:720px;box-sizing:border-box}
.sl-talk .sl-gal-h label,.sl-talk .sl-gal-h .sl-btn{flex:none;white-space:nowrap}
.sl-talk .sl-gal-h select{font:13px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B);background:var(--sheet,#F7F7F4);border:1px solid var(--rule,#D5D7D1);border-radius:6px;padding:4px 6px;font-weight:400;min-width:0;flex:0 1 auto;text-overflow:ellipsis}
.sl-talk p{margin:0 0 6px;color:var(--ink-2,#61676C);font-size:12.5px}
.sl-talk h4{margin:10px 0 4px;font:600 12.5px var(--sans,system-ui,sans-serif);color:var(--ink,#15181B)}
.sl-tk-budget{display:flex;align-items:center;gap:10px;margin:0 0 4px}
.sl-tk-budget b{font-weight:600}
.sl-tk-budget.bad b{color:#9A4A12}
.sl-tk-meter{position:relative;flex:1;max-width:260px;height:8px;border-radius:4px;background:color-mix(in srgb,var(--ink,#15181B) 10%,transparent);overflow:hidden}
.sl-tk-meter i{position:absolute;top:0;bottom:0;background:color-mix(in srgb,#3E8E5A 28%,transparent)}
.sl-tk-meter span{position:absolute;left:0;top:0;bottom:0;background:#3E8E5A;border-radius:4px}
.sl-tk-budget.bad .sl-tk-meter span{background:#C08A1E}
.sl-beats{list-style:none;margin:0;padding:0;display:grid;gap:3px}
.sl-beats li{display:flex;align-items:center;gap:7px;min-width:0}
.sl-beats li svg{flex:none;color:#3E8E5A}
.sl-beats li.missing svg{color:#9A4A12}
.sl-beats li.missing .nm{color:#9A4A12}
.sl-beats .nm{min-width:0}
.sl-beats .sl-more,.sl-talk .sl-more{padding:0 2px;flex:none}
.sl-beats .st{color:var(--ink-2,#61676C);font-size:12px;flex:none}
.sl-talk ul.sl-avoid{margin:0;padding-left:1.2em;color:var(--ink-2,#61676C);font-size:12.5px}
.sl-th.bk .sl-slide{opacity:.82}
.sl-th .sl-num .bkt{font-style:normal;color:var(--machine,#4A6487)}
@media (max-width:520px){.sl-ed{grid-template-columns:1fr}.sl-ed label{padding-top:0}.sl-strip{grid-template-columns:repeat(auto-fill,minmax(130px,1fr))}}
`;
  // The fonts the built-in themes are set in (app/slides_fonts.py BUNDLED): the app's own files, the same ones the
  // layout is measured with and the .pptx embeds. Loaded from this app only, never from the network.
  const FONT_DIR = '/static/slidefonts/';
  const FONT_FACES = [
    ['Source Sans 3', 400, 'normal', 'SourceSans3-Regular.ttf'], ['Source Sans 3', 700, 'normal', 'SourceSans3-Bold.ttf'],
    ['Source Sans 3', 400, 'italic', 'SourceSans3-It.ttf'], ['Source Sans 3', 700, 'italic', 'SourceSans3-BoldIt.ttf'],
    ['Source Serif 4', 400, 'normal', 'SourceSerif4-Regular.ttf'], ['Source Serif 4', 700, 'normal', 'SourceSerif4-Bold.ttf'],
    ['Source Serif 4', 400, 'italic', 'SourceSerif4-It.ttf'], ['Source Serif 4', 700, 'italic', 'SourceSerif4-BoldIt.ttf'],
    ['Source Code Pro', 400, 'normal', 'SourceCodePro-Regular.ttf'], ['Source Code Pro', 700, 'normal', 'SourceCodePro-Bold.ttf'],
    ['Libertinus Math', 400, 'normal', 'LibertinusMath-Regular.ttf'],
  ];
  const FONT_CSS = FONT_FACES.map(([fam, weight, style, file]) =>
    `@font-face{font-family:"${fam}";font-weight:${weight};font-style:${style};font-display:block;src:url("${FONT_DIR}${file}") format("truetype")}`).join('\n');
  let cssDone = false;
  function injectCSS() {
    if (cssDone) return;
    cssDone = true;
    const s = document.createElement('style');
    s.textContent = FONT_CSS + CSS;
    document.head.appendChild(s);
  }
  /** Resolves when the fonts the slides are set in are loaded (at most a few seconds: a face that fails to load is
   *  drawn in the next font of its stack). Slides are drawn after it, so no text is ever shown in another font. */
  let fontsP = null;
  function fontsReady(css) {
    injectCSS();
    if (!document.fonts || typeof document.fonts.load !== 'function') return Promise.resolve();
    if (!fontsP) {
      // the text faces every theme uses; the symbols font loads when a slide has a character that needs it
      const all = Promise.all(FONT_FACES.filter((f) => f[0] !== 'Libertinus Math').map(([fam, weight, style]) =>
        document.fonts.load(`${style} ${weight} 16px "${fam}"`).catch(() => [])));
      fontsP = Promise.race([all, new Promise((r) => setTimeout(r, 4000))]).then(() => {});
    }
    return fontsP;
  }
  /** The symbols font, when any of these slides has a character the text fonts lack (the browser asks for a
   *  fallback font only for the characters that need it). */
  function symbolsReady(prims) {
    if (!document.fonts || typeof document.fonts.load !== 'function') return Promise.resolve();
    const text = [];
    for (const slide of prims || []) for (const p of slide || []) {
      for (const q of (p && p.paras) || []) if (q && q.text) text.push(q.text);
      if (p && p.type === 'table') text.push(JSON.stringify([p.columns, p.rows]));
    }
    const odd = Array.from(new Set(text.join('').replace(/[\u0000-\u024F\u0370-\u03FF\u2010-\u2027]/g, ''))).join('');
    if (!odd) return Promise.resolve();
    return Promise.race([document.fonts.load('16px "Libertinus Math"', odd).catch(() => []), new Promise((r) => setTimeout(r, 3000))]).then(() => {});
  }
  function el(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === 'text') e.textContent = v;
      else if (k === 'class') e.className = v;
      else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids.flat()) if (k != null && k !== false) e.append(k.nodeType ? k : document.createTextNode(String(k)));
    return e;
  }
  const SVGNS = 'http://www.w3.org/2000/svg';
  async function api(method, url, body) {
    const opt = { method, headers: {} };
    if (body instanceof FormData) opt.body = body;
    else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    const r = await fetch(url, opt);
    let d = null;
    try { d = await r.json(); } catch { d = null; }
    if (!r.ok) {
      const det = d && d.detail;
      throw Object.assign(new Error(typeof det === 'string' ? det : `Something went wrong (${r.status})`), { status: r.status, data: d });
    }
    return d;
  }
  const toast = (msg, kind) => { const rb = window.__rb; if (rb && rb.toast) rb.toast(msg, kind || 'info'); };

  // ---------------------------------------------------------------- bullets as text and back
  function itemsToText(items) {
    const out = [];
    for (const it of items || []) {
      if (Array.isArray(it)) for (const s of it) out.push('  - ' + s);
      else out.push(it);
    }
    return out.join('\n');
  }
  function textToItems(text) {
    const out = [];
    for (const raw of String(text || '').split('\n')) {
      if (!raw.trim()) continue;
      const sub = /^(\s{2,}|\t)/.test(raw);
      const t = raw.replace(/^\s*([-*\u2022]|\d+[.)])\s+/, '').trim();
      if (!t) continue;
      if (sub && out.length) {
        if (Array.isArray(out[out.length - 1])) out[out.length - 1].push(t);
        else out.push([t]);
      } else out.push(t);
    }
    return out;
  }
  const rowsToText = (cols, rows) => [cols || [], ...(rows || [])].map((r) => r.join(' | ')).join('\n');
  function textToRows(text) {
    const lines = String(text || '').split('\n').filter((l) => l.trim()).map((l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim()));
    return { columns: lines[0] || [], rows: lines.slice(1) };
  }
  const eventsToText = (events) => (events || []).map((e) => [e.date || '', e.title || '', ...(e.text ? [e.text] : [])].join(' | ')).join('\n');
  function textToEvents(text) {
    return String(text || '').split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const c = l.split('|').map((x) => x.trim());
      return c.length > 1 ? { date: c[0], title: c[1], text: c.slice(2).join(' ') } : { date: '', title: c[0], text: '' };
    });
  }
  const stepsToText = (steps) => (steps || []).map((s) => (s.text ? `${s.title}: ${s.text}` : s.title)).join('\n');
  function textToSteps(text) {
    return String(text || '').split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const i = l.indexOf(': ');
      return i > 0 && i <= 40 ? { title: l.slice(0, i), text: l.slice(i + 2) } : { title: l, text: '' };
    });
  }

  // ---------------------------------------------------------------- figures from the same answer
  /** The figures drawn in the same answer (charts, diagrams, figures), in order: figure 1 is the first. */
  function answerFigures(box) {
    const root = box.closest('.msg-body, .ai-sum-body, .md') || document;
    return [...root.querySelectorAll('.md-visual')].filter((v) => !v.contains(box) && !v.classList.contains('md-visual-slides')
      && !v.classList.contains('md-visual-page'));
  }
  /** A deck made from figures already in the chat ("turn this chart into a slide", app/slides_convert.py) shows
   *  those figures where they are: outline.figures_from points at each one by its answer (data-mi) and place in
   *  it, with its block to recognise it (a style change in Edit figure doesn't count as a different figure) and to
   *  draw it, out of the way under the deck, only if its answer is gone. */
  function figKey(src) {
    const t = String(src || '').trim();
    try { const j = JSON.parse(t); if (j && typeof j === 'object') { delete j.rbStyle; return JSON.stringify(j); } } catch { /* not JSON */ }
    return t.replace(/^\s*%%\s*rbStyle.*$/gm, '').replace(/<!--\s*rbStyle[\s\S]*?-->/g, '').replace(/\s+/g, ' ').trim();
  }
  const FAMILY = { 'vega-lite': 'chart', vegalite: 'chart', vega: 'chart' };
  /** The block of a figure that is a chart (its JSON as the answer has it), else ''. */
  function chartSrc(v) {
    if (!v || !v.classList || !v.classList.contains('md-visual-chart')) return '';
    const code = v.querySelector('.md-visual-code code');
    return code ? String(code.textContent || '').trim().slice(0, 400000) : '';
  }
  function figuresIn(root, box) {
    return [...root.querySelectorAll('.md-visual')].filter((v) => !v.contains(box) && !box.contains(v)
      && !v.classList.contains('md-visual-slides') && !v.classList.contains('md-visual-page'));
  }
  function sameFigure(v, ref) {
    const want = figKey(ref.src);
    const code = v.querySelector('.md-visual-code code');
    return (code && figKey(code.textContent) === want) || (v._rbOrig && figKey(v._rbOrig.src) === want);
  }
  const fallbackFigs = new WeakMap();
  function refFigures(box, refs) {
    if (!Array.isArray(refs) || !refs.length) return [];
    const log = box.closest('#chat-log') || document;
    const gone = [];
    const out = refs.map((ref, n) => {
      const msg = ref.mi >= 0 ? log.querySelector(`[data-mi="${ref.mi}"]`) : null;
      if (msg && !msg.contains(box)) {
        const here = figuresIn(msg, box);
        const at = here[ref.k];
        const fam = FAMILY[ref.lang] || ref.lang;
        if (at && (sameFigure(at, ref) || at.classList.contains('md-visual-' + fam))) return at;
        const same = here.find((v) => sameFigure(v, ref));
        if (same) return same;
      }
      const anywhere = figuresIn(log, box).filter((v) => sameFigure(v, ref));
      if (anywhere.length) return anywhere[anywhere.length - 1];
      gone.push(n);
      return null;
    });
    if (gone.length && box.isConnected && box.closest('#chat-log')) {  // its answer is no longer in the chat: the deck's own copy, drawn under it
      let held = fallbackFigs.get(box);
      const want = gone.map((n) => n).join(',');
      if (!held || held.want !== want) {
        if (held) held.el.remove();
        const B = window.__rb;
        const md = B && B.renderMD ? B.renderMD(gone.map((n) => '```' + (refs[n].lang || 'chart') + '\n' + refs[n].src + '\n```').join('\n\n')) : '';
        const body = el('div', { class: 'md sl-src-figs-body' });
        body.innerHTML = md;
        const det = el('details', { class: 'sl-src-figs', open: true }, el('summary', { text: gone.length === 1 ? 'The figure these slides show (its answer is no longer in the chat)' : 'The figures these slides show (their answer is no longer in the chat)' }), body);
        box.append(det);
        if (window.RBVisuals) window.RBVisuals.draw(body);
        held = { want, el: det, body };
        fallbackFigs.set(box, held);
      }
      const drawn = figuresIn(held.body, box);
      gone.forEach((n, j) => { out[n] = drawn[j] || null; });
    }
    return out.filter(Boolean);
  }
  function svgDataUrl(svg) {
    // as a file (static/figexport.js): its styles on its elements and HTML labels as text, so the picture in the
    // .pptx has every word; the drawing as it is if that fails
    const X = window.RBFigExport;
    if (X) { try { return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(X.standalone(svg)); } catch { /* below */ } }
    const c = svg.cloneNode(true);
    const r = svg.getBoundingClientRect();
    if (!c.getAttribute('xmlns')) c.setAttribute('xmlns', SVGNS);
    if (!c.getAttribute('width') && r.width) c.setAttribute('width', String(Math.round(r.width)));
    if (!c.getAttribute('height') && r.height) c.setAttribute('height', String(Math.round(r.height)));
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(c));
  }
  /** A diagram drawn for the narrow chat comes out tall (a pipeline one box wide), and on a 16:9 slide even a
   *  full-height column made it unreadable. For slides it is laid out again for a slide's width (static/figures.js
   *  diagramText: the chain wraps into bands or turns sideways), kept when that is clearly wider. Cached per
   *  figure box; onReady redraws the slides once it is there. */
  const wideCache = new WeakMap();
  function wideDiagram(v, onReady) {
    if (!v || !v.classList.contains('md-visual-diagram')) return null;
    if (wideCache.has(v)) return wideCache.get(v);
    const F = window.RBFigures, svg = v.querySelector('.md-visual-fig svg'), code = v.querySelector('.md-visual-code code');
    const r = svg && svg.getBoundingClientRect();
    if (!F || !F.diagramText || !svg || !code || !r || !r.width || r.height < r.width * 1.25) { wideCache.set(v, null); return null; }
    wideCache.set(v, null);  // asked once
    Promise.resolve().then(() => F.diagramText(code.textContent, F.theme(false), 960)).then((out) => {
      if (!out || !out.svg || !out.w || !out.h || out.w / out.h < (r.width / r.height) * 1.4) return;
      const url = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(out.svg.includes('xmlns') ? out.svg : out.svg.replace('<svg', `<svg xmlns="${SVGNS}"`));
      wideCache.set(v, { url, aspect: +(out.w / out.h).toFixed(3) });
      if (onReady) onReady();
    }).catch(() => {});
    return null;
  }
  // ---------------------------------------------------------------- figures in the slides' own theme
  // A chart or a diagram from the answer is drawn again in the theme's colours and type for the slides (Blueprint's
  // cyan and amber, Chalk's chalk on its dark board, Nature's serif), here and in the file. Cached per figure and theme;
  // the slides are drawn again once it is there. Other figures (SVG, Mermaid, pictures) keep their own look.
  const themed = new WeakMap();  // figure box -> Map(theme key -> {url, bg} | Promise)
  let slideLook = null;          // the built-in theme the slides are being drawn in (view.theme.theme), or null
  const darkHex = (h) => {
    const m = /^#?([0-9a-f]{6})$/i.exec(h || '');
    if (!m) return false;
    const n = parseInt(m[1], 16);
    return 0.2126 * (n >> 16) / 255 + 0.7152 * ((n >> 8) & 255) / 255 + 0.0722 * (n & 255) / 255 < 0.45;
  };
  function figTheme(look) {
    const F = window.RBFigures;
    if (!F || !F.paper || !look || !look.colors) return null;
    const c = look.colors, bg = c.bg || '#FFFFFF', base = F.paper();
    const cat = [c.accent, c.accent2, ...base.cat].filter((x, i, a) => x && a.indexOf(x) === i);
    return { ...base, fixed: true, dark: darkHex(bg), ink: c.ink || base.ink, ink2: c.muted || base.ink2, ink3: c.muted || base.ink3,
      rule: c.rule || base.rule, grid: c.surface || base.grid, sheet: bg, card: bg, cat,
      font: (look.fonts && look.fonts.body_css) || base.font };
  }
  /** The figure in the current slide theme: {url, bg} once drawn, else null (and it starts drawing; onReady after). */
  function themedFigure(v, onReady) {
    const before = v && slideLook && themed.get(v) && themed.get(v).get(slideLook.key);
    const p = themedPromise(v);
    // onReady only when it is drawn now, not when it already was (the caller plans again: no loop)
    if (p && onReady && (before === undefined || before instanceof Promise)) p.then((r) => { if (r) onReady(); });
    const got = v && slideLook && themed.get(v) && themed.get(v).get(slideLook.key);
    return got && !(got instanceof Promise) ? got : null;
  }
  function themedPromise(v) {
    if (!v || !slideLook || !slideLook.key) return null;
    const kind = v.classList.contains('md-visual-chart') ? 'chart' : v.classList.contains('md-visual-diagram') ? 'diagram' : '';
    const code = v.querySelector('.md-visual-code code');
    if (!kind || !code) return null;
    let per = themed.get(v);
    if (!per) themed.set(v, per = new Map());
    const key = slideLook.key;
    if (per.has(key)) { const x = per.get(key); return x instanceof Promise ? x : Promise.resolve(x); }
    const F = window.RBFigures, th = figTheme(slideLook);
    if (!F || !th) return null;
    const src = code.textContent;
    // drawn at a slide's width (a chart in the chat is drawn at the chat's, often tall): its own proportions go to the plan
    const make = kind === 'diagram'
      ? Promise.resolve().then(() => F.diagramText(src, th, 960)).then((o) => o && o.svg)
      : F.vegaView(src, th, 'none', 760).then(async (view) => { const svg = await view.toSVG(); view.finalize(); return F.mathSvg ? F.mathSvg(svg) : svg; });
    const pr = make.then((svg) => {
      if (!svg) { per.set(key, null); return null; }
      const full = svg.includes('xmlns') ? svg : svg.replace('<svg', `<svg xmlns="${SVGNS}"`);
      const head = /<svg[^>]*>/.exec(full)[0];
      const num = (a) => { const m = new RegExp(`\\b${a}="([\\d.]+)`).exec(head); return m ? +m[1] : 0; };
      const vb = /viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)"/.exec(head);
      const w = num('width') || (vb ? +vb[1] : 0), h = num('height') || (vb ? +vb[2] : 0);
      // no background of its own: the chart sits on the slide (its chalk dust, its grid), here and in the file's PNG
      const r = { url: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(full), bg: 'transparent',
        aspect: w > 0 && h > 0 ? +(w / h).toFixed(3) : null };
      per.set(key, r);
      return r;
    }).catch(() => { per.set(key, null); return null; });
    per.set(key, pr);
    return pr;
  }
  /** A figure's picture as a URL the preview can show (SVG as it is; a tall diagram in its slide layout). */
  function figureUrl(v) {
    if (!v) return '';
    if (v.rbUrl != null) return v.rbUrl;  // handed over as a URL (the presenter window has no answer to read it from)
    const tf = slideLook && themed.get(v) && themed.get(v).get(slideLook.key);
    if (tf && !(tf instanceof Promise)) return tf.url;
    const wide = wideCache.get(v);
    if (wide) return wide.url;
    if (paperMermaidUrl.has(v)) return paperMermaidUrl.get(v);
    lightMermaid(v);  // starts the paper drawing for next time (and for the file)
    const img = v.querySelector('.md-visual-fig img');
    if (img && img.src) return img.src;
    const svg = v.querySelector('.md-visual-fig svg');
    return svg ? svgDataUrl(svg) : '';
  }
  /** The same as PNG (what goes into the .pptx): sharp enough for a projector, on white. '' when it can't be. */
  function figureBg(v) {
    if (v && v.rbUrl != null) return v.rbBg || '#fff';
    const tf = v && slideLook && themed.get(v) && themed.get(v).get(slideLook.key);
    return (tf && !(tf instanceof Promise) && tf.bg) || '#fff';  // a figure as it came: on white, as in the chat
  }
  /** A Mermaid drawing in paper colours (the chat may show it dark: dark boxes and white words on a white slide),
   *  cached per figure box. */
  const paperMermaid = new WeakMap(), paperMermaidUrl = new WeakMap();
  function lightMermaid(v) {
    const X = window.RBFigExport, code = v && v.querySelector('.md-visual-code code');
    if (!X || !code || !v.classList.contains('md-visual-mermaid') || v.classList.contains('md-visual-diagram') || v.classList.contains('md-visual-chart')) return null;
    if (!paperMermaid.has(v)) {
      paperMermaid.set(v, X.figureSvg('mermaid', code.textContent.trim(), v.querySelector('.md-visual-fig'))
        .then((svg) => { const u = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg); paperMermaidUrl.set(v, u); return u; }).catch(() => ''));
    }
    return paperMermaid.get(v);
  }
  async function figurePng(v) {
    const light = lightMermaid(v);
    const url = (light && await light) || figureUrl(v);
    if (!url) return Promise.resolve('');
    return new Promise((resolve) => {
      const im = new Image();
      im.onload = () => {
        try {
          const w = im.naturalWidth || 800, h = im.naturalHeight || 600;
          const k = Math.min(3, 3000 / Math.max(w, h));
          const cv = document.createElement('canvas');
          cv.width = Math.max(1, Math.round(w * k)); cv.height = Math.max(1, Math.round(h * k));
          const g = cv.getContext('2d');
          const fill = figureBg(v);
          if (fill !== 'transparent') { g.fillStyle = fill; g.fillRect(0, 0, cv.width, cv.height); }
          g.drawImage(im, 0, 0, cv.width, cv.height);
          resolve(cv.toDataURL('image/png'));
        } catch { resolve(''); }
      };
      im.onerror = () => resolve('');
      im.src = url;
    });
  }

  // ---------------------------------------------------------------- drawing primitives (app/slides_design.py)
  const pc = (f) => `${(f * 100).toFixed(3)}%`;
  function box(node, p) { Object.assign(node.style, { left: pc(p.x), top: pc(p.y), width: pc(p.w), height: pc(p.h) }); return node; }
  const fs = (pt) => `${(pt * PT).toFixed(3)}cqw`;
  /** Text with equations in it (app/slides_math.py: segs is [{t: text} | {m: LaTeX, p: plain characters, d: on a
   *  line of its own}]) into node: each equation drawn by the maths renderer the app has (KaTeX), the same LaTeX
   *  the file sets as PowerPoint's own maths. Without the renderer, or when it refuses, the plain characters. */
  function mathInto(node, segs, text) {
    if (!segs || !segs.length) { node.textContent = text == null ? '' : text; return node; }
    for (const s of segs) {
      if (s.t != null) { node.append(document.createTextNode(s.t)); continue; }
      const sp = el('span', { class: `sl-math${s.d ? ' d' : ''}`, role: 'img', 'aria-label': s.p || s.m });
      let drawn = false;
      if (window.katex) {
        try { window.katex.render(s.m, sp, { displayMode: !!s.d, throwOnError: true, output: 'html', strict: 'ignore', maxExpand: window.LatexEditor ? window.LatexEditor.maxExpand(s.m) : 100 }); drawn = true; } catch (e) { drawn = false; }
      }
      if (!drawn) { sp.classList.add('plain'); sp.textContent = s.p || s.m; }
      node.append(sp);
    }
    return node;
  }
  function para(p) {
    const n = el('p', { class: 'sp-p' });
    n.style.fontSize = fs(p.size);
    n.style.fontFamily = p.css || 'system-ui, sans-serif';
    n.style.color = p.color || '#111';
    n.style.fontWeight = p.bold ? '700' : '400';
    n.style.fontStyle = p.italic ? 'italic' : 'normal';
    n.style.textAlign = p.align === 'c' ? 'center' : p.align === 'r' ? 'right' : 'left';
    n.style.lineHeight = String(p.line || 1.15);
    if (p.after) n.style.marginBottom = fs(p.after);
    if (p.level) n.style.marginLeft = fs(18 * p.level);
    if (p.bullet) {
      n.classList.add('bul');
      n.style.setProperty('--hang', fs(p.size * 1.05));
      const mark = el('span', { text: p.bullet });
      if (!/^\d+\.$/.test(p.bullet)) mark.style.color = p.level ? 'inherit' : 'currentColor';
      n.append(mark, mathInto(el('span'), p.segs, p.text));
    } else mathInto(n, p.segs, p.text);
    if (p.display) {  // an equation on a line of its own: as tall as the layout measured it
      n.classList.add('eq'); if (p.align === 'l' || p.align === 'r') n.classList.add(p.align);
      if (p.mh) n.style.minHeight = `${p.mh}em`;
      n.style.lineHeight = '1';
    }
    return n;
  }
  function oxPara(q) {
    const n = el('p', { class: 'sp-p ox' });
    n.style.textAlign = q.align === 'c' ? 'center' : q.align === 'r' ? 'right' : q.align === 'j' ? 'justify' : 'left';
    n.style.lineHeight = q.linePt ? fs(q.linePt) : String(q.line || 1.2);
    n.style.fontSize = fs(q.size || 18);
    if (q.before) n.style.marginTop = fs(q.before);
    if (q.after) n.style.marginBottom = fs(q.after);
    if (q.ml) n.style.paddingLeft = fs(q.ml);
    if (q.ind) n.style.textIndent = fs(q.ind);
    const runs = q.runs || [];
    const r0 = runs.find((r) => r.text && r.text.trim()) || runs[0] || {};
    // the paragraph's own font is its text's: a line is as tall as the file says only when the line's strut and its
    // text sit on the same baseline (in the page's own font the strut pushed every line a little further down)
    if (r0.css) n.style.fontFamily = r0.css;
    if (q.bullet) {
      const b = el('span', { class: 'ox-bu', text: q.bullet });
      b.style.minWidth = fs(Math.max(0, -(q.ind || 0)));
      b.style.fontSize = fs(q.bsize || q.size || 18);
      b.style.color = q.bcolor || r0.color || 'inherit';
      b.style.fontFamily = q.bcss || r0.css || 'inherit';
      n.append(b);
    }
    for (const r of runs) {
      if (r.text === '\n') { n.append(el('br')); continue; }
      const sp = el('span', { text: r.text });
      sp.style.fontSize = fs(r.base ? r.size * 0.66 : r.size);
      sp.style.fontFamily = r.css || 'inherit';
      if (r.color) sp.style.color = r.color;
      sp.style.fontWeight = r.bold ? '700' : '400';
      if (r.italic) sp.style.fontStyle = 'italic';
      const deco = [r.u ? 'underline' : '', r.strike ? 'line-through' : ''].filter(Boolean).join(' ');
      if (deco) sp.style.textDecoration = deco;
      if (r.caps === 'all') sp.style.textTransform = 'uppercase';
      else if (r.caps === 'small') sp.style.fontVariant = 'small-caps';
      if (r.spc) sp.style.letterSpacing = fs(r.spc);
      if (r.base) sp.style.verticalAlign = r.base > 0 ? 'super' : 'sub';
      n.append(sp);
    }
    if (!runs.some((r) => r.text)) n.append(el('span', { text: '\u200b' }));  // an empty paragraph keeps its line
    return n;
  }
  /** Turned, flipped: as the file's shape (rotation clockwise, about its centre). */
  function turn(n, p) {
    const t = [];
    if (p.rot) t.push(`rotate(${p.rot}deg)`);
    if (p.flipH) t.push('scaleX(-1)');
    if (p.flipV) t.push('scaleY(-1)');
    if (t.length) n.style.transform = t.join(' ');
  }
  /** A shape's drop shadow, as the file has it (app/slides_ooxml.py shadow_of): cast by whatever the node draws. */
  const shade = (n, p) => { const s = p.shadow; if (s && s.color) n.style.filter = `drop-shadow(${fs(s.dx || 0)} ${fs(s.dy || 0)} ${fs((s.blur || 0) / 2)} ${s.color})`; };
  // A template's gradient from a point, as PowerPoint draws it (measured): the last colour on the circle through the
  // shape's corners, each colour between a circle shrunk from that one towards the point the gradient starts at
  // (g.at, fractions of the shape). From the centre that is a plain CSS circle; from anywhere else CSS has no such
  // gradient, so it is an SVG one (a focal point) as the background picture.
  const radial = (g, stops, p, aspect) => {
    if (!Array.isArray(g.at)) return `radial-gradient(ellipse at center, ${stops})`;
    const a = (p.w * (aspect || 16 / 9)) / (p.h || 1);  // the shape's width over its height
    const [fx, fy] = [Math.min(1, Math.max(0, +g.at[0] || 0)), Math.min(1, Math.max(0, +g.at[1] || 0))];
    if (Math.abs(fx - 0.5) < 0.002 && Math.abs(fy - 0.5) < 0.002) {
      const r = Math.hypot(p.w * 100, p.h * 100 / (aspect || 16 / 9)) / 2;  // in cqw: 1% of the slide's width
      return `radial-gradient(circle ${r.toFixed(3)}cqw at 50% 50%, ${stops})`;
    }
    const list = String(stops).split(/,\s*(?![^(]*\))/).map((t) => t.trim()).filter(Boolean);
    const tags = list.map((t, i) => {
      const m = /^(.*?)(?:\s+([\d.]+)%)?$/.exec(t);
      const at = m[2] != null ? +m[2] / 100 : (list.length > 1 ? i / (list.length - 1) : 0);
      return `<stop offset="${at}" stop-color="${m[1].trim().replace(/[<>"&]/g, '')}"/>`;
    }).join('');
    // the point a hair inside the circle (a corner lies on it, where a focal point is not defined)
    const k = 0.998, x = (0.5 + (fx - 0.5) * k) * a, y = 0.5 + (fy - 0.5) * k;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${a} 1" preserveAspectRatio="none"><defs>`
      + `<radialGradient id="g" gradientUnits="userSpaceOnUse" cx="${a / 2}" cy="0.5" r="${Math.hypot(a, 1) / 2}" fx="${x}" fy="${y}">${tags}</radialGradient>`
      + `</defs><rect width="${a}" height="1" fill="url(#g)"/></svg>`;
    return `url("data:image/svg+xml,${encodeURIComponent(svg)}") 0 0 / 100% 100% no-repeat`;
  };
  const role = (n, p) => { if (p.role) n.dataset.role = p.role; if (p.role === 'bg') n.classList.add('sl-bg'); shade(n, p); return n; };
  function drawPrims(slide, prims, figs) {
    let svg = null;
    const lines = () => {
      if (!svg) {
        svg = document.createElementNS(SVGNS, 'svg');
        svg.setAttribute('class', 'sp-line');
        svg.setAttribute('viewBox', '0 0 960 540');
        svg.setAttribute('preserveAspectRatio', 'none');
      }
      return svg;
    };
    for (const p of prims || []) {
      if (p.type === 'rect' || p.type === 'oval') {
        const n = box(el('div', { class: 'sp' }), p);
        // a gradient as PowerPoint draws it: its angle is measured clockwise from left-to-right (CSS: from bottom-to-top)
        const stops = p.grad && Array.isArray(p.grad.stops) && p.grad.stops.length > 2 ? p.grad.stops.join(', ') : `${p.fill}, ${p.grad && p.grad.to}`;
        n.style.background = p.grad ? `linear-gradient(${90 + (+p.grad.angle || 0)}deg, ${stops})` : (p.fill || 'transparent');
        if (p.line) n.style.border = `${Math.max(0.5, (p.lw || 0.75)) * PT}cqw solid ${p.line}`;
        if (p.grad && p.grad.radial) n.style.background = radial(p.grad, stops, p, parseFloat(slide.style.aspectRatio) || 16 / 9);
        if (p.img) {  // a picture fill, stretched over the shape (or tiled)
          n.style.backgroundImage = `url("${p.img}")`;
          n.style.backgroundSize = p.tile ? (Array.isArray(p.tsize) ? `${fs(p.tsize[0])} ${fs(p.tsize[1])}` : 'auto') : '100% 100%';
          n.style.backgroundRepeat = p.tile ? 'repeat' : 'no-repeat';
          if (p.tile && p.talign) {  // where the first tile sits (a:tile algn): top left, centre ...
            const a = String(p.talign);
            n.style.backgroundPosition = `${/l$/.test(a) || a === 'l' ? 'left' : /r$/.test(a) || a === 'r' ? 'right' : 'center'} ${/^t/.test(a) ? 'top' : /^b/.test(a) ? 'bottom' : 'center'}`;
          }
          if (!p.fill) n.style.backgroundColor = 'transparent';
        }
        if (p.line && p.dash) n.style.borderStyle = 'dashed';
        if (p.alpha != null) n.style.opacity = String(p.alpha);  // as the file's <a:alpha>
        if (p.type === 'oval') n.style.borderRadius = '50%';
        else if (p.rpt) n.style.borderRadius = fs(p.rpt);
        else if (p.radius) n.style.borderRadius = `${Math.min(p.w, p.h * 9 / 16) * p.radius * 100}cqw`;
        turn(n, p);
        slide.append(role(n, p));
      } else if (p.type === 'path') {  // a freeform or preset shape from a template, in the 960 x 540 box
        const s = document.createElementNS(SVGNS, 'svg');
        s.setAttribute('class', 'sp-line'); s.setAttribute('viewBox', '0 0 960 540'); s.setAttribute('preserveAspectRatio', 'none');
        const g = document.createElementNS(SVGNS, 'path');
        g.setAttribute('d', p.d || '');
        g.setAttribute('fill', p.fill || 'none');
        if (p.line) { g.setAttribute('stroke', p.line); g.setAttribute('stroke-width', p.lw || 1); }
        if (p.alpha != null) g.setAttribute('opacity', String(p.alpha));
        s.append(g);
        slide.append(role(s, p));
      } else if (p.type === 'poly') {
        // icons and hand-drawn strokes: the same points as the file's freeform shape, round ends like its stroke
        const s = document.createElementNS(SVGNS, 'svg');
        s.setAttribute('class', 'sp-line'); s.setAttribute('viewBox', '0 0 960 540'); s.setAttribute('preserveAspectRatio', 'none');
        const pts = (p.pts || []).map(([x, y]) => `${(x * 960).toFixed(2)},${(y * 540).toFixed(2)}`).join(' ');
        const g = document.createElementNS(SVGNS, p.closed ? 'polygon' : 'polyline');
        g.setAttribute('points', pts);
        g.setAttribute('fill', p.fill || 'none');
        if (p.line) {
          g.setAttribute('stroke', p.line); g.setAttribute('stroke-width', p.lw || 1);
          g.setAttribute('stroke-linecap', 'round'); g.setAttribute('stroke-linejoin', 'round');
        }
        if (p.alpha != null) g.setAttribute('opacity', String(p.alpha));
        s.append(g);
        slide.append(role(s, p));
      } else if (p.type === 'line') {
        // each line in its own layer keeps the drawing order (a line under the text drawn after it)
        const s = document.createElementNS(SVGNS, 'svg');
        s.setAttribute('class', 'sp-line'); s.setAttribute('viewBox', '0 0 960 540'); s.setAttribute('preserveAspectRatio', 'none');
        const l = document.createElementNS(SVGNS, 'line');
        l.setAttribute('x1', p.x1 * 960); l.setAttribute('y1', p.y1 * 540); l.setAttribute('x2', p.x2 * 960); l.setAttribute('y2', p.y2 * 540);
        l.setAttribute('stroke', p.color); l.setAttribute('stroke-width', p.lw || 1);
        if (p.dash) l.setAttribute('stroke-dasharray', '6 4');
        s.append(l);
        slide.append(role(s, p));
      } else if (p.type === 'text') {
        const n = box(el('div', { class: 'sp sp-t' + (p.valign === 'm' ? ' m' : p.valign === 'b' ? ' b' : '') + (p.ov || (p.paras || []).some((q) => q.segs) ? ' ov' : '') + (p.nowrap ? ' nw' : '') }), p);
        if (p.inset) n.style.padding = [p.inset[1], p.inset[2], p.inset[3], p.inset[0]].map((v) => fs(v || 0)).join(' ');  // [l, t, r, b]
        if (p.vert) n.style.writingMode = p.vert > 0 ? 'vertical-rl' : 'sideways-lr';
        for (const q of p.paras || []) n.append(q.runs ? oxPara(q) : para(q));
        turn(n, p);
        slide.append(role(n, p));
      } else if (p.type === 'pic') {
        if (p.src) {  // a picture from a template's file: stretched to its box, cropped as the file crops it
          const n = box(el('div', { class: 'sp sp-pic ox' }), p);
          const im = el('img', { src: p.src, alt: '' });
          const c = p.crop || [0, 0, 0, 0];
          const w = 1 - c[0] - c[2], h = 1 - c[1] - c[3];
          Object.assign(im.style, { width: `${100 / (w || 1)}%`, height: `${100 / (h || 1)}%`, left: `${-100 * c[0] / (w || 1)}%`, top: `${-100 * c[1] / (h || 1)}%` });
          if (p.oval) n.style.borderRadius = '50%';
          if (p.line) n.style.boxShadow = `inset 0 0 0 ${Math.max(0.5, p.lw || 0.75) * PT}cqw ${p.line}`;
          if (p.alpha != null) n.style.opacity = String(p.alpha);
          n.append(im);
          turn(n, p);
          slide.append(role(n, p));
          continue;
        }
        const n = box(el('div', { class: 'sp sp-pic' + (p.role === 'figure' ? ' sl-fig ox' : '') }), p);
        const url = p.url || figureUrl((figs || [])[p.figure - 1]);  // p.url: your logo (app/slides.py, Your style)
        if (url) {
          // what a screen reader says for the figure: its caption or the slide's title (the file's alt text too)
          const im = el('img', { src: url, alt: p.url ? 'Logo' : (p.alt || `Figure ${p.figure}`) });
          // the figure on what the file puts under it: the slide's own colour for one drawn in the theme, white otherwise
          if (!p.url) im.style.background = figureBg((figs || [])[p.figure - 1]);
          n.append(im);
        }
        slide.append(n);
      } else if (p.type === 'table') {
        const t = box(el('table', { class: 'sp-tab' }), p);
        t.style.fontFamily = p.css || 'system-ui, sans-serif';
        t.style.fontSize = fs(p.size);
        const rows = [p.columns || [], ...(p.rows || [])];
        // as measured by the server (app/slides_design.py table_layout), the same as in the file: each column as wide
        // as what it holds, each row as tall as its lines, numeric columns flush right, one emphasised row
        const measured = (p.widths || []).length === (p.columns || []).length && (p.heights || []).length === rows.length;
        if (measured) {
          t.classList.add('m');
          t.append(el('colgroup', {}, ...p.widths.map((w) => { const c = el('col'); c.style.width = pc(w); return c; })));
        }
        rows.forEach((r, i) => {
          const tr = el('tr');
          const strong = !!p.emph && i === p.emph;
          if (measured && p.h) tr.style.height = pc(p.heights[i] / p.h);
          r.forEach((c, ci) => {
            const td = mathInto(el(i ? 'td' : 'th'), (p.segs || {})[`${i}_${ci}`], c);
            td.style.font = 'inherit';  // the chat's own table header style (.md th: 12.5px) must not reach the slide
            if ((p.align || [])[ci] === 'r') td.className = 'r';
            td.style.background = i === 0 ? p.head_fill : strong ? (p.emph_fill || p.stripe) : (i % 2 === 0 ? p.stripe : (p.base || '#FFFFFF'));
            td.style.color = i === 0 ? p.head_color : p.ink;
            td.style.fontWeight = i === 0 || strong ? '700' : '400';
            const own = (p.cells || {})[`${i}_${ci}`];  // a priority cell (app/slides_gantt.py): its level's colour
            if (own) { td.style.background = own.fill; td.style.color = own.color; td.style.fontWeight = '700'; }
            td.style.borderBottom = `${0.75 * PT}cqw solid ${p.rule}`;
            tr.append(td);
          });
          t.append(tr);
        });
        slide.append(t);
      }
    }
    void lines;
    return slide;
  }

  // ---------------------------------------------------------------- an uploaded template's own kinds of slide
  const pct = (b) => ({ left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` });
  const place = (node, b) => { Object.assign(node.style, pct(b)); return node; };
  function fontStack(name, fallback) { return name ? `"${String(name).replace(/["\\]/g, '')}", ${fallback}` : fallback; }

  function drawTemplateSlide(s, th, figs, prims) {
    const drawn = !!prims;
    if (drawn) s = { ...s, layout: 'bullets', bullets: [] };  // the template's title layout; the app draws the rest
    if (s.layout === 'backup') s = { ...s, layout: 'section' };  // the backup divider: the template's section layout
    if (s.layout === 'agenda' || s.layout === 'references') s = { ...s, layout: 'bullets' };
    // a figure slide with no figure in this answer is saved as a plain slide (app/slides.py export): shown the same
    if (s.layout === 'figure' && (!s.figure || !(figs || [])[s.figure - 1])) {
      s = { ...s, layout: 'bullets', bullets: [...(s.bullets || []), ...(s.caption ? [s.caption] : [])] };
    }
    const k = (th.kinds && th.kinds[s.layout]) || (th.kinds && th.kinds.bullets) || {};
    const colors = th.colors || {};
    const bg = (k.background && (k.background.color || k.background.image)) ? k.background : (th.background || {});
    const dark = !!k.dark;
    const ts = th.title_style || {}, bs = th.body_style || {};
    const ink = dark ? (colors.lt1 || '#ffffff') : (bs.color || colors.dk1 || '#111111');
    const titleInk = dark ? (colors.lt1 || '#ffffff') : (ts.color || colors.dk1 || '#111111');
    const slide = el('div', { class: 'sl-slide', role: 'img', 'aria-label': s.title || s.layout });
    slide.style.aspectRatio = String(th.aspect || 16 / 9);
    slide.style.color = ink;
    slide.style.fontFamily = fontStack(bs.font || (th.fonts && th.fonts.minor), 'system-ui, sans-serif');
    const layer = el('div', { class: 'sl-bg' });
    layer.style.backgroundColor = bg.color || colors.lt1 || '#ffffff';
    if (bg.image) layer.style.backgroundImage = `url("${bg.image}")`;
    slide.append(layer);
    for (const p of [...(th.pictures || []), ...(k.pictures || [])]) {
      if (/^data:image\/(png|jpeg);base64,/.test(p.src)) slide.append(place(el('img', { class: 'sl-pic', src: p.src, alt: '' }), p));
    }
    const defT = { x: 0.07, y: 0.06, w: 0.86, h: 0.16 };
    const content = { x: 0.07, y: ((k.title || defT).y + (k.title || defT).h) + 0.03, w: 0.86, h: 0 };
    content.h = Math.max(0.2, 0.9 - content.y);
    const tBox = k.title || defT;
    const title = (text, center) => {
      if (!text) return;
      const t = place(el('div', { class: 'sl-t' + (center ? ' center' : ''), text }), tBox);
      t.style.color = titleInk;
      t.style.fontWeight = ts.bold ? '700' : '400';
      t.style.fontFamily = fontStack(ts.font || (th.fonts && th.fonts.major), 'system-ui, sans-serif');
      slide.append(t);
    };
    const list = (items, bx, head) => {
      const b = place(el('div', { class: 'sl-b' }), bx);
      if (head) b.append(el('div', { class: 'sl-colh', text: head }));
      const ul = el('ul');
      let last = null;
      for (const it of items || []) {
        if (Array.isArray(it)) {
          const sub = el('ul');
          for (const x of it) sub.append(el('li', { text: x }));
          (last || ul).append(sub);
        } else { last = el('li', { text: it }); ul.append(last); }
      }
      b.append(ul);
      slide.append(b);
    };
    const bodyBox = (i) => (k.body && k.body[i]) || null;
    if (s.layout === 'title' || s.layout === 'closing' || s.layout === 'section') {
      title(s.title, s.layout !== 'section' || !!k.center);
      if (s.subtitle) {
        const sb = k.subtitle || { x: 0.1, y: Math.min(0.85, tBox.y + tBox.h + 0.02), w: 0.8, h: 0.12 };
        const sub = place(el('div', { class: 'sl-b sl-sub', text: s.subtitle }), sb);
        sub.style.whiteSpace = 'pre-line';  // its lines as written
        slide.append(sub);
      }
    } else if (s.layout === 'two-column') {
      title(s.title);
      const half = { ...content, w: content.w / 2 - 0.015 };
      list(s.left, bodyBox(0) || half, s.left_title);
      list(s.right, bodyBox(1) || { ...half, x: content.x + content.w / 2 + 0.015 }, s.right_title);
    } else if (s.layout === 'figure') {
      title(s.title);
      let area = k.picture || content;
      if (s.bullets && s.bullets.length) {
        const side = { ...content, x: content.x + content.w * 0.64, w: content.w * 0.36 };
        list(s.bullets, side);
        area = k.picture || { ...content, w: content.w * 0.6 };
      }
      const capH = s.caption ? 0.06 : 0;
      const fb = place(el('div', { class: 'sl-b sl-fig' }), { ...area, h: area.h - capH });
      const url = s.figure ? figureUrl(figs[s.figure - 1]) : '';
      if (url) fb.append(el('img', { src: url, alt: `Figure ${s.figure}` }));
      else fb.append(document.createTextNode(s.figure ? `Figure ${s.figure} (not in this answer)` : 'A picture goes here'));
      if (url) fb.style.border = '0';
      slide.append(fb);
      if (s.caption) slide.append(place(el('div', { class: 'sl-cap', text: s.caption }), { ...area, y: area.y + area.h - capH, h: capH }));
    } else if (s.layout === 'quote') {
      title(s.title);
      const q = place(el('div', { class: 'sl-b sl-quote' }), s.title ? content : { x: 0.1, y: 0.18, w: 0.8, h: 0.64 });
      q.append(el('div', { text: `\u201c${s.quote || ''}\u201d` }));
      if (s.by) q.append(el('div', { class: 'by', text: s.by }));
      slide.append(q);
    } else {
      title(s.title);
      if (!drawn) list(s.bullets, bodyBox(0) || content);
    }
    if (drawn) drawPrims(slide, prims, figs);
    if (s.cite && s.cite.length) slide.append(el('div', { class: 'sl-cite', text: s.cite.join('; ') }));
    return slide;
  }

  /** The fonts a template carries inside it, loaded once (app/slides.py font_info). */
  const facesDone = new Set();
  function loadFaces(faces) {
    for (const f of faces || []) {
      if (!f || !f.url || facesDone.has(f.url) || typeof FontFace !== 'function') continue;
      facesDone.add(f.url);
      try {
        const ff = new FontFace(f.family, `url("${f.url}")`, { weight: String(f.weight || 400), style: f.style || 'normal' });
        ff.load().then((x) => document.fonts.add(x)).catch(() => {});
      } catch { /* a font the browser can't read: the stand-in is shown */ }
    }
  }
  /** A slide read back from the .pptx made from your template (app/slides_ooxml.py): what PowerPoint shows. */
  function drawFromFile(prims, th, label, figs) {
    loadFaces(th.faces);
    const slide = el('div', { class: 'sl-slide sl-ox', role: 'img', 'aria-label': label || 'Slide' });
    slide.style.aspectRatio = String(th.aspect || 16 / 9);
    return drawPrims(slide, prims, figs);
  }
  /** One planned slide as the page shows it: the theme's primitives, or an uploaded template's look. */
  function drawSlide(s, view, i, figs) {
    const th0 = view.theme || {};
    if (th0.mode === 'template' && th0.rendered && (view.prims || [])[i]) {
      slideLook = null;
      return drawFromFile(view.prims[i], th0, s.title || s.layout, figs);  // your fonts and sizes are in the file already
    }
    if (view.theme && view.theme.mode === 'theme') {
      slideLook = view.theme.theme || null;  // figures are drawn in this theme (themedFigure)
      const slide = el('div', { class: 'sl-slide', role: 'img', 'aria-label': s.title || s.layout });
      slide.style.aspectRatio = String(16 / 9);
      return drawPrims(slide, (view.prims || [])[i] || [], figs);
    }
    slideLook = null;
    const slide = drawTemplateSlide(s, view.theme || {}, figs, (view.prims || [])[i] || null);
    if (view.type && window.RBSlideText) window.RBSlideText.applyToTemplateSlide(slide, s, view.type);  // your fonts and sizes
    return slide;
  }

  // ---------------------------------------------------------------- the block: strip, editor, export, revise
  let templatesP = null;
  const templates = (fresh) => { if (fresh || !templatesP) templatesP = api('GET', '/api/slides/templates').catch(() => ({ templates: [], default: '', themes: [] })); return templatesP; };

  async function ready(src) {
    injectCSS();
    let d;
    const fonts = fontsReady();  // loading while the server lays the deck out
    try { d = await api('POST', '/api/slides/preview', { src }); }
    catch (e) { throw new Error(e.message.replace(/^These slides can.t be read: /, '')); }  // shown, and sent to the AI to fix
    await Promise.all([fonts, symbolsReady(d.prims)]);  // the slides are drawn in their own fonts, never a stand-in first
    return d;
  }
  const draw = (src, ctx) => build(ctx.got, src);

  // the slide being edited, by the block's text: an edit is saved into the answer, and when the chat draws that
  // answer again the new box opens the same slide
  const selMemo = new Map();
  const remember = (text, i) => {
    const k = String(text || '').trim();
    selMemo.delete(k);
    if (i >= 0) selMemo.set(k, i);
    while (selMemo.size > 40) selMemo.delete(selMemo.keys().next().value);
  };
  // "Show all N slides", by the block's text too: pressed, it stays pressed when the chat draws the answer again
  // (any redraw of the chat builds the box anew, and the strip went back to its first six slides)
  const allMemo = new Set();
  const rememberAll = (text, on) => {
    const k = String(text || '').trim();
    allMemo.delete(k);
    if (on) allMemo.add(k);
    while (allMemo.size > 40) allMemo.delete(allMemo.values().next().value);
  };
  // the toolbar's icons: drawn like the app's others (static/chatui.js): 18 px, a 1.5 stroke, in 32 px buttons
  const ico = (paths) => `<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
  const ICON = {
    revise: ico('<path d="M9 4.5l1.5 4 4 1.5-4 1.5-1.5 4-1.5-4-4-1.5 4-1.5z"/><path d="M15.5 3v3M14 4.5h3"/>'),
    present: ico('<rect x="2.5" y="3.5" width="15" height="10.5" rx="1.5"/><path d="M8.6 6.9v3.7l3.2-1.85z"/><path d="M7 17h6"/>'),
    open: ico('<path d="M8.5 4.5H5A1.5 1.5 0 0 0 3.5 6v9A1.5 1.5 0 0 0 5 16.5h9a1.5 1.5 0 0 0 1.5-1.5v-3.5"/><path d="M11.5 3.5h5v5"/><path d="M16.5 3.5l-7 7"/>'),
    download: ico('<path d="M10 3.5v9"/><path d="M6 8.5l4 4 4-4"/><path d="M4 16.5h12"/>'),
    pdf: ico('<path d="M11.5 2.5h-6A1.5 1.5 0 0 0 4 4v12a1.5 1.5 0 0 0 1.5 1.5h9A1.5 1.5 0 0 0 16 16V7z"/><path d="M11.5 2.5V7H16"/><path d="M7 10.5h6M7 13.5h4"/>'),
    presenter: ico('<rect x="2.5" y="3.5" width="10" height="7.5" rx="1.2"/><rect x="9.5" y="9" width="8" height="6" rx="1.2"/><path d="M5 14.5h2.5M5 17h6"/>'),
    talk: ico('<path d="M3.5 5.2l1.4 1.4 2.4-2.8"/><path d="M10 5.2h6.5"/><path d="M3.5 10.6l1.4 1.4 2.4-2.8"/><path d="M10 10.6h6.5"/><circle cx="5.2" cy="15.6" r="1.4"/><path d="M10 15.6h6.5"/>'),
    met: '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="7" cy="7" r="5.6"/><path d="M4.4 7.2l1.8 1.8 3.4-3.8"/></svg>',
    missing: '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><circle cx="7" cy="7" r="5.6" stroke-dasharray="2.4 2.2"/></svg>',
    chev: '<svg class="chev" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2.5 3.8 5 6.3l2.5-2.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };
  /** A toolbar action: its icon and its name (the name alone is hidden when the bar is narrow, and stays the
   *  button's accessible name and tooltip). */
  function dress(btn, icon, label, title) {
    btn.classList.add('sl-act');
    btn.innerHTML = icon + '<span class="sl-lbl"></span>';
    btn.lastChild.textContent = label;
    btn.dataset.label = label;
    btn.setAttribute('aria-label', label);
    btn.title = title || label;
    return btn;
  }

  function build(first, src) {
    const outline = first.outline;
    let view = { theme: first.theme, planned: first.planned || [], prims: first.prims || [], type: first.type || {}, fonts: first.fonts || [], paper: first.paper_figs || {} };
    let talk = first.talk || { id: '', choices: [], offer: '' };  // the deck as a talk (app/slides_skeleton.py report)
    let cur = src;              // the block's text as the answer has it (what an edit replaces)
    const was = selMemo.get(String(src || '').trim());
    let sel = Number.isInteger(was) && was < outline.slides.length ? was : -1;
    const bx = el('div', { class: 'sl-box' });
    const msg = el('div', { class: 'sl-msg' });
    const strip = el('div', { class: 'sl-strip', role: 'list', 'aria-label': 'Slides' });
    const big = el('div', { class: 'sl-big' });
    const editor = el('div', { class: 'sl-editor' });
    const count = el('span', { class: 'sl-n' });
    const fontNote = el('div', { class: 'sl-fontnote', hidden: true, role: 'note' });
    // the look: a button showing what these slides use, opening a gallery of every look's title slide for this deck
    const look = el('button', { class: 'sl-btn sl-look', type: 'button', 'aria-expanded': 'false', 'aria-haspopup': 'true',
      title: 'The look of these slides: a built-in theme, your style, or your own PowerPoint template' });
    const gal = el('div', { class: 'sl-gal', hidden: true });
    const styleBox = el('div', { class: 'sl-style', hidden: true });
    // Text: a font, a size and a weight for each kind of text (static/slidetext.js), kept in the outline ("type")
    const textBtn = el('button', { class: 'sl-btn sl-textbtn', type: 'button', text: 'Text', 'aria-expanded': 'false',
      title: 'Fonts and sizes of these slides (titles, text, captions, tables, footer)' });
    const textBox = el('div', { class: 'sl-textbox', hidden: true });
    const tooLong = () => {
      const n = (view.planned || []).filter((p) => p.too_long && p.too_long.length).length;
      return n ? `${n} slide${n === 1 ? '' : 's'} too long at these sizes (kept at your size): shorten ${n === 1 ? 'it' : 'them'} or choose a smaller size.` : '';
    };
    function closeText(focus) {
      textBox.hidden = true; textBtn.setAttribute('aria-expanded', 'false');
      if (focus !== false) textBtn.focus({ preventScroll: true });
    }
    function openText() {
      if (!window.RBSlideText) return;
      const fonts = view.fonts && view.fonts.length ? view.fonts : [];
      const p = window.RBSlideText.panel({ type: outline.type || {}, fonts, note: tooLong(),
        onChange: (t) => { if (Object.keys(t).length) outline.type = t; else delete outline.type; changed(false); },
        onClose: (wasReset) => { if (wasReset) { delete outline.type; changed(true); } closeText(); } });
      textBox.replaceChildren(p);
      textBox.hidden = false; textBtn.setAttribute('aria-expanded', 'true');
      const first = p.querySelector('select'); if (first) first.focus({ preventScroll: true });
    }
    textBtn.addEventListener('click', () => { if (textBox.hidden) openText(); else closeText(); });
    let gallery = first.gallery || [];
    const file = el('input', { type: 'file', accept: '.pptx,.potx,.pptm,.potm,.ppsx,.thmx,application/vnd.openxmlformats-officedocument.presentationml.presentation,application/vnd.openxmlformats-officedocument.presentationml.template', hidden: true });
    // open: in PowerPoint itself when this computer has it (never the default app, often Keynote), else presented
    // here in the browser, slide by slide, drawn the same way as the file
    const openBtn = el('button', { class: 'sl-btn sl-openbtn', type: 'button' });
    const presents = () => openBtn.dataset.label === 'Present';
    const asPresent = () => dress(openBtn, ICON.present, 'Present', 'Present these slides here, full window (PowerPoint isn\u2019t on this computer)');
    if (first.powerpoint === false) asPresent(); else dress(openBtn, ICON.open, 'Open in PowerPoint', 'Save to your Downloads and open in PowerPoint');
    const dl = dress(el('button', { class: 'sl-btn sl-main', type: 'button' }), ICON.download, 'Download .pptx', 'A PowerPoint file (opens in PowerPoint, Keynote and Google Slides). The built-in themes\u2019 fonts are inside the file for PowerPoint; Keynote shows them only where they are installed.');
    // export: the deck as a PDF, or a handout of it (several slides a page, with the notes), from one menu
    const exportBtn = dress(el('button', { class: 'sl-btn sl-exportbtn', type: 'button', 'aria-haspopup': 'menu', 'aria-expanded': 'false' }), ICON.pdf, 'Export', 'Save these slides as a PDF, or as a handout to print');
    exportBtn.insertAdjacentHTML('beforeend', ICON.chev);
    const exportMenu = el('div', { class: 'sl-menu', role: 'menu', 'aria-label': 'Export', hidden: true });
    const exportWrap = el('span', { class: 'sl-menuwrap' }, exportBtn, exportMenu);
    const hand = el('div', { class: 'sl-hand', hidden: true, role: 'group', 'aria-label': 'Handout' });
    // presenter view: your notes, the next slide and a timer in a second window while this one shows the slides
    const presBtn = dress(el('button', { class: 'sl-btn sl-presbtn', type: 'button' }), ICON.presenter, 'Presenter view', 'Present with your notes, the next slide and a timer in a second window');
    // the talk plan: the kind of talk (its skeleton), the slide budget used and each beat as met or missing
    const talkBtn = dress(el('button', { class: 'sl-btn sl-talkbtn', type: 'button', 'aria-expanded': 'false' }), ICON.talk, 'Talk plan',
      'The kind of talk these slides are for: its slide budget and the beats it needs');
    const talkBox = el('div', { class: 'sl-talk', hidden: true });
    const talkSum = el('div', { class: 'sl-talksum', hidden: true });
    const revBtn = dress(el('button', { class: 'sl-btn', type: 'button', 'aria-expanded': 'false' }), ICON.revise, 'Revise with AI', 'Ask your AI to change these slides');
    const rev = el('div', { class: 'sl-rev', hidden: true });
    const revIn = el('input', { type: 'text', placeholder: 'How should they change? e.g. “shorter, and add a slide on methods”', 'aria-label': 'How to revise the slides' });
    const revGo = el('button', { class: 'sl-btn sl-main', type: 'button', text: 'Revise' });
    rev.append(revIn, revGo);
    const say = (t, err) => { msg.textContent = t || ''; msg.classList.toggle('err', !!err); };

    // keep an edit: the answer gets the new outline (static/app.js rb:block-repaired), and Show code shows it. At once, at
    // every letter: when the conversation is drawn again, it is drawn with it
    function persist() {
      const next = JSON.stringify(outline, null, 2);
      if (next === cur) return;
      B().repaired('slides', cur, next, bx);  // this answer only
      remember(cur, -1);
      rememberAll(cur, false);
      cur = next;
      remember(cur, sel);
      rememberAll(cur, allSlides);
      const vis = bx.closest('.md-visual');
      const code = vis && vis.querySelector('.md-visual-code code');
      if (code) code.textContent = next;
    }

    function figs() { return answerFigures(bx).concat(refFigures(bx, outline.figures_from)); }
    /** The figures as the slides draw them: the answer's, and each paper figure (app/slides_paperfig.py) at its own
     *  number (101, 102, …), as the picture the app cut from the paper's PDF. */
    function drawFigs() {
      const f = figs();
      for (const [k, pf] of Object.entries((view && view.paper) || {})) if (pf && pf.status === 'ok' && pf.url) f[Number(k) - 1] = { rbUrl: pf.url, rbBg: '#fff' };
      return f;
    }
    /** The request these slides answer (the user's message above the answer): its wording may offer a talk skeleton. */
    function question() {
      if (!bx.isConnected) return '';
      let q = bx.closest('.msg'); q = q && q.previousElementSibling;
      while (q && !q.classList.contains('user')) q = q.previousElementSibling;
      return q ? (q.textContent || '').trim().slice(0, 600) : '';
    }
    // how many slides the question asked for ("a 10-slide defense outline", "make 7 slides"): a shorter outline gets
    // its structure filled in by the app (app/slides_design.py _fill_to), and a small model is asked once for the rest
    function askedFromQuestion() {
      if ((outline.asked && (outline.kind || outline.template)) || !bx.isConnected) return;
      const msg = bx.closest('.msg');
      let q = msg && msg.previousElementSibling;
      while (q && !q.classList.contains('user')) q = q.previousElementSibling;
      // what the deck is for, when the outline doesn't say ("a journal club", "a conference talk"): it picks the look
      // (the server writes it into new answers; this covers earlier ones)
      const kind = !outline.kind && !outline.template && q && /journal club|reading group|conference(?: talk)?|symposium|seminar|colloquium|invited talk|keynote|workshop|thesis|dissertation|committee|defen[cs]e|qualif\w*|group meeting|lab meeting|weekly update|progress update|\btalk\b/i.exec(q.textContent || '');
      if (kind) outline.kind = kind[0].toLowerCase();
      if (outline.asked) return;
      const words = { five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, fifteen: 15, twenty: 20 };
      const m = q && /\b(\d{1,2}|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)[\s-]*(?:slides?|slide deck|-slide)\b/i.exec(q.textContent || '');
      const n = m ? (words[m[1].toLowerCase()] || parseInt(m[1], 10)) : 0;
      if (n >= 3 && n <= 60) outline.asked = n;
    }
    // once the box is on the page: the asked length, and a redraw when it changes what the app adds
    (function whenAttached(tries) {
      if (!bx.isConnected) { if (tries < 40) setTimeout(() => whenAttached(tries + 1), 50); return; }
      const had = outline.asked, hadKind = outline.kind;
      askedFromQuestion();
      // a request that names a length or a kind of talk ("a 12 minute talk"): planned again with it, to offer its skeleton
      const offers = !talk.id && !talk.declined && !talk.offer && /\bmin(ute)?s?\b|lightning|review|pitch|conference|symposium/i.test(question());
      if ((outline.asked && outline.asked !== had) || outline.kind !== hadKind || offers) refresh(0);
    })(0);
    let expanded = !!outline.expanded;
    async function expandOnce(d) {
      if (expanded || !d || !d.lite || !outline.asked || (d.planned || []).length >= outline.asked) return;
      expanded = true; outline.expanded = true;
      const have = (d.planned || []).length;
      say(`Asking your AI for ${outline.asked - have} more slide${outline.asked - have === 1 ? '' : 's'}…`);
      try {
        const r = await api('POST', '/api/slides/revise', { outline, instruction: `The deck has ${have} slides but ${outline.asked} were asked for. Add ${outline.asked - have} slides with real content from the topic (methods, results, discussion, limitations, next steps), each with a clear title and 2 to 4 short points. Keep every existing slide.` });
        if (r && r.outline && (r.outline.slides || []).length > (outline.slides || []).length) {
          outline.slides = r.outline.slides; persist(); await refresh(0); say('');
        } else say('');
      } catch (e) { say(''); }
    }
    // each figure's width / height as the slides draw it (onReady: once a figure is drawn again for the slides)
    const figAspects = (onReady) => figs().map((v) => {
      const tf = themedFigure(v, onReady);  // drawn again for the slides: its own shape
      if (tf && tf.aspect) return tf.aspect;
      const wide = wideDiagram(v, onReady);  // a tall diagram: laid out for the slide, then asked again
      if (wide) return wide.aspect;
      const g = v.querySelector('.md-visual-fig svg, .md-visual-fig img'); const r = g && g.getBoundingClientRect();
      return r && r.height > 0 ? +(r.width / r.height).toFixed(3) : null; });
    // the deck as planned by the server for the outline as it is now (after an edit: asked again, shortly)
    let seq = 0, refT = 0;
    async function refresh(delay) {
      clearTimeout(refT);
      const run = async () => {
        const mine = ++seq;
        try {
          // each figure's proportions as drawn: a tall one gets a full-height column (the file measures its PNG the same way)
          askedFromQuestion();  // attached by now: the question above the answer can be read
          slideLook = view && view.theme && view.theme.mode === 'theme' ? (view.theme.theme || slideLook) : slideLook;
          const aspects = figAspects(() => refresh(0));
          const d = await api('POST', '/api/slides/preview', { outline, template: outline.template || '', figures: figs().length, aspects, question: question() });
          await symbolsReady(d.prims);
          if (mine !== seq) return;
          view = { theme: d.theme, planned: d.planned || [], prims: d.prims || [], type: d.type || {}, fonts: d.fonts || [], paper: d.paper_figs || {} };
          talk = d.talk || talk;
          if (!textBox.hidden && textBox.firstChild && textBox.firstChild.setStatus) textBox.firstChild.setStatus(tooLong());
          slideLook = view.theme && view.theme.mode === 'theme' ? (view.theme.theme || null) : null;
          for (const v of figs()) themedFigure(v, () => { if (mine === seq) refresh(0); });  // planned again with its shape
          gallery = d.gallery || gallery;
          if (d.powerpoint === false && !presents()) asPresent();
          expandOnce(d);
          paintStrip(); paintBig(); paintTalk();
          followPlan();  // its beat and its place (talk or backup) follow the plan
          fillTemplates(false);  // the button names the look (and why the app chose it)
          if (!gal.hidden) paintGallery(false);
        } catch (e) { if (mine === seq) say(e.message, true); }
      };
      if (delay) refT = setTimeout(run, delay); else await run();
    }
    // a slide's number as the deck shows it: backup slides are numbered on their own ("B2")
    const slideNo = (p, j) => (p && p.backup && p.backup_no ? `B${p.backup_no}` : p && p.layout === 'backup' ? 'Backup' : String(j + 1));
    function numLabel(p, j) {
      const n = el('span', { class: 'sl-num', text: slideNo(p, j) });
      if (p.backup && p.moved) n.append(el('i', { class: 'bkt', text: ' · moved to backup', title: 'Moved to backup by the app: the talk was over its slide budget. Untick “Backup slide” to keep it in the talk.' }));
      if (p.too_long && p.too_long.length) n.append(el('b', { class: 'sl-long', text: ' · too long at your text size',
        title: 'The text doesn\u2019t fit at the size you chose (it is kept at that size): shorten it, split the slide, or choose a smaller size under Text' }));
      if (p.src == null && AUTO[p.layout]) n.append(el('i', { text: ` · added: ${AUTO[p.layout]}` }));
      else if (p.auto && p.src != null) n.append(el('i', { text: p.auto === 'two-column' ? ' · as two columns' : p.auto === 'stat' ? ' · as a big number' : p.auto === 'process' ? ' · as a process' : p.auto === 'table' ? ' · as a table' : p.auto === 'statement' ? ' · as a statement' : '' }));
      const q = qualityDot(p, j);
      if (q) n.append(q);
      return n;
    }
    // the content check's score for a slide (app/slides_lint.py): a small dot after its number, green when nothing
    // needed repair; the reasons on hover, and on a click (or Enter) in a small box under the slide
    let qOpen = -1;
    const qWord = { good: 'Good', fair: 'Fair', poor: 'Needs work' };
    const comesFrom = (p, i) => !!p && p.src != null && (p.src === i || (p.also || []).includes(i));
    function qualityText(p) {
      const q = p.quality;
      return `${qWord[q.level] || 'Good'} (${q.score} of 100)` + ((q.reasons || []).length ? `: ${q.reasons.join('; ')}` : ': nothing to fix');
    }
    function qualityDot(p, j) {
      const q = p.quality;
      if (!q || typeof q.score !== 'number') return null;
      const b = el('button', { type: 'button', class: `sl-q ${q.level || 'good'}`, title: qualityText(p),
        'aria-label': `Slide ${j + 1} quality: ${qualityText(p)}`, 'aria-expanded': String(qOpen === j) });
      const flip = (e) => { e.stopPropagation(); e.preventDefault(); qOpen = qOpen === j ? -1 : j; paintStrip(); const again = strip.children[j] && strip.children[j].querySelector('.sl-q'); if (again) again.focus(); };
      b.addEventListener('click', flip);
      b.addEventListener('keydown', (e) => { if (e.key === 'Escape' && qOpen === j) flip(e); });  // Enter and Space click it
      return b;
    }
    function qualityBox(p) {
      const q = p.quality;
      const box = el('div', { class: 'sl-qpop', role: 'note' }, el('b', { text: `${qWord[q.level] || 'Good'} · ${q.score} of 100` }));
      box.addEventListener('click', (e) => e.stopPropagation());
      if ((q.reasons || []).length) box.append(el('ul', {}, ...q.reasons.map((r) => el('li', { text: r }))));
      else box.append(el('div', { text: 'Nothing to fix on this slide.' }));
      // an outline slide that was joined to this one, or left out beside it, can still be opened
      for (const i of (p.also || [])) {
        if (!outline.slides[i]) continue;
        box.append(el('button', { type: 'button', class: 'sl-more', text: `Edit outline slide ${i + 1}${outline.slides[i].title ? `: ${outline.slides[i].title}` : ''}`,
          onclick: (e) => { e.stopPropagation(); qOpen = -1; select(i, true); } }));
      }
      return box;
    }
    // the strip grows with the deck instead of scrolling inside itself (a thick inner scrollbar on Windows): the first
    // FEW slides, then "Show all N slides", which stays open, and opens by itself when the slide being edited is further down
    const FEW = 6;
    let allSlides = allMemo.has(String(cur || '').trim());
    // one button for the life of the box, left where it is when the strip is drawn again: the strip is drawn again
    // whenever a plan comes back (a figure above the deck got its shape, say), and a new button put in between the
    // press and the release of a click meant the click never happened (the strip stayed at six slides, or stayed
    // open after "Show fewer": seen now and then in the builds, on any theme, in both engines)
    const moreBtn = el('button', { type: 'button', class: 'sl-more',
      onclick: () => { allSlides = moreBtn.dataset.all === '1'; rememberAll(cur, allSlides); paintStrip(); } });
    // nor is it drawn while a mouse button is down on it: a slide taken away between the press and the release of a click
    // does not open
    let pressed = false, due = false;
    strip.addEventListener('pointerdown', () => { pressed = true; });
    strip.addEventListener('click', () => { pressed = false; }, true);
    for (const t of ['pointerup', 'pointercancel']) strip.addEventListener(t, () => setTimeout(() => { pressed = false; if (due) paintStrip(); }, 0));
    strip.addEventListener('pointerleave', () => { pressed = false; if (due) paintStrip(); });
    function paintStrip() {
      due = pressed;
      if (due) return;
      const f = drawFigs();
      const n = view.planned.length, at = sel >= 0 ? view.planned.findIndex((q) => comesFrom(q, sel)) : -1;
      if (qOpen >= n) qOpen = -1;
      if (at >= FEW || bigAt >= FEW) allSlides = true;
      const upto = allSlides || n <= FEW + 1 ? n : FEW;
      const more = n > upto || (allSlides && n > FEW + 1);
      const moreText = n > upto ? `Show all ${n} slides` : 'Show fewer slides';
      if (moreBtn.textContent !== moreText) moreBtn.textContent = moreText;  // (WebKit: new text under a held pointer loses the click too)
      moreBtn.dataset.all = n > upto ? '1' : '0';
      const thumbs = view.planned.slice(0, upto).map((p, j) => {
        const on = comesFrom(p, sel);
        const t = el('div', { class: 'sl-th' + (on ? ' on' : '') + (p.backup ? ' bk' : ''), role: 'listitem', tabindex: '0',
          title: p.src == null ? `Slide ${slideNo(p, j)}: added by the app (it follows the deck)` : `${p.backup ? 'Backup slide' : 'Slide'} ${slideNo(p, j)}: ${p.title || p.layout}. Click to edit`,
          onclick: () => pick(p, j),
          onkeydown: (e) => { if (e.target !== t) return; if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(p, j); } } },
        drawSlide(p, view, j, f), numLabel(p, j));
        if (qOpen === j && p.quality) t.append(qualityBox(p));
        return t;
      });
      for (const c of [...strip.children]) if (c !== moreBtn || !more) c.remove();
      if (more && moreBtn.parentNode !== strip) strip.append(moreBtn);
      if (more) moreBtn.before(...thumbs); else strip.append(...thumbs);
      const spare = view.planned.filter((q) => q.backup).length, shownN = view.planned.length - spare - (spare ? 1 : 0);
      count.textContent = `${shownN} slide${shownN === 1 ? '' : 's'}${spare ? ` + ${spare} backup` : ''}`;
      // a template font that isn't on this computer: said once, with what the preview shows instead
      // and a template whose slides could not be read back from the file: this preview is an approximation, said so
      const tplTheme = (view.theme && view.theme.mode === 'template') ? view.theme : null;
      const fnote = [tplTheme && !tplTheme.rendered && tplTheme.approx ? 'This preview is approximate: the slides could not be drawn from the template file itself. The downloaded .pptx is what counts.' : '',
        (tplTheme && tplTheme.font_note) || '', (tplTheme && tplTheme.link_note) || ''].filter(Boolean).join(' ');
      fontNote.textContent = fnote; fontNote.hidden = !fnote;
    }
    let bigAt = -1;  // which planned slide the large view shows
    function shown() { return bigAt >= 0 ? bigAt : (sel >= 0 ? view.planned.findIndex((q) => comesFrom(q, sel)) : -1); }
    /** A click on slide j shows it large and opens the outline slide it came from (clicking it again closes it). A
     *  long list split over two slides comes from one outline slide: either half opens it. */
    function pick(p, j) {
      if (shown() === j) { bigAt = -1; select(-1); return; }
      bigAt = j;
      select(p.src == null ? -1 : p.src, true);
    }
    function paintBig() {
      const j = shown();
      if (j < 0 || !view.planned[j]) { big.replaceChildren(); return; }
      const p = view.planned[j];
      const note = p.src == null && AUTO[p.layout] ? el('div', { class: 'sl-auto', text: `Added by the app: ${AUTO[p.layout]}. It follows the deck as you edit it.` }) : null;
      // what the content check did to this slide, or still finds wrong with it (nothing is said about a good one)
      const why = p.quality && (p.quality.reasons || []).length ? el('div', { class: 'sl-qnote', text: qualityText(p) + '.' }) : null;
      big.replaceChildren(...[drawSlide(p, view, j, drawFigs()), note, why].filter(Boolean));
    }
    // ---- the talk plan (app/slides_skeleton.py): the skeleton, the budget used, each beat as met or missing
    function goTo(j) {
      const p = view.planned[j];
      if (!p) return;
      bigAt = j;
      if (j >= FEW) allSlides = true;
      select(p.src == null ? -1 : p.src, true);
      paintStrip();
      const th = strip.children[j];
      if (th && th.scrollIntoView) th.scrollIntoView({ block: 'nearest' });
    }
    function toggleTalk(open, refocus) {
      const show = open == null ? talkBox.hidden : open;
      talkBox.hidden = !show; talkBtn.setAttribute('aria-expanded', String(show));
      if (show) { paintTalkBox(); const pick = talkBox.querySelector('select'); if (pick) pick.focus({ preventScroll: true }); }
      else if (refocus) talkBtn.focus({ preventScroll: true });
      const o = talkSum.querySelector('.sl-tk-open'); if (o) o.setAttribute('aria-expanded', String(show));
    }
    function useSkeleton(sid) {
      outline.skeleton = sid || 'none';  // "none": said on purpose, so no skeleton is offered again
      delete outline.offer;
      changed(true);
    }
    function paintTalk() {
      const t = talk || {};
      const kids = [];
      if (t.id) {
        const met = t.beats.filter((b) => b.met).length, miss = t.beats.filter((b) => !b.met);
        const off = t.used > t.budget[1] || t.used < t.budget[0];
        const open = el('button', { type: 'button', class: 'sl-tk-open', title: 'Open the talk plan', 'aria-expanded': String(!talkBox.hidden) },
          el('b', { text: t.name }),
          el('span', { class: 'sl-tk-used' + (off ? ' bad' : ''), text: `${t.used} of ${t.budget[0]} to ${t.budget[1]} slides` }),
          el('span', { class: 'sl-tk-beats' + (miss.length ? ' bad' : ''), text: miss.length ? `${met} of ${t.beats.length} beats, missing: ${miss.map((b) => b.name).join('; ')}` : `all ${t.beats.length} beats` }));
        open.addEventListener('click', () => toggleTalk());
        kids.push(open);
      } else if (t.offer && !t.declined) {
        const c = (t.choices || []).find((x) => x.id === t.offer);
        if (c) {
          kids.push(el('span', { text: `The request reads like ${c.a}.` }),
            el('button', { class: 'sl-btn sl-tk-use', type: 'button', text: 'Use that skeleton', title: `${c.budget[0]} to ${c.budget[1]} content slides, and its beats: ${c.beats.map((b) => b.name).join('; ')}`, onclick: () => useSkeleton(c.id) }),
            el('button', { class: 'sl-btn sl-tk-no', type: 'button', text: 'No thanks', onclick: () => useSkeleton('') }));
        }
      }
      talkSum.replaceChildren(...kids);
      talkSum.hidden = !kids.length;
      talkBtn.title = t.id ? `Talk plan: ${t.name}` : 'The kind of talk these slides are for: its slide budget and the beats it needs';
      if (!talkBox.hidden) paintTalkBox();
    }
    function paintTalkBox() {
      const t = talk || {};
      const sk = t.id ? t : null;
      const focused = talkBox.contains(document.activeElement) && document.activeElement.tagName === 'SELECT';
      const pid = id();
      const pick = el('select', { id: pid }, el('option', { value: '', text: 'No skeleton' }),
        ...(t.choices || []).map((c) => el('option', { value: c.id, text: `${c.name}: ${c.budget[0]} to ${c.budget[1]} slides` })));
      pick.value = sk ? sk.id : '';
      pick.addEventListener('change', () => useSkeleton(pick.value));
      const close = el('button', { class: 'sl-btn', type: 'button', text: 'Close', onclick: () => toggleTalk(false, true) });
      const kids = [el('div', { class: 'sl-gal-h' }, el('label', { for: pid, text: 'Talk plan' }), pick, el('span', { class: 'sl-sp' }), close)];
      const backIdx = view.planned.findIndex((q) => q.backup);
      const backup = () => {
        kids.push(el('h4', { text: 'Backup slides' }));
        if (t.backup) {
          kids.push(el('p', {}, document.createTextNode(`${t.backup} backup slide${t.backup === 1 ? '' : 's'} after the closing slide, numbered B1${t.backup > 1 ? ` to B${t.backup}` : ''} and not counted in the budget.` +
            (t.moved ? ` ${t.moved} ${t.moved === 1 ? 'was' : 'were'} moved there by the app to meet the budget: untick “Backup slide” on a slide to keep it in the talk.` : '') + ' '),
          el('button', { type: 'button', class: 'sl-more sl-tk-backup', text: 'Show the backup slides', onclick: () => goTo(backIdx) })));
        } else kids.push(el('p', { text: 'None yet. Tick “Backup slide” on a slide to move it after the closing slide: it stays in the file for the questions and is not counted.' }));
      };
      if (!sk) {
        kids.push(el('p', { text: 'Pick the kind of talk. The app then checks these slides against its slide budget and the beats it needs, and moves what is over the budget to backup slides after the closing slide.' }));
        backup();
      } else {
        const [lo, hi] = sk.budget, max = Math.max(Math.ceil(hi * 1.25), sk.used, 1);
        const off = sk.used > hi || sk.used < lo;
        const meter = el('div', { class: 'sl-tk-meter', role: 'img', 'aria-label': `${sk.used} of ${lo} to ${hi} content slides` },
          el('i'), el('span'));
        meter.firstChild.style.left = `${(lo - 1) / max * 100}%`; meter.firstChild.style.width = `${(hi - lo + 1) / max * 100}%`;
        meter.lastChild.style.width = `${Math.min(1, sk.used / max) * 100}%`;
        kids.push(el('div', { class: 'sl-tk-budget' + (off ? ' bad' : '') },
          el('b', { text: `${sk.used} of ${lo} to ${hi} content slides` }), meter),
        el('p', { text: (sk.used > hi ? `${sk.used - hi} over the budget: what is left carries a beat, or you kept it in the talk. ` : sk.used < lo ? `Room for ${lo - sk.used} more. ` : '') +
          `About ${sk.minutes} minutes. Title, section, references and closing slides and backup slides are not counted.` }),
        el('h4', { text: 'Beats, in order' }));
        kids.push(el('ul', { class: 'sl-beats' }, ...sk.beats.map((b) => {
          const ic = el('span'); ic.innerHTML = b.met ? ICON.met : ICON.missing;
          const li = el('li', { class: b.met ? 'met' : 'missing', 'data-beat': b.id }, ic.firstChild, el('span', { class: 'nm', text: b.name }));
          if (b.met) {
            const p = view.planned[b.slide];
            li.append(el('button', { type: 'button', class: 'sl-more', text: `Slide ${slideNo(p, b.slide)}`, title: p ? (p.title || '') : '', onclick: () => goTo(b.slide) }));
            if (b.late) li.append(el('span', { class: 'st', text: 'earlier than usual' }));
          } else li.append(el('span', { class: 'st', text: 'missing' }));
          return li;
        })));
        kids.push(el('h4', { text: 'Does not belong in it' }), el('ul', { class: 'sl-avoid' }, ...sk.avoid.map((a) => el('li', { text: a })),
          ...(sk.stray || []).filter((j) => view.planned[j]).map((j) => el('li', {}, el('button', { type: 'button', class: 'sl-more',
            text: `Slide ${slideNo(view.planned[j], j)}: ${view.planned[j].title || view.planned[j].layout}`, title: 'It may not belong in this talk: it could be a backup slide', onclick: () => goTo(j) })))));
        backup();
      }
      talkBox.replaceChildren(...kids);
      if (focused) pick.focus({ preventScroll: true });
    }
    talkBtn.addEventListener('click', () => toggleTalk(null, true));
    talkBox.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); toggleTalk(false, true); } });
    // what the editor shows of the plan for the slide being edited: painted again only when it changes
    let edWas = '';
    /** Not under a box you are typing in: once you have left it. */
    function followPlan() {
      if (sel >= 0 && edSig() !== edWas && !window.RB.later(editor, followPlan)) paintEditor();
    }
    function edSig() {
      const j = view.planned.findIndex((q) => comesFrom(q, sel));
      const p = view.planned[j];
      const b = talk && talk.id ? (talk.beats.find((x) => x.slide === j) || {}).id || '' : '';
      const pf = paperOf(sel);
      return [sel, talk && talk.id, b, p ? !!p.backup : '', p ? !!p.moved : '', pf ? `${pf.status}:${pf.page}:${pf.credit}` : ''].join('|');
    }
    function changed(structural) {
      persist();
      refresh(structural ? 0 : 280);
    }

    function field(label, node) { return [el('label', { text: label, for: node.id }), node]; }
    let uid = 0;
    const id = () => `sl-f-${Date.now().toString(36)}-${uid++}`;
    function input(value, on, attrs = {}) {
      const n = el('input', { type: 'text', id: id(), ...attrs });
      n.value = value || '';
      n.addEventListener('input', () => { on(n.value); changed(false); });
      return n;
    }
    function area(value, on, attrs = {}) {
      const n = el('textarea', { id: id(), ...attrs });
      n.value = value || '';
      n.addEventListener('input', () => { on(n.value); changed(false); });
      return n;
    }
    // ---- a figure from a paper in the library (app/slides_paperfig.py): pick the paper, then one of the figures
    // found in its PDF (or a page of it), adjust the part shown, edit the credit
    const pf = { open: false, q: '', papers: null, paper: null, data: null, page: 0, box: null, err: '' };
    /** What the server made of slide i's paper figure (found, not found and why, its credit), or null. */
    function paperOf(i) {
      const p = view && view.planned ? view.planned.find((q) => q.paper_slide === i) : null;
      const all = (view && view.paper) || {};
      if (p && p.figure && all[p.figure]) return all[p.figure];
      const want = outline.slides[i] && outline.slides[i].paper_fig;
      return want ? Object.values(all).find((x) => x.note === want.note && String(x.n || '') === String(want.n || '')) || null : null;
    }
    const pfUrl = (nid, page, box, side) => `/api/slides/paperfig/${encodeURIComponent(nid)}/image?page=${page}&side=${side}${box ? '&box=' + box.map((v) => (+v).toFixed(1)).join(',') : ''}`;
    async function pfSearch() {
      try { pf.papers = (await api('GET', `/api/slides/paperfig/papers?q=${encodeURIComponent(pf.q)}`)).papers || []; pf.err = ''; }
      catch (e) { pf.papers = []; pf.err = e.message; }
      if (pf.list && pf.list.isConnected) pf.fill(); else paintEditor();
    }
    async function pfPaper(nid) {
      pf.paper = nid; pf.data = null; pf.page = 0; pf.box = null; pf.err = '';
      paintEditor();
      try { pf.data = await api('GET', `/api/slides/paperfig/${encodeURIComponent(nid)}`); }
      catch (e) { pf.err = e.message; pf.data = { figures: [], pages: 0, sizes: [], state: 'error' }; }
      if (pf.paper === nid) paintEditor();
    }
    function pfSet(s, patch) {
      const cur = s.paper_fig && s.paper_fig.note === pf.paper ? s.paper_fig : { note: pf.paper };
      s.paper_fig = { ...cur, ...patch };
      for (const k of Object.keys(s.paper_fig)) if (s.paper_fig[k] == null || s.paper_fig[k] === '') delete s.paper_fig[k];
      s.figure = 0;
      changed(true);
    }
    function paperRows(s) {
      const got = paperOf(sel), want = s.paper_fig;
      const line = el('div', { class: 'sl-pfrow', id: id() });
      if (want) {
        const name = want.n ? `Fig. ${want.n}` : `Page ${want.page || ''}`;
        line.append(el('span', { class: 'sl-pfname', text: `${name} of ${(got && (got.label || got.title)) || 'a paper'}` }));
        line.append(el('button', { class: 'sl-btn sl-pfchange', type: 'button', text: pf.open ? 'Close' : 'Change…', 'aria-expanded': String(pf.open), onclick: () => {
          pf.open = !pf.open;
          if (pf.open && pf.paper !== want.note) { pfPaper(want.note); return; }
          paintEditor();
        } }));
        line.append(el('button', { class: 'sl-btn', type: 'button', text: 'Remove', onclick: () => { delete s.paper_fig; pf.open = false; changed(true); paintEditor(); } }));
        if (got && got.status !== 'ok' && got.why) line.append(el('span', { class: 'sl-pfwhy', role: 'status', text: got.why }));
      } else {
        line.append(el('button', { class: 'sl-btn sl-pfbtn', type: 'button', text: pf.open ? 'Close' : 'Figure from a paper…', 'aria-expanded': String(pf.open),
          title: 'Show a figure of a paper in your library: the app cuts it from the paper’s PDF and adds the credit', onclick: () => {
            pf.open = !pf.open;
            if (pf.open && pf.papers == null) { pfSearch(); return; }
            paintEditor();
          } }));
      }
      const out = [el('label', { text: 'From a paper', for: line.id }), line];
      if (pf.open) out.push(paperPanel(s, got));
      return out;
    }
    function paperPanel(s, got) {
      const box = el('div', { class: 'sl-pf', role: 'group', 'aria-label': 'A figure from a paper' });
      const want = s.paper_fig;
      if (!pf.paper) {
        // 1. the paper
        const q = el('input', { type: 'text', class: 'sl-pfq', placeholder: 'Title, author or year', 'aria-label': 'Find a paper' });
        q.value = pf.q;
        let t = 0;
        q.addEventListener('input', () => { pf.q = q.value; clearTimeout(t); t = setTimeout(pfSearch, 250); });
        q.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); clearTimeout(t); pfSearch(); } });
        box.append(el('h4', { text: 'Which paper?' }), el('div', { class: 'sl-pfsearch' }, q));
        const list = pf.list = el('div', { class: 'sl-pflist', role: 'list' }), note = el('p', { class: 'sl-pfnote' });
        pf.fill = () => {  // (the box you search in stays while the papers under it change)
          list.replaceChildren(...(pf.papers || []).map((p) => el('button', { type: 'button', role: 'listitem', 'data-id': p.id, onclick: () => pfPaper(p.id) }, p.title, el('small', { text: p.label || '' }))));
          note.textContent = pf.papers == null ? 'Looking through the library…' : pf.papers.length ? '' : pf.err || (pf.q ? 'No paper with a PDF matches.' : 'No paper in the library has a PDF on this computer.');
          note.hidden = !note.textContent;
        };
        pf.fill();
        box.append(list, note);
        return box;
      }
      const d = pf.data;
      box.append(el('div', { class: 'sl-pfline' }, el('h4', { text: d && d.title ? d.title : 'The paper' }),
        el('button', { class: 'sl-btn sl-pfother', type: 'button', text: 'Another paper…', onclick: () => { pf.paper = null; pf.data = null; if (pf.papers == null) pfSearch(); else paintEditor(); } })));
      if (!d) { box.append(el('p', { class: 'sl-pfnote', role: 'status', text: 'Reading the paper’s PDF for its figures…' })); return box; }
      if (pf.err) box.append(el('p', { class: 'sl-pfnote', role: 'status', text: pf.err }));
      if (d.state === 'no_pdf') { box.append(el('p', { class: 'sl-pfnote', role: 'status', text: 'This paper has no PDF on this computer.' })); return box; }
      // 2. the figure: those found in the PDF, or a page of it
      const found = (d.figures || []).filter((f) => f.thumb);
      const mine = want && want.note === pf.paper ? want : null;
      if (found.length) {
        const grid = el('div', { class: 'sl-pfgrid', role: 'list', 'aria-label': 'Figures found in the paper' });
        for (const f of found) {
          const on = mine && String(mine.n || '') === String(f.n) && !pf.page;
          const b = el('button', { type: 'button', role: 'listitem', class: 'sl-pfthumb' + (on ? ' on' : ''), 'data-n': f.n, 'aria-pressed': String(!!on), title: f.caption || `Figure ${f.n}` },
            el('img', { src: f.thumb, alt: f.caption || `Figure ${f.n}`, loading: 'lazy' }), el('b', { text: `Fig. ${f.n} · page ${f.page}` }), el('span', { text: (f.caption || '').replace(/^\s*fig(ure)?\.?\s*S?\d+[a-z]?\s*[.:|]?\s*/i, '') }));
          b.addEventListener('click', () => { pf.page = 0; pf.box = null; pfSet(s, { n: f.n, page: null, crop: null, credit: null }); paintEditor(); });
          grid.append(b);
        }
        box.append(grid);
      } else box.append(el('p', { class: 'sl-pfnote', role: 'status', text: 'No numbered figure was found in this PDF (a scan has no text to find captions in). Choose a page and the part of it to show.' }));
      const lost = (d.figures || []).filter((f) => !f.thumb).map((f) => `Fig. ${f.n} (page ${f.page})`);
      if (lost.length && found.length) box.append(el('p', { class: 'sl-pfnote', text: `Mentioned but not found as a drawing: ${lost.join(', ')}. Choose the page and the part of it to show.` }));
      // 3. the part of the page: the figure as found, adjusted here; or any page
      const cur = mine && got && got.status === 'ok' && !pf.page ? { page: got.page, box: got.box } : null;
      const page = pf.page || (cur && cur.page) || (mine && mine.page) || (got && got.page) || 0;
      const pages = d.pages || 0;
      const pick = el('select', { class: 'sl-pfpagesel', 'aria-label': 'Page of the paper' });
      pick.append(el('option', { value: '0', text: page ? 'Page…' : 'Choose from a page…' }));
      for (let i = 1; i <= pages; i++) { const o = el('option', { value: String(i), text: `Page ${i}` }); if (i === page) o.selected = true; pick.append(o); }
      pick.addEventListener('change', () => { pf.page = Number(pick.value) || 0; pf.box = null; paintEditor(); });
      box.append(el('div', { class: 'sl-pfline' }, el('span', { text: page ? 'The part of the page shown (drag the frame or its corners):' : 'Or cut it from a page yourself:' }), pick));
      if (page && pages) {
        const [PW, PH] = (d.sizes || [])[page - 1] || [612, 792];
        let bx0 = pf.box || (cur && cur.page === page && cur.box) || (mine && mine.page === page && mine.crop) || [PW * 0.15, PH * 0.35, PW * 0.85, PH * 0.75];
        bx0 = bx0.slice();
        const wrap = el('div', { class: 'sl-pfpage' }, el('img', { src: pfUrl(pf.paper, page, null, 1500), alt: `Page ${page} of the paper` }));
        const frame = el('div', { class: 'sl-pfcrop', tabindex: '0', role: 'slider', 'aria-label': 'The part of the page shown. Arrow keys move it, with Shift they resize it.', 'aria-valuetext': '' });
        for (const h of ['nw', 'ne', 'sw', 'se']) frame.append(el('i', { 'data-h': h }));
        const place = () => {
          frame.style.left = `${bx0[0] / PW * 100}%`; frame.style.width = `${(bx0[2] - bx0[0]) / PW * 100}%`;
          frame.style.top = `${(1 - bx0[3] / PH) * 100}%`; frame.style.height = `${(bx0[3] - bx0[1]) / PH * 100}%`;
          frame.setAttribute('aria-valuetext', `from ${Math.round(bx0[0] / PW * 100)}% to ${Math.round(bx0[2] / PW * 100)}% across, ${Math.round((1 - bx0[3] / PH) * 100)}% to ${Math.round((1 - bx0[1] / PH) * 100)}% down`);
          frame.dataset.box = bx0.map((v) => v.toFixed(1)).join(',');
        };
        const clamp = () => {
          const w = Math.max(12, Math.min(PW, bx0[2] - bx0[0])), h = Math.max(12, Math.min(PH, bx0[3] - bx0[1]));
          bx0[0] = Math.max(0, Math.min(PW - w, bx0[0])); bx0[2] = bx0[0] + w;
          bx0[1] = Math.max(0, Math.min(PH - h, bx0[1])); bx0[3] = bx0[1] + h;
        };
        const move = (h, dx, dy) => {  // dx, dy in points, y up
          if (!h) { bx0[0] += dx; bx0[2] += dx; bx0[1] += dy; bx0[3] += dy; }
          else {
            if (h.includes('w')) bx0[0] = Math.min(bx0[0] + dx, bx0[2] - 12); else bx0[2] = Math.max(bx0[2] + dx, bx0[0] + 12);
            if (h.includes('n')) bx0[3] = Math.max(bx0[3] + dy, bx0[1] + 12); else bx0[1] = Math.min(bx0[1] + dy, bx0[3] - 12);
            bx0[0] = Math.max(0, bx0[0]); bx0[1] = Math.max(0, bx0[1]); bx0[2] = Math.min(PW, bx0[2]); bx0[3] = Math.min(PH, bx0[3]);
          }
          clamp(); pf.box = bx0.slice(); place();
        };
        let drag = null;
        frame.addEventListener('pointerdown', (e) => {
          drag = { h: e.target.dataset && e.target.dataset.h || '', x: e.clientX, y: e.clientY };
          try { frame.setPointerCapture(e.pointerId); } catch { /* not a captured pointer */ }
          e.preventDefault(); frame.focus({ preventScroll: true });
        });
        frame.addEventListener('pointermove', (e) => {
          if (!drag) return;
          const r = wrap.getBoundingClientRect();
          move(drag.h, (e.clientX - drag.x) / r.width * PW, -(e.clientY - drag.y) / r.height * PH);
          drag.x = e.clientX; drag.y = e.clientY;
        });
        const end = () => { drag = null; };
        frame.addEventListener('pointerup', end); frame.addEventListener('pointercancel', end);
        frame.addEventListener('keydown', (e) => {
          const d1 = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
          if (!d1) return;
          e.preventDefault(); e.stopPropagation();
          const st = PW / 100;
          if (e.shiftKey) move('se', d1[0] * st, d1[1] * st); else move('', d1[0] * st, d1[1] * st);
        });
        place();
        wrap.append(frame);
        box.append(wrap);
        const use = el('button', { class: 'sl-btn sl-main sl-pfuse', type: 'button', text: 'Show this part', onclick: () => {
          const same = cur && cur.page === page && !pf.box;
          if (!same) pfSet(s, { n: (mine && mine.n) || null, page, crop: bx0.map((v) => +v.toFixed(1)), how: 'adapted', credit: null });
          pf.page = 0; pf.box = null; paintEditor();
        } });
        box.append(el('div', { class: 'sl-pfline' }, use));
      }
      // 4. the credit
      if (mine) {
        const how = el('select', { class: 'sl-pfhow', 'aria-label': 'How the figure is credited' });
        for (const [v, l] of [['from', 'From (as published)'], ['adapted', 'Adapted from (cropped or changed)']]) { const o = el('option', { value: v, text: l }); if (v === (mine.how || 'from')) o.selected = true; how.append(o); }
        how.addEventListener('change', () => { pfSet(s, { how: how.value === 'adapted' ? 'adapted' : null, credit: null }); });
        const cr = el('input', { type: 'text', class: 'sl-pfcredit', 'aria-label': 'Credit line', placeholder: (got && got.credit) || 'From Author et al., Journal Year, Fig. 3.' });
        cr.value = mine.credit || (got && got.credit) || '';
        cr.addEventListener('input', () => { const v = cr.value.trim(); s.paper_fig = { ...s.paper_fig }; if (v && v !== (got && !mine.credit ? got.credit : '')) s.paper_fig.credit = v; else delete s.paper_fig.credit; changed(false); });
        box.append(el('div', { class: 'sl-pfline' }, el('span', { text: 'Credit' }), how, cr));
        if (got && got.reference) box.append(el('p', { class: 'sl-pfnote', text: `In the references: ${got.reference}` }));
      }
      box.append(el('p', { class: 'sl-pfnote sl-pfperm', text: (d && d.permission) || 'Reusing a published figure may need the publisher’s permission. The credit stays on the slide.' }));
      return box;
    }
    function paintEditor(to = editor) {
      if (sel < 0 || !outline.slides[sel]) { to.replaceChildren(); return; }
      const s = outline.slides[sel];
      const kind = el('select', { id: id() });
      for (const [v, l] of KINDS) { const o = el('option', { value: v, text: l }); if (v === s.layout) o.selected = true; kind.append(o); }
      kind.addEventListener('change', () => {
        const pts = [...(s.bullets || []), ...(s.left || []), ...(s.right || [])];
        s.layout = kind.value;
        if (['title', 'section', 'closing'].includes(s.layout) && s.subtitle == null) s.subtitle = '';
        if (['bullets', 'agenda', 'references'].includes(s.layout) && !s.bullets) s.bullets = pts;
        if (s.layout === 'two-column' && !s.left && !s.right) { const b = s.bullets || []; const h = Math.ceil(b.length / 2); s.left = b.slice(0, h); s.right = b.slice(h); }
        if ((s.layout === 'figure' || s.layout === 'image') && !s.figure) s.figure = 1;
        if (s.layout === 'stat' && !s.stat) { s.stat = ''; s.label = s.label || ''; }
        if (s.layout === 'table' && !s.rows) { s.columns = ['', '']; s.rows = (s.bullets || []).filter((x) => typeof x === 'string').map((x) => [x, '']); }
        if (s.layout === 'process' && !s.steps) s.steps = (s.bullets || []).filter((x) => typeof x === 'string').map((x) => ({ title: x, text: '' }));
        if (s.layout === 'timeline' && !s.events) {  // steps keep their names; a point written "March 2026: First light" gives its date
          s.events = s.steps ? s.steps.map((st) => ({ date: '', title: st.title, text: st.text || '' }))
            : (s.bullets || []).filter((x) => typeof x === 'string').map((x) => { const m = /^(.{2,28}?)\s*:\s+(.+)$/.exec(x); return m ? { date: m[1], title: m[2], text: '' } : { date: '', title: x, text: '' }; });
        }
        if (s.layout === 'matrix' && !s.options) {  // a table keeps its cells; a list gives the criteria
          if (s.columns && s.rows && s.columns.length > 1) { s.corner = s.columns[0] || ''; s.options = s.columns.slice(1); s.criteria = s.rows.map((r) => r[0] || ''); s.cells = s.rows.map((r) => r.slice(1)); }
          else {
            s.options = ['Option A', 'Option B'];
            s.criteria = (s.bullets || []).filter((x) => typeof x === 'string');
            if (!s.criteria.length) s.criteria = ['Criterion'];
            s.cells = s.criteria.map(() => ['', '']);
          }
        }
        if (s.layout === 'backup') { if (s.subtitle == null) s.subtitle = ''; if (!s.title || s.title === 'New slide') s.title = 'Backup'; delete s.backup; }
        changed(true); paintEditor();
      });
      const rows = [...field('Layout', kind), ...field('Title', input(s.title, (v) => { s.title = v; }))];
      if (['title', 'section', 'closing', 'backup'].includes(s.layout)) rows.push(...field('Subtitle', area(s.subtitle, (v) => { s.subtitle = v; }, { rows: '2', title: 'A new line here is a new line on the slide.' })));
      if (['bullets', 'figure', 'stat', 'agenda', 'references'].includes(s.layout)) {
        rows.push(...field(s.layout === 'figure' ? 'Points beside it' : s.layout === 'stat' ? 'Context' : s.layout === 'references' ? 'References' : s.layout === 'agenda' ? 'Items' : 'Bullets',
          area(itemsToText(s.bullets), (v) => { s.bullets = textToItems(v); }, { title: 'One per line. Indent a line with two spaces for a sub-point.' })));
      }
      if (s.layout === 'stat') {
        rows.push(...field('Number', input(s.stat, (v) => { s.stat = v; }, { placeholder: 'e.g. 4×, 27 %, 3 ms' })),
          ...field('What it means', input(s.label, (v) => { s.label = v; })));
      }
      if (s.layout === 'table') {
        rows.push(...field('Rows', area(rowsToText(s.columns, s.rows), (v) => { const r = textToRows(v); s.columns = r.columns; s.rows = r.rows; },
          { title: 'The first line is the header. Separate cells with |.' })),
        ...field('Row in bold', input(s.emphasis != null ? String(s.emphasis) : '', (v) => { const x = parseInt(v, 10); if (x > 0) s.emphasis = x; else if (v.trim() === '0') s.emphasis = 0; else delete s.emphasis; },
          { inputmode: 'numeric', placeholder: 'none', title: 'The one row to emphasise (a total, your own method): 1 is the first row under the header. Empty: a row that starts with “Total” or “Ours” is found by the app; 0: none.' })),
        ...field('Caption', input(s.caption, (v) => { s.caption = v; })));
      }
      if (s.layout === 'process') {
        rows.push(...field('Steps', area(stepsToText(s.steps), (v) => { s.steps = textToSteps(v); }, { title: 'One step per line: “Name: a few words”.' })));
      }
      if (s.layout === 'timeline') {
        const today = el('input', { type: 'checkbox', id: id() }); today.checked = !!s.today;
        today.addEventListener('change', () => { if (today.checked) s.today = true; else delete s.today; changed(true); });
        rows.push(...field('Events', area(eventsToText(s.events), (v) => { s.events = textToEvents(v); },
          { rows: '6', placeholder: '2026-03-14 | Design review | optional detail', title: 'One event per line: its date, then its name, then a few words if you like, separated by |. Dates like 2026-03-14, 2026-03, Mar 2026, Q2 2026 or 2026 are placed to scale.' })),
        el('label', { class: 'sl-chk', for: today.id }, today, document.createTextNode('Mark today on the timeline')),
        ...field('Caption', input(s.caption, (v) => { s.caption = v; })));
      }
      if (s.layout === 'matrix') {
        rows.push(...field('Options and criteria', area(rowsToText([s.corner || '', ...(s.options || [])], (s.criteria || []).map((c, i) => [c, ...((s.cells || [])[i] || [])])),
          (v) => { const r = textToRows(v); s.corner = r.columns[0] || ''; s.options = r.columns.slice(1); s.criteria = r.rows.map((x) => x[0] || ''); s.cells = r.rows.map((x) => x.slice(1)); },
          { rows: '6', title: 'The first line names the options (after an empty first cell or a word for the criteria). Each line after it: a criterion, then yes, no, partial or a few words for each option, separated by |. Yes, no and partial are drawn as a tick, a cross and a half mark.' })),
        ...field('Option to bring out', input(s.emphasis ? String(s.emphasis) : '', (v) => { const x = parseInt(v, 10); if (x > 0) s.emphasis = x; else delete s.emphasis; },
          { inputmode: 'numeric', placeholder: 'none', title: 'The one option to bring out (the one you recommend): 1 is the first option.' })),
        ...field('Caption', input(s.caption, (v) => { s.caption = v; })));
      }
      if (s.layout === 'two-column') {
        rows.push(...field('Left heading', input(s.left_title, (v) => { s.left_title = v; })),
          ...field('Left', area(itemsToText(s.left), (v) => { s.left = textToItems(v); })),
          ...field('Right heading', input(s.right_title, (v) => { s.right_title = v; })),
          ...field('Right', area(itemsToText(s.right), (v) => { s.right = textToItems(v); })));
      }
      if (s.layout === 'figure') {
        // the arrangement: the app's choice (named), or the one picked here
        const planned = view.planned.find((q) => comesFrom(q, sel) && q.layout === 'figure');
        const picked = planned && (FIG_LAYOUTS.find(([v]) => v === planned.figure_layout) || [])[1];
        const how = el('select', { id: id(), title: 'How the figure and the text share the slide' });
        const auto = el('option', { value: '', text: picked && !s.figure_layout ? `Chosen by the app: ${picked.toLowerCase()}` : 'Chosen by the app' });
        if (!s.figure_layout) auto.selected = true;
        how.append(auto);
        for (const [v, l] of FIG_LAYOUTS) { const o = el('option', { value: v, text: l }); if (v === s.figure_layout) o.selected = true; how.append(o); }
        how.addEventListener('change', () => {
          if (how.value) s.figure_layout = how.value; else delete s.figure_layout;
          changed(true); paintEditor();
        });
        rows.push(...field('Figure layout', how));
        const shownAs = s.figure_layout || (planned && planned.figure_layout) || '';
        if (shownAs === 'takeaway' || s.takeaway) {
          rows.push(...field('Takeaway', input(s.takeaway, (v) => { if (v.trim()) s.takeaway = v; else delete s.takeaway; },
            { placeholder: 'The one thing to see in the figure', title: 'One sentence, set beside the figure. Empty: the first point is used.' })));
        }
      }
      if (s.layout === 'figure' || s.layout === 'image') {
        const n = figs().length;
        rows.push(...paperRows(s));
        rows.push(...field('Figure', input(s.figure ? String(s.figure) : '', (v) => { const x = parseInt(v, 10); s.figure = x > 0 ? x : 0; if (s.figure) { delete s.paper_fig; pf.open = false; } },
          { inputmode: 'numeric', title: n ? `1 to ${n}: the charts and diagrams earlier in this answer, in order` : 'There are no charts or diagrams in this answer' })),
        ...field('Caption', input(s.caption, (v) => { s.caption = v; })));
        // a chart of the answer: in the .pptx PowerPoint's own chart (its numbers can be edited there) or a picture
        if (s.figure && chartSrc(figs()[s.figure - 1])) {
          const deck = outline.charts === 'pictures' ? 'a picture' : 'editable';
          const as = el('select', { id: id(), class: 'sl-chartas', title: 'In the PowerPoint file: a real chart you can click and edit there (bars, lines, areas and scatters), or a picture. Other kinds of chart are always pictures. The slides here and the PDF show the chart as it is drawn here.' });
          for (const [v, l] of [['', `As the deck says (${deck})`], ['editable', 'Editable chart'], ['pictures', 'Picture']]) {
            const o = el('option', { value: v, text: l }); if (v === (s.chart_as || '')) o.selected = true; as.append(o);
          }
          as.addEventListener('change', () => { if (as.value) s.chart_as = as.value; else delete s.chart_as; changed(true); });
          rows.push(...field('In PowerPoint', as));
        }
      }
      if (s.layout === 'quote') rows.push(...field('Quote', area(s.quote, (v) => { s.quote = v; })), ...field('By', input(s.by, (v) => { s.by = v; })));
      // the slide in the talk plan: the beat it carries, and whether it is a backup slide
      const pj = view.planned.findIndex((q) => comesFrom(q, sel)), pl = view.planned[pj];
      if (talk && talk.id && !['title', 'backup', 'agenda', 'references'].includes(s.layout)) {
        const found = talk.beats.find((b) => b.slide === pj);
        const beat = el('select', { id: id(), title: 'Which beat of the talk this slide carries. The app finds it from the slide’s title and content; say it here when it does not.' });
        beat.append(el('option', { value: '', text: found && !s.beat ? `Found by the app: ${found.name}` : 'Found by the app' }));
        for (const b of talk.beats) { const o = el('option', { value: b.id, text: b.name }); if (b.id === s.beat) o.selected = true; beat.append(o); }
        beat.addEventListener('change', () => { if (beat.value) s.beat = beat.value; else delete s.beat; changed(true); });
        rows.push(...field('Beat', beat));
      }
      if (!['title', 'closing', 'backup'].includes(s.layout)) {
        const bk = el('input', { type: 'checkbox', id: id(), class: 'sl-bk' }); bk.checked = !!(pl ? pl.backup : s.backup);
        const after = outline.slides.slice(0, sel).some((x) => x.layout === 'backup');
        bk.addEventListener('change', () => {
          if (bk.checked) s.backup = true;
          else if ((pl && pl.moved) || after) s.backup = false;  // kept in the talk, whatever the budget says
          else delete s.backup;
          changed(true);
        });
        rows.push(el('label', { class: 'sl-chk', for: bk.id }, bk, document.createTextNode('Backup slide'),
          el('i', { text: pl && pl.moved ? '(moved there by the app: the talk was over its budget)' : '(after the closing slide, numbered B1, B2, …, not counted in the budget)' })));
      }
      edWas = edSig();
      rows.push(...field('Speaker notes', area(s.notes, (v) => { s.notes = v; }, { placeholder: 'What to say (goes in the notes, not on the slide)' })),
        ...field('Source', input((s.cite || []).join('; '), (v) => { s.cite = v.split(';').map((x) => x.trim()).filter(Boolean); },
          { placeholder: '[[note-id]] p. 3 (shown small at the bottom)' })));
      const move = (d) => {
        const j = sel + d;
        if (j < 0 || j >= outline.slides.length) return;
        const [x] = outline.slides.splice(sel, 1); outline.slides.splice(j, 0, x); sel = j;
        changed(true); paintEditor();
      };
      const acts = el('div', { class: 'sl-acts' },
        el('button', { class: 'sl-btn', type: 'button', text: 'Move left', disabled: sel === 0, onclick: () => move(-1) }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Move right', disabled: sel === outline.slides.length - 1, onclick: () => move(1) }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Add slide after', onclick: () => {
          outline.slides.splice(sel + 1, 0, { layout: 'bullets', title: 'New slide', bullets: ['A point'], notes: '', cite: [] });
          sel += 1; changed(true); paintEditor();
        } }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Duplicate', onclick: () => {
          outline.slides.splice(sel + 1, 0, JSON.parse(JSON.stringify(s))); sel += 1; changed(true); paintEditor();
        } }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Delete slide', disabled: outline.slides.length <= 1, onclick: () => {
          outline.slides.splice(sel, 1); sel = Math.min(sel, outline.slides.length - 1); changed(true); paintEditor();
        } }),
        el('button', { class: 'sl-btn', type: 'button', text: 'Done', onclick: () => select(-1) }));
      to.replaceChildren(el('div', { class: 'sl-ed' }, rows), acts);
    }
    // These slides were changed in another window, and the cursor rests in one of them here (static/chatkeep.js): every box
    // says what it says there, and stays the box you are in. Not when the slide that is open has other boxes by now
    const boxesOf = (part) => [...part.querySelectorAll('input, textarea, select')];
    const read = (text) => { try { return JSON.parse(text); } catch { return null; } };
    bx.fits = (text) => {
      const next = read(text), was = outline.slides[sel], now = next && next.slides && next.slides[sel];
      return !!next && Array.isArray(next.slides) && (!was || (!!now && now.layout === was.layout && next.slides.length === outline.slides.length));
    };
    /** A box gets another text, and the cursor stays where it was in it. */
    const retext = (b, now) => {
      const was = b.value, at = b === document.activeElement && b.selectionStart !== null ? [b.selectionStart, b.selectionEnd] : null;
      let p = 0, q = 0;  // what is the same before the change, and after it
      while (p < was.length && was[p] === now[p]) p++;
      while (q < Math.min(was.length, now.length) - p && was[was.length - 1 - q] === now[now.length - 1 - q]) q++;
      b.value = now;
      if (at) b.setSelectionRange(...at.map((c) => (c <= p ? c : Math.max(p, c >= was.length - q ? c + now.length - was.length : Math.min(c, now.length - q)))));
    };
    bx.adopt = (text) => {
      const into = (a, b) => {  // (what the boxes write to stays the same object)
        for (const k of Object.keys(a)) if (!(k in b)) { if (Array.isArray(a)) a.length = b.length; else delete a[k]; }
        for (const k of Object.keys(b)) if (a[k] && b[k] && typeof a[k] === 'object' && typeof b[k] === 'object' && Array.isArray(a[k]) === Array.isArray(b[k])) into(a[k], b[k]); else a[k] = b[k];
      };
      if (text === cur) return;
      into(outline, read(text));
      cur = text;
      remember(cur, sel); rememberAll(cur, allSlides);
      const fresh = el('div');
      paintEditor(fresh);
      const here = boxesOf(editor), there = boxesOf(fresh);
      if (here.length === there.length) here.forEach((b, i) => { if (b.type === 'checkbox') b.checked = there[i].checked; else if (b.value !== there[i].value) retext(b, there[i].value); });
      else if (!editor.contains(document.activeElement)) paintEditor();
      refresh(0);
    };
    function select(i, keepBig) {
      if (i !== sel) { pf.open = false; pf.page = 0; pf.box = null; }
      sel = i;
      if (!keepBig) bigAt = -1;
      remember(cur, sel);
      for (const [j, t] of [...strip.children].entries()) {
        const p = view.planned[j];
        t.classList.toggle('on', comesFrom(p, sel));
      }
      paintBig(); paintEditor();
    }

    // the look these slides use, said on the button: "Conference, chosen for a talk", "Lab, your style", "Lab template"
    function currentId() {
      const th = view && view.theme;
      if (!th) return '';
      if (th.mode === 'theme') return th.brand ? `@${th.key || ''}+you` : (th.auto && !outline.template ? '' : `@${th.key || ''}`);
      return th.template || outline.template || '';
    }
    async function fillTemplates() {
      const th = (view && view.theme) || {};
      const name = th.name || 'Lab';
      const label = th.auto && !outline.template ? `${name}${th.why ? `, chosen for ${th.why}` : ''}` : name;
      const why = th.auto && !outline.template && th.why ? `, chosen for ${th.why}` : '';
      look.innerHTML = '<span class="sl-lbl"><span class="sl-pre">Look: </span><span class="sl-name"></span><span class="sl-why"></span></span>' + ICON.chev;
      look.querySelector('.sl-name').textContent = name;
      look.querySelector('.sl-why').textContent = why;
      look.setAttribute('aria-label', `Look of these slides: ${label}. Choose another`);
    }
    function lookCard(g, cur) {
      const on = g.id === cur || (cur === '' && g.auto);
      const card = el('button', { class: 'sl-gc', type: 'button', role: 'radio', 'aria-checked': String(on), 'data-id': g.id,
        title: g.about || g.name });
      card.tabIndex = on ? 0 : -1;
      let slide;
      if (g.kind === 'template' && g.template && g.prims) {
        slide = drawFromFile(g.prims, g.template, `${g.name} title slide`, drawFigs());
      } else if (g.kind === 'template' && g.template) {
        slide = drawTemplateSlide(g.slide || view.planned[0] || { layout: 'title', title: outline.title || '' }, g.template, drawFigs(), null);
      } else {
        slide = el('div', { class: 'sl-slide', role: 'img', 'aria-label': `${g.name} title slide` });
        slide.style.aspectRatio = String(16 / 9);
        drawPrims(slide, g.prims || [], drawFigs());
      }
      const why = g.auto && g.why ? el('span', { class: 'gw' }, el('b', { text: 'Chosen for ' + g.why })) :
        g.auto && g.kind === 'template' ? el('span', { class: 'gw' }, el('b', { text: 'Your default' })) : el('span', { class: 'gw', text: g.about || '' });
      card.append(slide, el('span', { class: 'gn', text: g.name }), why);
      card.addEventListener('click', () => { closeGallery(); useTemplate(g.auto && !outline.template ? '' : g.id); });
      return card;
    }
    function extraCard(sym, name, note, fn) {
      const card = el('button', { class: 'sl-gc', type: 'button', title: note }, el('span', { class: 'sl-plus', text: sym }),
        el('span', { class: 'gn', text: name }), el('span', { class: 'gw', text: note }));
      card.tabIndex = -1;
      card.addEventListener('click', fn);
      return card;
    }
    function paintGallery(focus) {
      // a repaint while open (the preview or a figure arriving late) replaces the cards: keep the keyboard on the
      // same look (it was lost to the page, so arrows and Enter stopped working)
      if (galDown) { galLate = true; return; }
      const was = gal.contains(document.activeElement) ? document.activeElement : null;
      const wasId = was && was.dataset ? was.dataset.id || null : null;
      const cur = currentId();
      const grid = el('div', { class: 'sl-gal-grid', role: 'radiogroup', 'aria-label': 'Look of these slides' });
      for (const g of gallery) grid.append(lookCard(g, cur));
      if (!gallery.some((g) => g.kind === 'brand')) {
        grid.append(extraCard('✎', 'Your style…', 'Your colours, fonts, logo and a footer line, on any theme', () => { closeGallery(); openStyle(); }));
      } else grid.append(extraCard('✎', 'Edit your style…', 'Colours, fonts, logo, footer line', () => { closeGallery(); openStyle(); }));
      grid.append(extraCard('+', 'Add a template…', 'Your own PowerPoint file (.pptx)', () => { closeGallery(); mimicNext = false; file.click(); }));
      // an old deck to mimic (app/slides_mimic.py): its look, table style and pasted logo; it is not made your default
      grid.append(extraCard('≈', 'Mimic an old deck…', 'An old PowerPoint file: these slides take its look, its table style and its logo', () => { closeGallery(); mimicNext = true; file.click(); }));
      const close = el('button', { class: 'sl-btn', type: 'button', text: 'Close' });
      close.addEventListener('click', () => closeGallery(true));
      const auto = outline.template ? el('button', { class: 'sl-btn', type: 'button', text: 'Let the app choose',
        title: 'The theme that suits this kind of deck (and your style, if you use it on new decks)' }) : null;
      if (auto) auto.addEventListener('click', () => { closeGallery(); useTemplate(''); });
      gal.replaceChildren(el('div', { class: 'sl-gal-h' }, el('span', { text: 'Look' }), el('span', { class: 'sl-sp' }), auto, close), grid);
      // arrow keys move between the looks; Enter or Space picks one; Esc closes
      const cards = [...grid.querySelectorAll('.sl-gc')];
      grid.addEventListener('keydown', (e) => {
        const i = cards.indexOf(document.activeElement);
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeGallery(true); return; }
        if (i < 0) return;
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
        if (!step && e.key !== 'Home' && e.key !== 'End') return;
        e.preventDefault();
        const j = e.key === 'Home' ? 0 : e.key === 'End' ? cards.length - 1 : (i + step + cards.length) % cards.length;
        cards.forEach((c, k) => { c.tabIndex = k === j ? 0 : -1; });
        cards[j].focus();
      });
      const back = wasId ? cards.find((c) => c.dataset.id === wasId) : null;
      if (back) { cards.forEach((c) => { c.tabIndex = c === back ? 0 : -1; }); back.focus({ preventScroll: true }); } else if (focus || was) (cards.find((c) => c.getAttribute('aria-checked') === 'true') || cards[0]).focus({ preventScroll: true });
    }
    // a press on a look and its release must meet the same card: a repaint between the two (the preview or a figure
    // arriving late) replaced the card, so the click was lost and nothing happened. It waits for the release.
    let galDown = false, galLate = false;
    gal.addEventListener('pointerdown', () => {
      galDown = true;
      const up = () => {
        window.removeEventListener('pointerup', up, true); window.removeEventListener('pointercancel', up, true);
        setTimeout(() => { galDown = false; if (galLate) { galLate = false; if (!gal.hidden) paintGallery(false); } }, 0);
      };
      window.addEventListener('pointerup', up, true); window.addEventListener('pointercancel', up, true);
    });
    function openGallery() {
      styleBox.hidden = true;
      gal.hidden = false; look.setAttribute('aria-expanded', 'true');
      paintGallery(true);
    }
    function closeGallery(refocus) {
      gal.hidden = true; look.setAttribute('aria-expanded', 'false');
      if (refocus) look.focus({ preventScroll: true });
    }
    look.addEventListener('click', () => (gal.hidden ? openGallery() : closeGallery(true)));

    // your style: colours, fonts, logo, a footer line; on any built-in theme as "… your style"
    async function openStyle() {
      gal.hidden = true; look.setAttribute('aria-expanded', 'false');
      let d;
      try { d = await api('GET', '/api/slides/style'); } catch (e) { say(e.message, true); return; }
      const st = d.style || {};
      const uid = 'sls' + Math.random().toString(36).slice(2, 8);
      const color = (v, name) => {
        const pick = el('input', { type: 'color', value: v || '#1F5FAD', id: `${uid}-${name}`, 'aria-label': name });
        const use = el('input', { type: 'checkbox', 'aria-label': `Use my ${name}` }); use.checked = !!v;
        pick.addEventListener('input', () => { use.checked = true; });
        return { pick, use, node: el('span', { class: 'sl-logo' }, use, pick, el('span', { class: 'gw', text: 'off: the theme’s own' })) };
      };
      const acc = color(st.accent, 'accent colour'), acc2 = color(st.accent2, 'second colour');
      const fontSel = (v, name) => {
        const sel = el('select', { id: `${uid}-${name}`, 'aria-label': name }, el('option', { value: '', text: 'The theme’s own' }),
          ...(d.fonts || []).map((f) => el('option', { value: f, text: f })));
        sel.value = v || '';
        return sel;
      };
      const head = fontSel(st.head, 'title font'), body = fontSel(st.body, 'body font');
      const foot = el('input', { type: 'text', id: `${uid}-foot`, maxlength: 140, value: st.footer || '', placeholder: 'e.g. Your Name, Your Lab, University' });
      const logoImg = el('img', { alt: 'Your logo', hidden: !d.logo });
      if (d.logo) logoImg.src = d.logo.url;
      const logoIn = el('input', { type: 'file', accept: 'image/png,image/jpeg', hidden: true });
      const logoPick = el('button', { class: 'sl-btn', type: 'button', text: d.logo ? 'Change logo…' : 'Add a logo…' });
      const logoDel = el('button', { class: 'sl-btn', type: 'button', text: 'Remove', hidden: !d.logo });
      let newLogo = null, dropLogo = false;
      logoPick.addEventListener('click', () => logoIn.click());
      logoIn.addEventListener('change', () => {
        const f = logoIn.files && logoIn.files[0];
        if (!f) return;
        newLogo = f; dropLogo = false;
        logoImg.src = URL.createObjectURL(f); logoImg.hidden = false; logoDel.hidden = false;
      });
      logoDel.addEventListener('click', () => { newLogo = null; dropLogo = true; logoImg.hidden = true; logoDel.hidden = true; });
      const dflt = el('input', { type: 'checkbox', id: `${uid}-def` }); dflt.checked = !!st.default;
      const thisDeck = el('input', { type: 'checkbox', id: `${uid}-now` }); thisDeck.checked = true;
      const save = el('button', { class: 'sl-btn sl-main', type: 'button', text: 'Save' });
      const cancel = el('button', { class: 'sl-btn', type: 'button', text: 'Cancel' });
      const lab = (t, id) => el('label', { text: t, for: id });
      styleBox.replaceChildren(
        el('div', { class: 'sl-gal-h' }, el('span', { text: 'Your style' })),
        el('div', { class: 'sl-ed' },
          lab('Accent', `${uid}-accent colour`), acc.node, lab('Second colour', `${uid}-second colour`), acc2.node,
          lab('Title font', `${uid}-title font`), head, lab('Body font', `${uid}-body font`), body,
          lab('Footer line', `${uid}-foot`), foot,
          el('label', { text: 'Logo' }), el('span', { class: 'sl-logo' }, logoImg, logoPick, logoDel, logoIn),
          el('label', { class: 'sl-chk', for: `${uid}-now` }, thisDeck, document.createTextNode('Use it on these slides')),
          el('label', { class: 'sl-chk', for: `${uid}-def` }, dflt, document.createTextNode('Use it on new decks'))),
        el('div', { class: 'sl-acts' }, save, cancel));
      styleBox.hidden = false;
      head.focus({ preventScroll: true });
      cancel.addEventListener('click', () => { styleBox.hidden = true; look.focus({ preventScroll: true }); });
      styleBox.onkeydown = (e) => { if (e.key === 'Escape') { e.stopPropagation(); styleBox.hidden = true; look.focus({ preventScroll: true }); } };
      const form = () => ({ accent: acc.use.checked ? acc.pick.value : '', accent2: acc2.use.checked ? acc2.pick.value : '',
        head: head.value, body: body.value, footer: foot.value, default: dflt.checked });
      const first = form();
      save.addEventListener('click', async () => {
        save.disabled = true; say('Saving your style…');
        try {
          // only what you changed here: the rest may have been changed in another window since
          const mine = Object.fromEntries(Object.entries(form()).filter(([k, v]) => v !== first[k]));
          if ('footer' in mine) mine.footer_was = st.footer || '';
          await api('PUT', '/api/slides/style', mine);
          if (newLogo) { const fd = new FormData(); fd.append('file', newLogo, newLogo.name || 'logo.png'); await api('POST', '/api/slides/style/logo', fd); }
          else if (dropLogo) await api('DELETE', '/api/slides/style/logo');
          styleBox.hidden = true; styleBox.replaceChildren();
          const th = (view && view.theme) || {};
          const key = th.mode === 'theme' ? (th.key || 'lab') : 'lab';
          if (thisDeck.checked && !(dflt.checked && !outline.template)) await useTemplate('@' + key + '+you');
          else await refresh(0);
          say('Saved your style.');
        } catch (e) {
          const now = window.__rb.changedElsewhere(e, (line) => save.parentElement.before(line));
          if (now) { st.footer = now.now; say(''); } else say(e.message, true);
        }
        finally { save.disabled = false; }
      });
    }
    let mimicNext = false;  // the file being picked is an old deck to mimic, not a template to add
    async function useTemplate(tid, mimic) {
      if (tid) outline.template = tid; else delete outline.template;
      if (mimic) outline.mimic = tid; else if (outline.mimic && outline.mimic !== tid) delete outline.mimic;  // another look: no longer that deck's
      say('');
      persist();
      await refresh(0);
    }
    file.addEventListener('change', async () => {
      const f = file.files && file.files[0];
      file.value = '';
      if (!f) return;
      const mimic = mimicNext;
      mimicNext = false;
      if (mimic) {
        say('Reading the old deck…');
        try {
          const fd = new FormData(); fd.append('file', f, f.name);
          const t = await api('POST', '/api/slides/templates?mimic=1', fd);
          await templates(true);
          await useTemplate(t.id, true);
          toast(`These slides now mimic “${t.name}”: its look, its table style${t.mimic && t.mimic.logo ? ', its logo' : ''}. To rebuild them in its order of slides, give the deck with a question in the chat.`, 'ok');
        } catch (e) { say(e.message, true); }
        return;
      }
      say('Adding the template…');
      try {
        const fd = new FormData(); fd.append('file', f, f.name);
        const t = await api('POST', '/api/slides/templates', fd);
        const d2 = await templates(true);
        const tid = t.id === d2.default ? '' : t.id;  // your default template is what "let the app choose" uses
        await useTemplate(tid);
        toast(`Added the template “${t.name}”. New slides use your default template (change it under Look).${t.font_note ? ' ' + t.font_note : ''}${t.link_note ? ' ' + t.link_note : ''}`, 'ok');
      } catch (e) { say(e.message, true); }
    });

    // the answer's figures as PNG pictures for the file, in the theme, as the preview shows them
    async function fileFigures() {
      const f = figs(), figures = {}, charts = {};
      const missing = [];
      slideLook = view.theme && view.theme.mode === 'theme' ? (view.theme.theme || null) : null;
      for (const s of view.planned) {
        if (!['figure', 'image'].includes(s.layout) || !s.figure || figures[s.figure] || !f[s.figure - 1]) continue;
        await themedPromise(f[s.figure - 1]);
        const png = await figurePng(f[s.figure - 1]);
        if (png) figures[s.figure] = png; else missing.push(s.figure);
        // a chart goes with its block too: the file holds it as PowerPoint's own chart where PowerPoint has one
        // (app/slides_chart.py), its picture otherwise
        const src = chartSrc(f[s.figure - 1]);
        if (png && src) charts[s.figure] = src;
      }
      return { figures, missing, charts };
    }
    /** What the file's charts are, after the name of the file ("2 charts are editable in PowerPoint…"), and what its template
     *  links to that is not in it. */
    const fileNote = (r) => [r && r.chart_note, r && r.link_note].filter(Boolean).map((x) => ' ' + x).join('');
    // the slides full window: arrow keys, Space, Page Up/Down, Home/End, a number then Enter, B for a black screen,
    // F for full screen, Esc to leave. link: {bus} when a presenter window drives it too (the two stay in step).
    function present(start, opener, link) {
      // where the focus goes back to: the button that opened it (Safari doesn't focus a clicked button)
      const back = opener || (document.activeElement !== document.body ? document.activeElement : null);
      const ov = el('div', { class: 'sl-present', role: 'dialog', 'aria-modal': 'true', 'aria-label': `Presenting: ${outline.title || 'slides'}`, tabindex: '-1' });
      const stage = el('div', { class: 'sl-stage' });
      const count = el('span', { 'aria-live': 'polite' });
      const prev = el('button', { type: 'button', text: '‹ Back', 'aria-label': 'Previous slide' });
      const next = el('button', { type: 'button', text: 'Next ›', 'aria-label': 'Next slide' });
      const full = el('button', { type: 'button', text: 'Full screen' });
      const close = el('button', { type: 'button', text: 'Close (Esc)' });
      const cover = el('div', { class: 'sl-black', hidden: true, 'aria-label': 'Black screen' });
      const canFull = !!(ov.requestFullscreen || ov.webkitRequestFullscreen);
      if (!canFull) full.hidden = true;
      ov.append(stage, cover, el('div', { class: 'sl-pbar' }, prev, count, next, full, close));
      const deck = { planned: view.planned };
      const st = { i: Math.max(0, Math.min(start || 0, view.planned.length - 1)), black: false };
      const fit = () => {
        const W = window.innerWidth, H = window.innerHeight - 8;
        const w = Math.min(W, H * 16 / 9);
        stage.style.width = `${Math.floor(w)}px`;
      };
      const show = (remote) => {
        const i = st.i;
        const node = drawSlide(view.planned[i], view, i, drawFigs());
        node.addEventListener('click', () => go(1));
        stage.replaceChildren(node);
        cover.hidden = !st.black;
        count.textContent = positionText(deck, i);
        prev.disabled = i === 0; next.disabled = i === view.planned.length - 1;
        if (link && !remote) link.bus.post({ t: 'state', i, black: st.black });
      };
      const to = (j) => { const k = Math.max(0, Math.min(view.planned.length - 1, j)); if (k !== st.i || st.black) { st.i = k; st.black = false; show(); } };
      const go = (d) => to(st.i + d);
      const fsEl = () => document.fullscreenElement || document.webkitFullscreenElement;
      const toggleFull = () => {
        if (fsEl()) (document.exitFullscreen || document.webkitExitFullscreen).call(document);
        else (ov.requestFullscreen || ov.webkitRequestFullscreen).call(ov);
      };
      let left = false;
      const leave = (remote) => {
        if (left) return;
        left = true;
        if (fsEl()) try { (document.exitFullscreen || document.webkitExitFullscreen).call(document); } catch (e) { /* not full screen */ }
        window.removeEventListener('resize', fit);
        ov.remove();
        if (link) { if (!remote) link.bus.post({ t: 'bye' }); link.bus.close(); }
        if (back && back.focus) back.focus({ preventScroll: true });
      };
      const keys = presentKeys({ deck, at: () => st.i, to, black: () => { st.black = !st.black; show(); }, isBlack: () => st.black,
        leave: () => leave(false), shown: () => {} });
      ov.addEventListener('keydown', (e) => {
        const k = e.key;
        if (k === 'Enter' && e.target.tagName === 'BUTTON' && !keys.pending()) return;
        if (keys.handle(e)) return;
        if ((k === 'f' || k === 'F') && canFull) { e.preventDefault(); toggleFull(); }
        else if (k === 'Tab') {  // the focus stays in the presentation
          const b = [...ov.querySelectorAll('button')].filter((x) => !x.hidden && !x.disabled);
          if (!b.length) return;
          const at = b.indexOf(document.activeElement);
          if (e.shiftKey && at <= 0) { e.preventDefault(); b[b.length - 1].focus(); } else if (!e.shiftKey && at === b.length - 1) { e.preventDefault(); b[0].focus(); }
        }
      });
      prev.addEventListener('click', () => go(-1)); next.addEventListener('click', () => go(1));
      full.addEventListener('click', toggleFull); close.addEventListener('click', () => leave(false));
      window.addEventListener('resize', fit);
      document.body.append(ov);
      fit(); show(true);
      ov.focus({ preventScroll: true });
      if (link) link.bus.on((m) => {
        if (!m || left) return;
        if (m.t === 'state') { st.i = Math.max(0, Math.min(view.planned.length - 1, m.i | 0)); st.black = !!m.black; show(true); }
        else if (m.t === 'bye') leave(true);
      });
      return { state: () => ({ i: st.i, black: st.black }), leave };
    }
    // what the presenter view needs of this deck: the slides as drawn here, the figures as URLs, the talk's time
    function deckPayload() {
      slideLook = view.theme && view.theme.mode === 'theme' ? (view.theme.theme || null) : null;
      const sk = talk && talk.id ? (talk.choices || []).find((c) => c.id === talk.id) : null;
      return { title: outline.title || 'Slides', view: { theme: view.theme, planned: view.planned, prims: view.prims, type: view.type },
        figs: Array.from(drawFigs(), (v) => (v ? { rbUrl: figureUrl(v), rbBg: figureBg(v) } : null)),
        minutes: sk && sk.minutes ? sk.minutes : 0, talk: sk ? sk.name : '' };
    }
    const inAppWindow = () => {
      const l = window.__rbLive;
      if (l && (l.app === 'mac' || l.app === 'win')) return true;
      try { return !!sessionStorage.getItem('rb.appWindow'); } catch { return false; }
    };
    // presenter view in this one window (no second window here): the slide beside the notes
    function presenterHere(deck, why, start) {
      const back = presBtn;
      const host = el('div');
      document.body.append(host);
      const ui = presenterUI(host, deck, { state: { i: start, black: false }, single: why, onLeave: () => {
        host.remove(); window.__rbPresenter = null;
        if (back && back.isConnected) back.focus({ preventScroll: true });
      } });
      window.__rbPresenter = ui;
      return ui;
    }
    async function presenter() {
      const start = Math.max(0, shown());
      await symbolsReady(view.prims);
      const deck = deckPayload();
      if (inAppWindow()) {  // the Mac and Windows windows open new windows in the browser, which can't follow this one
        presenterHere(deck, 'This app window can’t open a second window, so the presenter view is here, with the slide beside your notes. For two windows, open research brain in your browser.', start);
        return;
      }
      const id = (Math.random().toString(36).slice(2) + Date.now().toString(36)).slice(0, 20);
      let win = null;
      try { win = window.open(`/static/present.html#${id}`, 'rb-presenter', 'popup=yes,width=1180,height=760'); } catch (e) { win = null; }
      if (!win) {
        presenterHere(deck, 'Your browser didn’t allow a second window (pop-ups are blocked for this page), so the presenter view is here, with the slide beside your notes.', start);
        return;
      }
      const bus = presentBus(id, () => win);
      const show = present(start, presBtn, { bus });
      bus.on((m) => { if (m && m.t === 'hello') bus.post({ t: 'deck', deck, state: show.state() }); });
      say('Presenter view is open in a second window. This window shows the slides: move it to the projector and press F for full screen.');
    }
    presBtn.addEventListener('click', () => { presenter().catch((e) => say(`Couldn’t open the presenter view: ${e.message}`, true)); });

    // the answer's figures for the PDF: as SVG where they are drawings (vectors in the PDF), else as pictures
    async function pdfFigures(pictures) {
      const f = figs(), figures = {};
      slideLook = view.theme && view.theme.mode === 'theme' ? (view.theme.theme || null) : null;
      for (const s of view.planned) {
        if (!['figure', 'image'].includes(s.layout) || !s.figure || figures[s.figure] || !f[s.figure - 1]) continue;
        const v = f[s.figure - 1];
        await themedPromise(v);
        const light = lightMermaid(v);
        const url = (light && await light) || figureUrl(v);
        const one = { bg: figureBg(v) };
        const m = /^data:image\/svg\+xml([^,]*),/.exec(url || '');
        if (m && !(pictures || []).includes(String(s.figure))) {
          try { const body = url.slice(m[0].length); one.svg = /;base64/.test(m[1]) ? new TextDecoder().decode(Uint8Array.from(atob(body), (c) => c.charCodeAt(0))) : decodeURIComponent(body); } catch (e) { /* its picture */ }
        }
        if (!one.svg) { const png = await figurePng(v); if (png) one.png = png; }
        figures[s.figure] = one;
      }
      return figures;
    }
    function download(r) {
      const a = el('a', { href: r.url, download: r.name, rel: 'noopener' });
      a.style.display = 'none'; document.body.append(a); a.click(); a.remove();
    }
    // the deck as a PDF (handout: {per, notes, paper} for several slides a page)
    async function makePdf(handout) {
      exportBtn.disabled = true; say(handout ? 'Making the handout…' : 'Making the PDF…');
      try {
        const base = { outline, template: outline.template || '', count: figs().length, aspects: figAspects(null), question: question(),
          locale: navigator.language || '' };
        if (handout) base.handout = handout;
        let r = await api('POST', '/api/slides/pdf', { ...base, figures: await pdfFigures() });
        if (r.need) r = await api('POST', '/api/slides/pdf', { ...base, figures: await pdfFigures(r.need), anyway: true });  // a drawing the PDF can't hold as vectors: its picture
        download(r);
        say(`Downloaded ${r.name}.${r.note ? ' ' + r.note : ''}`, !!r.note);
      } catch (e) { say(`Couldn’t make the PDF: ${e.message}`, true); }
      finally { exportBtn.disabled = false; }
    }
    // the handout's choices: slides per page, the speaker notes, the paper (Letter where the system's language uses it)
    const letter = /-(US|CA|MX|PH|CL|CO|VE|GT|CR|PA|DO|PR)\b/i.test(navigator.language || '');
    const perSel = el('select', { 'aria-label': 'Slides per page' },
      ...[[1, '1'], [2, '2'], [3, '3, with lines for notes'], [4, '4'], [6, '6']].map(([v, t]) => el('option', { value: String(v), text: t, selected: v === 3 })));
    const notesChk = el('input', { type: 'checkbox' });
    const paperSel = el('select', { 'aria-label': 'Paper' },
      el('option', { value: 'a4', text: 'A4', selected: !letter }), el('option', { value: 'letter', text: 'Letter', selected: letter }));
    const handGo = el('button', { class: 'sl-btn sl-main', type: 'button', text: 'Make the handout' });
    const handClose = el('button', { class: 'sl-btn', type: 'button', text: 'Close' });
    hand.append(el('b', { text: 'Handout (PDF to print)' }), el('label', {}, 'Slides per page', perSel), el('label', {}, notesChk, 'Speaker notes'),
      el('label', {}, 'Paper', paperSel), el('span', { class: 'sl-hand-acts' }, handGo, handClose));
    const closeHand = (focus) => { hand.hidden = true; if (focus) exportBtn.focus({ preventScroll: true }); };
    handClose.addEventListener('click', () => closeHand(true));
    hand.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); closeHand(true); } });
    handGo.addEventListener('click', async () => {
      handGo.disabled = true;
      try { await makePdf({ per: +perSel.value || 3, notes: notesChk.checked, paper: paperSel.value }); } finally { handGo.disabled = false; }
    });
    function closeMenu(focus) {
      if (exportMenu.hidden) return;
      exportMenu.hidden = true; exportBtn.setAttribute('aria-expanded', 'false');
      document.removeEventListener('pointerdown', outside, true);
      if (focus) exportBtn.focus({ preventScroll: true });
    }
    function outside(e) { if (!exportWrap.contains(e.target)) closeMenu(false); }
    function openMenu() {
      const item = (name, about, run) => {
        const b = el('button', { type: 'button', role: 'menuitem', tabindex: '-1' }, name, el('small', { text: about }));
        b.addEventListener('click', () => { closeMenu(false); run(); });
        return b;
      };
      const items = [item('PDF', 'One slide per page, as shown here', () => makePdf(null)),
        item('Handout…', 'Several slides per page, with notes, to print', () => { hand.hidden = false; perSel.focus({ preventScroll: true }); })];
      // at the narrowest widths presenting has no buttons of its own: they are here
      if (getComputedStyle(presBtn).display === 'none') {
        items.push(item('Presenter view', 'Your notes, the next slide and a timer', () => presBtn.click()),
          item(openBtn.dataset.label, presents() ? 'These slides, full window' : 'Saved to your Downloads, then opened', () => openBtn.click()));
      }
      // the deck's charts in the .pptx: PowerPoint's own charts (their numbers can be edited there), or pictures
      if (figs().some((v) => chartSrc(v))) {
        const on = outline.charts !== 'pictures';
        const b = el('button', { type: 'button', role: 'menuitemcheckbox', 'aria-checked': String(on), tabindex: '-1', class: 'sl-chartsas' },
          `${on ? '✓ ' : ''}Charts editable in PowerPoint`, el('small', { text: on ? 'In the .pptx a chart is a real chart. Click for pictures' : 'Now: charts as pictures. Click for real charts' }));
        b.addEventListener('click', () => {
          if (on) outline.charts = 'pictures'; else delete outline.charts;
          closeMenu(true); persist();
          say(on ? 'Charts will be pictures in the PowerPoint file.' : 'Charts will be editable charts in the PowerPoint file, where PowerPoint has that kind of chart.');
          if (sel >= 0) paintEditor();
        });
        items.push(b);
      }
      exportMenu.replaceChildren(...items);
      exportMenu.hidden = false; exportBtn.setAttribute('aria-expanded', 'true');
      document.addEventListener('pointerdown', outside, true);
      items[0].focus({ preventScroll: true });
    }
    exportBtn.addEventListener('click', () => { if (exportMenu.hidden) openMenu(); else closeMenu(true); });
    exportWrap.addEventListener('keydown', (e) => {
      if (exportMenu.hidden) { if (e.key === 'ArrowDown' && e.target === exportBtn) { e.preventDefault(); openMenu(); } return; }
      const its = [...exportMenu.querySelectorAll('button')], at = its.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); its[(at + 1) % its.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); its[(at - 1 + its.length) % its.length].focus(); }
      else if (e.key === 'Home') { e.preventDefault(); its[0].focus(); }
      else if (e.key === 'End') { e.preventDefault(); its[its.length - 1].focus(); }
      else if (e.key === 'Tab') closeMenu(false);
    });
    openBtn.addEventListener('click', async () => {
      if (presents()) { present(Math.max(0, shown()), openBtn); return; }
      openBtn.disabled = true; say('Opening in PowerPoint…');
      try {
        const { figures, missing, charts } = await fileFigures();
        const r = await api('POST', '/api/slides/open', { outline, template: outline.template || '', figures, charts });
        if (r.opened) say(`Opened in PowerPoint (saved as ${r.name} in your Downloads).${missing.length ? ` Figure ${missing.join(', ')} couldn’t be added: add it in PowerPoint.` : ''}${r.font_note ? ' ' + r.font_note : ''}${fileNote(r)}`, !!missing.length || !!r.font_note);
        else { say(r.reason || 'Presenting in the browser.'); asPresent(); present(Math.max(0, shown()), openBtn); }
      } catch (e) { say(`Couldn’t open the slides: ${e.message}`, true); }
      finally { openBtn.disabled = false; }
    });

    dl.addEventListener('click', async () => {
      dl.disabled = true; say('Making the PowerPoint file…');
      try {
        const { figures, missing, charts } = await fileFigures();
        const r = await api('POST', '/api/slides/export', { outline, template: outline.template || '', figures, charts });
        download(r);
        // a font the deck uses that is not inside the file (app/slides_fonts.py export_note): said here, with its name
        say((missing.length ? `Downloaded. Figure ${missing.join(', ')} couldn’t be turned into a picture: add it in PowerPoint.` : `Downloaded ${r.name}.`) + (r.font_note ? ' ' + r.font_note : '') + fileNote(r), !!missing.length || !!r.font_note);
      } catch (e) { say(`Couldn’t make the file: ${e.message}`, true); }
      finally { dl.disabled = false; }
    });

    revBtn.addEventListener('click', () => {
      rev.hidden = !rev.hidden; revBtn.setAttribute('aria-expanded', String(!rev.hidden));
      if (!rev.hidden) revIn.focus();
    });
    async function revise() {
      const how = revIn.value.trim();
      if (!how) { revIn.focus(); return; }
      revGo.disabled = true; say('Revising with your AI…');
      try {
        const r = await api('POST', '/api/slides/revise', { outline, instruction: how });
        outline.slides = r.outline.slides; outline.title = r.outline.title;
        sel = -1; bigAt = -1; paintEditor(); persist(); await refresh(0);
        revIn.value = ''; rev.hidden = true; revBtn.setAttribute('aria-expanded', 'false');
        say((r.warnings && r.warnings.length) ? `Revised. ${r.warnings[0]}` : 'Revised.');
      } catch (e) { say(e.message, true); }
      finally { revGo.disabled = false; }
    }
    revGo.addEventListener('click', revise);
    revIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); revise(); } if (e.key === 'Escape') { e.stopPropagation(); rev.hidden = true; } });

    // one row at any width: as the box narrows the actions keep only their icons, then the look only its name,
    // then the count goes, then presenting moves into the Export menu (a class per step, set from the box's own width)
    const bar = el('div', { class: 'sl-bar' }, count, look, textBtn, talkBtn, file, el('span', { class: 'sl-sp' }), revBtn, presBtn, openBtn, exportWrap, dl);
    const fitBar = () => { const w = bx.clientWidth; if (!w) return;
      bar.classList.toggle('w1', w < 1060); bar.classList.toggle('w2', w < 540); bar.classList.toggle('w3', w < 485); bar.classList.toggle('w4', w < 350); };
    if (window.ResizeObserver) new ResizeObserver(fitBar).observe(bx);
    bx.append(bar, gal, styleBox, textBox, talkBox, hand, rev, fontNote, talkSum, strip, big, editor, msg);
    paintStrip(); paintTalk();
    if (sel >= 0) { paintBig(); paintEditor(); }
    fillTemplates(false);
    if ((first.warnings || []).length) say(first.warnings.slice(0, 2).join('. ') + '.');
    // figures earlier in the answer finish drawing after this: plan again once they have (a figure slide shows it)
    if (outline.slides.some((s) => (s.layout === 'figure' || s.layout === 'image') && s.figure)) {
      let n = 0, seen = '';
      const sig = () => figs().map((v) => (figureUrl(v) ? 1 : 0)).join('');
      seen = sig();
      if (figs().length) refresh(0);
      const t = setInterval(() => {
        if (!bx.isConnected || ++n > 20) { clearInterval(t); return; }
        const now = sig();
        if (now !== seen) { seen = now; refresh(0); }
      }, 600);
    }
    return bx;
  }

  // ---------------------------------------------------------------- presenting: shared by both windows
  /** A slide's number as the deck shows it: backup slides are numbered on their own ("B2"). */
  const deckNo = (p, j) => (p && p.backup && p.backup_no ? `B${p.backup_no}` : p && p.layout === 'backup' ? 'Backup' : String(j + 1));
  /** "3 / 10": the slide and how many the talk has (backup slides and their divider are not counted). */
  function positionText(deck, i) {
    const spare = deck.planned.filter((q) => q.backup).length;
    return `${deckNo(deck.planned[i], i)} / ${deck.planned.length - spare - (spare ? 1 : 0)}`;
  }
  /** The keys of a presentation, for both windows: arrows, Space and the page keys move; Home and End; a number
   *  then Enter goes to that slide ("B" then a number: a backup slide); B alone or a full stop blacks the screen;
   *  Esc leaves (first it drops a number being typed). api: {deck, at(), to(i), black(), isBlack(), leave(), shown(text)}. */
  function presentKeys(api) {
    let buf = '', afterB = false;
    const set = (v) => { buf = v; api.shown(buf ? `Go to ${buf}, then Enter` : ''); };
    const find = (label) => api.deck.planned.findIndex((p, j) => deckNo(p, j).toLowerCase() === label.toLowerCase());
    return {
      pending: () => !!buf,
      handle(e) {
        const k = e.key;
        if (e.metaKey || e.ctrlKey || e.altKey) return false;
        const wasB = afterB;
        afterB = false;
        if (/^[0-9]$/.test(k)) {
          e.preventDefault();
          if (wasB && !buf) { if (api.isBlack()) api.black(); set('B' + k); }  // "B1": a backup slide, not a black screen
          else set(buf + k);
          return true;
        }
        if (k === 'Enter') {
          e.preventDefault();
          if (buf) { const j = find(buf); set(''); if (j >= 0) api.to(j); else api.shown('No such slide'); }
          else api.to(api.at() + 1);
          return true;
        }
        if (k === 'Backspace' && buf) { e.preventDefault(); set(buf.slice(0, -1)); return true; }
        if (k === 'Escape') { e.preventDefault(); e.stopPropagation(); if (buf) set(''); else api.leave(); return true; }
        if (buf) set('');
        if (['ArrowRight', 'ArrowDown', 'PageDown', ' '].includes(k)) { e.preventDefault(); api.to(api.at() + 1); return true; }
        if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(k)) { e.preventDefault(); api.to(api.at() - 1); return true; }
        if (k === 'Home') { e.preventDefault(); api.to(0); return true; }
        if (k === 'End') { e.preventDefault(); api.to(api.deck.planned.length - 1); return true; }
        if (k === 'b' || k === 'B' || k === '.') { e.preventDefault(); api.black(); afterB = k !== '.'; return true; }
        return false;
      },
    };
  }
  /** How the two windows of a presentation talk: a BroadcastChannel named for this presentation (same browser, same
   *  origin, nothing over the network), or messages through the window handle where there is no BroadcastChannel. */
  function presentBus(id, peer) {
    const subs = [];
    let ch = null, heard = null;
    if (typeof BroadcastChannel === 'function') {
      ch = new BroadcastChannel('rb-present-' + id);
      ch.onmessage = (e) => subs.slice().forEach((f) => f(e.data));
    } else {
      heard = (e) => { if (e.origin === location.origin && e.data && e.data.rbPresent === id) subs.slice().forEach((f) => f(e.data.msg)); };
      window.addEventListener('message', heard);
    }
    return {
      post(msg) {
        try {
          if (ch) ch.postMessage(msg);
          else { const w = peer && peer(); if (w && !w.closed) w.postMessage({ rbPresent: id, msg }, location.origin); }
        } catch (e) { /* the other window is gone */ }
      },
      on(f) { subs.push(f); },
      close() { if (ch) ch.close(); if (heard) window.removeEventListener('message', heard); subs.length = 0; },
    };
  }
  const clock = (sec) => { const s = Math.max(0, Math.floor(sec)); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return (h ? `${h}:${String(m).padStart(2, '0')}` : String(m)) + ':' + String(s % 60).padStart(2, '0'); };
  /** The presenter view in host: the current slide, the next one, the speaker notes (their size is yours to
   *  change), the time gone and, when the deck is a talk with a length, the time left (amber near the end, red at
   *  the end and after it), the position, and the keys of a presentation.
   *  deck: {title, view, figs, minutes, talk}. opts: {bus, state: {i, black}, single: why this is one window, onLeave}. */
  function presenterUI(host, deck, opts) {
    injectCSS();
    opts = opts || {};
    const view = deck.view, planned = view.planned || [], figs = deck.figs || [];
    const st = { i: Math.max(0, Math.min((opts.state && opts.state.i) || 0, planned.length - 1)), black: !!(opts.state && opts.state.black) };
    const root = el('div', { class: 'sl-pv', role: 'dialog', 'aria-modal': 'true', 'aria-label': `Presenter view: ${deck.title || 'slides'}`, tabindex: '-1' });
    const accent = view.theme && view.theme.theme && view.theme.theme.colors && view.theme.theme.colors.accent;
    if (accent && /^#[0-9a-f]{6}$/i.test(accent)) root.style.setProperty('--pv-accent', `color-mix(in srgb, ${accent} 55%, #FFFFFF)`);
    const pos = el('span', { class: 'sl-pv-pos', 'aria-live': 'polite' });
    const time = el('span', { class: 'sl-pv-time' });
    const left = el('span', { class: 'sl-pv-left', hidden: !deck.minutes });
    const goto = el('span', { class: 'sl-pv-goto', 'aria-live': 'polite' });
    const pause = el('button', { type: 'button', text: 'Pause', 'aria-pressed': 'false', title: 'Pause or resume the timer' });
    const reset = el('button', { type: 'button', text: 'Restart timer' });
    const black = el('button', { type: 'button', text: 'Black screen (B)', 'aria-pressed': 'false' });
    const end = el('button', { type: 'button', text: 'End (Esc)' });
    const stage = el('div', { class: 'sl-pv-stage' });
    const fitBox = el('div', { class: 'sl-pv-fit' }, stage);
    const nextBox = el('div', { class: 'sl-pv-next' });
    const nextH = el('span');
    const notes = el('div', { class: 'sl-pv-notes', tabindex: '0', role: 'region', 'aria-label': 'Speaker notes' });
    const smaller = el('button', { type: 'button', text: 'Smaller', 'aria-label': 'Smaller notes' });
    const larger = el('button', { type: 'button', text: 'Larger', 'aria-label': 'Larger notes' });
    const curH = el('span', { text: 'Now showing' });
    root.append(
      el('div', { class: 'sl-pv-top' }, pos, time, left, goto, el('span', { class: 'sl-pv-sp' }), pause, reset, black, end),
      el('div', { class: 'sl-pv-main' },
        el('div', { class: 'sl-pv-cur' }, el('p', { class: 'sl-pv-h' }, curH), fitBox),
        el('div', { class: 'sl-pv-side' }, el('p', { class: 'sl-pv-h' }, nextH), nextBox,
          el('p', { class: 'sl-pv-h' }, el('span', { text: 'Notes' }), el('span', { class: 'sl-pv-sp' }), smaller, larger), notes)),
      el('div', { class: 'sl-pv-foot' },
        opts.single ? el('span', { class: 'why', role: 'note', text: opts.single }) : el('span', { text: 'The other window shows the slides and follows this one.' }),
        el('span', { text: 'Arrows, Space or Page keys: move. Home, End. A number then Enter: that slide (B1: a backup slide). B: black screen. Esc: end.' })));
    let size = 22;
    try { size = Math.max(14, Math.min(44, +localStorage.getItem('rb.presenterNotes') || 22)); } catch (e) { size = 22; }
    const setSize = (v) => { size = Math.max(14, Math.min(44, v)); notes.style.setProperty('--pv-notes', `${size}px`); try { localStorage.setItem('rb.presenterNotes', String(size)); } catch (e) { /* private mode */ } };
    setSize(size);
    smaller.addEventListener('click', () => setSize(size - 2)); larger.addEventListener('click', () => setSize(size + 2));
    const aspect = +(view.theme && view.theme.aspect) || 16 / 9;
    const fit = () => {
      const r = fitBox.getBoundingClientRect();
      if (!r.width || !r.height) return;
      stage.style.width = `${Math.floor(Math.min(r.width, r.height * aspect))}px`;
    };
    const show = (remote) => {
      const i = st.i, p = planned[i] || {};
      stage.replaceChildren(drawSlide(p, view, i, figs));
      stage.classList.toggle('black', st.black);
      black.setAttribute('aria-pressed', String(st.black));
      pos.replaceChildren(document.createTextNode(positionText({ planned }, i)), el('small', { text: p.backup || p.layout === 'backup' ? 'backup' : '' }));
      const nx = planned[i + 1];
      nextH.textContent = nx ? `Next: ${deckNo(nx, i + 1)}` : 'Next';
      nextBox.replaceChildren(nx ? drawSlide(nx, view, i + 1, figs) : el('div', { class: 'end', text: 'End of the slides' }));
      const text = String(p.notes || '').trim();
      notes.textContent = text || 'No notes for this slide.';
      notes.classList.toggle('none', !text);
      notes.scrollTop = 0;
      if (opts.bus && !remote) opts.bus.post({ t: 'state', i, black: st.black });
    };
    const to = (j) => { const k = Math.max(0, Math.min(planned.length - 1, j)); if (k !== st.i || st.black) { st.i = k; st.black = false; show(); } };
    // the timer: the time gone since the view opened (pause, restart), and the time left of the talk's length
    let began = performance.now(), held = 0, pausedAt = 0;
    const gone = () => ((pausedAt || performance.now()) - began - held) / 1000;
    const tick = () => {
      const t = gone();
      time.replaceChildren(el('small', { text: 'Elapsed' }), document.createTextNode(clock(t)));
      if (deck.minutes) {
        const total = deck.minutes * 60, rem = total - t;
        left.replaceChildren(el('small', { text: rem >= 0 ? 'Left' : 'Over by' }), document.createTextNode(clock(Math.abs(rem))));
        left.title = deck.talk ? `${deck.talk}: ${deck.minutes} minutes` : `${deck.minutes} minutes`;
        const amber = Math.min(120, total * 0.2), red = Math.min(30, total * 0.05);
        left.classList.toggle('red', rem <= red); left.classList.toggle('amber', rem > red && rem <= amber);
        left.dataset.state = rem <= red ? 'red' : rem <= amber ? 'amber' : 'ok';
      }
    };
    const timer = setInterval(tick, 250);
    pause.addEventListener('click', () => {
      if (pausedAt) { held += performance.now() - pausedAt; pausedAt = 0; } else pausedAt = performance.now();
      pause.textContent = pausedAt ? 'Resume' : 'Pause'; pause.setAttribute('aria-pressed', String(!!pausedAt)); tick();
    });
    reset.addEventListener('click', () => { began = performance.now(); held = 0; if (pausedAt) pausedAt = began; tick(); });
    const setBlack = () => { st.black = !st.black; show(); };
    black.addEventListener('click', setBlack);
    let left_ = false;
    const leave = (remote) => {
      if (left_) return;
      left_ = true;
      clearInterval(timer);
      window.removeEventListener('resize', fit);
      if (opts.bus) { if (!remote) opts.bus.post({ t: 'bye' }); opts.bus.close(); }
      root.remove();
      if (opts.onLeave) opts.onLeave();
    };
    end.addEventListener('click', () => leave(false));
    const keys = presentKeys({ deck: { planned }, at: () => st.i, to, black: setBlack, isBlack: () => st.black, leave: () => leave(false),
      shown: (t) => { goto.textContent = t; } });
    root.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && e.target.tagName === 'BUTTON' && !keys.pending()) return;
      if (e.key === ' ' && e.target.tagName === 'BUTTON') return;
      if (e.target === notes && ['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', ' ', 'Home', 'End'].includes(e.key)) return;  // the notes scroll
      if (keys.handle(e)) return;
      if (e.key === 'Tab') {
        const b = [...root.querySelectorAll('button, [tabindex="0"]')].filter((x) => !x.hidden && !x.disabled);
        const at = b.indexOf(document.activeElement);
        if (e.shiftKey && at <= 0) { e.preventDefault(); b[b.length - 1].focus(); } else if (!e.shiftKey && at === b.length - 1) { e.preventDefault(); b[0].focus(); }
      }
    });
    if (opts.bus) opts.bus.on((m) => {
      if (!m || left_) return;
      if (m.t === 'state') { st.i = Math.max(0, Math.min(planned.length - 1, m.i | 0)); st.black = !!m.black; show(true); }
      else if (m.t === 'bye') leave(true);
    });
    window.addEventListener('resize', fit);
    host.append(root);
    fit(); show(true); tick();
    if (window.ResizeObserver) new ResizeObserver(fit).observe(fitBox);
    root.focus({ preventScroll: true });
    return { el: root, state: () => ({ i: st.i, black: st.black }), to, leave,
      /** for the tests: the timer as if `seconds` had gone by */
      elapsed(seconds) { began = performance.now() - seconds * 1000; held = 0; if (pausedAt) pausedAt = performance.now(); tick(); } };
  }

  // ---------------------------------------------------------------- Settings > Creations > Slide template
  /** Your PowerPoint templates: add one (.pptx or .potx), see its title slide, make it the default, rename it, remove
   *  it. The default template is what every new deck uses, whatever the Style preset says (app/slides.py resolve). */
  function templatesSection(sayIt) {
    injectCSS();
    const say = (t, bad) => { if (sayIt) sayIt(t, bad); };
    const ask = async (title, body, yes) => { const R = window.__rb || {}; return R.confirmDialog ? R.confirmDialog(title, body, yes) : window.confirm(title); };
    const file = el('input', { type: 'file', accept: '.pptx,.potx,.pptm,.potm,.ppsx,.thmx,application/vnd.openxmlformats-officedocument.presentationml.presentation,application/vnd.openxmlformats-officedocument.presentationml.template', hidden: true, 'aria-label': 'Choose a PowerPoint template' });
    const add = el('button', { class: 'btn', type: 'button', text: 'Add a template (.pptx or .potx)…', onclick: () => file.click() });
    const list = el('div', { class: 'sl-tpl-list', role: 'radiogroup', 'aria-label': 'The look of new slide decks' });
    const sec = el('section', { class: 'ls-sec', id: 'ls-slide-template' },
      el('div', { class: 'ls-h', text: 'Slide template' }),
      el('p', { class: 'ls-p', text: 'Use your own PowerPoint template for decks: its colours, fonts, logo and layouts. A default template is used for every new deck instead of the built-in theme your Style would choose (Look under a deck still switches that one). Decks are made when you pick Slides in Make, or start a question with /slides.' }),
      list, el('div', { class: 'ls-row' }, add), file);
    const SAMPLE = { title: 'Your talk title', slides: [{ layout: 'title', title: 'Your talk title', subtitle: 'Your name, the date' }] };
    async function preview(tid) {
      const box = el('div', { class: 'sl-tpl-pv' });
      try {
        const d = await api('POST', '/api/slides/preview', { outline: SAMPLE, template: tid || '' });
        const view = { theme: d.theme, planned: d.planned || [], prims: d.prims || [] };
        if (view.planned[0]) box.append(drawSlide(view.planned[0], view, 0, []));
      } catch { box.append(el('span', { class: 'sl-tpl-err', text: 'No preview' })); }
      return box;
    }
    async function paint() {
      let d;
      try { d = await templates(true); } catch (e) { say(e.message, true); return; }
      const cur = d.default || '';
      const card = (tid, name, about, tools) => {
        const pick = el('button', { type: 'button', role: 'radio', class: 'sl-tpl-pick', 'aria-checked': String(tid === cur),
          'aria-label': `${name}: ${about}`, onclick: async () => {
            try { await api('PUT', '/api/slides/templates/default', { id: tid }); say(tid ? `New decks use “${name}”` : 'New decks use the built-in theme your Style chooses'); paint(); }
            catch (e) { say(e.message, true); }
          } });
        const row = el('div', { class: 'sl-tpl' + (tid === cur ? ' on' : ''), 'data-id': tid || '' },
          pick, el('div', { class: 'sl-tpl-txt' }, el('b', { text: name }), el('small', { text: about })), tools || null);
        preview(tid || '@auto').then((pv) => pick.append(pv));
        return row;
      };
      const rows = [card('', 'Built-in, chosen by your Style', 'The app picks a clean theme that fits your Style and the kind of talk')];
      for (const t of d.templates || []) {
        const ren = el('button', { class: 'sl-btn', type: 'button', text: 'Rename', 'aria-label': `Rename ${t.name}`, onclick: () => {
          const inp = el('input', { type: 'text', value: t.name, 'aria-label': 'Template name', maxlength: '80' });
          let saving = false;  // Enter saves, and the list drawn again takes the box away, which is a blur: one save, not two
          const save = async () => {
            if (saving) return;
            saving = true;
            const v = inp.value.trim();
            if (!v || v === t.name) { paint(); return; }
            try { await api('PUT', `/api/slides/templates/${encodeURIComponent(t.id)}/name`, { name: v }); say(`Renamed to “${v}”`); } catch (e) { say(e.message, true); }
            paint();
          };
          inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); saving = true; paint(); } });
          inp.addEventListener('blur', save);
          ren.replaceWith(inp); inp.focus(); inp.select();
        } });
        const del = el('button', { class: 'sl-btn', type: 'button', text: 'Remove', 'aria-label': `Remove ${t.name}`, onclick: async () => {
          if (!(await ask(`Remove the template “${t.name}”?`, 'Decks already made keep their look in their .pptx files. New decks use the built-in theme if this was your default.', 'Remove'))) return;
          try { await api('DELETE', `/api/slides/templates/${encodeURIComponent(t.id)}`); say(`Removed “${t.name}”`); } catch (e) { say(e.message, true); }
          paint();
        } });
        rows.push(card(t.id, t.name, t.id === cur ? 'Your default for new decks' : 'Your PowerPoint template', el('div', { class: 'sl-tpl-tools' }, ren, del)));
      }
      list.replaceChildren(...rows);
    }
    file.addEventListener('change', async () => {
      const f = file.files && file.files[0];
      file.value = '';
      if (!f) return;
      say('Adding the template…');
      try {
        const fd = new FormData(); fd.append('file', f, f.name);
        const t = await api('POST', '/api/slides/templates', fd);
        await api('PUT', '/api/slides/templates/default', { id: t.id });  // added here to be used: it becomes the default
        say(`Added “${t.name}”: new decks use it.${t.font_note ? ' ' + t.font_note : ''}${t.link_note ? ' ' + t.link_note : ''}`);
      } catch (e) { say(e.message, true); }
      paint();
    });
    paint();
    return sec;
  }

  B().register('slides', { label: 'set of slides', ready: (src) => ready(src), draw: (src, ctx) => draw(src, ctx) });
  // drawn from elsewhere (the PDF viewer, the presentation view): the slides' styles come with them
  window.RBSlides = { fontsReady, drawSlide: (...a) => { injectCSS(); return drawSlide(...a); },
    drawPrims: (...a) => { injectCSS(); return drawPrims(...a); }, textToItems, itemsToText, templatesSection,
    presenterUI, presentBus, ready: (prims) => Promise.all([fontsReady(), symbolsReady(prims)]) };
})();
