"""Page frame: base CSS, header, tab bar, block layout, and the JS hook registry the extensions' JS uses."""

import json
import re
import urllib.parse

from dash import boards, core

CSS = """@font-face{font-family:"JetBrainsMono NF";src:url(/vendor/fonts/JetBrainsMonoNerdFontMono-Regular.ttf);font-weight:400}@font-face{font-family:"JetBrainsMono NF";src:url(/vendor/fonts/JetBrainsMonoNerdFontMono-Bold.ttf);font-weight:700}@font-face{font-family:"Hack NF";src:url(/vendor/fonts/HackNerdFontMono-Regular.ttf);font-weight:400}@font-face{font-family:"Hack NF";src:url(/vendor/fonts/HackNerdFontMono-Bold.ttf);font-weight:700}
*{box-sizing:border-box}[hidden]{display:none!important}
:root{--fs:1.08}body{font:14px/1.45 var(--uifont,-apple-system,BlinkMacSystemFont,Inter,"Segoe UI",system-ui,sans-serif);margin:0;background:#f4f5f7;color:#0f172a;-webkit-font-smoothing:antialiased}
*{scrollbar-width:thin;scrollbar-color:#cbd5e1 transparent}
a{color:#2563eb}a:hover{color:#1d4ed8}
input:focus-visible,select:focus-visible,textarea:focus-visible,button:focus-visible{outline:2px solid #6366f180;outline-offset:1px}
:root{--tabh:38px;--hh:calc(var(--tabh) + 10px)}
header{position:sticky;top:0;z-index:5;background:#0f172a;color:#e2e8f0;padding:0 10px;display:flex;gap:6px;align-items:center;height:var(--hh);border-bottom:1px solid #1e293b;container-type:inline-size}
header .meta{color:#64748b}.grow{flex:1}
.health{display:flex;align-items:center;gap:5px;background:none;border:0;cursor:pointer;padding:5px 7px;border-radius:999px;margin-right:4px}.health:hover{background:#1e293b}
.hdot{width:9px;height:9px;border-radius:50%;background:#64748b;box-shadow:0 0 0 3px #64748b33}
.health.ok .hdot{background:#22c55e;box-shadow:0 0 0 3px #22c55e33}.health.warn .hdot{background:#f59e0b;box-shadow:0 0 0 3px #f59e0b33}.health.bad .hdot{background:#ef4444;box-shadow:0 0 0 3px #ef444433}
#wsname{font:600 13px system-ui,sans-serif;color:#e2e8f0;background:none;border:0;border-radius:6px;padding:4px 8px;cursor:pointer;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#wsname:hover{background:#1e293b}
#dver{font:11px ui-monospace,monospace;color:#64748b;background:none;border:0;border-radius:6px;padding:4px 6px;cursor:pointer;white-space:nowrap}#dver:hover{background:#1e293b;color:#e2e8f0}
#tabmenu .wsrow{display:flex;align-items:center;gap:2px}#tabmenu .wsrow .wsgo{flex:1;min-width:0;display:flex;align-items:center;gap:8px}#tabmenu .wsgo .nm{display:flex;flex-direction:column;min-width:0}#tabmenu .wsgo .meta{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#tabmenu .wsgo.cur b::after{content:' · this one';font-weight:400;color:#64748b}#tabmenu .wsrow .ix{padding:6px 8px;color:#64748b}#tabmenu .wdot{width:7px;height:7px;border-radius:50%;background:#cbd5e1;flex:none}#tabmenu .wdot.on{background:#22c55e}#tabmenu .wsopen{display:flex;gap:6px;padding:6px 8px}#tabmenu .wsopen input{flex:1;font:inherit;font-size:13px;padding:4px 8px;border:1px solid #e2e8f0;border-radius:6px;background:inherit;color:inherit;min-width:220px}
.hcount{font-size:11px;font-weight:600;color:#fff;background:#ef4444;border-radius:999px;padding:0 6px;line-height:16px}.hcount:empty{display:none}
#tabs{position:fixed;left:0;top:var(--hh);bottom:0;width:var(--tw,220px);display:flex;flex-direction:column;align-items:stretch;gap:2px;overflow:auto;background:#0f172a;border-right:1px solid #1e293b;padding:10px 8px;scrollbar-width:thin}
.tab .tt{flex:1;overflow:hidden;text-overflow:ellipsis}
#tabs .tab.lastfixed{margin-bottom:9px;position:relative}#tabs .tab.lastfixed::after{content:'';position:absolute;left:4px;right:4px;bottom:-5px;border-bottom:1px solid #1e293b}
.ficon{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none}
#hleft{display:flex;align-items:center;width:calc(var(--tw,220px) - 10px);flex:none}
.tab{background:transparent;color:#94a3b8;border:0;border-radius:8px;padding:0 12px;height:var(--tabh);flex:none;cursor:pointer;white-space:nowrap;font:inherit;font-size:13px;display:flex;gap:7px;align-items:center;transition:background .15s,color .15s}
.tab:hover{background:#1e293b;color:#e2e8f0}
.tab.active{background:#1e293b;color:#fff;box-shadow:inset 0 0 0 1px #334155}.tab .x{opacity:.5;padding:0 2px;border-radius:4px}.tab .x:hover{opacity:1;color:#f87171}
.dot{flex:none;width:8px;height:8px;border-radius:50%;background:#22c55e}.tab.done .dot{background:#9ca3af}
.tab.busy .dot{background:none;border:2px solid #f59e0b;border-top-color:transparent;animation:spin .8s linear infinite}.tab.bell .dot{background:#3b82f6}
@keyframes spin{to{transform:rotate(360deg)}}.tab .tt{display:flex;flex-direction:column;line-height:1.3;text-align:left}
.tab .sub{font-size:11px;opacity:.7}
.ticon{display:none;width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none}
.tab.shell .dot{display:none}.tab .ticon{display:block;width:16px;height:16px}
.tic{position:relative;flex:none;display:flex}.tic .dot{position:absolute;right:-3px;bottom:-3px;box-shadow:0 0 0 2px #0f172a}
/* busy: the icon shrinks and fades into a spinner, and back when the work ends (both always there, so it transitions).
   The spinner: a big gradient square turns inside a rounded-square ring mask. Turning (transform) runs on the GPU at the
   screen's refresh rate; animating the gradient itself would repaint every frame. */
.tic .ticon,.tic .spin{transition:opacity .35s ease,transform .35s cubic-bezier(.2,.8,.2,1)}
.tic .spin{position:absolute;inset:-3px;border-radius:6px;padding:2px;overflow:hidden;pointer-events:none;opacity:0;transform:scale(.4) rotate(-90deg);mask:linear-gradient(#000 0 0) content-box exclude,linear-gradient(#000 0 0)}
.tic .spin::before{content:'';position:absolute;inset:-50%;background:conic-gradient(#f59e0b 0 30%,transparent 30%);animation:spin 1s linear infinite;will-change:transform}
.tab.busy .tic .spin{opacity:1;transform:none}.tab.busy .tic:has(.spin) .ticon{opacity:0;transform:scale(.4) rotate(90deg)}
.tab.busy .tic:has(.spin) .dot{display:none}
#tabmenu label{display:flex;align-items:center;gap:8px;padding:6px 12px;font-size:13px;color:#475569}#tabmenu hr{border:0;border-top:1px solid #f1f5f9;margin:4px 0}
.tab.pinned .x{display:none}.tab.dragging{opacity:.4}
#tabs .tab.drop-before{box-shadow:0 -3px 0 #6366f1}#tabs .tab.drop-after{box-shadow:0 3px 0 #6366f1}#tabs .grp.drop-in{color:#a5b4fc;background:#6366f126;border-radius:6px}.tab.pinned::after{content:'📌';font-size:10px}
#tabs .newtab{display:flex;align-items:center;gap:7px;margin-top:4px;padding:0 12px;height:var(--tabh,38px);border:1px dashed #334155;border-radius:8px;background:none;color:#64748b;font:inherit;font-size:13px;cursor:pointer;flex:none}
#tabs .newtab:hover{color:#e2e8f0;border-color:#64748b}#tabs .newtab .i{width:14px;height:14px}
#tabmenu.ntmenu{width:calc(var(--tw,220px) - 16px);min-width:0;box-sizing:border-box;background:#0f172a;border-color:#334155;box-shadow:0 12px 30px #0009;padding:4px}
body.tabsmini #tabmenu.ntmenu{width:240px}
#tabmenu.ntmenu .menu-h{color:#64748b}
#tabmenu.ntmenu .ntitem{display:flex;align-items:center;gap:9px;min-height:var(--tabh,38px);padding:4px 10px;border-radius:8px;color:#94a3b8;min-width:0}
#tabmenu.ntmenu .ntitem:hover{background:#1e293b;color:#fff}
#tabmenu .ntitem .tt{display:flex;flex-direction:column;min-width:0;line-height:1.15}#tabmenu .ntitem b{font-weight:400;font-size:13px}
#tabmenu .ntitem .meta{font-size:10px;color:inherit;opacity:.7;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#tabmenu .ntitem svg{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
#tabfold{margin-right:2px}
body.white{background:var(--n100);color:var(--n900);--pbg:var(--surface)}body.white dialog{background:var(--surface);color:inherit}
body.white :is(header,#tabs,#tabmenu.ntmenu){background:var(--n50);color:var(--n800);border-color:var(--n200)}
body.white .tab{color:var(--n600)}body.white .tab:hover{background:var(--n100);color:var(--n900)}
body.white .tab.active{background:var(--n200);color:var(--n900);box-shadow:inset 0 0 0 1px var(--n300)}
body.white #tabs .tab.lastfixed::after{border-color:var(--n200)}body.white .tic .dot{box-shadow:0 0 0 2px var(--n50)}
body.white #tabs .newtab{border-color:var(--n300);color:var(--n500)}body.white #tabs .newtab:hover{color:var(--n900);border-color:var(--n400)}
body.white #tabmenu.ntmenu{box-shadow:0 10px 30px #1c19171f}
body.white #tabmenu.ntmenu .ntitem{color:var(--n600)}body.white #tabmenu.ntmenu .ntitem:hover{background:var(--n100);color:var(--n900)}
body.white .hbtn{background:var(--surface);color:var(--n700);border-color:var(--n200)}body.white .hbtn:hover{background:var(--n100);color:var(--n900)}
body.white .hbtn.pri{background:#4f46e5;border-color:#4f46e5;color:#fff}body.white .hbtn.pri:hover{background:#6366f1}
body.white .hbtn.ghost{background:none;border-color:transparent;color:var(--n500)}body.white .hbtn.ghost:hover{background:var(--n100);color:var(--n900)}
body.white .hsep{background:var(--n200)}body.white .hform input{background:var(--surface);border-color:var(--n200);color:var(--n900)}
body.white #wsname{color:var(--n900)}body.white :is(#wsname,#dver,.health):hover{background:var(--n100)}body.white .kbd{border-color:var(--n300);color:var(--n500)}
body.tabsmini #hleft{width:auto}
body.tabsmini #tabs{padding:10px 6px;overflow-x:hidden}
body.tabsmini #tabs .tab{font-size:0;justify-content:center;padding:0;gap:0;position:relative}
body.tabsmini #tabs .tab :is(.tt,.x,.kbd),body.tabsmini #outs,body.tabsmini .tab.pinned::after{display:none}
body.tabsmini #tabs .newtab{font-size:0;justify-content:center;padding:0;gap:0}
#tabs .grp{display:flex;align-items:center;gap:5px;font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.06em;color:#64748b;padding:10px 8px 4px;cursor:pointer;user-select:none;border-radius:6px;flex:none}
#tabs .grp:hover{color:#cbd5e1}#tabs .grp .gn{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#tabs .grp .gc{margin-left:auto;font-weight:500;opacity:.7}
#tabs .grp .gchev{width:12px;height:12px;flex:none;fill:none;stroke:currentColor;stroke-width:2.5;stroke-linecap:round;stroke-linejoin:round;transition:transform .15s}
#tabs .grp.folded .gchev{transform:rotate(-90deg)}#tabs .tab.fold{display:none}
#tabs .grp .gdot{display:none;width:7px;height:7px;border-radius:50%;flex:none}#tabs .grp.folded.bell .gdot{display:block;background:#3b82f6}
#tabs .grp.folded.busy .gdot{display:block;border:2px solid #f59e0b;border-top-color:transparent;width:5px;height:5px;animation:spin .8s linear infinite}
#tabs .grp .gico{width:13px;height:13px;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;opacity:.85}
#tabs .grp.mine{color:var(--gc);text-transform:none;letter-spacing:0;font-size:11.5px}#tabs .grp.mine:hover{color:var(--gc);background:color-mix(in srgb,var(--gc) 10%,transparent)}
#tabs .grp .gsw{width:9px;height:9px;border-radius:3px;background:var(--gc);flex:none}
#tabs .tab[data-grp^="m:"]{background-image:linear-gradient(var(--gc),var(--gc));background-size:3px 55%;background-position:2px center;background-repeat:no-repeat}
body.tabsmini #tabs .grp.mine{background:var(--gc)}
#tabs .grp.dragging{opacity:.4}#tabs .grp.drop-before{box-shadow:0 -3px 0 #6366f1}
body.white #tabs .grp:not(.mine):hover{color:var(--n900)}
body.tabsmini #tabs .grp{display:block;height:1px;padding:0;margin:5px 6px;background:#1e293b;font-size:0;cursor:default}body.tabsmini #tabs .tab.fold{display:flex}
body.white.tabsmini #tabs .grp{background:var(--n200)}
#tabmenu{position:fixed;z-index:20;background:#fff;border:1px solid #e2e8f0;border-radius:10px;box-shadow:0 10px 30px #0f172a26;display:flex;flex-direction:column;padding:4px;min-width:170px}
#tabmenu button{border:0;background:none;text-align:left;padding:6px 12px;font:inherit;cursor:pointer;border-radius:6px}#tabmenu button:hover{background:#f1f5f9}
main,#terms{margin-left:var(--tw,220px)}
#vgrip{position:fixed;top:var(--hh);bottom:0;left:calc(var(--tw,220px) - 3px);width:6px;cursor:col-resize;z-index:6}
#vgrip:hover{background:#3b82f655}
.hbtn{display:inline-flex;align-items:center;gap:6px;flex:none;height:30px;background:#1e293b;color:#cbd5e1;border:1px solid #334155;border-radius:8px;padding:0 10px;cursor:pointer;font:inherit;font-size:13px;white-space:nowrap;transition:background .15s,color .15s}
.hbtn:hover{background:#334155;color:#fff}
.hbtn.pri{background:#4f46e5;border-color:#4f46e5;color:#fff}.hbtn.pri:hover{background:#6366f1}
.hbtn.ghost{background:none;border-color:transparent;color:#94a3b8;width:30px;padding:0;justify-content:center}.hbtn.ghost:hover{background:#1e293b;color:#fff}.hbtn.ghost .lbl{display:none}
.hsep{width:1px;height:20px;background:#334155;margin:0 6px;flex:none}
.hbtn svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none}
.hform{display:flex;flex:0 1 520px;min-width:0}
.hform input{flex:1;min-width:60px;height:30px;background:#1e293b;border:1px solid #334155;border-right:0;color:#f1f5f9;border-radius:8px 0 0 8px;padding:0 10px;font:inherit;font-size:13px}
.hform .hbtn{border-radius:0 8px 8px 0}
.hform input::placeholder{color:#64748b}
#refbtn.loading svg{animation:spin 1s linear infinite}
@container (max-width:1250px){.hbtn .lbl{display:none}.hbtn{padding:5px 7px}}
section{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:12px 16px;box-shadow:0 1px 2px #0f172a0a,0 1px 3px #0f172a0d;min-width:0;overflow:auto}
.sh .more{opacity:0;transition:opacity .15s}section:hover .sh .more,.panel.max .sh .more{opacity:1}
main.board{padding:8px 10px}.grid-stack{min-height:200px}
.panel{display:flex;flex-direction:column;overflow:hidden!important;padding:10px 14px}.panel>.sb{flex:1;min-height:0;overflow:auto}.panel>.sb>p:only-child{margin:0}
.panel .sh{cursor:grab;min-height:26px}.panel .sh h2{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;font-weight:600;color:#475569}
.panel.max{position:fixed!important;z-index:9;inset:calc(var(--hh) + 12px) 16px 12px calc(var(--tw,220px) + 16px)!important;box-shadow:0 20px 60px #0f172a40}
.grid-stack-item.ui-draggable-dragging .panel,.grid-stack-item.ui-resizable-resizing .panel{box-shadow:0 10px 30px #0f172a33}
.grid-stack-placeholder>.placeholder-content{border:2px dashed #6366f1;background:#6366f114!important;border-radius:12px}
ul.kv{list-style:none;margin:0;padding:0}ul.kv li{display:flex;align-items:center;gap:8px;padding:4px 0;border-bottom:1px solid #f1f5f9;font-size:13px}
ul.kv .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}ul.kv .nm .meta{white-space:normal}ul.kv>li>.meta{text-align:right;max-width:62%;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
ul.kv li.click{cursor:pointer;border-radius:6px}ul.kv li.click:hover{background:#f1f5f9}
.dot.ok{background:#22c55e}.dot.warn{background:#f59e0b}.dot.bad{background:#ef4444}.dot.off{background:#cbd5e1}
.fixcmd{font:12px "JetBrainsMono NF",ui-monospace,monospace;background:#fff;border:1px solid #fde68a;border-radius:6px;padding:3px 8px;max-width:45%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;user-select:all}
table.vt td,table.vt th{padding:4px 6px;font-size:13px}
.bdlg{border:1px solid #e5e7eb;border-radius:14px;padding:18px 22px;width:460px;box-shadow:0 20px 50px #0f172a40}.bdlg h3{margin:0 0 4px}
.bdlg label{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:4px 0;font-size:13px}
.bdlg input:not([type=checkbox]),.bdlg select{width:220px;padding:4px 8px;border:1px solid #e2e8f0;border-radius:8px;font:inherit;background:inherit;color:inherit}
#adlg{width:620px}.adl{max-height:60vh;overflow:auto;outline:none}.adl h4{text-transform:capitalize;color:#64748b}
.adi{display:flex;flex-direction:column;align-items:flex-start;width:100%;text-align:left;border:0;background:none;padding:6px 10px;border-radius:8px;cursor:pointer;font:inherit;color:inherit}
.adi:hover{background:#f1f5f9}.adi:disabled{opacity:.45;cursor:default}
#tabmenu .menu-h{font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:#64748b;padding:6px 12px 2px}
#tabmenu button:disabled{opacity:.4;cursor:default}
.sh{display:flex;align-items:center;gap:8px;margin-bottom:6px}.sh h2{flex:1}.sh .act{margin:0}
h2{margin:0;font-size:14px;font-weight:650;letter-spacing:-.01em}h3,h4,h5,h6{margin:10px 0 4px;font-size:13px}
.meta{color:#64748b;font-size:12px}.clip{max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:6px 6px;border-bottom:1px solid #f1f5f9;vertical-align:top}
th{font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:#64748b}tbody tr:hover{background:#f8fafc}
.err{color:#b91c1c}.ok{color:#15803d}
td.acts{white-space:nowrap;text-align:right}td.acts .act{display:flex;justify-content:flex-end;margin:0 0 4px}
details.grp td:first-child{width:100%}details.grp>summary{color:#475569}
.badge{white-space:nowrap;display:inline-block;padding:1px 8px;margin:0 4px 3px 0;border-radius:999px;font-size:11.5px;font-weight:500;background:#f1f5f9;color:#334155;cursor:default}
.badge.ok{background:#dcfce7;color:#166534}.badge.warn{background:#fef3c7;color:#92400e}.badge.bad{background:#fee2e2;color:#991b1b;cursor:pointer}
.badge.dim{color:#6b7280}
details.grp>summary{cursor:pointer}details.grp>summary h4{display:inline}
pre{white-space:pre-wrap;background:#f8fafc;border:1px solid #f1f5f9;padding:8px 10px;font-size:12px;border-radius:8px}ul{margin:4px 0;padding-left:20px}
.act{display:inline-flex;gap:4px;margin:4px 4px 0 0}.act input{width:260px;padding:3px 6px}
.act button,.btn{border:1px solid #e2e8f0;background:#fff;border-radius:8px;padding:4px 11px;cursor:pointer;font:inherit;font-size:13px;white-space:nowrap;box-shadow:0 1px 1px #0f172a08;transition:background .15s,border-color .15s}
.act button:hover,.btn:hover{background:#f8fafc;border-color:#cbd5e1}.act button.primary,.btn.primary{background:#4f46e5;border-color:#4f46e5;color:#fff}
.act button.primary:hover,.btn.primary:hover{background:#4338ca}
#toasts{position:fixed;top:calc(var(--hh) + 8px);right:12px;z-index:10;display:flex;flex-direction:column;gap:6px;width:300px}
.toast{position:relative;background:#fff;border:1px solid #e5e7eb;border-left:3px solid #3b82f6;border-radius:8px;padding:6px 26px 6px 10px;font-size:12.5px;line-height:1.35;box-shadow:0 4px 14px #0f172a14;animation:in .2s}
.toast.ok,.toast.notice{border-left-color:#22c55e}.toast.warn{border-left-color:#f59e0b}.toast.err{border-left-color:#ef4444}.toast:is(.ok,.err){color:inherit}
.toast b{display:block;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.toast pre{margin:2px 0 0;padding:0;border:0;background:none;font:inherit;font-size:11.5px;color:#64748b;white-space:pre-wrap;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;cursor:pointer}
.toast.open pre{display:block;max-height:160px;overflow:auto}
.toast .x{position:absolute;top:3px;right:4px;border:0;background:none;font-size:14px;line-height:1;padding:2px 4px;color:#94a3b8;cursor:pointer}.toast .x:hover{color:inherit}
.toast.fade{opacity:0;transition:opacity .6s}
@keyframes in{from{opacity:0;transform:translateY(-6px)}}
.term{height:calc(100vh - var(--hh));display:flex;flex-direction:column;background:var(--tbg,#11151c)}.term>.tx{flex:1;min-height:0;overflow:hidden}
#helpdlg{border:1px solid #e5e7eb;border-radius:14px;padding:18px 22px;width:400px;box-shadow:0 20px 50px #0f172a40}
dialog::backdrop{background:#0f172a59;backdrop-filter:blur(3px)}
#helpdlg{width:520px}#helpdlg td{padding:3px 8px;border-bottom:1px solid #f1f5f9}#helpdlg h3{margin:0 0 10px}
.cf{display:flex;flex-direction:column;gap:8px;padding:6px 8px;font-size:13px;max-width:260px}.cf div{display:flex;gap:6px;justify-content:flex-end}
#tabmenu .cf .btn{border:1px solid #e2e8f0;background:#fff;padding:4px 12px;text-align:center}#tabmenu .cf .btn:hover{background:#f8fafc}
#tabmenu.askbox{min-width:280px;max-width:380px;padding:12px 14px;gap:8px}#tabmenu.askbox .askt{font-weight:600;font-size:13px}#tabmenu.askbox p{margin:0}
#tabmenu.askbox .askin{font:inherit;font-size:13px;padding:6px 9px;border:1px solid #e2e8f0;border-radius:8px;background:inherit;color:inherit}
#tabmenu.askbox .askb{display:flex;justify-content:flex-end;gap:6px;margin-top:2px}#tabmenu.askbox .askb .btn{padding:4px 12px;text-align:center;border:1px solid #e2e8f0;background:#fff}
#tabmenu.askbox .btn.danger{background:#dc2626;border-color:#dc2626;color:#fff}#tabmenu.askbox .btn.danger:hover{background:#b91c1c}
#tabmenu.askbox .btn.primary{background:#4f46e5;border-color:#4f46e5;color:#fff}#tabmenu.askbox .btn.primary:hover{background:#6366f1}
#tabs .tab.drop-on{box-shadow:inset 0 0 0 2px #6366f1;background:#6366f11f}
#tabmenu .cf .btn.danger{background:#dc2626;border-color:#dc2626;color:#fff}#tabmenu .cf .btn.danger:hover{background:#b91c1c}
.dlgb{display:flex;justify-content:flex-end;gap:8px;margin-top:10px}
.ib{border:0;background:none;cursor:pointer;font-size:14px;padding:2px 6px;border-radius:4px;color:#475569}.ib:hover{background:#e2e8f0}
a{text-decoration:none}a:hover{text-decoration:underline}
.i{display:inline-block;width:14px;height:14px;flex:none;vertical-align:-2px;background:currentColor;-webkit-mask:var(--i) center/contain no-repeat;mask:var(--i) center/contain no-repeat}
.act button,.btn{display:inline-flex;align-items:center;gap:5px}.badge .i{width:12px;height:12px;margin-right:3px}
.ib{display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;padding:0;border-radius:6px;color:#64748b}.ib .i{width:15px;height:15px}
section::-webkit-resizer{background:transparent}
.kbd{margin-left:auto;flex:none;font:10.5px/1 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;color:#64748b;border:1px solid #334155;border-radius:4px;padding:2px 4px}.kbd:empty{display:none}
.tab .x{display:none;opacity:.6}.tab:not(.pinned):is(:hover,.active) .x{display:flex}.tab:not(.pinned):is(:hover,.active) .x~.kbd,.tab:not(.pinned):is(:hover,.active) .kbd:has(+.x){display:none}.tab .x .i{width:13px;height:13px}
:root{color-scheme:light dark}
#tip{position:fixed;inset:auto;margin:0;max-width:320px;padding:4px 8px;font:12px/1.35 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;color:#1f2328;background:#f6f8fa;border:1px solid #d0d7de;border-radius:5px;box-shadow:0 3px 10px #0f172a22;white-space:pre-line;pointer-events:none;overflow:visible}
@media (prefers-color-scheme:dark){
#tip{background:#2b2f36;color:#e6e6e6;border-color:#454b54;box-shadow:0 3px 10px #0008}
body{background:#111114;color:#e2e8f0}*{scrollbar-color:#334155 transparent}
a{color:#7aa7ff}a:hover{color:#a5c4ff}
section,#tabmenu,.toast,#helpdlg,dialog{background:#1a1a1d;border-color:#2f2f32;color:#e2e8f0}
section{box-shadow:none}.toast{box-shadow:0 4px 14px #0006}.toast pre{color:#94a3b8;background:none}
.meta,th{color:#94a3b8}
td,th,#helpdlg td,#tabmenu hr{border-color:#29292c}
tbody tr:hover,.act button:hover,.btn:hover,#tabmenu button:hover,#tabmenu .cf .btn:hover{background:#252528}
.err{color:#f87171}.ok{color:#4ade80}
.act button,.btn,.act input,#tabmenu .cf .btn{background:#202023;border-color:#38383b;color:#e2e8f0}
.act button.primary,.btn.primary{background:#4f46e5;border-color:#4f46e5;color:#fff}
.badge{background:#29292c;color:#cbd5e1}
.badge.ok{background:#12351f;color:#86efac}.badge.warn{background:#3d2c0c;color:#fcd34d}.badge.bad{background:#3f1820;color:#fca5a5}
.badge.dim{color:#94a3b8}
.ib{color:#94a3b8}.ib:hover{background:#2f2f32}
pre{background:#161619;border-color:#29292c}
#tabmenu label{color:#cbd5e1}
section{--pbg:#1a1a1d}.panel .sh h2{color:#cbd5e1}
ul.kv li{border-color:#29292c}ul.kv li.click:hover,.adi:hover{background:#252528}.dot.off{background:#475569}
.fixcmd{background:#161619;border-color:#3d2c0c;color:#fcd34d}.bdlg{border-color:#2f2f32}
.bdlg input:not([type=checkbox]),.bdlg select{background:#202023;border-color:#38383b}
details.grp>summary{color:#94a3b8}
}"""

