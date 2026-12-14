const WaspCam = (() => {
  const KEY="wasp-cam-layers";
  const DEFAULT={markers:true,labels:true,items:false,points:false};
  const PRIMARY=["helmet","vest"];
  const LABEL={helmet:"HELMET",vest:"VEST",goggles:"GOGGLES",gloves:"GLOVES",boots:"BOOTS"};
  const HEAD=["nose","l_eye","r_eye","l_ear","r_ear"];
  const fonts={brand:'"Saira Stencil One", sans-serif',ui:'"Saira", sans-serif',num:'"Saira", sans-serif'};
  const CV=window.WASPCamView,FX=window.WASPCamFX,reduceMotion=window.matchMedia("(prefers-reduced-motion: reduce)").matches,fxState=FX.createState();
  const FX_GAP=66; // FX-only redraws at most 15/s; new frames still draw up to 30/s
  let latest=null,workers=[],fillTarget=null,curView=null,panning=false,dirty=false,lastDraw=0,camFit,fxOn;
  const ambientCache={};
  let drawCount=0,antsCount=0,lastSize={w:0,h:0};
  function pref(key,param,allowed,fallback){const q=new URLSearchParams(location.search).get(param);if(allowed.includes(q))return q;try{const v=localStorage.getItem(key);if(allowed.includes(v))return v;}catch(_){}return fallback;}
  function savePref(key,value){try{localStorage.setItem(key,value);}catch(_){}}
  camFit=pref("wasp-cam-fit","camfit",["fill","fit"],"fit");fxOn=pref("wasp-cam-fx","fx",["on","off"],reduceMotion?"off":"on")==="on";
  const param=new URLSearchParams(location.search).get("cam");
  const FORCE_MJPEG=param==="mjpeg",PAUSED=param==="off";
  let view,canvas,ctx,img,waitEl,offEl,metaEl,layers={...DEFAULT},packet=null,bitmap=null,lastAt=0;
  let decoding=false,queued=null,es=null,mode=FORCE_MJPEG?"mjpeg":"live",errors=0,retryTimer=null,firstTimer=null,online=false,colors={},rafPending=false;
  try{layers=Object.assign({},DEFAULT,JSON.parse(localStorage.getItem(KEY)||"{}"));}catch(_){}
  function save(){try{localStorage.setItem(KEY,JSON.stringify(layers));}catch(_){}
  }
  function readColors(){const s=getComputedStyle(document.documentElement),v=(n,f)=>s.getPropertyValue(n).trim()||f;colors={alarm:v("--alarm","#d62828"),alarmInk:v("--alarm-ink","#fff"),warn:v("--warn","#f5c400"),warnInk:v("--warn-ink","#111"),ok:v("--link-ok","#7fb77e"),stale:v("--stale","#b68ad8"),text:v("--text","#e6"),dim:v("--text-dim","#9a9"),bg:v("--cam-bg","#141517")};fonts.brand=v("--font-brand",'"Saira Stencil One", sans-serif');fonts.ui=v("--font-ui",'"Saira", sans-serif');fonts.num=v("--font-num",fonts.ui);}
  function hexA(hex,a){if(!/^#[0-9a-f]{6}$/i.test(hex))return hex;const n=parseInt(hex.slice(1),16);return "rgba("+((n>>16)&255)+","+((n>>8)&255)+","+((n)&255)+","+a+")";}
  function font(px,weight,family){return weight+" "+Math.round(px)+"px "+family;}
  function decode(b64){const bin=atob(b64),bytes=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)bytes[i]=bin.charCodeAt(i);return createImageBitmap(new Blob([bytes],{type:"image/jpeg"}));}
  async function onPacket(p){if(decoding){queued=p;return;}decoding=true;try{const bmp=await decode(p.jpeg);delete p.jpeg;if(bitmap)bitmap.close();bitmap=bmp;packet=p;lastAt=performance.now();errors=0;clearTimeout(firstTimer);latest={packet:p,img:bmp,at:lastAt,stallDrawn:false};workers=toWorkers(p);FX.notePacket(fxState,workers,lastAt);dirty=true;}catch(_){}decoding=false;if(queued){const q=queued;queued=null;onPacket(q);}}
  function connect(){if(PAUSED||FORCE_MJPEG)return;if(es)es.close();es=new EventSource("/api/cv/live");es.onmessage=e=>{try{onPacket(JSON.parse(e.data));}catch(_){}};es.onerror=()=>{errors++;if(errors>=3&&mode==="live")setMode("mjpeg");if(es.readyState===EventSource.CLOSED){clearTimeout(retryTimer);retryTimer=setTimeout(connect,15000);}};clearTimeout(firstTimer);firstTimer=setTimeout(()=>{if(online&&!packet)setMode("mjpeg");},8000);}
  function setMode(next){mode=FORCE_MJPEG?"mjpeg":next;view.dataset.mode=mode;applyVisibility();updateMeta();}
  function applyVisibility(){const hidden=PAUSED||mode==="mjpeg";const fit=document.getElementById("cam-fit"),fx=document.getElementById("cam-fx");if(fit)fit.hidden=hidden;if(fx)fx.hidden=hidden;if(PAUSED){offEl.style.display="flex";canvas.hidden=true;img.hidden=true;waitEl.hidden=true;return;}const live=mode==="live";offEl.style.display=online?"none":"flex";canvas.hidden=!online||!live;waitEl.hidden=!online||!live||!!packet;const wantImg=online&&!live;img.hidden=!wantImg;if(wantImg&&!img.getAttribute("src"))img.setAttribute("src","/video_feed");if(!wantImg&&img.getAttribute("src"))img.removeAttribute("src");if(!canvas.hidden)schedule();}
  function setOnline(on){online=!!on;applyVisibility();updateMeta();}
  function updateMeta(){if(!metaEl)return;let t="CONNECTING",st="normal";if(PAUSED)t="PAUSED";else if(!online)t="OFFLINE";else if(mode==="mjpeg"){t="FALLBACK FEED";st="warn";}else if(packet&&performance.now()-lastAt>3000){t="NO SIGNAL";st="warn";}else if(packet)t="LIVE · "+(packet.fps==null?"--":Number(packet.fps).toFixed(1))+" FPS"+(packet.lat==null?"":" · "+packet.lat+" MS");metaEl.textContent=t;metaEl.dataset.state=st;}
  function schedule(){dirty=true;}
  function measure(text,opt,k){const size=(opt.size||12)*k;ctx.font=font(size,opt.weight||600,opt.family||fonts.ui);return{w:Math.ceil(ctx.measureText(text).width+14*k),h:Math.ceil(size+9*k),size};}
  function paintChip(r,text,opt,k){ctx.save();ctx.setLineDash([]);if(opt.bg){ctx.fillStyle=opt.bg;ctx.fillRect(r.x,r.y,r.w,r.h);}if(opt.border){ctx.strokeStyle=opt.border;ctx.lineWidth=Math.max(1,k);if(opt.dashed)ctx.setLineDash([4*k,3*k]);ctx.strokeRect(r.x+.5,r.y+.5,r.w-1,r.h-1);}ctx.font=font(r.size,opt.weight||600,opt.family||fonts.ui);ctx.fillStyle=opt.fg;ctx.textAlign="left";ctx.textBaseline="middle";ctx.fillText(text,r.x+7*k,r.y+r.h/2+.5*k);ctx.restore();}
  const overlaps=(a,b)=>a.x<b.x+b.w&&b.x<a.x+a.w&&a.y<b.y+b.h&&b.y<a.y+a.h;
  function place(r,placed,T){const minX=T.ox+2,maxX=T.ox+T.vw-r.w-2,minY=T.oy+2,maxY=T.oy+T.vh-r.h-2;r.x=Math.max(minX,Math.min(r.x,maxX));r.y=Math.max(minY,Math.min(r.y,maxY));for(let i=0;i<8&&placed.some(p=>overlaps(r,p));i++)r.y=Math.min(r.y+r.h+3*T.k,maxY);placed.push(r);return r;}
  function fitText(t,maxW){if(ctx.measureText(t).width<=maxW)return t;let s=t;while(s.length>3&&ctx.measureText(s+"…").width>maxW)s=s.slice(0,-1);return s+"…";}
  function guidanceRect(g,T,cw){if(!g||g.level==="none"||!g.text)return null;const main=36*T.k,sub=g.sub?22*T.k:0;return{x:0,y:0,w:cw,h:main+sub,main,sub};}
  function drawGuidance(g,r,T){if(!r)return;const pair=g.level==="alarm"?[colors.alarm,colors.alarmInk]:g.level==="warn"?[colors.warn,colors.warnInk]:["rgba(24,24,24,.9)",colors.ok];ctx.save();ctx.fillStyle=pair[0];ctx.fillRect(r.x,r.y,r.w,r.main);ctx.fillStyle=pair[1];ctx.font=font(18*T.k,400,fonts.brand);ctx.textAlign="left";ctx.textBaseline="middle";ctx.fillText(fitText(g.text,r.w-28*T.k),r.x+14*T.k,r.y+r.main/2+T.k);if(r.sub){ctx.fillStyle="rgba(20,21,23,.92)";ctx.fillRect(r.x,r.y+r.main,r.w,r.sub);ctx.fillStyle=colors.warn;ctx.font=font(12*T.k,600,fonts.ui);ctx.fillText(fitText(g.sub,r.w-28*T.k),r.x+14*T.k,r.y+r.main+r.sub/2+T.k);}ctx.restore();}
  function drawPoints(persons,T){ctx.save();ctx.lineWidth=1.5*T.k;ctx.strokeStyle="rgba(255,255,255,.35)";ctx.fillStyle="rgba(255,255,255,.85)";persons.forEach(p=>{const kp=p.kp||{};const pairs=[["l_sh","r_sh"],["l_sh","l_el"],["l_el","l_wr"],["r_sh","r_el"],["r_el","r_wr"],["l_sh","l_hip"],["r_sh","r_hip"],["l_hip","r_hip"],["l_hip","l_knee"],["l_knee","l_ank"],["r_hip","r_knee"],["r_knee","r_ank"],["nose","l_eye"],["nose","r_eye"],["l_eye","l_ear"],["r_eye","r_ear"]];pairs.forEach(a=>{if(kp[a[0]]&&kp[a[1]]){ctx.beginPath();ctx.moveTo(T.X(kp[a[0]][0]),T.Y(kp[a[0]][1]));ctx.lineTo(T.X(kp[a[1]][0]),T.Y(kp[a[1]][1]));ctx.stroke();}});Object.values(kp).forEach(q=>{ctx.beginPath();ctx.arc(T.X(q[0]),T.Y(q[1]),2.6*T.k,0,Math.PI*2);ctx.fill();});});ctx.restore();}
  function drawItems(items,T){items.forEach(d=>{const x=T.X(d.b[0]),y=T.Y(d.b[1]),w=(d.b[2]-d.b[0])*T.s,h=(d.b[3]-d.b[1])*T.s;ctx.save();ctx.setLineDash([3*T.k,3*T.k]);ctx.lineWidth=1.2*T.k;ctx.strokeStyle="rgba(220,220,220,.85)";ctx.strokeRect(x,y,w,h);ctx.restore();const text=d.c+" "+Number(d.conf).toFixed(2),opt={bg:"rgba(0,0,0,.6)",fg:"#e6e6e3",size:12,weight:500},m=measure(text,opt,T.k);paintChip({x,y:Math.max(T.oy,y-m.h),w:m.w,h:m.h,size:m.size},text,opt,T.k);});}
  function tagRect(p,T,placed){const head=HEAD.map(n=>p.kp&&p.kp[n]).filter(Boolean);const cx=head.length?head.reduce((a,q)=>a+q[0],0)/head.length:(p.b[0]+p.b[2])/2;const hz=p.zones&&p.zones.helmet&&p.zones.helmet[0],top=hz?Math.min(hz[1],p.b[1]):p.b[1];let text=p.id,opt;if(p.too_far){text=p.id+" · FAR";opt={bg:"rgba(20,21,23,.8)",fg:colors.text,border:colors.dim,dashed:true};}else if(p.status==="VIOLATION")opt={bg:colors.alarm,fg:colors.alarmInk};else if(p.status==="WARN")opt={bg:colors.warn,fg:colors.warnInk};else{text=p.id+" ✓";opt={bg:"#3d4247",fg:"#e6e6e3"};}Object.assign(opt,{family:fonts.brand,weight:400,size:14});const m=measure(text,opt,T.k);return{text,opt,r:place({x:T.X(cx)-m.w/2,y:T.Y(top)-m.h-6*T.k,w:m.w,h:m.h,size:m.size},placed,T)};}
  function drawMissing(p,T,placed,now){if(p.too_far)return;Object.entries(p.items||{}).forEach(([item,state])=>{if(state!=="missing")return;const zones=p.zones&&p.zones[item]||[];if(!zones.length)return;const primary=PRIMARY.includes(item),line=primary?colors.alarm:colors.warn;zones.forEach(z=>{const x=T.X(z[0]),y=T.Y(z[1]),w=(z[2]-z[0])*T.s,h=(z[3]-z[1])*T.s;ctx.save();ctx.beginPath();ctx.roundRect?ctx.roundRect(x,y,w,h,8*T.k):ctx.rect(x,y,w,h);ctx.fillStyle=hexA(line,.16);ctx.fill();ctx.setLineDash([7*T.k,4*T.k]);ctx.lineWidth=2.5*T.k;ctx.strokeStyle=line;if(fxOn){FX.antsOn(ctx,now);antsCount+=1;}ctx.stroke();if(fxOn)FX.antsOff(ctx);ctx.restore();});const z=zones[0],zx1=T.X(z[0]),zx2=T.X(z[2]),zcy=T.Y((z[1]+z[3])/2),text="NO "+LABEL[item],opt={bg:line,fg:primary?colors.alarmInk:colors.warnInk,size:13,weight:600},m=measure(text,opt,T.k);let x=(zx1+zx2)/2<=T.X((p.b[0]+p.b[2])/2)?zx1-26*T.k-m.w:zx2+26*T.k;if(x<T.ox+2)x=zx2+26*T.k;if(x+m.w>T.ox+T.vw-2)x=zx1-26*T.k-m.w;const r=place({x,y:zcy-m.h/2,w:m.w,h:m.h,size:m.size},placed,T),left=r.x+r.w/2<(zx1+zx2)/2;ctx.save();ctx.strokeStyle=line;ctx.lineWidth=1.5*T.k;ctx.beginPath();ctx.moveTo(left?zx1:zx2,zcy);ctx.lineTo(left?r.x+r.w:r.x,r.y+r.h/2);ctx.stroke();ctx.restore();paintChip(r,text,opt,T.k);});}
  function drawWorn(p,T,placed){if(p.too_far||p.status==="SAFE")return;Object.entries(p.items||{}).forEach(([item,state])=>{const z=p.zones&&p.zones[item]&&p.zones[item][0];if(state!=="worn"||!z)return;const text=LABEL[item]+" ✓",opt={bg:"rgba(29,31,34,.88)",fg:"#e6e6e3",border:"#6c7177",size:12,weight:500},m=measure(text,opt,T.k),r=place({x:T.X(z[2])+6*T.k,y:T.Y(z[1]),w:m.w,h:m.h,size:m.size},placed,T);paintChip(r,text,opt,T.k);});}
  function toWorkers(p){return (p.persons||[]).map(person=>{const items=person.items||{},missing=Object.values(items).some(v=>v==="missing"),primary=PRIMARY.some(k=>items[k]==="missing"),secondary=Object.entries(items).some(([k,v])=>v==="missing"&&!PRIMARY.includes(k));return{id:person.id,box:person.b,level:primary||person.status==="VIOLATION"?"alarm":secondary||person.status==="WARN"?"warn":"ok",missing};});}
  function insets(){const d=view?view.dataset:{};return{l:Math.max(0,parseFloat(d.insetLeft)||0),r:Math.max(0,parseFloat(d.insetRight)||0)};}
  function targetView(cw,ch,p){if(camFit==="fit")return CV.fitView(cw,ch,p.w,p.h);fillTarget=CV.settleTarget(fillTarget,CV.fillView(cw,ch,p.w,p.h,CV.focusFor(workers),0.2),12);return fillTarget;}
  function draw(now,dt,alarm){
    if(!ctx||canvas.hidden||!latest)return;
    packet=latest.packet;bitmap=latest.img;
    const rect=view.getBoundingClientRect(),dpr=devicePixelRatio||1,W=Math.round(rect.width*dpr),H=Math.round(rect.height*dpr);
    if(canvas.width!==W||canvas.height!==H){canvas.width=W;canvas.height=H;}
    ctx.setTransform(dpr,0,0,dpr,0,0);
    const cw=rect.width,ch=rect.height,p=latest.packet,fw=p.w,fh=p.h;
    const ins=insets(),iw=Math.max(80,cw-ins.l-ins.r),tv=targetView(iw,ch,p);
    const r=CV.easeView(curView,{s:tv.s,ox:tv.ox+ins.l,oy:tv.oy},dt,camFit==="fill"&&!reduceMotion?600:0);
    curView=r.view;panning=r.moving;
    drawCount+=1;lastSize={w:cw,h:ch};
    const T={s:curView.s,vw:fw*curView.s,vh:fh*curView.s,ox:curView.ox,oy:curView.oy,k:Math.min(1.8,Math.max(.75,fw*curView.s/640))};
    T.X=x=>curView.ox+x*curView.s;T.Y=y=>curView.oy+y*curView.s;
    if(CV.hasBars(curView,cw,ch,fw,fh))FX.drawAmbient(ctx,bitmap,fw,fh,cw,ch,ambientCache,latest.at);
    else ctx.clearRect(0,0,cw,ch);
    ctx.save();ctx.beginPath();ctx.rect(0,0,cw,ch);ctx.clip();
    ctx.drawImage(bitmap,curView.ox,curView.oy,fw*curView.s,fh*curView.s);
    if(performance.now()-latest.at>2000){ctx.fillStyle="rgba(0,0,0,.55)";ctx.fillRect(0,0,cw,ch);ctx.fillStyle=colors.text;ctx.font=font(26*T.k,400,fonts.brand);ctx.textAlign="center";ctx.fillText("NO SIGNAL",ins.l+iw/2,ch/2);ctx.restore();return;}
    const persons=p.persons||[],g=p.guidance,strip=guidanceRect(g,T,iw),placed=strip?[strip]:[];
    if(strip)strip.x=ins.l;
    if(layers.points)drawPoints(persons,T);
    if(layers.items)drawItems(p.items||[],T);
    const tags=layers.labels?persons.map(person=>{const t=tagRect(person,T,placed),a=fxOn?CV.glide(fxState.tags,person.id,t.r.x+t.r.w/2,t.r.y+t.r.h/2,now,70):{x:t.r.x+t.r.w/2,y:t.r.y+t.r.h/2};t.r.x=a.x-t.r.w/2;t.r.y=a.y-t.r.h/2;return t;}):[];
    if(layers.markers)persons.forEach(person=>drawMissing(person,T,placed,now));
    if(layers.labels)persons.forEach(person=>drawWorn(person,T,placed));
    tags.forEach(t=>paintChip(t.r,t.text,t.opt,T.k));
    ctx.restore();
    if(camFit==="fill"){ctx.save();ctx.translate(ins.l,0);FX.drawOffscreen(ctx,workers,{s:curView.s,ox:curView.ox-ins.l,oy:curView.oy},iw,ch,colors,fonts.ui);ctx.restore();}
    if(fxOn)FX.drawAcquire(ctx,fxState,workers,curView,now);
    drawGuidance(g,strip,T);
    if(alarm)FX.drawAlarmEdge(ctx,cw,ch,now,colors.alarm,fxOn);
    ctx.save();ctx.translate(ins.l,0);FX.drawOSD(ctx,iw,ch,{live:performance.now()-latest.at<2000,fps:typeof p.fps==="number"?p.fps:null,camera:"CAM 1",time:new Date()},colors,fonts.num);ctx.restore();
    canvas.setAttribute("aria-label",g&&g.text?"Live camera. "+g.text:"Live camera");
  }
  function tick(now){requestAnimationFrame(tick);if(!latest||document.hidden)return;if(!latest.stallDrawn&&now-latest.at>2000){latest.stallDrawn=true;dirty=true;}const risk=(document.body.dataset.risk||"").toUpperCase(),alarm=risk==="HIGH"||risk==="CRITICAL",missing=workers.some(w=>w.missing),settling=fxOn&&now-latest.at<300,animating=panning||settling||FX.needsFrames(fxState,now,{fx:fxOn,alarm,missing});if(!dirty&&!animating)return;if(now-lastDraw<(dirty||panning?33:FX_GAP))return;const dt=lastDraw?Math.min(now-lastDraw,250):0;lastDraw=now;dirty=false;draw(now,dt,alarm);}
    function crop(id,target){if(!target)return false;const c=target.getContext("2d");c.fillStyle=colors.bg;c.fillRect(0,0,target.width,target.height);if(!bitmap||!packet)return false;const p=(packet.persons||[]).find(q=>q.id===id);if(!p)return false;let[x1,y1,x2,y2]=p.b;const pad=.08*(x2-x1);x1=Math.max(0,x1-pad);y1=Math.max(0,y1-pad);x2=Math.min(packet.w,x2+pad);y2=Math.min(packet.h,y2+pad);const sw=x2-x1,sh=y2-y1,sc=Math.min(target.width/sw,target.height/sh),dw=sw*sc,dh=sh*sc;c.drawImage(bitmap,x1,y1,sw,sh,(target.width-dw)/2,(target.height-dh)/2,dw,dh);return true;}
  function snapshot(){const d=new Date,pad=n=>String(n).padStart(2,"0"),stamp=d.getFullYear()+pad(d.getMonth()+1)+pad(d.getDate())+"_"+pad(d.getHours())+pad(d.getMinutes())+pad(d.getSeconds());let source=canvas;if(mode!=="live"||canvas.hidden){if(img.hidden||!img.naturalWidth)return;source=document.createElement("canvas");source.width=img.naturalWidth;source.height=img.naturalHeight;source.getContext("2d").drawImage(img,0,0);}source.toBlob(blob=>{if(!blob)return;const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download="wasp_snapshot_"+stamp+".png";document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),2000);},"image/png");}
  function fullscreen(){const panel=view&&view.closest(".panel");if(document.fullscreenElement)document.exitFullscreen();else if(panel&&panel.requestFullscreen)panel.requestFullscreen();}
  async function init(){view=document.getElementById("camera-view");canvas=document.getElementById("cam-canvas");ctx=canvas.getContext("2d");img=document.getElementById("feed");waitEl=document.getElementById("cam-wait");offEl=document.getElementById("cam-off");metaEl=document.getElementById("cam-meta");readColors();new MutationObserver(()=>{readColors();schedule();}).observe(document.documentElement,{attributes:true,attributeFilter:["data-theme"]});new ResizeObserver(schedule).observe(view);window.addEventListener("wasp:layout",schedule);window.addEventListener("wasp:view",()=>{curView=null;fillTarget=null;schedule();});document.addEventListener("fullscreenchange",schedule);document.addEventListener("wasp:theme",()=>{readColors();Promise.all([fonts.brand,fonts.ui,fonts.num].map(f=>document.fonts.load("600 12px "+f))).catch(()=>{}).then(()=>{dirty=true;});});document.querySelectorAll("[data-layer]").forEach(b=>{const key=b.dataset.layer;b.setAttribute("aria-pressed",String(!!layers[key]));b.addEventListener("click",()=>{layers[key]=!layers[key];save();b.setAttribute("aria-pressed",String(layers[key]));schedule();});});const fitBtn=document.getElementById("cam-fit"),fxBtn=document.getElementById("cam-fx");if(fitBtn){fitBtn.className="tool";fitBtn.title="FIT on: whole frame, soft sides. FIT off: zoom on workers (max 20 % cut, head kept)";}if(fxBtn){fxBtn.className="tool";fxBtn.title="Moving effects: crawling outlines on missing PPE, alarm edge pulse, lock-on when someone new appears";}function syncCamButtons(){if(fitBtn)fitBtn.setAttribute("aria-pressed",String(camFit==="fit"));if(fxBtn)fxBtn.setAttribute("aria-pressed",String(fxOn));}if(FORCE_MJPEG||PAUSED){if(fitBtn)fitBtn.hidden=true;if(fxBtn)fxBtn.hidden=true;}if(fitBtn)fitBtn.addEventListener("click",()=>{camFit=camFit==="fill"?"fit":"fill";savePref("wasp-cam-fit",camFit);fillTarget=null;curView=null;dirty=true;syncCamButtons();fitBtn.blur();});if(fxBtn)fxBtn.addEventListener("click",()=>{fxOn=!fxOn;savePref("wasp-cam-fx",fxOn?"on":"off");dirty=true;syncCamButtons();fxBtn.blur();});syncCamButtons();document.getElementById("cam-snap").addEventListener("click",snapshot);document.getElementById("cam-full").addEventListener("click",fullscreen);if(PAUSED){offEl.querySelector("strong").textContent="CAMERA PAUSED";offEl.querySelector("span").textContent="Live view off (cam=off)";}view.dataset.mode=mode;applyVisibility();try{await Promise.all([fonts.brand,fonts.ui,fonts.num].map(f=>document.fonts.load("600 12px "+f)));}catch(_){}connect();if(mode==="live")requestAnimationFrame(tick);setInterval(()=>{updateMeta();if(mode==="live"&&packet)schedule();},1000);}
  window.WASPCamState=()=>({
    camFit,
    fxOn,
    reduceMotion,
    draws:drawCount,
    ants:antsCount,
    view:curView?{s:curView.s,ox:curView.ox,oy:curView.oy}:null,
    frame:latest?{w:latest.packet.w,h:latest.packet.h}:null,
    canvas:{w:lastSize.w,h:lastSize.h},
    insets:insets(),
    workers:workers.map(w=>({box:w.box,level:w.level,missing:w.missing})),
    age:latest?performance.now()-latest.at:null,
  });
  return{init,setOnline,crop,snapshot,fullscreen,redraw:schedule,mode:()=>mode};
})();
