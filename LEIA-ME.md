# Editor Automático v2.0

Sistema completo de **edição, sincronização inteligente e renderização** de episódios e vídeos narrados (9:16, 16:9, 1:1, 4:5), com **interface web moderna** e **motor PyAV integrado** (não exige instalar FFmpeg externamente!).

## Como iniciar (1 clique)
- **Windows:** dê duplo clique em **`INICIAR_STUDIO.bat`**
- **Terminal:** `python iniciar_studio.py`

A interface abrirá automaticamente em `http://127.0.0.1:8765` com um **episódio demonstrativo completo** (`demo_ep01`) pronto para testar, editar, sincronizar e exportar.

## Instalação (uma vez)
```bash
pip install -r requisitos.txt
```
> Requisitos: Python 3.10+. O motor de vídeo usa **PyAV** (`libx264` + `aac`) embutido — funciona mesmo sem `ffmpeg.exe` no PATH.

## Principais recursos

### Interface Moderna & Intuitiva
- Preview composto em tempo real (vídeo sincronizado + Ken Burns + color grading + legendas animadas word-by-word + título + etiquetas + barra de progresso + CTA final)
- Timeline multi-faixa interativa (Cenas redimensionáveis por arraste, Legendas, Waveform real da narração com marcadores de pausa, Trilha com curva de ducking e marcadores SFX)
- Guias de zona segura para Reels / Shorts / TikTok
- Inspetor contextual de cena com preview instantâneo de SFX via Web Audio API
- Undo/Redo (`Ctrl+Z` / `Ctrl+Y`), atalhos de teclado (`Espaço`, `S`, `←/→`, `Delete`, `Ctrl+S`)

### Motor de Inteligência de Cenas & Áudio
- **4 modos de sincronização:** `Narrativo IA`, `Cronológico Preciso`, `Ritmo Dinâmico` e `Cinematográfico`
- **Análise visual automática dos clipes:** curva de movimento, nitidez, brilho, contraste, paleta dominante, humor visual e remoção de frames pretos
- **Otimização de ponto de entrada (`inicio_no_clipe`):** escolhe o trecho mais dinâmico de cada clipe alinhado à intensidade dramática da frase
- **Análise semântica PT-BR:** detecta tom (abertura, tensão, ação, revelação, clímax, calma, encerramento), intensidade emocional, palavras-chave e sugestões de etiquetas
- **Auto-direção cinematográfica:** varia câmera (`zoom_in`, `zoom_out`, `pan_left`, `pan_right`), transições (`dissolve`, `fade_preto`, `flash_branco`, `zoom_punch`, `slide_esq`, `blur_rapido`), color grading e efeitos sonoros com cooldown anti-poluição
- **Diagnóstico de Sincronização (0–100):** audita ritmo, alinhamento com pausas, risco de slow-mo/congelamento, variedade e musicalidade, com correções aplicáveis em **1 clique**
- **Mixagem inteligente:** 4 trilhas sintetizadas integradas (`Épico Grave`, `Suspense Pulsante`, `Mistério Etéreo`, `Ação & Ritmo`), 7 efeitos sonoros (`impacto`, `whoosh`, `riser`, `vento`, `pulso`, `flash`, `grave`), sidechain ducking suave e normalização broadcast

## Compatibilidade CLI clássica
O modo linha de comando e arrastar-e-soltar (`MONTAR_Windows.bat`) continuam funcionando:
```bash
python montar.py caminho/ep01
python montar.py caminho/ep01 --modo ritmo_dinamico --resincronizar
python montar.py caminho/ep01 --rascunho
```
Todos os arquivos clássicos (`cenas.csv`, `legendas.json`, `config.json`, `roteiro.txt`, `final.mp4`) continuam 100% compatíveis.