# Small icons as CSS masks (Lucide-style 24px strokes); they take the text color. Use <i class="i i-NAME"></i>.
GLYPHS = {
    "spark": "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
    "down": "M12 4v15M18 13l-6 6-6-6",
    "check": "M20 6L9 17l-5-5",
    "undo": "M3 7v6h6M21 17a9 9 0 0 0-15-6.7L3 13",
    "edit": "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
    "lock": "M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4",
    "refresh": "M21 12a9 9 0 1 1-2.6-6.4L21 8M21 3v5h-5",
    "msg": "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
    "chev": "M9 18l6-6-6-6",
    "down2": "M6 9l6 6 6-6",
    "expand": "M7 15l5 5 5-5M7 9l5-5 5 5",
    "collapse": "M7 20l5-5 5 5M7 4l5 5 5-5",
    "code": "M16 18l6-6-6-6M8 6l-6 6 6 6",
    "grip": "M9 5h.01M9 12h.01M9 19h.01M15 5h.01M15 12h.01M15 19h.01",
    "more": "M5 12h.01M12 12h.01M19 12h.01",
    "x": "M18 6L6 18M6 6l12 12",
    "plus": "M12 5v14M5 12h14",
}
# Header and page icons (inline SVG paths).
ICONS = {
    "spark": "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
    "term": "M4 17l6-6-6-6M12 19h8",
    "panel": "M3 4h18v16H3zM9 4v16",
    "refresh": "M21 12a9 9 0 1 1-2.6-6.4L21 8M21 3v5h-5",
    "activity": "M22 12h-4l-3 9L9 3l-3 9H2",
    "sliders": "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
    "layout": "M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z",
    "power": "M18.4 6.6a9 9 0 1 1-12.8 0M12 2v10",
    "code": "M16 18l6-6-6-6M8 6l-6 6 6 6",
    "help": "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01",
}


