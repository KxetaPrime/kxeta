// Ponte entre a página da Shopee e a extensão: recebe o PDF capturado e avisa a extensão.
(function(){
  const b64=u8=>{ let s=""; for(let i=0;i<u8.length;i+=0x8000) s+=String.fromCharCode.apply(null,u8.subarray(i,i+0x8000)); return btoa(s); };
  const enviar=(u8)=>chrome.runtime.sendMessage({pdfShopee:b64(u8),nome:"etiquetas-shopee-"+new Date().toISOString().slice(0,16).replace(/[-:T]/g,"")});
  window.addEventListener("message",ev=>{
    const d=ev.data; if(!d||d.__etqBonita!=="pdf"||!d.buf) return;
    enviar(new Uint8Array(d.buf));
  });
  // Se o PDF aparece num <iframe>/<embed> com endereço normal, a extensão busca ele.
  const pedidos=new Set();
  function olhar(){
    document.querySelectorAll("iframe[src],embed[src],object[data]").forEach(el=>{
      const u=el.src||el.data; if(!u||!/^https:/.test(u)||pedidos.has(u)) return;
      if(!/\.pdf(\?|#|$)|pdf|awb|waybill|document/i.test(u)) return;
      pedidos.add(u); chrome.runtime.sendMessage({pdfUrlShopee:u});
    });
  }
  if(window===window.top){ new MutationObserver(olhar).observe(document.documentElement,{childList:true,subtree:true}); setTimeout(olhar,1500); }
})();
