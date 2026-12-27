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
