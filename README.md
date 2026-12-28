# Editor Automático v2.0

Sistema completo de **edição, sincronização inteligente e renderização automática de vídeos narrados** (`9:16`, `16:9`, `4:5`, `1:1`), com interface web moderna, timeline multi-faixa interativa, motor de inteligência semântica/visual e renderização H.264/AAC integrada via **PyAV** (sem precisar instalar FFmpeg externamente).

## Início rápido

```bash
pip install -r requisitos.txt
python iniciar_studio.py
```

No Windows, você também pode abrir diretamente com **`INICIAR_STUDIO.bat`**.  
A interface abrirá em `http://127.0.0.1:8765` com um episódio demonstrativo criado automaticamente na primeira execução.

## Recursos principais

- **Interface Web Moderna:** preview composto em tempo real, guias de zona segura (Reels/Shorts/TikTok), timeline multi-faixa com arraste de cortes e snap magnético em pausas, waveform real, curva de sidechain ducking, undo/redo e atalhos de teclado.
- **Motor de Inteligência de Cenas:**
  - 4 modos: `Narrativo IA`, `Cronológico Preciso`, `Ritmo Dinâmico` e `Cinematográfico`
  - Análise visual automática dos clipes (curva de movimento, nitidez, brilho, cor dominante, remoção de frames pretos)
  - Análise semântica do roteiro PT-BR/EN (tom, intensidade dramática, palavras-chave, etiquetas)
  - Auto-direção de câmera (Ken Burns variado), transições, color grading e SFX com cooldown
  - Diagnóstico de Sincronização (0–100) com correções em 1 clique
- **Motor de Áudio Integrado:** 4 trilhas sintetizadas, 7 efeitos sonoros procedurais (com preview Web Audio API), sidechain ducking suave e normalização broadcast.
- **Renderização MP4 Self-Contained:** exportação H.264/AAC em **Final HD (1080p)** ou **Rascunho Rápido**, progresso em tempo real via SSE e exportação de legendas `.srt`/`.vtt` e `cenas.csv`.
- **CLI Clássico:**
  ```bash
  python montar.py caminho/ep01
  python montar.py caminho/ep01 --modo ritmo_dinamico --resincronizar
  python montar.py caminho/ep01 --rascunho
  ```

## Estrutura

```text
editor-automatico/
├── studio/
│   ├── media_engine.py   # PyAV probe, decode, waveform, análise visual
│   ├── audio_fx.py       # Pausas, batidas, trilhas/SFX sintetizados, mixagem
│   ├── intelligence.py   # Análise semântica, sync inteligente, diagnóstico 0-100
│   ├── renderer.py       # Renderizador H.264/AAC com Ken Burns, transições e legendas
│   ├── project.py        # Gerenciamento de episódios, cache e gerador demo
│   ├── server.py         # API FastAPI + streaming Range + SSE
│   └── web/              # Interface web moderna (HTML/CSS/JS ES Modules)
├── fontes/               # Montserrat variável (OFL)
├── iniciar_studio.py     # Launcher web
├── INICIAR_STUDIO.bat    # Launcher Windows 1 clique
├── montar.py             # CLI compatível
├── MONTAR_Windows.bat    # Drag-and-drop Windows
└── requisitos.txt
```

## Motor de geração com a Lume (Muse)

A **Lume**, assistente pessoal do Muse, pode ser o motor de geração do
Editor Automático: ela produz os clipes, a narração e as capas, e o Editor
Automático faz a montagem completa. Fluxo validado em produção com a série
**O Último Horizonte**. Detalhes em [GERACAO_COM_LUME.md](GERACAO_COM_LUME.md).

## Fluxos de geração

O material bruto (clipes + narração) pode vir de dois fluxos
intercambiáveis, ambos coordenados pela Lume e montados pelo Editor
Automático: **Fluxo 1**, geração completa pela Lume (Muse), e **Fluxo 2**,
geração externa com Google Flow (clipes) + ElevenLabs (narração) nas contas
do autor. Regras comuns, estrutura da pasta do episódio e como escolher:
[FLUXOS_DE_GERACAO.md](FLUXOS_DE_GERACAO.md).

## Modo Aprendizado

Cada geração é registrada e alimenta um perfil por série com os parâmetros
que funcionaram, para montar mais rápido e sincronizar melhor a cada
episódio — base para o futuro SaaS. Detalhes em
[APRENDIZADO.md](APRENDIZADO.md).
