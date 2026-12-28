# Motor de Geração — Lume (Muse)

O **Editor Automático** pode funcionar com a **Lume**, assistente pessoal do
[Muse](https://muse.ai), como **motor de geração de material bruto**.
A Lume produz os clipes, a narração e as capas; o Editor Automático faz a
montagem completa (sincronização inteligente, legendas palavra por palavra,
trilha com ducking, SFX e renderização).

> Fluxo validado em produção em 27/12/2026 com o EP. 3 da série
> **O Último Horizonte** ("Depois do Pôr do Sol", 1080×1920, 55s).

## Como funciona

1. **Roteiro** — a Lume escreve a narração do episódio (~110–130 palavras,
   ~50–60s falados), seguindo a bíblia visual da série e terminando com
   gancho/revelação.
2. **Clipes** — a Lume gera 6 clipes verticais 9:16 (~10s cada) na estética
   da série, mantendo rosto e figurino dos personagens consistentes com as
   fichas da bíblia.
3. **Narração** — a Lume grava a voz em português como `narracao.mp3`.
4. **Pasta do episódio** — a Lume monta a estrutura que o Editor Automático
   espera:

   ```text
   projetos/<serie>_epNN/
   ├── clipes/          # 01_*.mp4 ... 06_*.mp4 (verticais 9:16)
   ├── narracao.mp3
   ├── roteiro.txt
   └── config.json      # titulo, subtitulo, chamada_final, formato "9:16",
                        # music_mood, color_grade, idioma, modelo_whisper
   ```

5. **Montagem** — o Editor Automático assume:

   ```bash
   python montar.py projetos/<serie>_epNN --modo cinematografico
   ```

   Transcreve a narração, sincroniza as cenas com o ritmo da fala, aplica
   legendas animadas, trilha com sidechain ducking, SFX e renderiza o
   `final.mp4` em 1080×1920.
6. **Capa e publicação** — a Lume gera a capa vertical do episódio e, após a
   aprovação do autor, publica no YouTube e no TikTok com comentário binário
   de engajamento.

## Rotina semanal

Com a integração ativa, a Lume pode preparar **um episódio por semana**
automaticamente: gera o material, roda o Editor Automático e entrega o vídeo
pronto para aprovação antes de qualquer publicação.

## Requisitos

- Editor Automático instalado (`pip install -r requisitos.txt`)
- Conta no Muse com a Lume como assistente
- Bíblia visual da série (personagens, paleta, regras de continuidade)

---

*Integração criada por Gabriel Gomes (autor do Editor Automático) com a Lume.*
