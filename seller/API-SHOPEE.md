# O que a API da Shopee permite para o Nova Prime Seller

Conferido na documentação oficial (open.shopee.com, API v2). Todos os itens abaixo aceitam app do tipo
**Seller In House System**, que é o tipo do nosso app.

| Para quê | Endpoint | Observação |
|---|---|---|
| Pedidos novos e detalhes | `order/get_order_list`, `order/get_order_detail` | Já usado pelo ERP. |
| Organizar envio (1 ou vários) | `logistics/ship_order`, `logistics/mass_ship_order` | O `mass_` organiza em lote. |
| Etiqueta oficial | `create_shipping_document` → `get_shipping_document_result` → `download_shipping_document` | Tipos: `NORMAL_AIR_WAYBILL`, `THERMAL_AIR_WAYBILL` (térmica), `*_JOB_*`, `THERMAL_UNPACKAGED_LABEL`. |
| Etiqueta em lote | `create_shipping_document_job` → `get_shipping_document_job_status` → `download_shipping_document_job` | — |
| **Etiqueta própria (layout nosso)** | `logistics/get_shipping_document_data_info` | Devolve os dados da etiqueta "para AWB de design próprio", com nome e endereço do comprador **em imagem**. Funciona sem PII: é a "etiqueta bonita" direto do ERP. |
| **Enviar a NF-e para a Shopee** | `order/upload_invoice_doc` | Só PH e BR. Aceita arquivo pdf, jpeg, png ou xml. |
| Baixar a NF-e enviada | `order/download_invoice_doc` | — |
| Avisos na hora (webhook) | `order_status_push`, `order_trackingno_push`, `shipping_document_status_push` | Em vez de consultar a cada 2 minutos. |
| Configurar o webhook | `push/set_app_push_config`, `push/get_lost_push_message` | — |

## Situação do app e decisões (08/12/2026)

- O app é **Seller In House System** e está em **Developing**, com o Go Live em análise. O Test Partner ID é **1257931**. O Live Partner ID só aparece depois da aprovação.
- Existe uma **loja sandbox BR**, shop_id **228043712**. Para entrar no Seller Center dela, use o botão "Login Seller Center" no console.
- **Permissões:** os módulos order, logistics, payment, product, returns e push aceitam o nosso tipo de app. O limite real é por país ou tipo de loja: nada de CB, Mart ou Instant.
- **NF-e:** a etiqueta já sai com "DANFE SIMPLIFICADO" (NF e série 101). Isso mostra que a loja usa o **emissor de NF-e da própria Shopee**. Com esse emissor, a API **recusa** o `upload_invoice_doc`. Por isso o ERP **não emite nem envia NF-e**: ela continua automática pela Shopee.
- **Dados do comprador no Brasil:**
  - Vendedor CPF: só o endereço, e só nos status READY_TO_SHIP, PROCESSED e devolução.
  - Vendedor CNPJ: nome, endereço e CPF.
  - Para imprimir a etiqueta isso não importa: a etiqueta oficial e o `get_shipping_document_data_info` trazem tudo.
- **Webhook:** não existe "pedido novo" separado. O pedido novo chega pelo `order_status_push` (code 3); o rastreio pelo `order_trackingno_push` (4); a etiqueta pelo `shipping_document_status_push` (15). O webhook exige uma URL pública HTTPS, por isso a v1 do ERP consulta a Shopee a cada 2 minutos.
- **Etiqueta:**
  - Fluxo obrigatório: `create_shipping_document`, depois `get_shipping_document_result` até READY, depois `download_shipping_document`.
  - Use `THERMAL_AIR_WAYBILL`.
  - Não existe parâmetro de tamanho de papel.
  - Erros a tratar: `shipping_document_should_print_first`, `download_later`, `package_can_not_download_together`.
- **Lote (canal Padrão BR 90003):** `batch_ship_order`, `mass_ship_order` e `create_shipping_document_job`.
