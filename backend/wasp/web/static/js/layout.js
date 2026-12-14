const WaspLayout = (() => {
  const KEY = "wasp-layout-v1";
  const PRESET_KEY = "wasp-grid-preset";
  const ROWS = 24;
  const PRESETS = {
    monitor: [
      { id:"camera",x:0,y:0,w:7,h:16 }, { id:"people",x:0,y:16,w:3,h:8 }, { id:"events",x:3,y:16,w:4,h:8 },
      { id:"decision",x:7,y:0,w:5,h:7 }, { id:"environment",x:7,y:7,w:5,h:10 },
      { id:"ppe",x:7,y:17,w:2,h:7 }, { id:"links",x:9,y:17,w:3,h:7 }
    ],
    camera: [
      { id:"camera",x:0,y:0,w:9,h:17 }, { id:"people",x:0,y:17,w:3,h:7 }, { id:"events",x:3,y:17,w:4,h:7 },
      { id:"decision",x:9,y:0,w:3,h:6 }, { id:"environment",x:9,y:6,w:3,h:14 },
      { id:"ppe",x:7,y:17,w:2,h:7 }, { id:"links",x:9,y:20,w:3,h:4 }
    ]
  };
  const IDS = PRESETS.monitor.map(w => w.id).sort().join(",");
  let grid=null, editing=false;
  let current=(()=>{try{const v=localStorage.getItem(PRESET_KEY);return PRESETS[v]?v:"monitor";}catch(_){return "monitor";}})();
  const item=id=>document.querySelector('.grid-stack-item[gs-id="'+id+'"]');
  const isNarrow=()=>window.innerWidth<1100;
  const announce=()=>window.dispatchEvent(new Event("wasp:layout"));
  function valid(layout) {
    return Array.isArray(layout)&&layout.map(w=>w.id).sort().join(",")===IDS&&
      layout.every(w=>[w.x,w.y,w.w,w.h].every(Number.isInteger)&&w.x+w.w<=12&&w.y+w.h<=ROWS);
  }
  function readSaved(){ return readKey(KEY); }
  function readKey(key){ try { const l=JSON.parse(localStorage.getItem(key)); return valid(l)?l:null;} catch(_) {return null;} }
  function setCurrent(name){ current=name; try{localStorage.setItem(PRESET_KEY,name);}catch(_){} }
  function usePreset(name){ if(!PRESETS[name])return; if(!grid){setCurrent(name);return;} if(name===current)return; try{localStorage.setItem(KEY+":"+current,JSON.stringify(snapshot()));}catch(_){} const layout=readKey(KEY+":"+name)||PRESETS[name]; setCurrent(name); grid.load(layout.map(w=>Object.assign({},w))); persist(); announce(); }
  function snapshot(){ return grid.getGridItems().map(el=>{const n=el.gridstackNode||{};return{id:n.id||el.getAttribute("gs-id"),x:n.x,y:n.y,w:n.w,h:n.h};}); }
  function persist(){ if(!grid)return; try {localStorage.setItem(KEY,JSON.stringify(snapshot()));} catch(_){} }
  function fitCells(){ if(!grid)return; const main=document.getElementById("main"),cs=getComputedStyle(main); const avail=main.clientHeight-parseFloat(cs.paddingTop)-parseFloat(cs.paddingBottom); const cell=Math.max(18,Math.floor(avail/ROWS)); grid.cellHeight(cell); document.documentElement.style.setProperty("--cell-h",cell+"px"); announce();}
  function applyPreset(name){ const layout=PRESETS[name]; if(!grid||!layout)return; setCurrent(name); grid.load(layout.map(w=>Object.assign({},w))); persist(); announce();}
  function restoreMax(){ document.querySelectorAll(".grid-stack-item.is-max").forEach(el=>{el.classList.remove("is-max");const b=el.querySelector(".panel-max");if(b){b.setAttribute("aria-label","Maximize panel");b.title="Maximize";}});document.body.classList.remove("has-max");announce();}
  function toggleMax(el){ if(!el||editing)return; const was=el.classList.contains("is-max");restoreMax();if(was)return;const r=document.getElementById("main").getBoundingClientRect();document.documentElement.style.setProperty("--max-top",Math.round(r.top+4)+"px");document.documentElement.style.setProperty("--max-bottom",Math.round(window.innerHeight-r.bottom+4)+"px");el.classList.add("is-max");document.body.classList.add("has-max");const b=el.querySelector(".panel-max");if(b){b.setAttribute("aria-label","Restore panel");b.title="Restore";}announce();}
  function setEditing(on){ if(!grid)return; editing=on;restoreMax();grid.setStatic(!on);document.body.classList.toggle("editing",on);document.getElementById("layout-bar").hidden=!on;const btn=document.getElementById("layout-toggle");btn.setAttribute("aria-pressed",String(on));btn.textContent=on?"DONE":"EDIT LAYOUT";if(!on)persist();requestAnimationFrame(fitCells);}
  function init(){
    document.querySelectorAll(".panel-max").forEach(b=>b.addEventListener("click",()=>toggleMax(b.closest(".grid-stack-item"))));
    document.querySelectorAll(".panel-header").forEach(h=>h.addEventListener("dblclick",e=>{if(e.target.closest("button,input,label,a"))return;toggleMax(h.closest(".grid-stack-item"));}));
    document.getElementById("main").addEventListener("click",e=>{if(e.target.id==="main"&&document.body.classList.contains("has-max"))restoreMax();});
    document.getElementById("layout-toggle").addEventListener("click",()=>setEditing(!editing));
    document.getElementById("layout-done").addEventListener("click",()=>setEditing(false));
    document.getElementById("layout-reset").addEventListener("click",()=>{try{localStorage.removeItem(KEY);}catch(_){}applyPreset("monitor");});
    document.querySelectorAll("[data-preset]").forEach(b=>b.addEventListener("click",()=>applyPreset(b.dataset.preset)));
    const narrowAtLoad=isNarrow();let t=null;
    window.addEventListener("resize",()=>{clearTimeout(t);t=setTimeout(()=>{if(isNarrow()!==narrowAtLoad)window.location.reload();},400);});
    if(narrowAtLoad||typeof GridStack==="undefined"){document.body.classList.add("stacked");return;}
    const forced=PRESETS[new URLSearchParams(window.location.search).get("layout")];
    const layout=forced||readSaved()||PRESETS.monitor;
    layout.forEach(w=>{const el=item(w.id);if(!el)return;el.setAttribute("gs-x",w.x);el.setAttribute("gs-y",w.y);el.setAttribute("gs-w",w.w);el.setAttribute("gs-h",w.h);});
    grid=GridStack.init({column:12,maxRow:ROWS,cellHeight:32,margin:5,float:false,animate:true,staticGrid:true,handle:".panel-header",draggable:{handle:".panel-header",cancel:"button,input,label,a,select"},resizable:{handles:"e,se,s,sw,w"}},"#grid");
    grid.on("change",()=>{if(editing)persist();announce();});
    grid.on("resizestop",announce);
    new ResizeObserver(()=>fitCells()).observe(document.getElementById("main"));
    fitCells();
  }
  return {init,toggleEdit:()=>setEditing(!editing),escape:()=>{if(document.body.classList.contains("has-max"))restoreMax();else if(editing)setEditing(false);},isEditing:()=>editing,usePreset,current:()=>current,refresh:()=>{restoreMax();fitCells();}};
})();
