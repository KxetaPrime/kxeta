# Nova Prime Seller

Sistema próprio para os pedidos da Shopee:

1. **Recebe os pedidos.**
2. **Organiza o envio.** Pode ser coleta ou postagem.
3. **Baixa e imprime a etiqueta sozinho.**
4. **Mostra tudo numa tela LCD.** O leitor de código de barras marca o pedido como embalado, o que evita embalar duas vezes.

```
 Shopee API ──► SERVIDOR (FastAPI + SQLite)            RASPBERRY PI
                 • busca pedidos a cada 2 min           • agente_impressao.py → impressora
                 • organiza envio + baixa etiqueta ◄──  • Chromium em tela cheia (painel)
                 • painel web e API                     • leitor de código de barras (USB)
```

> **NF-e:** este sistema não emite nota. A Shopee só libera os dados do comprador (CPF e endereço) para apps com PII. Use o Robô de Notas do Fluv Hub, o Bling ou o UpSeller para a NF-e.

## 1. Servidor

Requisitos: Linux e Python 3.10 ou mais novo.

```bash
cd kxeta/seller
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

Crie o arquivo `/etc/nova-seller.env`. Ele guarda as chaves, por isso **nunca** o coloque no GitHub.

```
SHOPEE_AMBIENTE=live              # ou test (sandbox)
SHOPEE_PARTNER_ID=...
SHOPEE_PARTNER_KEY=...
SHOPEE_TEST_PARTNER_ID=...        # só para o sandbox
SHOPEE_TEST_PARTNER_KEY=...
SHOPEE_REDIRECT_URL=https://kxetaprime.github.io
SELLER_TOKEN_AGENTE=uma-senha-longa-qualquer
SELLER_PASTA_DADOS=/var/lib/nova-seller
SELLER_MODO_ENVIO=auto            # auto | pickup (coleta) | dropoff (postagem)
SELLER_NOME_REMETENTE=Seu Nome    # exigido na postagem
SELLER_HORAS_URGENTE=24
SELLER_ORGANIZAR_ENVIO=1          # 0 = só imprime pedidos já organizados na Central
```

Serviço systemd em `/etc/systemd/system/nova-seller.service`. Troque `usuario` pelo seu usuário.

```
[Unit]
Description=Nova Prime Seller
After=network-online.target

[Service]
User=usuario
WorkingDirectory=/home/usuario/kxeta/seller
EnvironmentFile=/etc/nova-seller.env
ExecStart=/home/usuario/kxeta/seller/.venv/bin/uvicorn nova_seller.app:app --host 0.0.0.0 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
```

Depois de criar o arquivo, ative o serviço:

```bash
sudo mkdir -p /var/lib/nova-seller && sudo chown usuario /var/lib/nova-seller
sudo systemctl daemon-reload && sudo systemctl enable --now nova-seller
```

### Autorizar a loja (uma vez só)

1. Abra `http://IP-DO-SERVIDOR:8000/autorizar`.
2. Clique no link e entre com o login da loja.
3. A Shopee abre o endereço de redirecionamento. Copie o endereço inteiro da barra do navegador, cole na página e conclua.

Depois disso o token é renovado sozinho.

## 2. Raspberry Pi

### Impressora

Ligue a impressora pelo USB e cadastre no CUPS:

```bash
sudo apt install -y cups python3-requests
sudo usermod -aG lpadmin $USER
```

Para cadastrar, abra `http://localhost:631`, vá em Administration e depois em Add Printer. Térmica que entende ZPL (Zebra, Elgin L42 e parecidas) deve ser cadastrada como **Raw**. Depois confira o nome da impressora:

```bash
lpstat -p
```

### Agente de impressão

Crie `/etc/systemd/system/nova-impressao.service`:

```
[Unit]
Description=Nova Prime - impressão de etiquetas
After=network-online.target

[Service]
User=pi
Environment=SELLER_SERVIDOR=http://IP-DO-SERVIDOR:8000
Environment=SELLER_TOKEN_AGENTE=a-mesma-senha-do-servidor
Environment=SELLER_IMPRESSORA=nome-do-lpstat
ExecStart=/usr/bin/python3 /home/pi/kxeta/seller/raspberry/agente_impressao.py
Restart=always

[Install]
WantedBy=multi-user.target
```

