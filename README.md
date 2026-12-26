# Olhos e Maos (Visao PC)

Agente local de visao/controlo: janelas, captura PNG, controlos UIA, clique por nome/coordenadas, texto Unicode, teclas, abrir programa, painel visivel e log com hora.

- Escuta so `127.0.0.1:18765`, token local em `token.txt` exigido.
- Corre na sessao interativa (tarefa `OlhosEMaos`, LogonType Interactive, Limited, 12h) — por SSH (sessao 0) captura/UIA falham.
- Tray sem janela: `OLHOS-MAOS-TRAY.vbs` (Ligar/Desligar/log). Painel so quando atua.
- VNC: `vnc_persist.py` sessao RFB unica via tunel SSH, VNC so loopback 5900, primeiro frame completo depois incrementais.
- Instalar: `INSTALAR-OLHOS-MAOS.ps1` (Pillow; ffmpeg Gyan + yt-dlp via winget).

CLI: `ping|windows|shot [--window T|--region x0,y0,x1,y1]|controls T|value T|focus T|click-name T Nome|click-xy X Y|type texto|key enter|open prog|log`

Sem rede externa, sem passwords, sem apagar/alterar config sem utilizador. Nao atua em ecra de bloqueio/UAC.
