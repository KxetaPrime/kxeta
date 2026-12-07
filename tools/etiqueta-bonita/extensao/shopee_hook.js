// Roda DENTRO da página de impressão da Shopee: pega o PDF de etiquetas quando a página carrega.
(function(){
  if(window.__etqBonitaHook) return; window.__etqBonitaHook=true;
  const vistos=new Set();
  async function talvezPdf(blob,origem){
    try{
      if(!blob||blob.size<800) return;
      const buf=await blob.arrayBuffer(); const u8=new Uint8Array(buf);
      if(!(u8[0]===0x25&&u8[1]===0x50&&u8[2]===0x44&&u8[3]===0x46)) return; // "%PDF"
      const chave=u8.length+":"+u8.slice(200,232).join(",");
      if(vistos.has(chave)) return; vistos.add(chave);
      window.postMessage({__etqBonita:"pdf",buf,origem},"*",[buf]);
    }catch(e){}
  }
  const coURL=URL.createObjectURL;
  URL.createObjectURL=function(obj){ if(obj instanceof Blob) talvezPdf(obj,"blob"); return coURL.apply(this,arguments); };
  const f0=window.fetch;
  window.fetch=async function(){ const r=await f0.apply(this,arguments);
    try{ const ct=(r.headers.get("content-type")||"").toLowerCase();
      const tam=+(r.headers.get("content-length")||0); if((ct.includes("pdf")||ct.includes("octet-stream"))&&tam<30e6) r.clone().blob().then(b=>talvezPdf(b,"fetch")); }catch(e){}
    return r; };
  const op=XMLHttpRequest.prototype.open, sd=XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send=function(){
    this.addEventListener("load",()=>{ try{
      const r=this.response;
      if(r instanceof Blob) talvezPdf(r,"xhr");
      else if(r instanceof ArrayBuffer) talvezPdf(new Blob([r]),"xhr");
    }catch(e){} });
    return sd.apply(this,arguments); };
  XMLHttpRequest.prototype.open=op;
})();