Depois ative:

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now nova-impressao
```

### Tela LCD e leitor de código de barras

O leitor USB funciona como teclado, então não precisa instalar nada para ele. Para abrir o painel em tela cheia quando o Pi ligar, crie `~/.config/autostart/painel.desktop` com:

```
[Desktop Entry]
Type=Application
Name=Painel
Exec=chromium-browser --kiosk --noerrdialogs --disable-infobars --autoplay-policy=no-user-gesture-required "http://IP-DO-SERVIDOR:8000/?t=a-mesma-senha-do-servidor"
```

Como o painel usa o leitor:

- **Bipou a etiqueta depois de embalar:** aparece a faixa verde e toca um bip curto.
- **Bipou o mesmo pedido de novo:** aparece o alerta vermelho "JÁ EMBALADO às HH:MM".
- **Pedido cancelado:** aparece o alerta "NÃO ENVIAR".

A tela alterna sozinha entre a **fila de embalagem** (40 s) e os **resultados do dia** (15 s): pedidos, faturamento, ticket médio, mais vendido e o gráfico dos 7 dias.

## Radar de oportunidades

Página `http://IP-DO-SERVIDOR:8000/radar` (para alterar termos, abra com `?t=SUA_SENHA`).

Usa a API de Afiliados da Shopee. Coloque nas variáveis do servidor:

```
SHOPEE_AFF_APP_ID=...
SHOPEE_AFF_SECRET=...
SELLER_MINHA_LOJA=Nova-Tecnologia   # para mostrar a nossa posição em cada busca
SELLER_RADAR_HORAS=24               # de quanto em quanto tempo varrer
```

Uma vez por dia o radar busca os 50 mais vendidos de cada termo vigiado e guarda a foto.
Da segunda varredura em diante ele compara as fotos e mostra:

- **Melhores oportunidades**: termos com mais vendas por dia, preço típico, se um vendedor domina, nossa posição;
- **Produtos em alta**: os que mais venderam por dia;
- **Palavras** que aparecem nos títulos de quem mais vende (use no título);
- **Concorrentes** que mais aparecem nos nossos termos;
- **Termos novos descobertos** nos títulos de quem vende bem, para aprovar com um clique.

Ele começa com uns 30 nichos de impressão 3D (porta ampolas, chaveiro religioso, organizador de
esmaltes, suporte de Alexa...). Dá para pausar ou adicionar termos na própria página.

### Próximas etapas (escritório virtual)

1. **Radar** (pronto): acha produtos e palavras que vendem.
2. **Agente de títulos**: compara nossos anúncios com as palavras do radar e sugere título; só aplica com aprovação.
3. **Agente de tráfego**: lê o Shopee Ads (precisa do app aprovado na Shopee) e propõe ligar/aumentar
   anúncio que vende com ROAS bom e pausar o que gasta sem vender, sempre com limite de gasto e aprovação.
4. **Cadastro**: produto novo entra com fotos e o sistema monta título, descrição e preço a partir do radar.

## 3. Testes

### Sandbox da Shopee (loja de teste)

Rode no servidor ou no seu PC, com as chaves de **teste** nas variáveis `SHOPEE_TEST_PARTNER_ID` e `SHOPEE_TEST_PARTNER_KEY`:

```bash
cd seller
python3 sandbox_teste.py link                  # abra o link e entre com a loja de teste
python3 sandbox_teste.py token "URL-QUE-ABRIU" # cole o endereço com code e shop_id
python3 sandbox_teste.py produto               # só se a loja não tiver produto (o Seller Center do sandbox não sobe foto)
python3 sandbox_teste.py ciclo                 # lista, organiza o envio e baixa a etiqueta
```

Os dados do teste ficam em `~/nova-seller-sandbox`, separados da loja real. O sistema usa a etiqueta
`THERMAL_AIR_WAYBILL` quando a Shopee oferece (mude com `SELLER_TIPO_ETIQUETA`).

### Testes automáticos

```bash
cd seller && pip install pytest && pytest -q
```

Os testes usam uma Shopee falsa, por isso não chamam a API de verdade.