def glyph_css(glyphs: dict) -> str:
    """CSS mask classes .i-<name> for the glyphs."""
    return "".join(
        ".i-%s{--i:url(\"data:image/svg+xml,%s\")}" % (k, urllib.parse.quote(
            "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' "
            f"stroke-width='{3 if k in ('grip', 'more') else 2}' stroke-linecap='round' stroke-linejoin='round'><path d='{d}'/></svg>"))
        for k, d in glyphs.items()
    )


JS = r"""
const $ = s => document.querySelector(s);
let active = 'dash', want = null;
// Extension hooks: the extensions' JS (added after this) pushes into these.
const hooks = {
  tabsets: {},    // name -> {id: tab}; a tab has .el (its pane), .tab (its button) and may have .close(anchor, tab)
  show: [],       // fn(id) after a tab is shown
  resize: [],     // fn() after the tab bar or the tab height changed
  handlers: [],   // async fn(result) after core handled an action result (toast, reload, tab)
  refresh: [],    // fn() on the Refresh button
  busy: [],       // fn() -> true while the page holds unsaved edits: no automatic reload then
  health: [],     // fn() -> [{lvl, text, tab, urgent}], or null while loading: the health light
  healthHome: '', // tab the health light opens when nothing is urgent
  tabmenu: [],    // fn(id) -> [[action, label, run]]: extra items in a tab's right-click menu
  termAdd: [],    // fn(term, msg) when a terminal tab is created (terminals extension)
  agentChange: [],  // fn(AGENT) after the active agent changed (terminals extension)
  theme: [],      // fn() after the page theme changed (System / White / Dark in Settings)
  settings: [],   // {title, about, render(el)}: sections of the Settings tab; a change applies at once
  newtab: [],     // fn() -> [{label, sub, icon, color, run}]: choices of the New tab button below the tabs
  viz: {},       // name -> {label, render(body, data, panel), options}: how panels draw data (BOARD_JS)
};
const TAB_ICONS = {};
// Page theme, kept in localStorage 'pageTheme': system (follows the OS), white (light) or dark; the header and tab bar follow it. The dark CSS sits in @media (prefers-color-scheme:dark) blocks; a fixed theme switches them on or off.
const darkOS = matchMedia('(prefers-color-scheme: dark)');
const pageTheme = () => localStorage.getItem('pageTheme') || 'system';
const pageDark = () => pageTheme() === 'dark' || (pageTheme() === 'system' && darkOS.matches);
const DARK_RULES = [...document.styleSheets].flatMap(sh => { try { return [...sh.cssRules]; } catch { return []; } })
  .filter(r => r.media && r.media.mediaText.includes('prefers-color-scheme: dark')).map(r => [r, r.media.mediaText]);
function applyTheme() {
  const t = pageTheme();
  for (const [r, text] of DARK_RULES) r.media.mediaText = t === 'white' ? 'not all' : t === 'dark' ? 'all' : text;
  document.body.classList.toggle('white', !pageDark());  // light header and tab bar whenever the page is light
  document.documentElement.style.colorScheme = t === 'white' ? 'light' : t === 'dark' ? 'dark' : 'light dark';
  for (const f of hooks.theme) f();
}
darkOS.addEventListener('change', applyTheme);
applyTheme();  // tab kind -> svg path, filled by extensions
function allTabs() { return Object.assign({}, ...Object.values(hooks.tabsets)); }
function refit() { for (const f of hooks.resize) f(); }

function post(path, body) {
  return fetch(path, {method: 'POST', headers: {'X-Token': TOKEN, 'Content-Type': 'application/json'},
                      body: JSON.stringify(body || {})})
    .then(r => r.ok ? r.json() : r.text().then(t => ({toast: {kind: 'err', title: 'HTTP ' + r.status, body: t}})))
    .catch(e => ({toast: {kind: 'err', title: 'dashboard not reachable', body: String(e)}}));
}
function esc(s) { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; }
function toast(t) {
  const el = document.createElement('div');
  el.className = 'toast ' + t.kind;
  el.innerHTML = '<button class=x>×</button><b title="' + esc(t.title) + '">' + esc(t.title) + '</b>' + (t.body ? '<pre>' + esc(t.body) + '</pre>' : '');
  el.querySelector('.x').onclick = () => el.remove();
  el.querySelector('pre')?.addEventListener('click', e => { if (!el.dataset.tab) { e.stopPropagation(); el.classList.toggle('open'); } });  // 2 lines, click for all
  $('#toasts').prepend(el);
  [...$('#toasts').children].slice(4).forEach(x => x.remove());  // at most 4, newest on top
  if (t.kind === 'info' || t.kind === 'ok') setTimeout(() => el.remove(), 6000);
  return el;
}
async function handle(res) {
  if (res.toast) toast(res.toast);
  const tab = res.term ?? res.editor;
  if (tab != null) { want = tab; if (allTabs()[tab]) show(tab); }
  if (res.reload) loadPanel();
  for (const f of hooks.handlers) await f(res);
}
function refreshAll() { loadPanel(true); for (const f of hooks.refresh) f(); }
// Endless animations (spinners) all count from the page's start, so every tab moves in step,
// also when one starts later or a tab is moved (moving an element restarts its animations).
document.addEventListener('animationstart', e => {
  for (const a of e.target.getAnimations({subtree: true})) if (a.effect.getTiming().iterations === Infinity) a.startTime = 0;
});
document.addEventListener('toggle', e => {  // toggle does not bubble, so capture
  const d = e.target;
  if (!d.matches || !d.matches('details.grp')) return;
  const shut = JSON.parse(localStorage.getItem('grpFolded') || '[]').filter(g => g !== d.dataset.g);
  localStorage.setItem('grpFolded', JSON.stringify(d.open ? shut : [...shut, d.dataset.g]));
}, true);
document.addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, b = f.querySelector('button'), label = b.innerHTML;  // innerHTML: keep the icon
  b.disabled = true; b.textContent = '…';
  const res = await post(f.getAttribute('action'), Object.fromEntries(new FormData(f)));
  b.disabled = false; b.innerHTML = label;
  f.querySelectorAll('input[name=extra]').forEach(i => i.value = '');
  handle(res);
});
const ago = s => s < 90 ? Math.round(s) + ' s' : s < 5400 ? Math.round(s / 60) + ' min' : s < 172800 ? Math.round(s / 3600) + ' h' : Math.round(s / 86400) + ' days';
const when = iso => { const s = (new Date(iso) - Date.now()) / 1000; return s > 0 ? 'in ' + ago(s) : ago(-s) + ' ago'; };
function updateHealth() {  // the light next to the tabs: what needs a look, from every extension
  const parts = hooks.health.map(f => f()), items = parts.filter(Boolean).flat(), h = $('#health');
  h.className = 'health ' + (items.some(i => i.lvl === 'bad') ? 'bad' : items.length ? 'warn' : parts.includes(null) ? '' : 'ok');
  h.querySelector('.hcount').textContent = items.length || '';
  h.title = items.map(i => i.text).join('\n') || 'all good';
  if (typeof markGroups === 'function') markGroups();
}
function goHealth() {  // a tab that needs you first, else the extension's home tab (Dashboard)
  const it = hooks.health.map(f => f()).filter(Boolean).flat().find(i => i.urgent);
  show(it ? it.tab : hooks.healthHome || 'dash');
}

// ---- tabs ----
function show(id) {
  active = String(id);
  sessionStorage.setItem('active', active);  // restored after a reload
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.id === active));
  document.querySelectorAll('body>main').forEach(m => m.hidden = m.id !== active);
  for (const [i, o] of Object.entries(allTabs())) o.el.hidden = i !== active;
  $('#toasts').querySelector(`[data-tab="${active}"]`)?.remove();
  for (const f of hooks.show) f(active);
}
$('#tabs').addEventListener('click', e => {
  const tab = e.target.closest('.tab');
  if (!tab) return;
  const x = e.target.closest('.x');  // the × holds an icon, so the click target may be inside it
  if (x) {
    e.stopPropagation();  // else the document click handler closes the popover at once
    closeTab(tab, x);
  } else show(tab.dataset.id);
});
function closeTab(tab, anchor) {  // running tabs ask first (each tab's close())
  const o = allTabs()[tab.dataset.id];
  if (o && o.close) o.close(anchor, tab);
}
function confirmClose(x, tab, yes) {  // small popover next to the ×, instead of the browser's confirm()
  const m = $('#tabmenu'), r = x.getBoundingClientRect();
  m.className = '';
  m.innerHTML = '<div class=cf><span>Stop <b>' + esc(tab.querySelector('.tl').textContent) + '</b>?</span>'
    + '<div><button class=btn data-a=no>Cancel</button><button class="btn danger" data-a=yes>Stop</button></div></div>';
  m.style.left = r.right + 10 + 'px'; m.style.top = Math.min(r.top - 8, innerHeight - 90) + 'px'; m.hidden = false;
  m.querySelector('[data-a=yes]').focus();
  m.onkeydown = ev => { if (ev.key === 'Escape') m.hidden = true; };
  m.onclick = ev => {
    const a = ev.target.dataset.a; if (!a) return;
    m.hidden = true;
    if (a === 'yes') yes();
  };
}
const es = new EventSource('/events?token=' + TOKEN);
es.addEventListener('hello', e => {  // after a server restart: reload the page if the code changed
  if (JSON.parse(e.data).build === BUILD) return;
  if (hooks.busy.some(f => f())) toast({kind: 'warn', title: 'Dashboard was updated', body: 'Save your edit, then reload the page.'});
  else location.reload();
});
es.addEventListener('notice', e => toast(JSON.parse(e.data)));

// ---- tab order, pins, groups, left bar; kept in localStorage 'tabs' ----
// Pinned tabs come first, then ungrouped, then each group under its label. Drag a tab onto a tab or a label to move it.
const TS = Object.assign({order: [], pin: [], grp: {}, gorder: [], fold: {}, gcol: {}}, JSON.parse(localStorage.getItem('tabs') || '{}'));
function applyTW() {  // the bar's width, or icons only when folded (TS.mini)
  document.body.classList.toggle('tabsmini', !!TS.mini);
  document.body.style.setProperty('--tw', (TS.mini ? 52 : TS.w || 220) + 'px');
}
applyTW();
function foldTabs() { TS.mini = !TS.mini; applyTW(); saveTabs(); refit(); }
document.documentElement.style.setProperty('--tabh', (TS.tabh || 38) + 'px');
$('#vgrip').addEventListener('mousedown', e => {  // drag to resize the left tab bar
  e.preventDefault();
  const move = ev => { TS.mini = ev.clientX < 90; if (!TS.mini) TS.w = Math.min(600, Math.max(120, ev.clientX)); applyTW(); };  // narrower than 90 px folds it
  const up = () => {
    removeEventListener('mousemove', move); removeEventListener('mouseup', up); saveTabs();
    refit();
  };
  addEventListener('mousemove', move); addEventListener('mouseup', up);
});
// New tab: below the last tab; a menu of what the extensions can open (agent session, shell, VS Code).
const NEWTAB = document.createElement('button');
NEWTAB.className = 'newtab'; NEWTAB.title = 'open a new tab'; NEWTAB.innerHTML = '<i class="i i-plus"></i>New tab';
NEWTAB.onclick = e => {
  e.stopPropagation();  // else the document click closes the menu at once
  const r = NEWTAB.getBoundingClientRect(), items = hooks.newtab.flatMap(f => f());
  menuAt(8, r.bottom + 4, '<div class=menu-h>New tab</div>' + items.map((t, i) =>
    `<button class=ntitem data-a=${i}><svg viewBox="0 0 24 24" style="color:${t.color || 'currentColor'}"><path d="${t.icon}"/></svg>`
    + `<span class=tt><b>${esc(t.label)}</b><span class=meta>${esc(t.sub || '')}</span></span></button>`).join(''), a => items[a].run(), 'ntmenu');
};
// Page text: size (--fs, every px font size in the CSS is scaled by it) and font, kept in localStorage 'pageText'.
const PT = Object.assign({size: 108, font: ''}, JSON.parse(localStorage.getItem('pageText') || '{}'));
const UI_FONTS = ['Inter', 'SF Pro Text', 'Helvetica Neue', 'Avenir Next', 'IBM Plex Sans', 'Roboto', 'Source Sans 3', 'Noto Sans',
  'Open Sans', 'Lato', 'Ubuntu', 'Cantarell', 'Segoe UI', 'Fira Sans', 'Atkinson Hyperlegible', 'Georgia', 'JetBrainsMono NF'];
function applyText() {
  const r = document.documentElement.style;
  r.setProperty('--fs', PT.size / 100);
  if (PT.font) r.setProperty('--uifont', `"${PT.font}", system-ui, sans-serif`); else r.removeProperty('--uifont');
  refit();
}
applyText();
function fontThere(f) {  // installed = draws differently from both fallbacks
  const c = fontThere.c ??= document.createElement('canvas').getContext('2d'), t = 'mmmmmmmmmmlli10OQW@';
  const w = font => { c.font = '32px ' + font; return c.measureText(t).width; };
  return ['serif', 'sans-serif'].some(b => w(`"${f}", ${b}`) !== w(b)) || f === 'JetBrainsMono NF';
}
hooks.settings.push({title: 'Page', about: 'Theme and text of the dashboard (terminals have their own below).', render: el => {
  el.innerHTML = '<label><span>Theme</span><select data-k=theme><option value=system>System (follows the OS)</option><option value=white>Light</option><option value=dark>Dark</option></select></label>'
    + '<label><span>Text size<small class=meta data-v></small></span><input type=range min=90 max=130 step=2 data-k=size></label>'
    + '<label><span>Font<small class=meta>fonts installed on this computer</small></span><select data-k=font><option value="">System</option>'
    + UI_FONTS.filter(fontThere).map(f => `<option style="font-family:'${f}'">${esc(f)}</option>`).join('') + '</select></label>';
  const q = k => el.querySelector(`[data-k=${k}]`), v = () => el.querySelector('[data-v]').textContent = ' ' + PT.size + '%';
  q('theme').value = pageTheme(); q('size').value = PT.size; q('font').value = PT.font; v();
  el.oninput = e => {
    const k = e.target.dataset.k;
    if (k === 'theme') { localStorage.setItem('pageTheme', e.target.value); applyTheme(); return; }
    PT[k] = k === 'size' ? +e.target.value : e.target.value; v();
    localStorage.setItem('pageText', JSON.stringify(PT)); applyText();
  };
}});
hooks.settings.push({title: 'Tab bar', about: 'The list of tabs on the left.', render: el => {
  el.innerHTML = '<label><span>Fold to icons<small class=meta>or drag its edge narrow</small></span><input type=checkbox data-k=mini></label>'
    + '<label><span>Tab height</span><input type=range min=28 max=64 data-k=tabh></label>';
  el.querySelector('[data-k=mini]').checked = !!TS.mini; el.querySelector('[data-k=tabh]').value = TS.tabh || 38;
  el.oninput = e => {
    if (e.target.dataset.k === 'mini') { if (!!TS.mini !== e.target.checked) foldTabs(); return; }
    TS.tabh = +e.target.value; document.documentElement.style.setProperty('--tabh', TS.tabh + 'px'); saveTabs(); refit();
  };
}});
hooks.settings.push({title: 'Dashboard server', about: 'It restarts by itself when its code or a config file changes. Tabs keep running in tmux.', render: el => {
  el.innerHTML = '<label><span>Restart on the current code</span><button class=btn>Restart now</button></label>';
  el.querySelector('button').onclick = () => post('/reload').then(handle);
}});
function saveTabs() { localStorage.setItem('tabs', JSON.stringify(TS)); renderTabs(); }
// Sections: pinned tabs first, then one section per tab type (Agents, Shells, Code; with icons), then your groups
// (TS.grp: tab -> name, TS.gorder; each its own color, TS.gcol). A section label folds it (TS.fold: 't:<type>' / 'm:<group>').
const TYPES = {agent: 'Agents', shell: 'Shells', code: 'Code'};
const TYPE_ICONS = {agent: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z', shell: 'M4 17l6-6-6-6M12 19h8', code: 'M16 18l6-6-6-6M8 6l-6 6 6 6'};
const GROUP_COLORS = ['#3b82f6', '#ef4444', '#f59e0b', '#22c55e', '#ec4899', '#a855f7', '#06b6d4', '#84cc16'];  // hues far apart
const tabType = t => t.dataset.type || t.dataset.kind || 'other';
const CHEV = '<svg class=gchev viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>';
function groupColor(g) {  // a random color no other group has (any color once all are taken)
  if (!TS.gcol[g]) {
    const used = Object.values(TS.gcol), free = GROUP_COLORS.filter(c => !used.includes(c));
    const from = free.length ? free : GROUP_COLORS;
    TS.gcol[g] = from[Math.floor(Math.random() * from.length)];
  }
  return TS.gcol[g];
}
function grpLabel(key, name, n) {
  const l = document.createElement('div'), mine = key.startsWith('m:');
  l.className = 'grp ' + (mine ? 'mine' : 'native') + (TS.fold[key] ? ' folded' : ''); l.dataset.g = key;
  l.draggable = mine;  // your groups move by drag; type sections stay in their order
  if (mine) l.style.setProperty('--gc', groupColor(name));
  const ic = !mine && `<svg class=gico viewBox="0 0 24 24"><path d="${TYPE_ICONS[key.slice(2)] || TAB_ICONS[key.slice(2)] || TYPE_ICONS.agent}"/></svg>`;
  l.innerHTML = `${CHEV}${ic || '<span class=gsw></span>'}<span class=gn>${esc(name)}</span><span class=gdot></span><span class=gc>${n}</span>`;
  l.title = (TS.fold[key] ? 'unfold' : 'fold') + (l.draggable ? '; drag to move the group, right-click to rename or ungroup' : '');
  return l;
}
function renderTabs() {
  const all = allTabs(), ids = Object.keys(all);
  const order = TS.order.filter(i => ids.includes(i)).concat(ids.filter(i => !TS.order.includes(i)));
  const rest = order.filter(i => !TS.pin.includes(i)), els = [...$('#tabs').querySelectorAll('.tab.fixed')];
  for (const i of order.filter(i => TS.pin.includes(i))) { all[i].tab.dataset.grp = ''; all[i].tab.classList.remove('fold'); all[i].tab.style.removeProperty('--gc'); els.push(all[i].tab); }
  const named = [...new Set(rest.map(i => TS.grp[i]).filter(Boolean))];
  TS.gorder = [...(TS.gorder || []).filter(g => named.includes(g)), ...named.filter(g => !(TS.gorder || []).includes(g))];
  const types = [...new Set(rest.filter(i => !TS.grp[i]).map(i => tabType(all[i].tab)))]
    .sort((a, b) => (Object.keys(TYPES).indexOf(a) + 1 || 99) - (Object.keys(TYPES).indexOf(b) + 1 || 99));
  for (const g of Object.keys(TS.gcol)) if (!named.includes(g)) delete TS.gcol[g];
  const sections = [...types.map(t => ['t:' + t, TYPES[t] || t[0].toUpperCase() + t.slice(1), rest.filter(i => !TS.grp[i] && tabType(all[i].tab) === t)]),
                    ...TS.gorder.map(g => ['m:' + g, g, rest.filter(i => TS.grp[i] === g)])];
  for (const [key, name, tids] of sections) {
    const vis = tids.filter(i => !all[i].tab.classList.contains('hide'));
    if (!vis.length) continue;
    els.push(grpLabel(key, name, vis.length));
    for (const i of tids) {
      const t = all[i].tab; t.dataset.grp = key; t.classList.toggle('fold', !!TS.fold[key]);
      if (key.startsWith('m:')) t.style.setProperty('--gc', TS.gcol[name]); else t.style.removeProperty('--gc');
      els.push(t);
    }
  }
  for (const i of ids) all[i].tab.classList.toggle('pinned', TS.pin.includes(i));
  $('#tabs').replaceChildren(...els);
  if (hooks.newtab.length) $('#tabs').append(NEWTAB);
  tabKeys(); markGroups();
}
function markGroups() {  // a folded section still shows that one of its tabs works or needs you
  for (const l of $('#tabs').querySelectorAll('.grp')) {
    const ts = [...$('#tabs').querySelectorAll(`.tab[data-grp="${CSS.escape(l.dataset.g)}"]`)];
    l.classList.toggle('bell', ts.some(t => t.classList.contains('bell')));
    l.classList.toggle('busy', !l.classList.contains('bell') && ts.some(t => t.classList.contains('busy')));
  }
}
function renameGroup(old, name) {
  for (const [i, g] of Object.entries(TS.grp)) if (g === old) { if (name) TS.grp[i] = name; else delete TS.grp[i]; }
  TS.gorder = TS.gorder.map(g => g === old ? name : g).filter(Boolean);
  if (name && TS.fold['m:' + old]) TS.fold['m:' + name] = true;
  if (name && TS.gcol[old]) TS.gcol[name] = TS.gcol[old];
  delete TS.gcol[old];
  delete TS.fold['m:' + old]; saveTabs();
}
function newGroupName() {  // Group 1, Group 2, ... (renamed right after)
  let n = 1; while (Object.values(TS.grp).includes('Group ' + n)) n++;
  return 'Group ' + n;
}
function nameGroup(name, title) {  // ask for a group's name next to its label
  const r = $(`#tabs .grp[data-g="${CSS.escape('m:' + name)}"]`)?.getBoundingClientRect();
  ask({title, text: true, value: name, ok: 'Save', at: r ? {x: r.left, y: r.bottom + 4} : PTR})
    .then(n => { if (n && n.trim() && n.trim() !== name) renameGroup(name, n.trim()); });
}
$('#tabs').addEventListener('click', e => {  // a section label folds or unfolds it
  const l = e.target.closest('.grp'); if (!l) return;
  TS.fold[l.dataset.g] = !TS.fold[l.dataset.g]; if (!TS.fold[l.dataset.g]) delete TS.fold[l.dataset.g];
  saveTabs();
});
// Each of the first 9 tabs shows its hotkey (see 'tab hotkeys' below), in the page's OS style.
const IS_MAC = /mac|iphone|ipad/i.test(navigator.userAgentData?.platform || navigator.platform || navigator.userAgent);
// Not Alt alone off a Mac: Alt + 1..9 switches Firefox tabs on Linux. Ctrl + Alt is free in Firefox, Chrome and common desktops.
const TAB_MOD = IS_MAC ? ['⌥', 'Option'] : ['Ctrl+Alt+', 'Ctrl + Alt'];
function tabKeys() {  // fixed tabs (Dashboard, Settings) have no number
  $('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)').forEach((t, i) => {
    let k = t.querySelector('.kbd');
    if (!k) { k = document.createElement('kbd'); k.className = 'kbd'; t.insertBefore(k, t.querySelector('.x')); }
    k.textContent = i < 9 ? TAB_MOD[0] + (i + 1) : '';
    k.title = i < 9 ? `${TAB_MOD[1]} + ${i + 1} opens this tab` : '';
  });
}
// Drag a tab: a line shows where it lands (before/after the tab under the mouse, or into a group label).
let dragId = null, dropAt = null;
function dropMark(d) {
  $('#tabs').querySelectorAll('.drop-before,.drop-after,.drop-in,.drop-on').forEach(x => x.classList.remove('drop-before', 'drop-after', 'drop-in', 'drop-on'));
  dropAt = d; if (d) d.el.classList.add(d.grp ? 'drop-before' : d.el.dataset.g !== undefined ? 'drop-in' : d.after === 'on' ? 'drop-on' : d.after ? 'drop-after' : 'drop-before');
}
let dragGrp = null;  // a group label being dragged: it lands before another group's label
$('#tabs').addEventListener('dragstart', e => {
  const g = e.target.closest?.('.grp[draggable=true]');
  if (g) { dragGrp = g.dataset.g; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', dragGrp); setTimeout(() => g.classList.add('dragging')); return; }
  const t = e.target.closest('.tab'); dragId = t?.dataset.id;
  if (t) { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', dragId); setTimeout(() => t.classList.add('dragging')); }
});
$('#tabs').addEventListener('dragend', () => { $('#tabs').querySelector('.dragging')?.classList.remove('dragging'); dragId = dragGrp = null; dropMark(null); });
$('#tabs').addEventListener('dragover', e => {
  if (dragGrp) {
    const l = e.target.closest('.grp');
    if (!l || !l.dataset.g.startsWith('m:') || l.dataset.g === dragGrp) return dropMark(null);
    e.preventDefault(); if (dropAt?.el !== l) dropMark({el: l, after: false, grp: true});
    return;
  }
  if (!dragId) return;
  let el = e.target.closest('.tab:not(.fixed),.grp'), after = false;
  if (!el) {  // empty space below the tabs: after the last one
    const all = [...$('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)')], last = all[all.length - 1];
    if (!last || e.clientY < last.getBoundingClientRect().bottom) return dropMark(null);
    el = last; after = true;
  } else if (el.dataset.g === undefined) {  // top quarter: before, bottom quarter: after, the middle: onto it (a group of the two)
    const r = el.getBoundingClientRect(), y = (e.clientY - r.top) / r.height;
    after = y > .75 ? true : y < .25 || TS.pin.includes(el.dataset.id) ? false : 'on';
  }
  if (el.dataset.id === dragId) return dropMark(null);
  e.preventDefault(); e.dataTransfer.dropEffect = 'move';
  if (dropAt?.el !== el || dropAt.after !== after) dropMark({el, after});
});
$('#tabs').addEventListener('dragleave', e => { if (!$('#tabs').contains(e.relatedTarget)) dropMark(null); });
$('#tabs').addEventListener('drop', e => {
  e.preventDefault();
  const d = dropAt, id = dragId, gk = dragGrp; dropMark(null); dragId = dragGrp = null;
  if (d && gk) {  // move a group before another one
    const o = TS.gorder.filter(g => 'm:' + g !== gk); o.splice(o.indexOf(d.el.dataset.g.slice(2)), 0, gk.slice(2));
    TS.gorder = o; return saveTabs();
  }
  if (!d || !id) return;
  const to = d.el, order = [...$('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)')].map(x => x.dataset.id).filter(i => i !== id);
  let tid, pin, g, k;  // the dropped tab takes the target's pin state and group, next to it
  // your group's label or tab: join that group; a type section: leave your group (the tab goes to its own type's section)
  if (to.dataset.g !== undefined) { g = to.dataset.g.startsWith('m:') ? to.dataset.g.slice(2) : ''; pin = false; tid = order.find(i => to.dataset.g === allTabs()[i]?.tab.dataset.grp); k = order.indexOf(tid); }
  else { tid = to.dataset.id; pin = TS.pin.includes(tid); g = TS.grp[tid]; k = order.indexOf(tid) + (d.after ? 1 : 0); }
  let fresh = '';  // onto a tab outside your groups: a new group of the two
  if (d.after === 'on' && !g) { g = fresh = newGroupName(); TS.grp[tid] = g; }
  order.splice(k < 0 ? order.length : k, 0, id);
  TS.order = order; TS.pin = TS.pin.filter(i => i !== id); if (pin) TS.pin.push(id);
  if (g) TS.grp[id] = g; else delete TS.grp[id];
  saveTabs();
  if (fresh) nameGroup(fresh, 'Name the new group');
});
$('#tabs').addEventListener('contextmenu', e => {
  const l = e.target.closest('.grp');
  if (l) {
    e.preventDefault();
    const g = l.dataset.g, mine = g.startsWith('m:'), others = [...$('#tabs').querySelectorAll('.grp')].filter(x => x !== l);
    menuAt(e.clientX, e.clientY, (mine ? '<button data-a=rename>Rename group…</button><button data-a=color>Another color</button><button data-a=ungroup>Ungroup</button><hr>' : '')
      + `<button data-a=fold>${TS.fold[g] ? 'Unfold' : 'Fold'}</button>` + (others.length ? '<button data-a=solo>Fold the others</button>' : '')
      + '<button data-a=all>Unfold all</button>', a => {
      if (a === 'rename') return nameGroup(g.slice(2), 'Rename group');
      if (a === 'ungroup') return renameGroup(g.slice(2), '');
      if (a === 'color') { const n = g.slice(2), old = TS.gcol[n]; do { delete TS.gcol[n]; groupColor(n); } while (TS.gcol[n] === old); }
      if (a === 'fold') TS.fold[g] = !TS.fold[g];
      if (a === 'solo') { for (const x of others) TS.fold[x.dataset.g] = true; delete TS.fold[g]; }
      if (a === 'all') TS.fold = {};
      saveTabs();
    });
    return;
  }
  const tab = e.target.closest('.tab'); if (!tab) return;
  e.preventDefault();
  const id = tab.dataset.id, pinned = TS.pin.includes(id), m = $('#tabmenu'), fixed = tab.classList.contains('fixed');
  m.className = '';
  const extra = fixed ? [] : hooks.tabmenu.flatMap(f => f(id));
  const groups = (TS.gorder || []).filter(g => g !== TS.grp[id]);
  m.innerHTML = (fixed ? '' : '<button data-a=pin>' + (pinned ? 'Unpin' : 'Pin') + '</button><button data-a=grp>Add to new group…</button>'
                + groups.map((g, i) => `<button data-a=to${i}>Move to ${esc(g)}</button>`).join('')
                + (TS.grp[id] ? '<button data-a=ungrp>Remove from group</button>' : '')
                + extra.map(([a, label]) => `<button data-a="${esc(a)}">${esc(label)}</button>`).join('') + '<button data-a=close>Close</button><hr>')
                + `<label>Tab height <input type=range min=28 max=64 value=${TS.tabh || 38}></label>`;
  m.style.left = e.clientX + 'px'; m.style.top = e.clientY + 'px'; m.hidden = false;
  m.querySelector('input').oninput = ev => {  // all tabs, fixed ones too; the header grows with them
    TS.tabh = +ev.target.value; document.documentElement.style.setProperty('--tabh', TS.tabh + 'px');
    localStorage.setItem('tabs', JSON.stringify(TS));
    refit();
  };
  m.onclick = ev => {
    const a = ev.target.dataset.a; if (!a) return;
    m.hidden = true;
    const x = extra.find(i => i[0] === a);
    if (x) return x[2]();
    if (a === 'pin') TS.pin = pinned ? TS.pin.filter(i => i !== id) : [...TS.pin, id];
    if (a === 'grp') { TS.grp[id] = newGroupName(); saveTabs(); return nameGroup(TS.grp[id], 'Name the new group'); }
    if (a.startsWith('to')) TS.grp[id] = groups[+a.slice(2)];
    if (a === 'close') return closeTab(tab, tab);
    if (a === 'ungrp') delete TS.grp[id];
    saveTabs();
  };
});
document.addEventListener('click', e => { if (!e.target.closest('#tabmenu')) $('#tabmenu').hidden = true; });

// ---- tab hotkeys: Option (Mac) or Ctrl + Alt (else) + 1..9 = tab N, + [ or ] = previous / next ----
// Capture phase, so the terminal never gets them. e.code, because Option+digit types a symbol on a Mac.
addEventListener('keydown', e => {
  if (!e.altKey || e.metaKey || e.ctrlKey === IS_MAC) return;  // Ctrl is needed off a Mac and must be off on a Mac
  const ids = [...$('#tabs').querySelectorAll('.tab')].map(x => x.dataset.id), i = ids.indexOf(active);
  let to;
  if (/^Digit[1-9]$/.test(e.code)) to = [...$('#tabs').querySelectorAll('.tab:not(.fixed):not(.hide):not(.fold)')][+e.code.slice(5) - 1]?.dataset.id;
  else if (e.code === 'BracketLeft') to = ids[(i - 1 + ids.length) % ids.length];
  else if (e.code === 'BracketRight') to = ids[(i + 1) % ids.length];
  else return;
  e.preventDefault(); e.stopPropagation();
  if (to) show(to);
}, true);
tabKeys();
function showHelp() {
  let d = $('#helpdlg');
  if (!d) {
    const rows = [
      ['Go to tab 1…9 (Dashboard and Settings have no number)', 'Option + 1…9', 'Ctrl + Alt + 1…9'],
      ['Previous / next tab', 'Option + [ / ]', 'Ctrl + Alt + [ / ]'],
      ...HELP,
      ['Tab menu: rename, pin, add to a group, tab height', 'right-click a tab', 'right-click a tab'],
      ['Fold a section; rename or ungroup your group', 'click its label; right-click it', 'click its label; right-click it'],
      ['Move a tab into a group / move a group', 'drag the tab onto it / drag its label', 'drag the tab onto it / drag its label'],
      ['Move a tab', 'drag it', 'drag it'],
      ['Move a panel', 'drag its title bar', 'drag its title bar'],
      ['Resize a panel', 'drag an edge or corner', 'drag an edge or corner'],
      ['Panel menu: edit, duplicate, view, remove', '⋯ on the panel', '⋯ on the panel'],
      ['Add panels; new, rename, reset or delete boards', 'Board button (top right)', 'Board button (top right)'],
    ];
    d = document.createElement('dialog'); d.id = 'helpdlg';
    d.innerHTML = '<h3>Keys</h3><table><tr><th></th><th>Mac</th><th>Linux</th></tr>'
      + rows.map(r => '<tr>' + r.map(c => '<td>' + esc(c) + '</td>').join('') + '</tr>').join('')
      + '</table><p class=meta>Cmd/Ctrl + 1…9 and Ctrl + Tab belong to the browser; a page cannot take them.</p>'
      + '<div class=dlgb><button class=btn onclick="this.closest(\'dialog\').close()">Close</button></div>';
    document.body.append(d);
  }
  d.showModal();
}
// Tooltips: [title] shows at once in a small box (the browser's own waits about a second). A popover, so it shows above dialogs.
// The title moves to data-tip on hover, else the browser's tooltip shows too; code that sets title again just moves it again.
const tip = document.createElement('div'); tip.id = 'tip'; tip.popover = 'manual'; document.body.append(tip);
let tipEl = null;
function hideTip() { tipEl = null; if (tip.matches(':popover-open')) tip.hidePopover(); }
document.addEventListener('mouseover', e => {
  const el = e.target.closest?.('[title],[data-tip]');
  if (el === tipEl) return;
  hideTip();
  if (!el) return;
  if (el.title) { el.dataset.tip = el.title; el.removeAttribute('title'); }
  if (!el.dataset.tip) return;
  tipEl = el; tip.textContent = el.dataset.tip; tip.showPopover();
  const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.max(4, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 4)) + 'px';
  tip.style.top = (r.bottom + 6 + h > innerHeight ? r.top - h - 6 : r.bottom + 6) + 'px';
});
document.addEventListener('mousedown', hideTip, true);
document.documentElement.addEventListener('mouseleave', hideTip);
addEventListener('scroll', hideTip, true);
"""

