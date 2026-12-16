# RaceHub — API + Bot F1 🏎️

API em FastAPI que alimenta um Bot do Telegram com notícias e informações da Fórmula 1, incluindo previsão de vencedor com modelo Random Forest.

## O que o projeto faz

- **Notícias:** Google Notícias, ESPN, ge.globo e Motorsport UOL, sem repetição e da mais nova para a mais antiga.
- **Dados do campeonato:** calendário, resultados e classificação vindos da ESPN, Jolpica (Ergast) e OpenF1.
- **Ao vivo:** posições da sessão em andamento, com avisos automáticos no Telegram.
- **Resumo com LLM:** junta tudo, reescreve com Google Gemini ou Ollama Cloud e envia por Telegram/e-mail.
- **Previsão de vencedor (em construção):** o modelo Random Forest ainda não foi treinado; por enquanto a API devolve a pole position como favorita.

## Fontes

| Fonte | Usada para | Observação |
|-------|------------|------------|
| ESPN | calendário, resultados, classificação, ao vivo, notícias | API do próprio site, sem documentação oficial |
| Jolpica | resultados com tempos e pontos, equipes | não publica treinos |
| OpenF1 | treinos, direção de prova | o plano gratuito libera cada sessão ~30 min após o fim |
| Google Notícias | notícias | os termos do feed RSS só permitem uso pessoal e não comercial |
| ge.globo, Motorsport UOL | notícias | |

Uma fonte só informa resultado quando tem o resultado real daquela sessão; caso contrário devolve vazio.

## LLM

`LLM_PROVIDER` define a ordem de tentativa; se a primeira falhar ou estourar a cota, usa a seguinte. Sem nenhuma disponível, vai a mensagem bruta.

- **Gemini:** crie a chave em https://aistudio.google.com/apikey. O plano gratuito tem limite de uso, e o Google pode usar os textos enviados para melhorar os produtos dele.
- **Ollama Cloud:** crie a chave em https://ollama.com/settings/keys.

## Bot do Telegram

- `/news` — últimas notícias
- `/live` — sessão ao vivo; `/live on` avisa início, trocas no top 3, parciais a cada 10 voltas e fim; `/live off` desliga
- `/race` — corrida desta semana ou próxima corrida
- `/quali` — resultado da qualificação
- `/standings` — classificação do campeonato
- `/driver <nome>` — info sobre um piloto (ex: `/driver Bortoleto`)
- `/drivers` — pilotos em foco
- `/help` — ajuda

As inscrições do `/live on` ficam em memória: se o servidor reiniciar, é preciso ativar de novo.

## Endpoints principais

| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/weekend/next` | Próxima corrida |
| GET | `/weekend/schedule` | Calendário completo |
| GET | `/weekend/live` | Sessão ao vivo |
| GET | `/weekend/news?limit=8` | Últimas notícias |
| GET | `/weekend/standings` | Classificação do campeonato |
| GET | `/weekend/preview?session_type=race` | Texto que iria para a LLM |
| POST | `/weekend/notify` | Gera o resumo e envia (exige header `X-API-Key`) |
| POST | `/prediction/winner` | Previsão do vencedor |
| POST | `/prediction/build-dataset` | Gera dataset para treinar o modelo |

Docs interativas: `http://127.0.0.1:8000/docs`

## Como rodar

```bash
cp .env.example .env  # preencha TELEGRAM_BOT_TOKEN, GEMINI_API_KEY e/ou OLLAMA_API_KEY, NOTIFY_API_KEY etc.
uv sync
uv run uvicorn app.main:app --reload
uv run pytest
```

Enviar o resumo da corrida:

```bash
curl -X POST http://127.0.0.1:8000/weekend/notify \
  -H "X-API-Key: $NOTIFY_API_KEY" -H "Content-Type: application/json" \
  -d '{"session_type": "race"}'
```

## Stack

FastAPI, httpx, Google Gemini / Ollama Cloud, Telegram Bot API.
