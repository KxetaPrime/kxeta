const q=location.search.replace(/[?&]de=shopee/,"");
const p=new URLSearchParams(location.search);
if(p.get("de")==="shopee") document.getElementById("txt").textContent="A Shopee abriu as etiquetas. Gerar com o quadro de conferência e imprimir?";
document.getElementById("g").onclick=()=>chrome.runtime.sendMessage({gerar:q});
document.getElementById("n").onclick=()=>window.close();
document.addEventListener("keydown",e=>{if(e.key==="Enter")document.getElementById("g").click(); if(e.key==="Escape")window.close();});