JS_END = r"""
initBoards();
{  // after a reload (the page reloads itself on a code change): show the tab that was open; tabs added later via want
  const a = sessionStorage.getItem('active');
  if (a && $(`.tab.fixed[data-id="${a}"]`)) show(a); else { show(BOARDS[0].id); if (a) want = a; }
}
updateHealth(); loadPanel();
"""

# Boards (dash/boards.py): each is a fixed tab with a grid of panels (gridstack). A panel draws one data source
# (core.Source) with a visualization from hooks.viz; position, size, title and options are saved in boards.json.
BOARD_JS = r"""
const lvlOf = (q, warn = 75, bad = 90) => q >= bad ? 'bad' : q >= warn ? 'warn' : 'ok';
// ---- visualizations: name -> {label, render(body, data, panel), options}. Data shapes (from core.Source.fn):
//   list   {items: [{lvl: ok|warn|bad|off, name, value, hint, cmd, title, post: [path, body]}], none}
//   table  {cols, rows} (or list items)
//   html   {html}                                     any    {act: header html, empty: text, error: text}
// options are extra panel options the editor shows for that visualization. VIZ_ALT: what else can draw a shape.
const VIZ = hooks.viz;
const rowsOf = d => (d.items || []).map(i => ({lvl: i.lvl || (i.pct != null ? lvlOf(i.pct) : 'off'), name: i.name, value: i.value ?? i.text ?? '', ...i}));
VIZ.list = {label: 'List', render(el, d) {
  const items = rowsOf(d);
  el.innerHTML = !items.length ? `<p class=meta>${esc(d.none || 'nothing')}</p>` : '<ul class=kv>' + items.map(i =>
    `<li${i.post ? ` class=click data-post="${esc(i.post[0])}" data-body="${esc(JSON.stringify(i.post[1] || {}))}"` : ''}><span class="dot ${i.lvl}"></span>`
    + `<span class=nm title="${esc(i.title || i.name)}">${esc(i.name)}${i.hint ? `<div class=meta>${esc(i.hint)}</div>` : ''}</span>`
    + (i.cmd ? `<code class=fixcmd>${esc(i.cmd)}</code><button class=btn data-copy="${esc(i.cmd)}" title="copy; run it in your terminal">Copy</button>`
             : `<span class=meta title="${esc(i.value)}">${esc(i.value)}</span>`) + '</li>').join('') + '</ul>';
}};
VIZ.table = {label: 'Table', render(el, d) {
  const cols = d.cols || ['', 'Name', 'Value'], rows = d.rows || rowsOf(d).map(i => [{dot: i.lvl}, i.name, i.cmd || i.value]);
  const cell = c => c && c.dot ? `<span class="dot ${c.dot}"></span>` : esc(c ?? '');
  el.innerHTML = `<table class=vt><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr>`
    + rows.map(r => `<tr>${r.map(c => `<td>${cell(c)}</td>`).join('')}</tr>`).join('') + '</table>';
}};
VIZ.html = {label: 'HTML', render(el, d) {
  el.innerHTML = d.html || '';
  const shut = JSON.parse(localStorage.getItem('grpFolded') || '[]');
  el.querySelectorAll('details.grp').forEach(x => x.open = !shut.includes(x.dataset.g));
}};
const VIZ_ALT = {list: ['list', 'table'], table: ['table']};
const LABELS = {};  // option key -> label in the panel editor (else the key)
const CHOICES = {};  // option key -> [[value, label]]: options shown as a select
document.addEventListener('click', e => {  // list rows that run an action
  const li = e.target.closest('.kv li[data-post]'); if (li) post(li.dataset.post, JSON.parse(li.dataset.body)).then(handle);
});
document.addEventListener('click', e => {  // fixes are shown, not run: SSO and logins need your own terminal and browser
  const b = e.target.closest('[data-copy]'); if (!b) return;
  const ok = () => { b.textContent = 'Copied'; setTimeout(() => b.textContent = 'Copy', 1500); };
  navigator.clipboard.writeText(b.dataset.copy).then(ok, () => {  // no clipboard API access: copy the selected command
    getSelection().selectAllChildren(b.previousElementSibling);
    if (document.execCommand('copy')) ok(); else b.textContent = 'Press Cmd+C';
  });
});

// ---- boards and panels ----
const GRIDS = {}, PANELS = {};  // board id -> GridStack; panel id -> {p: saved panel, b: its board, el, body, at, data}
let booting = true, saveTimer;
const srcTitle = p => p.title || SOURCES[p.src]?.title || p.src;
const newId = src => src.replace(/\W/g, '-') + '-' + Math.random().toString(36).slice(2, 6);
function saveBoards(now) {  // positions from the grids, then the whole file; debounced
  clearTimeout(saveTimer);
  const go = () => {
    for (const b of BOARDS) for (const n of GRIDS[b.id]?.save(false) || []) {
      const p = b.panels.find(x => x.id === n.id); if (p) Object.assign(p, {x: n.x, y: n.y, w: n.w, h: n.h});
    }
    return post('/boards/save', {boards: BOARDS}).then(r => { if (r.toast) toast(r.toast); });
  };
  if (now) return go();
  saveTimer = setTimeout(go, 400);
}
function initBoards() {
  for (const b of BOARDS) {
    const g = GRIDS[b.id] = GridStack.init({column: 12, cellHeight: 40, margin: 6, handle: '.sh', animate: true,
      resizable: {handles: 'e,se,s,sw,w'}}, document.querySelector(`#${b.id} .grid-stack`));
    for (const p of b.panels) mountPanel(b, p);
    g.on('change', () => { if (!booting) saveBoards(); });
  }
  booting = false;
}
function mountPanel(b, p) {
  const s = SOURCES[p.src], it = document.createElement('div');
  it.className = 'grid-stack-item'; it.setAttribute('gs-id', p.id);
  it.setAttribute('gs-w', p.w || s?.w || 3); it.setAttribute('gs-h', p.h || s?.h || 6);
  if (p.x != null) { it.setAttribute('gs-x', p.x); it.setAttribute('gs-y', p.y); } else it.setAttribute('gs-auto-position', 'true');
  it.innerHTML = '<section class="grid-stack-item-content panel"><div class=sh><h2></h2><span class=sact></span>'
    + '<button class="ib more" title="panel menu"><i class="i i-more"></i></button></div><div class=sb><p class=meta>loading…</p></div></section>';
  it.querySelector('h2').textContent = srcTitle(p);
  GRIDS[b.id].el.append(it); GRIDS[b.id].makeWidget(it);
  const P = PANELS[p.id] = {p, b, el: it, body: it.querySelector('.sb'), at: 0};
  if (s && !s.every) { P.data = {}; drawPanel(P); }  // the visualization loads its own data
  return P;
}
function drawPanel(P) {
  const d = P.data, s = SOURCES[P.p.src], name = P.p.viz || s?.viz, v = VIZ[name];
  P.body.className = 'sb v-' + name;
  if (d.act !== undefined || d.error || d.empty) P.el.querySelector('.sact').innerHTML = d.act || '';  // custom ones set their own
  if (d.error) P.body.innerHTML = `<p class=err>${esc(d.error)}</p>`;
  else if (d.empty) P.body.innerHTML = `<p class=meta>${esc(d.empty)}</p>`;
  else if (!v) P.body.innerHTML = `<p class=err>unknown visualization: ${esc(name)}</p>`;
  else v.render(P.body, d, P);
}
async function refreshPanel(P, fresh) {
  const s = SOURCES[P.p.src];
  if (!s) { P.at = Infinity; P.body.innerHTML = `<p class=err>No source ${esc(P.p.src)}: its extension is not enabled.</p>`; return; }
  if (!s.every || P.busy) return;
  const a = document.activeElement;
  if (!fresh && a && P.el.contains(a) && a.value) return;  // don't wipe text being typed
  P.busy = true; P.at = Date.now();
  try {
    const v = VIZ[P.p.viz || s.viz]?.options || {};  // the visualization's options too
    const q = new URLSearchParams({src: P.p.src, opts: JSON.stringify({...v, ...P.p.opts})}); if (fresh) q.set('fresh', 1);
    const raw = await (await fetch('/data?' + q)).text();
    if (raw === P.raw && P.data) { P.busy = false; return; }  // nothing new: keep what is drawn
    P.raw = raw; P.data = JSON.parse(raw);
  } catch (e) { P.data = {error: 'dashboard not reachable'}; P.raw = null; }
  P.busy = false;
  if (PANELS[P.p.id] === P) drawPanel(P);
}
async function loadPanel(fresh) {  // every panel on every board (Refresh button, actions that change data)
  const b = $('#refbtn'); b.classList.add('loading');
  await Promise.all(Object.values(PANELS).map(P => refreshPanel(P, fresh)));
  b.classList.remove('loading'); b.title = `Updated ${new Date().toLocaleTimeString()}. Click to refresh every panel, skipping caches.`;
}
const stale = P => { const s = SOURCES[P.p.src]; return s && s.every && Date.now() - P.at > 1000 * (P.p.every || s.every); };
setInterval(() => {  // panels of the board in view, each at its own interval
  if (!document.hidden) for (const P of Object.values(PANELS)) if (P.b.id === active && stale(P)) refreshPanel(P);
}, 1000);
hooks.show.push(id => {
  $('#boardbtn').hidden = !GRIDS[id];
  for (const P of Object.values(PANELS)) if (P.b.id === id && stale(P)) refreshPanel(P);
});
function removePanel(P) {
  GRIDS[P.b.id].removeWidget(P.el); delete PANELS[P.p.id];
  P.b.panels = P.b.panels.filter(x => x !== P.p); saveBoards();
}
function addPanel(b, src, extra = {}) {
  const s = SOURCES[src], p = {id: newId(src), src, w: s.w, h: s.h, opts: {}, ...extra};
  delete p.x; delete p.y;
  b.panels.push(p);
  const P = mountPanel(b, p); refreshPanel(P); saveBoards();
  P.el.scrollIntoView({block: 'nearest'});
}
function maxPanel(P, on) {
  document.querySelectorAll('.panel.max').forEach(x => x.classList.remove('max'));
  if (on) P.el.querySelector('.panel').classList.add('max');
}
addEventListener('keydown', e => { if (e.key === 'Escape' && $('.panel.max') && $('#tabmenu').hidden && !$('dialog[open]')) maxPanel(null, false); });
document.addEventListener('contextmenu', e => {  // right-click a panel's title bar: the same menu as ⋯
  const h = e.target.closest('.panel > .sh'); if (!h || e.target.closest('a,input,select,textarea')) return;
  e.preventDefault(); h.querySelector('.more').click();
});
document.addEventListener('click', e => {  // panel menu (⋯)
  const btn = e.target.closest('.panel .more'); if (!btn) return;
  const P = PANELS[btn.closest('.grid-stack-item').getAttribute('gs-id')], r = btn.getBoundingClientRect(), max = !!P.el.querySelector('.panel.max');
  setTimeout(() => menuAt(r.left - 150, r.bottom + 4, '<button data-a=edit>Edit…</button><button data-a=dup>Duplicate</button>'
    + `<button data-a=max>${max ? 'Restore size' : 'View'}</button><button data-a=refresh>Refresh</button><hr><button data-a=remove>Remove</button>`, a => {
    if (a === 'edit') editPanel(P);
    if (a === 'dup') addPanel(P.b, P.p.src, structuredClone(P.p));
    if (a === 'max') maxPanel(P, !max);
    if (a === 'refresh') refreshPanel(P, true);
    if (a === 'remove') ask({title: `Remove the panel "${srcTitle(P.p)}"?`, ok: 'Remove', danger: true}).then(y => y && removePanel(P));
  }));  // after this click reaches the document, which closes menus
});
function dlg(id) {
  let d = document.getElementById(id);
  if (!d) { d = document.createElement('dialog'); d.id = id; d.className = 'bdlg'; document.body.append(d); }
  return d;
}
function editPanel(P) {  // title, visualization, refresh interval, and the source's and visualization's options
  const s = SOURCES[P.p.src] || {options: {}, viz: P.p.viz}, name = P.p.viz || s.viz, alts = VIZ_ALT[s.viz] || [s.viz];
  const defs = {...s.options, ...VIZ[name]?.options}, opts = {...defs, ...P.p.opts};
  const input = (k, v) => CHOICES[k] ? `<select data-o="${k}">${(CHOICES[k].some(([x]) => x === v) ? CHOICES[k] : [...CHOICES[k], [v, v]])
      .map(([x, l]) => `<option value="${esc(x)}"${x === v ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`
    : typeof v === 'boolean' ? `<input type=checkbox data-o="${k}"${v ? ' checked' : ''}>`
    : typeof v === 'number' ? `<input type=number step=any data-o="${k}" value="${v}">`
    : `<input data-o="${k}"${Array.isArray(v) ? ' data-list=1' : ''} value="${esc(Array.isArray(v) ? v.join(', ') : v)}">`;
  const d = dlg('pedlg');
  d.innerHTML = `<h3>Panel</h3><p class=meta>${esc(s.title || P.p.src)}${s.about ? ' · ' + esc(s.about) : ''}</p>`
    + `<label>Title <input data-k=title value="${esc(P.p.title || '')}" placeholder="${esc(s.title || '')}"></label>`
    + (alts.length > 1 ? `<label>Visualization <select data-k=viz>${alts.map(v => `<option value=${v}${v === name ? ' selected' : ''}>${VIZ[v]?.label || v}</option>`).join('')}</select></label>` : '')
    + (s.every ? `<label>Refresh every (s) <input type=number min=1 data-k=every value="${P.p.every || s.every}"></label>` : '')
    + Object.entries(opts).filter(([k]) => k in defs).map(([k, v]) => `<label>${esc(LABELS[k] || k)} ${input(k, v)}</label>`).join('')
    + '<div class=dlgb><button class=btn data-a=cancel>Cancel</button><button class="btn primary" data-a=save>Save</button></div>';
  d.onclick = e => {
    const a = e.target.dataset.a; if (!a) return;
    if (a === 'save') {
      const t = d.querySelector('[data-k=title]').value.trim(), v = d.querySelector('[data-k=viz]'), ev = d.querySelector('[data-k=every]');
      if (t && t !== s.title) P.p.title = t; else delete P.p.title;
      if (v && v.value !== s.viz) P.p.viz = v.value; else delete P.p.viz;
      if (ev && +ev.value > 0 && +ev.value !== s.every) P.p.every = +ev.value; else delete P.p.every;
      P.p.opts = {};
      for (const el of d.querySelectorAll('[data-o]')) {
        const k = el.dataset.o, val = el.type === 'checkbox' ? el.checked : el.type === 'number' || typeof defs[k] === 'number' ? +el.value
          : el.dataset.list ? el.value.split(',').map(x => x.trim()).filter(Boolean) : el.value;
        if (JSON.stringify(val) !== JSON.stringify(defs[k])) P.p.opts[k] = val;
      }
      P.el.querySelector('h2').textContent = srcTitle(P.p);
      saveBoards(); if (P.data) drawPanel(P); refreshPanel(P, true);
    }
    d.close();
  };
  d.showModal();
}
function addDialog(b) {  // every source, grouped by extension
  const used = new Set(BOARDS.flatMap(x => x.panels.map(p => p.src))), groups = {};
  for (const [k, s] of Object.entries(SOURCES)) (groups[s.group] ||= []).push([k, s]);
  const d = dlg('adlg');
  d.innerHTML = `<h3>Add a panel to ${esc(b.title)}</h3><div class=adl>` + Object.entries(groups).map(([g, l]) => `<h4>${esc(g)}</h4>` + l.map(([k, s]) =>
    `<button class=adi data-src="${esc(k)}"${s.single && used.has(k) ? ' disabled' : ''}><b>${esc(s.title)}</b>`
    + `<span class=meta>${esc(s.about || VIZ[s.viz]?.label || s.viz)}${used.has(k) ? ' · on a board' : ''}</span></button>`).join('')).join('')
    + '</div><div class=dlgb><button class=btn data-a=close>Close</button></div>';
  d.onclick = e => {
    const x = e.target.closest('[data-src]');
    if (x && !x.disabled) { d.close(); addPanel(b, x.dataset.src); }
    if (e.target.dataset.a) d.close();
  };
  d.showModal();
}
function boardMenu(ev) {  // header Board button: panels and boards
  ev.stopPropagation();
  const b = BOARDS.find(x => x.id === active), r = ev.currentTarget.getBoundingClientRect();
  menuAt(r.right - 220, r.bottom + 6, `<div class=menu-h>${esc(b ? b.title : 'Boards')}</div>`
    + (b ? '<button data-a=add>Add panel…</button><hr><button data-a=rename>Rename board…</button><button data-a=reset>Reset board</button>'
      + '<button data-a=del>Delete board</button><hr>' : '') + '<button data-a=new>New board…</button>', async a => {
    const reload = async id => { await saveBoards(true); if (id) sessionStorage.setItem('active', id); location.reload(); };
    if (a === 'add') return addDialog(b);
    if (a === 'rename') {
      const t = await ask({title: 'Rename board', text: true, value: b.title, ok: 'Save'});
      if (t && t.trim()) { b.title = t.trim(); reload(b.id); }
    }
    if (a === 'reset' && await ask({title: `Reset "${b.title}"?`, body: 'Back to its default panels; your panels on it are removed.', ok: 'Reset', danger: true})) {
      b.panels = structuredClone(DEFAULT_BOARDS.find(x => x.id === b.id)?.panels || []); reload(b.id);
    }
    if (a === 'del') {
      if (BOARDS.length < 2) return toast({kind: 'err', title: 'The last board cannot be deleted'});
      if (await ask({title: `Delete the board "${b.title}"?`, body: 'Its panels go with it.', ok: 'Delete', danger: true})) { BOARDS.splice(BOARDS.indexOf(b), 1); reload(BOARDS[0].id); }
    }
    if (a === 'new') {
      const t = await ask({title: 'New board', text: true, placeholder: 'name', ok: 'Create'}); if (!t || !t.trim()) return;
      let id = 'b-' + (t.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'board');
      while (BOARDS.some(x => x.id === id)) id += '-2';
      BOARDS.push({id, title: t.trim(), icon: 'layout', panels: []}); reload(id);
    }
  });
}
// Workspace switcher (dash/hub.py): every workspace has its own server; behind the hub each is a page /<slug>/, on its
// own it is a port. The list is shared in ~/.config/dashboard.
async function wsMenu(e) {
  e.stopPropagation();  // else the document click handler closes the menu at once
  const r = e.currentTarget.getBoundingClientRect();
  const go = w => location.href = w ? (BASE ? `/${w.slug}/` : `http://${location.hostname}:${w.port}/`) : (BASE ? '/' : `http://${location.hostname}:${HUB}/`);
  const ws = await (await fetch('/workspaces')).json();
  const row = w => `<div class=wsrow><button class="wsgo${w.path === ROOT ? ' cur' : ''}" data-a=go data-id="${esc(w.path)}" title="${esc(w.path)} · port ${w.port}">`
    + `<span class="wdot${w.running ? ' on' : ''}"></span><span class=nm><b>${esc(w.name)}</b><span class=meta>${esc(w.short)}</span></span></button>`
    + (w.running ? `<button class=ix data-a=stop data-id="${esc(w.path)}" title="stop its server, tabs and editors">■</button>` : '')
    + `<button class=ix data-a=forget data-id="${esc(w.path)}" title="stop it and remove it from the list">×</button></div>`;
  menuAt(r.left, r.bottom + 4, '<div class=menu-h>Dashboards</div>' + (ws.map(row).join('') || '<div class="meta wsopen">none yet</div>')
    + '<hr><div class=wsopen><input placeholder="open a folder: ~/Git/project"><button class=btn data-a=open>Open</button></div>'
    + `<button data-a=hub>All dashboards</button>`, async (a, path) => {
    if (a === 'hub') return go(null);
    if (a === 'go' && path === ROOT) return;
    if (a === 'open') path = $('#tabmenu input').value.trim();
    if (!path) return;
    if (a === 'go' || a === 'open') {
      toast({kind: 'info', title: 'Opening ' + path + '…'});
      const res = await post('/workspaces/open', {path});
      return res.port ? go(res) : handle(res);
    }
    const res = await post('/workspaces/' + a, {path});
    if (path === ROOT) return go(null);  // this server is stopping
    handle(res);
  });
  const inp = $('#tabmenu input');
  inp.onkeydown = ev => { if (ev.key === 'Enter') $('#tabmenu [data-a=open]').click(); };
}
// Our own prompt/confirm: a small popover at the last mouse position (or at), never the browser's dialogs.
// ask({title, text: true, value}) resolves to the text (null on cancel); without text it resolves true / null.
let PTR = {x: innerWidth / 2, y: innerHeight / 3};
addEventListener('pointerdown', e => { PTR = {x: e.clientX, y: e.clientY}; }, true);
addEventListener('contextmenu', e => { PTR = {x: e.clientX, y: e.clientY}; }, true);
function ask({title, body = '', text = false, value = '', placeholder = '', ok = 'OK', danger = false, at = PTR}) {
  return new Promise(res => setTimeout(() => {  // after the click that asked, which closes menus
    const m = $('#tabmenu');
    m.className = 'askbox';
    m.innerHTML = `<div class=askt>${esc(title)}</div>` + (body ? `<p class=meta>${esc(body)}</p>` : '')
      + (text ? `<input class=askin placeholder="${esc(placeholder)}">` : '')
      + `<div class=askb><button class=btn data-a=no>Cancel</button><button class="btn ${danger ? 'danger' : 'primary'}" data-a=yes>${esc(ok)}</button></div>`;
    m.hidden = false;
    m.style.left = Math.max(8, Math.min(at.x, innerWidth - m.offsetWidth - 8)) + 'px';
    m.style.top = Math.max(8, Math.min(at.y, innerHeight - m.offsetHeight - 8)) + 'px';
    const inp = m.querySelector('input');
    if (inp) { inp.value = value; inp.focus(); inp.select(); } else m.querySelector('[data-a=yes]').focus();
    const done = v => { m.hidden = true; m.onclick = m.onkeydown = null; res(v); };
    m.onclick = e => { const a = e.target.dataset.a; if (a) done(a === 'yes' ? (inp ? inp.value : true) : null); };
    m.onkeydown = e => {
      if (e.key === 'Escape') done(null);
      if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); done(inp ? inp.value : true); }
    };
    const watch = new MutationObserver(() => { if (m.hidden || m.className !== 'askbox') { watch.disconnect(); if (m.onclick) res(null); } });
    watch.observe(m, {attributes: true});  // closed by a click elsewhere: cancel
  }));
}
function menuAt(x, y, html, onpick, cls = '') {  // the shared popover (#tabmenu), kept inside the window; cls styles it
  const m = document.getElementById('tabmenu');
  m.className = cls; m.innerHTML = html; m.hidden = false;
  m.style.left = Math.min(x, innerWidth - m.offsetWidth - 8) + 'px'; m.style.top = Math.min(y, innerHeight - m.offsetHeight - 8) + 'px';
  m.onclick = ev => { const b = ev.target.closest('button'); if (!b || b.disabled) return; m.hidden = true; onpick(b.dataset.a, b.dataset.id); };
  m.onkeydown = ev => { if (ev.key === 'Escape') m.hidden = true; };
}
"""


