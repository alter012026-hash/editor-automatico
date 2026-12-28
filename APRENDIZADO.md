# Modo Aprendizado — Editor Automático

A cada geração, o sistema registra o que aconteceu, aprende com o resultado
e ajusta os próximos episódios para montar **mais rápido** e sincronizar
**melhor**. É a base para transformar o Editor Automático em SaaS: cada
usuário e cada série acumulam um perfil próprio de montagem.

## Como funciona

1. **Registro por geração** — toda renderização grava uma entrada em
   `aprendizado/geracoes.jsonl` com: série, episódio, fluxo usado
   (Lume ou Flow+ElevenLabs), duração da narração, número e duração dos
   clipes, modo de montagem, tempo de renderização, parâmetros de
   sincronização usados e o veredito do autor (aprovado / rejeitado + motivo).
2. **Perfil da série** — `aprendizado/perfil-<serie>.json` guarda os
   parâmetros que funcionaram: ritmo médio de fala, duração ideal de cena,
   volume de trilha e ducking, estilo de legenda, mood musical e
   correções aprendidas (ex.: "personagens de boca fechada").
3. **Ajuste automático** — antes de montar um episódio novo, o sistema lê
   o perfil da série e aplica os parâmetros aprendidos no `config.json`,
   em vez de começar do padrão genérico.
4. **Velocidade** — o registro de tempos por etapa (transcrição,
   sincronização, render) mostra onde o gargalo está; cache de transcrição
   e de análise de clipes é reaproveitado entre gerações do mesmo episódio.
5. **Veredito do autor fecha o ciclo** — aprovação reforça os parâmetros;
   rejeição com motivo vira regra nova no perfil (foi assim que nasceu a
   regra "boca fechada, fala só no áudio", após a rejeição do EP. 2
   refeito em 27/12/2026).

## Estrutura

```text
aprendizado/
├── geracoes.jsonl          # uma linha por geração (append-only)
├── perfil-<serie>.json     # parâmetros aprendidos por série
└── regras.md               # regras aprendidas com rejeições e aprovações
```

## Caminho para SaaS

- **Multi-tenant**: cada cliente tem seu perfil por série; o aprendizado de
  um não vaza para o outro.
- **Planos**: geração pela Lume (Fluxo 1) ou com as contas do cliente
  (Fluxo 2 — Google Flow + ElevenLabs).
- **Métricas de qualidade**: tempo de montagem, taxa de aprovação na
  primeira versão e precisão de sincronização viram o painel do produto.
- **Fila de renderização**: episódios entram numa fila; o perfil aprendido
  reduz retrabalho e tempo de máquina por episódio.

---

*Modo Aprendizado criado por Gabriel Gomes com a Lume, 27/12/2026.*
