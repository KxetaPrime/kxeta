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