def icon(name: str) -> str:
    """Inline SVG icon for a fixed tab."""
    return f"<svg class=ficon viewBox='0 0 24 24'><path d='{ICONS.get(name, ICONS['layout'])}'/></svg>"


# One neutral scale for every theme: the CSS's slate and gray shades become --n50..--n900 (Tailwind steps). Dark is
# zinc (gray, not blue); light (body.white) is warm stone, so a light color never clashes with another. White backgrounds are --surface.
NEUTRALS = dict.fromkeys(["f8fafc", "f9fafb", "f6f8fa"], 50) | dict.fromkeys(["f1f5f9", "f3f4f6", "f4f5f7"], 100) \
    | dict.fromkeys(["e2e8f0", "e5e7eb", "e6e6e6"], 200) | dict.fromkeys(["cbd5e1", "d1d5db", "d0d7de"], 300) \
    | dict.fromkeys(["94a3b8", "9ca3af"], 400) | dict.fromkeys(["64748b", "6b7280"], 500) | dict.fromkeys(["475569", "4b5563"], 600) \
    | dict.fromkeys(["334155", "374151"], 700) | dict.fromkeys(["1e293b", "1f2937"], 800) | dict.fromkeys(["0f172a", "111827"], 900)
PALETTE = """:root{--n50:#fafafa;--n100:#f4f4f5;--n200:#e4e4e7;--n300:#d4d4d8;--n400:#a1a1aa;--n500:#71717a;--n600:#52525b;--n700:#3f3f46;
--n800:#27272a;--n900:#18181b;--surface:#fff}
body.white{--n50:#fafaf9;--n100:#f5f5f4;--n200:#e7e5e4;--n300:#d6d3d1;--n400:#a8a29e;--n500:#78716c;--n600:#57534e;--n700:#44403c;
--n800:#292524;--n900:#1c1917;--surface:#fdfdfc}
"""


