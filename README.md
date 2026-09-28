# RaceHub — API + Bot F1 🏎️

API em FastAPI que alimenta um Bot do Telegram com notícias e informações da Fórmula 1, incluindo previsão de vencedor com modelo Random Forest.

## O que o projeto faz

- **Notícias e fim de semana de corrida:** busca dados de múltiplas fontes (Jolpica/Ergast, ESPN, ge.globo, OpenF1, Motorsport.com/UOL), sintetiza com LLM (Ollama Cloud) e envia via Telegram/e-mail.
- **Bot do Telegram:** sobe junto com a API (polling) e responde comandos.
- **Previsão Random Forest:** modelo que prevê o vencedor da corrida, consultável pela API e pelo bot.

Não faz mais parte do escopo: dashboard, autenticação/login, CRUD de pilotos/equipes, estatísticas gerais.

## Bot do Telegram

Comandos:

- `/news` — últimas notícias
- `/race` — corrida desta semana ou próxima corrida
- `/quali` — grid da qualificação
- `/driver <nome>` — info sobre um piloto (ex: `/driver Bortoleto`)
- `/drivers` — pilotos em foco
- `/predict` — previsão do vencedor (Random Forest)
- `/help` — ajuda

## Endpoints principais

| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/weekend/next` | Próxima corrida |
| GET | `/weekend/schedule` | Calendário completo |
| GET | `/weekend/news?limit=8` | Últimas notícias |
| GET | `/weekend/standings` | Classificação do campeonato |
| POST | `/weekend/notify` | Gera resumo (LLM) e envia para Telegram/e-mail |
| POST | `/prediction/winner` | Prevê vencedor (Random Forest) |
| POST | `/prediction/build-dataset` | Gera dataset para treinar o modelo |
| GET | `/prediction/model-status` | Status do modelo (`models/rf_winner.joblib`) |

Docs interativas: `http://127.0.0.1:8000/docs`

## Como rodar

```bash
cp .env.example .env  # preencha TELEGRAM_BOT_TOKEN, OLLAMA_API_KEY, etc.
uv sync
uv run uvicorn app.main:app --reload
```

## Configuração mínima (.env)

```env
TELEGRAM_BOT_TOKEN=seu_token_do_BotFather
TELEGRAM_CHAT_ID=seu_chat_id
OLLAMA_API_KEY=sua_chave
WEEKEND_PROVIDER=all
```

## Stack

FastAPI, httpx, BeautifulSoup4 + lxml, Ollama Cloud, scikit-learn (Random Forest), Telegram Bot API.
