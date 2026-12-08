(function(){
"use strict";
if(window.pdfjsLib&&window.chrome&&chrome.runtime&&chrome.runtime.getURL){ pdfjsLib.GlobalWorkerOptions.workerSrc=chrome.runtime.getURL("pdf.worker.min.js"); }
const $=id=>document.getElementById(id);
let outBytes=null, outUrl=null;

/* ---------- regras de produto (nome curto, SKU, variação) ---------- */
const noAcc=s=>(s||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
function userRules(){const out=[];($("regras").value||"").split("\n").forEach(l=>{const i=l.indexOf("=");if(i>0){const a=noAcc(l.slice(0,i).trim()),b=l.slice(i+1).trim();if(a&&b) out.push([a,b.toUpperCase()]);}});return out;}
const STOP=new Set(["de","da","do","das","dos","com","para","e","em","a","o","as","os","kit","p/","c/"]);
function nomeCurto(title){
  let s=(title||"").split(/\s[|–—-]\s|\s\|\s?/)[0];           // corta no primeiro separador " | " ou " - "
  const w=s.replace(/[()]/g,"").split(/\s+/).filter(Boolean);
  const out=[]; for(const x of w){ out.push(x); if(out.filter(y=>!STOP.has(noAcc(y))).length>=5) break; }
  while(out.length&&STOP.has(noAcc(out[out.length-1]))) out.pop();
  return out.join(" ").toUpperCase();
}
function classify(title,variation,sku){
  const t=noAcc(title); let nome=nomeCurto(title);
  for(const [a,b] of userRules()){ if(t.includes(a)){ nome=b; break; } }
  return {nome, sku:sku||"", varl:(variation||"").replace(/\s*,\s*/g," · ").toUpperCase()};
}

/* ---------- leitura do texto da etiqueta ---------- */
function lines(items){
  const arr=items.filter(i=>i.str&&i.str.trim()).map(i=>({s:i.str,x:i.transform[4],y:i.transform[5],h:Math.abs(i.transform[3])||8,w:i.width||0}));
  arr.sort((a,b)=>b.y-a.y||a.x-b.x);
  const out=[];
  for(const it of arr){ const L=out.find(l=>Math.abs(l.y-it.y)<Math.max(0.9,it.h*0.12)); if(L){L.parts.push(it);} else out.push({y:it.y,h:it.h,parts:[it]}); }
  out.forEach(l=>{l.parts.sort((a,b)=>a.x-b.x); l.x0=l.parts[0].x; l.x1=Math.max(...l.parts.map(p=>p.x+p.w)); l.text=l.parts.map(p=>p.s).join(" ").replace(/\s+/g," ").trim();});
  return out.sort((a,b)=>b.y-a.y);
}
function parsePage(textItems){
  const L=lines(textItems);
  const ai=L.findIndex(l=>/SKU\s*:/i.test(l.text)&&/Total\s*Items/i.test(l.text)) ;
  const idx= ai>=0?ai:L.findIndex(l=>/Total\s*Items\s*:/i.test(l.text));
  if(idx<0) return null;
  let head=L[idx], hi=idx;
  let H=head.text;
  while(!/Deadline\s*:/i.test(H) && hi+1<L.length && hi-idx<2 && !/^\d{1,2}\.\s/.test(L[hi+1].text)){ hi++; H+=" "+L[hi].text; }
  const below=L.slice(hi+1);
  const total=(H.match(/Total\s*Items\s*:\s*(\d+)/i)||[])[1];
  const pedido=(H.match(/#\s*([A-Z0-9]+)/i)||[])[1]||"";
  const prazo=(H.match(/Deadline\s*:\s*([0-9/]+)/i)||[])[1]||"";
  const its=[]; let cur=null;
  for(const l of below){
    // separa inícios de item no meio da linha: "... 2. (Azul) / ..."
    const pieces=l.text.split(/(?=(?:^|\s)\d{1,2}\.\s+\()/).map(x=>x.trim()).filter(Boolean);
    for(let t of pieces){
      const q=t.match(/\*\s*(\d+)\b/);
      const m=t.match(/^(\d{1,2})\.\s+(.*)$/);
      if(m){ cur={txt:"",qty:null}; its.push(cur); t=m[2]; }
      if(!cur) continue;
      if(q){ if(cur.qty==null) cur.qty=parseInt(q[1],10); t=t.replace(/\*\s*\d+\b/,""); }
      cur.txt=(cur.txt+" "+t).replace(/\s+/g," ").trim();
    }
  }
  const skuTxt=((H.match(/SKU\s*:\s*([^;]*)/i)||[])[1]||"").trim();
  let skus=skuTxt.split(/\s*,\s*/).filter(x=>x&&!/^\d{1,2}$/.test(x)); // "1" = sem SKU no UpSeller
  if(skus.length!==its.length) skus=its.length===1&&skus.length===1?skus:[];
  let k=-1;
  const items=its.map(it=>{ k++;
    let v="",title=it.txt; const m=it.txt.match(/^\((.*?)\)\s*\/\s*(.*)$/);
    if(m){v=m[1].trim(); title=m[2].trim();}
    const c=classify(title,v,skus[k]);
    return {qty:it.qty||1,title,variation:v,...c};
  });
  let minY=Math.min(L[hi].y, ...below.map(l=>l.y));
  let minX=Math.min(head.x0, ...below.map(l=>l.x0));
  let maxX=Math.max(head.x1, ...below.map(l=>l.x1));
  return {top:head.y+head.h*1.05, bottom:minY-2, x0:minX, x1:maxX, total:total?parseInt(total,10):items.reduce((a,b)=>a+b.qty,0), pedido, prazo, items};
}

/* ---------- desenho ---------- */
function safe(s){ // só caracteres que a fonte padrão do PDF aceita
  return (s||"").replace(/[–—]/g,"-").replace(/[“”]/g,'"').replace(/[‘’]/g,"'").replace(/[^\x20-\x7E\xA0-\xFF]/g,"");
}
function fit(font,text,size,maxW){ text=safe(text); if(font.widthOfTextAtSize(text,size)<=maxW) return text;
  while(text.length>1 && font.widthOfTextAtSize(text+"...",size)>maxW) text=text.slice(0,-1); return text+"..."; }
const DIM={full:{head:13,warn:11,qW:34,cW:22},compact:{head:10,warn:9,qW:24,cW:16}};
function rowHeight(it,s,mode){ return mode==="compact"?17*s:(it&&it.sku?31:25)*s; }
function needH(info,s,mode){ const d=DIM[mode]; const units=info.items.reduce((a,b)=>a+b.qty,0); const multi=info.items.length>1||units>1;
  return d.head*s+(multi?d.warn*s:0)+info.items.reduce((a,it)=>a+rowHeight(it,s,mode),0)+2; }
function drawBox(page,F,box,info,opts){
  const {rgb}=PDFLib; const K=rgb(0,0,0), W=rgb(1,1,1);
  const {x,y,w,h}=box; const s=opts.scale; const mode=opts.mode; const d=DIM[mode==="overflow"?"compact":mode];
  page.drawRectangle({x,y,width:w,height:h,color:W});
  page.drawRectangle({x,y,width:w,height:h,borderColor:K,borderWidth:1.6*s});
  let top=y+h;
  const headH=d.head*s, hf=headH*0.62; top-=headH;
  page.drawRectangle({x,y:top,width:w,height:headH,color:K});
  const units=info.items.reduce((a,b)=>a+b.qty,0);
  const right=`${info.items.length} ${info.items.length===1?"produto":"produtos"} · ${units} un`;
  const rw=F.b.widthOfTextAtSize(safe(right),hf);
  page.drawText(safe(right),{x:x+w-rw-4*s,y:top+headH*0.28,size:hf,font:F.b,color:W});
  page.drawText(fit(F.b,info.pedido?`PEDIDO ${info.pedido}`:"CONFERIR ANTES DE FECHAR",hf,w-rw-14*s),{x:x+4*s,y:top+headH*0.28,size:hf,font:F.b,color:W});
  const multi=info.items.length>1||units>1;
  if(multi||mode==="overflow"){ const wh=d.warn*s; top-=wh;
    page.drawRectangle({x,y:top,width:w,height:wh,color:W,borderColor:K,borderWidth:1.2*s});
    const base=multi?`ATENÇÃO: ${info.items.length} ${info.items.length===1?"PRODUTO":"PRODUTOS"} · ${units} UNIDADES`:"ATENÇÃO";
    const t=mode==="overflow"?`${base} - LISTA NA PRÓXIMA ETIQUETA`:base;
    page.drawSvgPath("M0,7 L4,0 L8,7 Z",{x:x+4*s,y:top+wh-1.5*s,scale:s*wh/(11*s),color:K});
    page.drawText(fit(F.b,t,wh*0.66,w-20*s),{x:x+15*s,y:top+wh*0.27,size:wh*0.66,font:F.b,color:K});
  }
  if(mode==="overflow") return;
  const qW=d.qW*s, cW=d.cW*s;
  for(const it of info.items){
    const base=rowHeight(it,s,mode); const rowH=base+(opts.extra||0); const pad=(rowH-base)/2; const ry=top-rowH; if(ry<y-0.5) break;
    page.drawLine({start:{x,y:top},end:{x:x+w,y:top},thickness:1.2*s,color:K});
    page.drawLine({start:{x:x+qW,y:ry},end:{x:x+qW,y:top},thickness:1.2*s,color:K});
    page.drawLine({start:{x:x+w-cW,y:ry},end:{x:x+w-cW,y:top},thickness:1.2*s,color:K});
    const qt=`${it.qty}x`; const qs=Math.min((mode==="compact"?12:17)*s,rowH*0.62); const qwid=F.b.widthOfTextAtSize(qt,qs);
    page.drawText(qt,{x:x+(qW-qwid)/2,y:ry+(rowH-qs*0.72)/2,size:qs,font:F.b,color:K});
    const bx=Math.min(12*s,rowH*0.5); page.drawRectangle({x:x+w-cW+(cW-bx)/2,y:ry+(rowH-bx)/2,width:bx,height:bx,borderColor:K,borderWidth:1.3*s});
    const tx=x+qW+4*s, tw=w-qW-cW-8*s;
    const pill=(txt,size,yy)=>{ const vt=fit(F.b,txt,size,tw-10*s); const vw=F.b.widthOfTextAtSize(vt,size);
      page.drawSvgPath("M0,0 L5,3.5 L0,7 Z",{x:tx,y:yy+size*0.9,scale:size/7.5,color:K});
      page.drawRectangle({x:tx+6.5*s,y:yy-size*0.22,width:vw+4*s,height:size*1.15,color:K});
      page.drawText(vt,{x:tx+8.5*s,y:yy,size,font:F.b,color:W}); };
    if(mode==="compact"){
      const v=it.varl||it.nome; pill(v,6.6*s,top-8.4*s-pad);
      const l2=(it.varl?[it.sku,it.nome]:[it.sku]).filter(Boolean).join("  ·  ");
      page.drawText(fit(F.b,l2,5.4*s,tw),{x:tx,y:ry+2.6*s+pad,size:5.4*s,font:F.b,color:K});
    } else {
      let ty=top-3.5*s-pad;
      if(it.sku){ ty-=7.5*s; page.drawText(fit(F.m,it.sku,7.5*s,tw),{x:tx,y:ty,size:7.5*s,font:F.m,color:K}); ty-=2*s; }
      if(it.varl){ ty-=6.5*s; page.drawText(fit(F.b,it.nome,6.5*s,tw),{x:tx,y:ty,size:6.5*s,font:F.b,color:K}); }
      else { // sem variação: nome maior, em até 2 linhas
        const fs=8*s; const words=safe(it.nome).split(" "); let l1=""; while(words.length&&F.b.widthOfTextAtSize((l1+" "+words[0]).trim(),fs)<=tw) l1=(l1+" "+words.shift()).trim();
        ty-=fs; page.drawText(l1,{x:tx,y:ty,size:fs,font:F.b,color:K});
        if(words.length){ ty-=fs*1.15; page.drawText(fit(F.b,words.join(" "),fs,tw),{x:tx,y:ty,size:fs,font:F.b,color:K}); } }
      if(it.varl){ ty-=3.2*s+7*s; pill(it.varl,7*s,ty); }
    }
    top=ry;
  }
}
/* ---------- lista de empacotamento da Shopee (tabela com colunas) ---------- */
function palavras(l){ // posição estimada de cada palavra dentro da linha
  const out=[]; for(const p of l.parts){ const n=p.s.length||1; let i=0;
    for(const w of p.s.split(/(\s+)/)){ if(w.trim()) out.push({s:w,x:p.x+p.w*i/n}); i+=w.length; } }
  return out;
}
const COLS=[["n",/^(#|n|no|n[ºo°]\.?)$/],["nome",/^(nome|produto|produtos|item|descricao)$/],["var",/^variac/],["sku",/^sku/],["qtd",/^(qtd|qtde|qnt|qnt\.|quant|quantidade|qty)\.?$/]];
function parseTabela(textItems){
  const L=lines(textItems);
  const hi=L.findIndex(l=>/(produto|nome|item)/i.test(noAcc(l.text))&&/\b(qtd|qtde|qnt|quant|quantidade|qty)\b/i.test(noAcc(l.text)));
  if(hi<0) return null;
  const head=L[hi], cols=[];
  for(const w of palavras(head)){ const t=noAcc(w.s).replace(/[:.]$/,"");
    for(const [k,re] of COLS){ if(re.test(t)&&!cols.find(c=>c.k===k)){ cols.push({k,x:w.x}); break; } } }
  if(!cols.find(c=>c.k==="nome")||!cols.find(c=>c.k==="qtd")) return null;
  cols.sort((a,b)=>a.x-b.x);
  const colDe=x=>{ let c=cols[0]; for(const k of cols) if(k.x<=x+3) c=k; return c.k; };
  const rows=[]; let cur=null, ultimoY=head.y, fim=hi;
  for(let j=hi+1;j<L.length;j++){ const l=L[j];
    if(/^(sub)?total\b/i.test(noAcc(l.text))||ultimoY-l.y>Math.max(30,l.h*4)) break;
    const cel={}; for(const w of palavras(l)){ const k=colDe(w.x); cel[k]=((cel[k]||"")+" "+w.s).trim(); }
    const q=(cel.qtd||"").match(/\d+/); const n=(cel.n||"").match(/^\d+\.?$/);
    if(n||(!cols.find(c=>c.k==="n")&&q)||!cur){ cur={nome:"",var:"",sku:"",qty:null}; rows.push(cur); }
    if(q&&cur.qty==null) cur.qty=parseInt(q[0],10);
    for(const k of ["nome","var","sku"]) if(cel[k]) cur[k]=(cur[k]+" "+cel[k]).trim();
    ultimoY=l.y; fim=j;
  }
  rows.forEach(r=>{ r.nome=r.nome.replace(/^[✓✔√]?\s*\d{1,2}\.?\s+/,"").trim(); });
  const items=rows.filter(r=>r.nome).map(r=>({qty:r.qty||1,title:r.nome,variation:r.var,...classify(r.nome,r.var,r.sku)}));
  if(!items.length) return null;
  // título logo acima da tabela ("Lista de Empacotamento", nº do pedido) sai junto
  let ti=hi; while(ti>0&&hi-ti<3&&/(lista de|empacotamento|packing|pedido|order)/i.test(noAcc(L[ti-1].text))) ti--;
  const tudo=L.map(l=>l.text).join(" ");
  const sns=pedidosDe(tudo); const pedido=sns.size===1?[...sns][0]:""; // sem número único = não junta com nenhuma etiqueta
  const bloco=L.slice(ti,fim+1);
  return {top:L[ti].y+L[ti].h*1.05, x0:Math.min(...bloco.map(l=>l.x0)), x1:Math.max(...bloco.map(l=>l.x1)),
    total:items.reduce((a,b)=>a+b.qty,0), pedido, prazo:"", items};
}

/* ---------- montagem ---------- */
// Números de pedido escritos no pedaço ("Pedido: 2612...", "ID Pedido 2612... package 1", "#2612...").
function pedidosDe(txt){
  const out=new Set(); const re=/(?:pedido|#)\W{0,3}(\d{6}[A-Z0-9]{6,10})(?![A-Za-z0-9])/gi; let m;
  while((m=re.exec(txt))) out.add(m[1].toUpperCase());
  return out;
}
// A Shopee manda folha A4 com várias etiquetas (2x2). Cada pedaço do tamanho de uma etiqueta vira uma "célula".
async function lerPagina(doc,i){
  const pg=await doc.getPage(i); const tc=await pg.getTextContent();
  const vp1=pg.getViewport({scale:1}); const PW0=vp1.width, PH0=vp1.height;
  // coordenadas "em pé" (independe de rotação/origem da página): x da esquerda, y de baixo para cima
  const todos=tc.items.map(it=>{ const t=it.transform; const [vx,vy]=pdfjsLib.Util.applyTransform([t[4],t[5]],vp1.transform);
    return {str:it.str,width:it.width,h:Math.hypot(t[2],t[3])||8,x:vx,y:PH0-vy}; });
  // só divide folha tamanho A4 em pé (2x2); qualquer outro tamanho é 1 etiqueta/lista por página
  const a4=Math.abs(PW0-595)<40&&Math.abs(PH0-842)<50;
  const cruza=todos.some(t=>t.str.trim()&&t.x<PW0/2-4&&t.x+t.width>PW0/2+4);
  const nc=a4&&!cruza?2:1, nr=a4?2:1;
  const cw=PW0/nc, res=[];
  for(let c=0;c<nc;c++){
    // onde cada linha começa: na Shopee o "Checklist de carregamento" (a lista) começa logo abaixo da etiqueta
    let cortes=[...Array(nr+1)].map((_,r)=>r*PH0/nr);
    if(nr===2){ const ck=todos.filter(t=>/checklist|lista de empacotamento/i.test(t.str)&&t.x>=c*cw-1&&t.x<(c+1)*cw-1);
      if(ck.length){ const y=Math.min(...ck.map(t=>PH0-(t.y+t.h)))-10; if(y>PH0*0.3&&y<PH0*0.7) cortes[1]=y; } }
  for(let r=0;r<nr;r++){
    const x0=c*cw, top=cortes[r], ch=cortes[r+1]-cortes[r], base=PH0-top-ch;
    const sub=todos.filter(t=>t.x>=x0-1&&t.x<x0+cw-1&&t.y>=base-1&&t.y<base+ch+1&&t.str.trim())
      .map(t=>({str:t.str,width:t.width,transform:[1,0,0,t.h,t.x-x0,t.y-base]}));
    if(nc*nr>1&&!sub.length) continue;                 // pedaço vazio da folha
    const info=parsePage(sub)||parseTabela(sub);
    const textoEsp=sub.map(x=>x.str).join(" ");
    const etiqueta=/DESTINAT|REMETENTE/i.test(noAcc(textoEsp).toUpperCase())||/DESTINAT|REMETENTE/i.test(textoEsp);
    // lista sem etiqueta junto (checklist da Shopee): será juntada à etiqueta do MESMO número de pedido
    if(info&&!etiqueta) info.separada=true;
    res.push({i,r,c,pg,inteira:nc*nr===1,height:ch,cell:{x:x0,top,w:cw,h:ch},info,
      etiqueta, sns:pedidosDe(textoEsp)});
  } }
  res.sort((a,b)=>a.r-b.r||a.c-b.c);
  return res;
}
let cacheRender=null;
async function renderizar(pg){
  if(cacheRender&&cacheRender.pg===pg) return cacheRender;
  const SC=4; const vp=pg.getViewport({scale:SC});
  const cv=document.createElement("canvas"); cv.width=Math.round(vp.width); cv.height=Math.round(vp.height);
  const cx=cv.getContext("2d"); cx.fillStyle="#fff"; cx.fillRect(0,0,cv.width,cv.height);
  await pg.render({canvasContext:cx,viewport:vp}).promise;
  return cacheRender={pg,cv,cx,SC};
}
async function recorte(pg,cell,regH){ // imagem do pedaço da folha, sem as sobras brancas
  const {cv,cx,SC}=await renderizar(pg);
  const X0=Math.round(cell.x*SC), Y0=Math.round(cell.top*SC);
  const W=Math.max(1,Math.min(cv.width-X0,Math.round(cell.w*SC))), rh=Math.max(1,Math.min(cv.height-Y0,Math.round(regH*SC)));
  const px=cx.getImageData(X0,Y0,W,rh).data; let x0=W,x1=-1,y0=rh,y1=-1;
  for(let yy=0;yy<rh;yy+=2){ const row=yy*W*4; for(let xx=0;xx<W;xx+=2){ const k=row+xx*4; if(px[k]<190||px[k+1]<190||px[k+2]<190){ if(xx<x0)x0=xx; if(xx>x1)x1=xx; if(yy<y0)y0=yy; if(yy>y1)y1=yy; } } }
  if(x1<0){x0=0;x1=W-1;y0=0;y1=rh-1;}
  x0=Math.max(0,x0-4); y0=Math.max(0,y0-4); x1=Math.min(W-1,x1+4); y1=Math.min(rh-1,y1+4);
  const bw=x1-x0+1, bh=y1-y0+1; const cut=document.createElement("canvas"); cut.width=bw; cut.height=bh;
  cut.getContext("2d").drawImage(cv,X0+x0,Y0+y0,bw,bh,0,0,bw,bh);
  return {cut,cW:bw/SC,cH:bh/SC};
}
const PW=283.46, PH=425.2; // etiqueta final sempre 100 x 150 mm
async function soEtiqueta(out,P){ // pedaço sem lista: só coloca no tamanho 10x15
  const {cut,cW,cH}=await recorte(P.pg,P.cell,P.height); const m=5;
  const e=Math.min((PW-2*m)/cW,(PH-2*m)/cH); const page=out.addPage([PW,PH]);
  const img=await out.embedPng(cut.toDataURL("image/png"));
  page.drawImage(img,{x:(PW-cW*e)/2,y:PH-m-cH*e,width:cW*e,height:cH*e});
}
async function compor(out,F,P,regH,info,resumo){
  const MIN_ESCALA=0.72; // a parte da Shopee nunca fica menor que 72% (códigos de barras legíveis)
  const {cut,cW,cH}=await recorte(P.pg,P.cell,regH);
  const m=5, gap=4;
  const sb=1.25; let mode=null, need=0, esc=0;
  for(const md of ["full","compact"]){ const nd=needH(info,sb,md); const e=Math.min((PW-2*m)/cW,(PH-2*m-gap-nd)/cH);
    if(e>=MIN_ESCALA){ mode=md; need=nd; esc=e; break; } }
  const fits=!!mode; if(!fits){ mode="overflow"; esc=Math.max(MIN_ESCALA,Math.min((PW-2*m)/cW,(PH-2*m-gap-40)/cH)); }
  esc=Math.min(esc,(PW-2*m)/cW); // nunca corta as laterais da etiqueta
  const page=out.addPage([PW,PH]);
  const img=await out.embedPng(cut.toDataURL("image/png"));
  const ew=cW*esc, eh=cH*esc;
  page.drawImage(img,{x:(PW-ew)/2,y:PH-m-eh,width:ew,height:eh});
  const boxH=PH-m-eh-gap-m;                           // o quadro vai até o fim da etiqueta
  const rows=info.items.length; const extra=mode==="overflow"?0:Math.max(0,(boxH-need)/rows);
  drawBox(page,F,{x:m,y:m,w:PW-2*m,h:boxH},info,{scale:sb,mode,extra});
  info.items.forEach(it=>resumo.push([P.i,info.pedido,it.qty,it.sku,it.nome,it.varl]));
  if(fits) return 0;
  const width=PW, height=PH; const np=out.addPage([width,height]);
  const {rgb}=PDFLib; const K=rgb(0,0,0);
  const hs=Math.max(1,Math.min(2,width/200));
  np.drawText(fit(F.b,`PEDIDO ${info.pedido}`,11*hs,width-20),{x:10,y:height-22*hs,size:11*hs,font:F.b,color:K});
  if(info.prazo) np.drawText(safe(`Enviar até ${info.prazo}`),{x:10,y:height-36*hs,size:8*hs,font:F.b,color:K});
  const s2=Math.max(1,Math.min(1.8,(width-16)/260));
  const avail=height-46*hs-10; let m2="full"; if(needH(info,s2,m2)>avail) m2="compact";
  const hh=Math.min(avail,needH(info,s2,m2));
  drawBox(np,F,{x:8,y:height-46*hs-hh,w:width-16,h:hh},info,{scale:s2,mode:m2});
  return 1;
}
async function processar(file){
  const st=$("status"); st.className="status"; st.textContent="Lendo o PDF...";
  ["baixar","abrir"].forEach(id=>$(id).disabled=true); $("diagCard").hidden=true;
  const buf=new Uint8Array(await file.arrayBuffer());
  window.__original=new Blob([buf],{type:"application/pdf"}); $("original").disabled=false;
  const doc=await pdfjsLib.getDocument({data:buf.slice()}).promise;
  const srcDoc=await PDFLib.PDFDocument.load(buf);
  const out=await PDFLib.PDFDocument.create();
  const F={b:await out.embedFont(PDFLib.StandardFonts.HelveticaBold), m:await out.embedFont(PDFLib.StandardFonts.CourierBold)};
  const cel=[]; for(let i=1;i<=doc.numPages;i++) cel.push(...await lerPagina(doc,i));
  // Junta cada lista avulsa SÓ com a etiqueta que tem o MESMO número de pedido. Nada de adivinhar pela posição.
  const par=new Map(), usadas=new Set(), avisos=[];
  for(const P of cel){ if(!P.info||!P.info.separada) continue;
    const sn=P.info.pedido;
    const alvos=sn?cel.filter(q=>q.etiqueta&&!q.info&&q.sns.size===1&&q.sns.has(sn)):[];
    if(alvos.length===1&&!par.has(alvos[0])){ par.set(alvos[0],P.info); usadas.add(P); }
    else avisos.push(`Lista ${sn||"sem número de pedido"} (pág. ${P.i}): não achei a etiqueta do mesmo pedido, saiu como a Shopee mandou.`);
  }
  let feitos=0, extras=0; const resumo=[];
  for(const P of cel){
    if(usadas.has(P)) continue;
    let info=par.get(P)||(P.info&&!P.info.separada?P.info:null);
    // lista e etiqueta no mesmo pedaço: o pedaço tem que ter um único pedido, e ser o da lista
    if(info&&!par.has(P)&&(P.sns.size>1||(info.pedido&&P.sns.size===1&&!P.sns.has(info.pedido)))){
      avisos.push(`Página ${P.i}: números de pedido não conferem (${[...P.sns].join(", ")}), saiu como a Shopee mandou.`); info=null; }
    if(info&&!info.pedido&&P.sns.size===1) info.pedido=[...P.sns][0];
    if(!info||!info.items.length){
      if(P.etiqueta&&!P.info) avisos.push(`Etiqueta ${[...P.sns].join(", ")||""} (pág. ${P.i}): sem lista de produtos, conferir pela Shopee.`);
      if(P.inteira){ const [cp]=await out.copyPages(srcDoc,[P.i-1]); out.addPage(cp); } else await soEtiqueta(out,P);
      continue; }
    const regH=par.has(P)?P.height:P.height-Math.min(P.height,info.top+1);
    extras+=await compor(out,F,P,regH,info,resumo); feitos++;
  }
  cacheRender=null;
  if(!feitos&&avisos.length){ st.className="status bad"; st.textContent="Nenhuma etiqueta montada, por segurança: "+avisos.join(" | "); await diagnostico(doc); return; }
  if(!feitos){ st.className="status bad";
    st.textContent="Não encontrei a lista de produtos neste PDF. Na Shopee, escolha \"Etiqueta de Envio e Lista de Empacotamento\" em PDF. Se já escolheu, me mande o texto abaixo.";
    await diagnostico(doc); return; }
  outBytes=await out.save(); window.etiquetaUltimoPDF=outBytes;
  if(outUrl) URL.revokeObjectURL(outUrl);
  outUrl=URL.createObjectURL(new Blob([outBytes],{type:"application/pdf"}));
  st.className=avisos.length?"status bad":"status ok";
  st.textContent=`Pronto: ${feitos} etiqueta(s) ajustada(s)`+(extras?` e ${extras} etiqueta(s) extra de lista para pedidos grandes.`:".")+
    (avisos.length?` ATENÇÃO: ${avisos.length} aviso(s): `+avisos.join(" | "):"");
  ["baixar","abrir"].forEach(id=>$(id).disabled=false);
  $("resumo").innerHTML=resumo.map(r=>`<tr><td>${r[0]}</td><td>${esc(r[1])}</td><td><b>${r[2]}x</b></td><td class="sku">${esc(r[3]||"-")}</td><td>${esc(r[4])}</td><td>${esc(r[5])}</td></tr>`).join("");
  $("resumoCard").hidden=false;
  await previa(outBytes);
  await montarImpressao(outBytes);
  if(window.__autoPrint) imprimir();
}
async function diagnostico(doc){ // texto lido das 2 primeiras páginas, para ajustar a leitura
  const txt=[]; for(let i=1;i<=Math.min(2,doc.numPages);i++){ const p=await doc.getPage(i); const tc=await p.getTextContent();
    const vp=p.getViewport({scale:1}); const its=tc.items.map(it=>{ const t=it.transform; const [vx,vy]=pdfjsLib.Util.applyTransform([t[4],t[5]],vp.transform);
      return {str:it.str,width:it.width,transform:[1,0,0,Math.hypot(t[2],t[3])||8,vx,vp.height-vy]}; });
    txt.push(`--- página ${i}`); lines(its).forEach(l=>txt.push(`[${Math.round(l.x0)},${Math.round(l.y)}] ${l.text}`)); }
  $("diag").value=txt.join("\n"); $("diagCard").hidden=false;
}
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
async function previa(bytes){
  const d=await pdfjsLib.getDocument({data:bytes.slice()}).promise; const box=$("pages"); box.innerHTML="";
  const n=Math.min(d.numPages,8);
  for(let i=1;i<=n;i++){ const p=await d.getPage(i); const vp=p.getViewport({scale:2});
    const c=document.createElement("canvas"); c.width=vp.width; c.height=vp.height;
    await p.render({canvasContext:c.getContext("2d"),viewport:vp}).promise;
    const f=document.createElement("figure"); const cap=document.createElement("figcaption"); cap.textContent=`Página ${i}`;
    f.append(c,cap); box.append(f); }
  $("previewInfo").textContent=d.numPages>n?`mostrando ${n} de ${d.numPages} páginas`:`${d.numPages} página(s)`;
  $("previewCard").hidden=false;
}

/* ---------- interface ---------- */
const drop=$("drop"), inp=$("file");
drop.addEventListener("click",()=>inp.click());
drop.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();inp.click();}});
["dragenter","dragover"].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add("over");}));
["dragleave","drop"].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove("over");}));
drop.addEventListener("drop",e=>{const f=e.dataTransfer.files[0]; if(f) run(f);});
inp.addEventListener("change",()=>{const f=inp.files[0]; if(f) run(f);});
let lastName="etiquetas";
function run(f){ lastName=f.name.replace(/\.pdf$/i,""); processar(f).catch(err=>{console.error(err);$("status").className="status bad";$("status").textContent="Não consegui ler este PDF: "+err.message;}); }
$("baixar").addEventListener("click",()=>{ if(!outUrl) return; const a=document.createElement("a"); a.href=outUrl; a.download=lastName+"-bonita.pdf"; document.body.append(a); a.click(); a.remove(); });
$("abrir").addEventListener("click",()=>imprimir());
$("original").addEventListener("click",()=>{ if(!window.__original) return; const a=document.createElement("a"); a.href=URL.createObjectURL(window.__original); a.download=lastName+"-original.pdf"; document.body.append(a); a.click(); a.remove(); });

async function montarImpressao(bytes){
  const d=await pdfjsLib.getDocument({data:bytes.slice()}).promise; const area=$("printArea"); area.innerHTML="";
  for(let i=1;i<=d.numPages;i++){ const p=await d.getPage(i); const vp0=p.getViewport({scale:1});
    const sc=Math.min(4,(203/72)*1.5); const vp=p.getViewport({scale:sc});
    const c=document.createElement("canvas"); c.width=vp.width; c.height=vp.height; const x=c.getContext("2d");
    x.fillStyle="#fff"; x.fillRect(0,0,c.width,c.height); await p.render({canvasContext:x,viewport:vp}).promise;
    const img=new Image(); img.src=c.toDataURL("image/png"); img.alt=""; area.append(img); }
  await Promise.all([...area.querySelectorAll("img")].map(im=>im.decode().catch(()=>{})));
}
function imprimir(){ if($("printArea").children.length) window.print(); }

/* ---------- extensão: configurações e PDF baixado ---------- */
const hasExt=!!(window.chrome&&chrome.storage&&chrome.storage.local);
const DEF={auto:true,autoPrint:true,any:false,direto:false};
async function getCfg(){ if(!hasExt) return DEF; return Object.assign({},DEF,await chrome.storage.local.get(["auto","autoPrint","any","direto"])); }
(async()=>{
  const c=await getCfg();
  $("cfgAuto").checked=c.auto; $("cfgPrint").checked=c.autoPrint; $("cfgAny").checked=c.any; $("cfgDireto").checked=c.direto;
  [["cfgAuto","auto"],["cfgPrint","autoPrint"],["cfgAny","any"],["cfgDireto","direto"]].forEach(([id,k])=>$(id).addEventListener("change",()=>{ if(hasExt) chrome.storage.local.set({[k]:$(id).checked}); }));
  if(hasExt&&chrome.extension&&chrome.extension.isAllowedFileSchemeAccess){
    chrome.extension.isAllowedFileSchemeAccess(ok=>{ $("cfgFile").textContent= ok?"Acesso aos arquivos baixados: liberado.":"Para o modo automático funcionar, libere \"Permitir acesso a URLs de arquivo\" em chrome://extensions > Etiqueta Bonita > Detalhes."; });
  }
  const sess=new URLSearchParams(location.search).get("sess");
  if(sess&&hasExt&&chrome.storage.session){
    try{ const k="pdf_"+sess; const d=(await chrome.storage.session.get(k))[k]; if(!d) throw new Error("PDF expirou, gere de novo");
      chrome.storage.session.remove(k);
      const bin=atob(d.b64); const u8=new Uint8Array(bin.length); for(let j=0;j<bin.length;j++) u8[j]=bin.charCodeAt(j);
      window.__autoPrint=c.autoPrint; lastName=d.nome||"etiquetas-shopee";
      await processar(new File([u8],lastName+".pdf",{type:"application/pdf"}));
    }catch(err){ $("status").className="status bad"; $("status").textContent="Não consegui pegar o PDF da Shopee ("+err.message+"). Baixe o PDF e arraste aqui."; }
    return;
  }
  const qurl=new URLSearchParams(location.search).get("url");
  if(qurl){
    try{ $("status").textContent="Baixando as etiquetas do UpSeller...";
      const r=await fetch(qurl,{credentials:"include"}); if(!r.ok) throw new Error("HTTP "+r.status);
      const blob=await r.blob(); const name=decodeURIComponent(qurl.split("?")[0].split("/").pop()||"etiquetas.pdf");
      window.__autoPrint=c.autoPrint; lastName=name.replace(/\.pdf$/i,"");
      await processar(new File([blob],name,{type:"application/pdf"}));
    }catch(err){ $("status").className="status bad"; $("status").textContent="Não consegui buscar o PDF do UpSeller ("+err.message+"). Baixe o PDF e arraste aqui."; }
    return;
  }
  const dl=new URLSearchParams(location.search).get("dl");
  if(dl&&hasExt&&chrome.downloads){
    const [it]=await chrome.downloads.search({id:parseInt(dl,10)});
    if(!it){ $("status").textContent="Não achei o download."; return; }
    const path=it.filename.replace(/\\/g,"/"); const url="file://"+(path.startsWith("/")?"":"/")+encodeURI(path).replace(/#/g,"%23");
    try{
      const r=await fetch(url); if(!r.ok) throw new Error("HTTP "+r.status);
      const blob=await r.blob(); const name=path.split("/").pop();
      window.__autoPrint=c.autoPrint;
      lastName=name.replace(/\.pdf$/i,""); await processar(new File([blob],name,{type:"application/pdf"}));
    }catch(err){ $("status").className="status bad"; $("status").textContent="Não consegui abrir o PDF baixado. Libere \"Permitir acesso a URLs de arquivo\" em chrome://extensions > Etiqueta Bonita > Detalhes. ("+err.message+")"; }
  }
})();
try{ $("regras").value=localStorage.getItem("etqRegras")||""; }catch(e){}
$("regras").addEventListener("input",()=>{ try{ localStorage.setItem("etqRegras",$("regras").value); }catch(e){} });
})();