def neutral_vars(css: str) -> str:
    """Slate and gray hex colors to the neutral variables, white backgrounds to --surface (8-digit hex with alpha stays)."""
    css = re.sub(r"#([0-9a-fA-F]{6})(?![0-9a-fA-F])", lambda m: f"var(--n{NEUTRALS[m[1].lower()]})" if m[1].lower() in NEUTRALS else m[0], css)
    return re.sub(r"background:#fff(?:fff)?(?![0-9a-fA-F])", "background:var(--surface)", css)


def scale_fonts(css: str) -> str:
    """Every px font size times --fs, the page's text size (Settings); terminals size their own text."""
    return re.sub(r"(font(?:-size)?:(?:[^;{}]*?\s)?)(\d+(?:\.\d+)?)px", r"\1calc(\2px*var(--fs))", css)


def hbtn(icon: str, label: str, title: str, attrs: str = "", cls: str = "") -> str:
    """Header button: icon plus a label that hides when the header is narrow."""
    return (
        f"<button class='hbtn {cls}' title='{title}' {attrs}><svg viewBox='0 0 24 24'><path d='{ICONS[icon]}'/></svg>"
        f"<span class=lbl>{label}</span></button>"
    )



# Behind the hub the page lives at /<slug>/ while its code uses absolute paths (/api/..., /vendor/...): this runs first
# and adds the prefix to fetch, EventSource and src/href/action attributes. Browser storage is shared by every page on
# the hub, so keys get the prefix too (each workspace keeps its own settings, as on its own port).
PREFIX_JS = r"""(() => {
  const B = __BASE__; if (!B) return;
  const fix = u => typeof u === 'string' && /^\/(?!\/)/.test(u) && !u.startsWith(B + '/') ? B + u : u;
  const f = window.fetch; window.fetch = (u, o) => f(fix(u), o);
  const ES = window.EventSource; window.EventSource = class extends ES { constructor(u, o) { super(fix(u), o); } };
  const sp = Storage.prototype, g = sp.getItem, st = sp.setItem, rm = sp.removeItem;
  sp.getItem = function (k) { return g.call(this, B + ':' + k); };
  sp.setItem = function (k, v) { return st.call(this, B + ':' + k, v); };
  sp.removeItem = function (k) { return rm.call(this, B + ':' + k); };
  const el = n => { for (const a of ['src', 'href', 'action']) { const v = n.getAttribute(a); if (v && fix(v) !== v) n.setAttribute(a, fix(v)); } };
  new MutationObserver(ms => { for (const m of ms) {
    if (m.type === 'attributes') el(m.target);
    else for (const n of m.addedNodes) if (n.nodeType === 1) { el(n); n.querySelectorAll('[src],[href],[action]').forEach(el); }
  } }).observe(document.documentElement, {subtree: true, childList: true, attributes: true, attributeFilter: ['src', 'href', 'action']});
})();"""


