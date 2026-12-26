# Olhos e Maos (Visao PC) v2.0-eficiente

Agente local de visao/controlo: janelas, captura, controlos UIA, clique por nome/coordenadas, texto Unicode, teclas, abrir programa, painel visivel e log com hora.

- Escuta so `127.0.0.1:18765`, token local em `token.txt` exigido. Varios pedidos JSON-lines na mesma ligacao reutilizada.
- Corre na sessao interativa (tarefa `OlhosEMaos`, LogonType Interactive, Limited, 12h) — por SSH (sessao 0) captura/UIA falham.
- Tray sem janela: `OLHOS-MAOS-TRAY.vbs`. O menu fala JSON direto ao agente (ping/stats), sem CLI. Painel so quando atua.
- VNC: `vnc_persist.py` sessao RFB unica via tunel SSH, VNC so loopback 5900, primeiro frame completo depois incrementais.
- Instalar: `INSTALAR-OLHOS-MAOS.ps1` (Pillow; ffmpeg Gyan + yt-dlp via winget).

## Eficiencia v2

- `batch ping windows log` ou `batch --stdin` (array/JSON-lines com args): uma so ligacao, `ms` por comando + `total_ms`.
- Worker PowerShell UIA persistente (`uia-worker.ps1`, arranca com o servico, timeout 25s, um reinicio automatico): `controls`/`value` repetidos sem arrancar PowerShell novo.
- Cache curta: janelas 0.4s, controlos 2s, texto 0.8s; clique/tecla/escrita/foco/abrir limpa. Resposta marca `cached`.
- Captura: `shot [--window T|--region x0,y0,x1,y1] [--scale 0.5] [--format jpg] [--quality small] [saida]`; PNG nivel 1 por omissao.
- Foco verificado por polling ate 0.8s; clique devolve cursor + janela em primeiro plano.
- `--fast` opcional (omissao visivel/acompanhavel), `--timeout N` com erro claro, CLI UTF-8, `stats` (pedidos, cache hits, chamadas/reinicios UIA, pid do worker).

CLI: `[--timeout N] [--fast] ping|stats|windows|shot|controls T|value T|focus T|click-name T Nome|click-xy X Y|type texto|key enter|open prog|log|batch ...`

Sem rede externa, sem passwords, sem apagar/alterar config sem utilizador. Nao atua em ecra de bloqueio/UAC.
