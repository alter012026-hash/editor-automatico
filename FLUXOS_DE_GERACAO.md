# Fluxos de Geração — Editor Automático

O Editor Automático monta o episódio final a partir de uma pasta com
`clipes/`, `narracao.mp3`, `roteiro.txt` e `config.json`. O material bruto
(clipes + narração) pode vir de **dois fluxos de geração** intercambiáveis.
Nos dois casos, quem coordena é a **Lume** (assistente pessoal do Muse) e
quem monta é o Editor Automático (`montar.py --modo cinematografico`).

## Regras comuns aos dois fluxos

- **Personagens de boca fechada nos clipes** — só agindo e reagindo.
  As falas entram apenas no áudio; assim nunca há dessincronia de lábios.
- Formato vertical **9:16** para Shorts/TikTok; **16:9** só para Facebook.
- Rosto, figurino e paleta seguem a bíblia visual da série.
- Narração em português, com vozes por personagem quando há diálogo.
- Capa vertical com texto de gancho curto + nome da série e do episódio.
- O episódio só é publicado após aprovação do autor.

## Fluxo 1 — Geração pela Lume (Muse)

A Lume é o motor de geração completo, sem custo extra para o autor:

1. **Roteiro** — a Lume escreve a narração/falas do episódio.
2. **Clipes** — a Lume gera 6 clipes verticais (~10s cada) com o modelo de
   vídeo do Muse, na estética da série.
3. **Narração** — a Lume grava as vozes com a síntese de voz do Muse.
4. **Montagem** — pasta do episódio no formato do Editor Automático e
   renderização com `montar.py`.
5. **Capa e publicação** — capa gerada pela Lume; publicação no YouTube e
   TikTok após aprovação, com comentário binário de engajamento.

Limite conhecido: a geração de vídeo do Muse tem cota semanal. Quando ela
estoura, usa-se o Fluxo 2.

Validado em produção: EP. 3 de *O Último Horizonte* (27/12/2026).

## Fluxo 2 — Geração externa (Google Flow + ElevenLabs)

Usa as contas do próprio autor nas ferramentas externas, coordenadas pela
Lume:

1. **Roteiro** — a Lume escreve a narração/falas e os prompts dos clipes
   (salvos em `prompts-clipes.md` na pasta do episódio).
2. **Clipes** — gerados no **Google Flow** (conta Google do autor), um por
   um, vertical 9:16, com os prompts preparados; arquivos baixados para
   `clipes/`.
3. **Narração** — gerada no **ElevenLabs** (conta do autor), uma voz por
   personagem; áudio final salvo como `narracao.mp3`.
4. **Montagem** — idêntica ao Fluxo 1: Editor Automático renderiza o
   `final.mp4`.
5. **Capa e publicação** — idênticas ao Fluxo 1.

Validado em produção: EP. 4 de *O Último Horizonte* (27/12/2026).

## Estrutura da pasta do episódio (os dois fluxos)

```text
projetos/<serie>_epNN/
├── clipes/              # 01_*.mp4 ... 06_*.mp4 (verticais 9:16)
├── narracao.mp3         # narração/falas já mixadas
├── roteiro.txt          # texto corrido da narração
├── roteiro-falas.txt    # falas por personagem
├── prompts-clipes.md    # prompts usados (Fluxo 2) ou referência (Fluxo 1)
└── config.json          # titulo, subtitulo, chamada_final, formato "9:16",
                         # music_mood, color_grade, idioma, modelo_whisper
```

## Como escolher o fluxo

| Situação | Fluxo |
|---|---|
| Cota de vídeo do Muse disponível | **Fluxo 1** (tudo pela Lume) |
| Cota estourada ou preferência por vozes do ElevenLabs | **Fluxo 2** (Flow + ElevenLabs) |
| Rotina semanal automática | Fluxo 1, com Fluxo 2 de reserva |

---

*Sistema criado por Gabriel Gomes (autor do Editor Automático) com a Lume.*