def shell_html(base: str = "") -> str:
    """The page: header, tab bar, Dashboard blocks, extension pages, scripts; base = the hub's /<slug> prefix, or ''."""
    exts = core.EXTS
    for m in exts:
        ICONS.update(getattr(m, "ICONS", {}))
    glyphs = GLYPHS | {k: v for m in exts for k, v in getattr(m, "GLYPHS", {}).items()}
    css = PALETTE + scale_fonts(neutral_vars(CSS + glyph_css(glyphs) + "".join(getattr(m, "CSS", "") for m in exts)))
    js = "".join(getattr(m, "JS", "") for m in exts)
    assets = ["gridstack.min.css", "gridstack-all.js", *(a for m in exts for a in getattr(m, "ASSETS", []))]
    pages = [m.PAGE for m in exts if hasattr(m, "PAGE")]
    bl = boards.load()
    help_rows = [r for m in exts for r in getattr(m, "HELP", [])]
    fixed = [(p["id"], p["icon"], p["label"]) for p in pages if p.get("first")] + [(b["id"], b.get("icon") or "layout", b["title"]) for b in bl] \
        + [(p["id"], p["icon"], p["label"]) for p in pages if not p.get("first")]
    nav = "".join(
        f"<button class='tab fixed{' active' if pid == bl[0]["id"] else ''}{' lastfixed' if i == len(fixed) - 1 else ''}' data-id={pid} title='{core.esc(label)}'>"
        + icon(ic) + core.esc(label) + "</button>"
        for i, (pid, ic, label) in enumerate(fixed)
    )
    ag = core.agent()
    agents = {k: {"label": a.label, "commands": list(a.commands), "icon": a.icon, "color": a.color} for k, a in core.AGENTS.items()}
    consts = {"ROOT": str(core.ROOT), "HUB": core.hub.HUB_PORT, "BASE": base, "TOKEN": core.TOKEN, "BUILD": core.BUILD, "BOARDS": bl, "SOURCES": boards.catalog(),
              "DEFAULT_BOARDS": boards.defaults(), "EXT": [core.short(m) for m in exts], "HELP": help_rows,
              "AGENTS": agents, "AGENT": ag and {"name": ag.name, "label": ag.label}}
    return (
        f"<!doctype html><html><head><meta charset=utf-8><title>{core.esc(core.NAME)}</title>"
        + "<script>" + PREFIX_JS.replace("__BASE__", json.dumps(base)) + "</script>"
        + "".join(f"<link rel=stylesheet href={base}/vendor/{a}>" for a in assets if a.endswith(".css"))
        + f"<style>{css}</style></head><body>"
        "<header><div id=hleft>" + hbtn("panel", "Fold", "fold the tab bar to icons, or unfold it (drag its edge narrow to fold too)", "id=tabfold onclick='foldTabs()'", "ghost") + "<button id=health class=health onclick='goHealth()' title='loading…'><span class=hdot></span><span class=hcount></span></button>"
        f"<button id=wsname onclick='wsMenu(event)' title='{core.esc(str(core.ROOT))}: switch, open or stop dashboards'>{core.esc(core.NAME)}</button>"
        "</div>"
        f"<nav id=tabs>{nav}</nav><span class=grow></span>"
        + "".join(f() for f in core.hook("header"))
        + "<span class=grow></span>"
        + "".join(f() for f in core.hook("tools"))
        + hbtn("layout", "Board", "add panels; new, rename, reset or delete boards", "id=boardbtn onclick='boardMenu(event)'", "ghost")
        + hbtn("refresh", "Refresh", "refresh every panel, skipping caches", "id=refbtn onclick='refreshAll()'", "ghost")
        + hbtn("help", "Help", "keys and help", "onclick='showHelp()'", "ghost")
        + f"<button id=dver onclick=\"post('/update').then(handle)\" title='dashboard version: click to pull updates'>{core.esc(core.version())}</button>"
        + "</header><div id=toasts></div><div id=tabmenu hidden></div><div id=vgrip title='drag to resize'></div>"
        + "".join(f"<main id={b['id']} class=board{' hidden' if i else ''}><div class=grid-stack></div></main>" for i, b in enumerate(bl))
        + "".join(f"<main id={p['id']} hidden>{p['html']}</main>" for p in pages)
        + "<div id=terms></div>"
        + "".join(f"<script src={base}/vendor/{a}></script>" for a in assets if a.endswith(".js"))
        + "<script>" + "".join(f"let {k} = {json.dumps(v)};".replace("</", "<\\/") for k, v in consts.items())
        + f"{JS}{BOARD_JS}{js}{JS_END}</script></body></html>"
    )
