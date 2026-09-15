# RaceHub 
### É uma plataforma de dados, com uma API servindo os dados desenvolvida em FastAPI para disponibilizar informações sobre a Fórmula 1🏎️.

De início a plataforma permitirá consultar:

- Pilotos
- Equipes
- Circuitos
- Corridas
- Temporadas
- Resultados

No futuro a plataforma terá:

- Automação para informar horários, pódios etc. Provavelmente usando n8n ou algo do tipo
- Paginação, filtros e ordenação
- Estatísticas
- Login, roles
- Autenticação (JWT, OAuth2, Password hash, etc)
- Favoritos
- Coleta de dados separado
- ETL
- Predições(Random Forest ou XGBoost pra prever pódio ou pontuação)
- Dashboard
- Variáveis de ambiente para credenciais.
- Redis
- Nginx
- Streamlit ou um dashboard em react para visualizar estatísticas

## Atualizando dados sobre as corridas:
Como ideia de atualização dos dados, como corridas, temporadas e etc. Puxar os dados de um site atualizado (ESPN por exemplo)-> fazendo um web scraping, ou puxar de alguma API que contenha os dados.

# Stack

- FastAPI
- PostgreSQL
- SQLAlchemy2.0
- Alembic
- Pydantic
- Docker Compose
- Uvicorn
- BeautifulSoup4 + lxml (scraping ESPN / ge.globo)
- httpx

# Rodando o projeto

```bash
uv venv
source .venv/bin/activate
uv sync
uv run uvicorn app.main:app --reload
# http://127.0.0.1:8000
# Caso o comando acima falhar:
uv run python -m uvicorn app.main:app --reload
```

## Módulo: Atualizações de fim de semana de corrida

Fluxo isolado que respeita a estrutura existente do projeto (`routers/services/schemas/core/repositories`):

```
Jolpica (Ergast) + ESPN Brasil + ge.globo + OpenF1 + Motorsport.com/UOL -> síntese multi-fonte (provider=all) -> API interna -> Ollama Cloud (LLM edita/sintetiza msg) -> Email/Telegram
+ Bot Telegram polling (/news, /race, /quali, /driver, /drivers) com fuso local
```

Cobre: **Treinos (FP1/FP2/FP3), Sprint, Qualificação e Corrida.** Suporta `provider=jolpica|espn|globo|openf1|motorsport|all` ou lista `jolpica,espn,globo`.

### Arquitetura (seguindo padrão FastAPI do projeto)

```
app/core/config.py              -> WeekendSettings (lê .env via pydantic-settings)
app/core/timezone.py            -> get_local_tz(), utc_to_local() (fuso local America/Sao_Paulo)
app/schemas/weekend.py          -> SessionType, WeekendInfo, NotifyRequest/Response (provider=jolpica|espn|globo|openf1|motorsport|all)
app/repositories/weekend_provider.py -> JolpicaProvider (Ergast) + build_raw_message() com horário local
app/repositories/espn_provider.py    -> EspnProvider (https://www.espn.com.br/f1/classificacao + https://www.espn.com.br/f1/)
app/repositories/globo_provider.py   -> GloboProvider (https://ge.globo.com/motor/formula-1/)
app/repositories/openf1_provider.py  -> OpenF1Provider (https://api.openf1.org/v1)
app/repositories/motorsport_provider.py -> MotorsportProvider (https://www.motorsport.com/f1/news|standings|schedule + https://motorsport.uol.com.br/f1/)
app/repositories/history_provider.py -> HistoryProvider (coleta histórica Jolpica para dataset RF, cache data/raw/)
app/services/llm_service.py     -> OllamaClient (https://ollama.com/api/chat) com fallback
app/services/notify_service.py  -> EmailNotifier (SMTP) + TelegramNotifier (Bot API, MarkdownV2)
app/services/bot_service.py     -> TelegramBot polling (/news, /race, /quali, /driver, /drivers, /help) com lifespan
app/services/weekend_service.py -> orquestra ingest (get_providers/build_multi_source_raw) -> llm -> notify (suporta síntese 5 fontes)
app/services/dataset_service.py -> build_dataset() gera data/processed/dataset.csv para RF (usuário treina)
app/services/prediction_service.py -> stub RF (baseline grid se models/rf_winner.joblib não existe)
app/schemas/prediction.py       -> PredictionRequest/Response, DatasetInfo
app/routers/weekend.py          -> endpoints FastAPI (/weekend/* ?provider=all + /weekend/news|standings|bot-info)
app/routers/prediction.py       -> endpoints RF (/prediction/winner, /prediction/build-dataset, /prediction/dataset-info, /model-status)
```

**Fallbacks:** sem `OLLAMA_API_KEY` envia mensagem bruta; sem SMTP/Telegram apenas reporta `configured: false`; sem resultados ainda, envia grade de horários.

### Configuração (.env)

Copie `.env.example` para `.env`:

```bash
cp .env.example .env
# edite com suas chaves
```

Variáveis principais (ver `.env.example`):

| Var | Descrição |
|-----|-----------|
| `WEEKEND_PROVIDER` | `jolpica` (default) \| `espn` \| `globo` \| `openf1` \| `motorsport` \| `all` (síntese 5 fontes) ou lista `jolpica,espn,motorsport` |
| `JOLPICA_BASE_URL` | default `https://api.jolpi.ca/ergast/f1` |
| `ESPN_CLASSIFICACAO_URL` / `ESPN_F1_URL` | `https://www.espn.com.br/f1/classificacao` e `https://www.espn.com.br/f1/` |
| `GLOBO_HOME_URL` / `GLOBO_CALENDARIO_URL` | `https://ge.globo.com/motor/formula-1/` e artigo de calendário |
| `OPENF1_BASE_URL` | default `https://api.openf1.org/v1` |
| `MOTORSPORT_NEWS_URL` / `MOTORSPORT_UOL_URL` / `MOTORSPORT_STANDINGS_URL` / `MOTORSPORT_SCHEDULE_URL` | `motorsport.com` + `motorsport.uol.com.br` (news/standings/schedule 2026) |
| `OLLAMA_API_KEY` | Key do https://ollama.com/settings/keys |
| `OLLAMA_MODEL` | default `llama3.1:8b` |
| `SMTP_HOST/PORT/USER/PASSWORD/TO` | SMTP para email |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | Bot do @BotFather + chat (bot polling sobe no lifespan) |

### Endpoints

| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/weekend/health` | Confere se LLM/email/telegram/providers/bot + timezone local |
| GET | `/weekend/next?provider=globo` | Próxima corrida (aceita `jolpica`\|`espn`\|`globo`\|`openf1`\|`motorsport`\|`all`) |
| GET | `/weekend/schedule?provider=all` | Calendário completo (sintetiza 5 fontes se `all`) |
| GET | `/weekend/preview?session_type=qualifying&provider=espn` | Mensagem bruta sem LLM/sem envio (use `fp1` para notícias) |
| POST | `/weekend/notify` | Pipeline completo (ingest -> LLM síntese -> envio), aceita `provider` |
| GET | `/weekend/news?limit=8` | Notícias Motorsport UOL+com (para bot /news) |
| GET | `/weekend/standings` | Pontuação campeonato 2026 (Motorsport standings) |
| GET | `/weekend/bot-info` | Info bot + pilotos foco + timezone |
| POST | `/prediction/winner` | Prediz vencedor (RF; baseline grid se modelo não treinado) |
| GET | `/prediction/winner?year=2026&round=14` | Prediz vencedor via GET |
| POST | `/prediction/build-dataset?years=2023,2024,2025` | **Gera dataset** `data/processed/dataset.csv` (você treina tópicos 2,3,4) |
| GET | `/prediction/dataset-info` | Info do dataset gerado |
| GET | `/prediction/model-status` | Status modelo RF (`models/rf_winner.joblib`) |

Exemplos:

```bash
# saúde (mostra providers + timezone + bot)
curl http://127.0.0.1:8000/weekend/health | jq
curl http://127.0.0.1:8000/weekend/bot-info | jq

# próxima corrida — por provider
curl "http://127.0.0.1:8000/weekend/next?provider=jolpica" | jq
curl "http://127.0.0.1:8000/weekend/next?provider=motorsport" | jq
curl "http://127.0.0.1:8000/weekend/next?provider=all" | jq

# notícias / standings / bot
curl "http://127.0.0.1:8000/weekend/news?limit=5" | jq  # Motorsport UOL+com
curl "http://127.0.0.1:8000/weekend/standings" | jq
curl "http://127.0.0.1:8000/weekend/schedule?provider=motorsport" | jq

# prévia sem envio — notícias vs classificação
curl "http://127.0.0.1:8000/weekend/preview?session_type=fp1&provider=espn" | jq # notícias ESPN
curl "http://127.0.0.1:8000/weekend/preview?session_type=fp1&provider=globo" | jq # notícias ge.globo
curl "http://127.0.0.1:8000/weekend/preview?session_type=qualifying&provider=espn" | jq # grid top10
curl "http://127.0.0.1:8000/weekend/preview?session_type=race&provider=all" | jq # síntese 5 fontes

# pipeline completo (dry_run para testar sem enviar)
curl -X POST http://127.0.0.1:8000/weekend/notify \
  -H "Content-Type: application/json" \
  -d '{"session_type":"qualifying","provider":"all","dry_run":true}' | jq

# envio real — single provider
curl -X POST http://127.0.0.1:8000/weekend/notify \
  -H "Content-Type: application/json" \
  -d '{"session_type":"race","provider":"motorsport","channels":["telegram"]}' | jq

# envio real — síntese multi-fonte (recomendado)
curl -X POST http://127.0.0.1:8000/weekend/notify \
  -H "Content-Type: application/json" \
  -d '{"session_type":"fp1","provider":"all","channels":["telegram"]}' | jq

# bot Telegram (polling sobe com uvicorn se TELEGRAM_BOT_TOKEN setado)
# no Telegram: /news, /race, /quali, /driver Verstappen, /drivers, /help

# via swagger: http://127.0.0.1:8000/docs
```

## Módulo: Predição — Random Forest (você treina tópicos 2,3,4)

Terreno já preparado. **Você é responsável por tópicos 2 (feature engineering), 3 (dataset/label/split) e 4 (treino/validação)**. A API só gera o dataset e consome o modelo.

```
app/repositories/history_provider.py -> coleta Jolpica 2023-2026 (cache data/raw/)
app/services/dataset_service.py      -> gera data/processed/dataset.csv (14 cols básicas)
app/services/prediction_service.py   -> stub RF: se models/rf_winner.joblib existe usa, senão baseline grid
app/routers/prediction.py            -> endpoints /prediction/*
```

**Dataset gerado (COLUMNS):** `year, round, race_name, circuit, driver, team, grid_position, qualifying_time, championship_points_before, championship_position_before, avg_finish_last5, wins_season, podiums_season, result_position, is_winner, date`

**Fluxo para você:**

```bash
# 1) Gere o dataset (coleta histórica Jolpica)
uv run python -m app.services.dataset_service --years 2023,2024,2025
# ou via API:
curl -X POST "http://127.0.0.1:8000/prediction/build-dataset?years=2023,2024,2025" | jq
# saída: data/processed/dataset.csv (e .json) + preview


# 5) API consome automaticamente:
curl -X POST http://127.0.0.1:8000/prediction/winner -H "Content-Type: application/json" \
  -d '{"year":"2026","round":"14","top_k":3}' | jq
# se modelo não existe: baseline pole com prob 0.35/0.22/0.15 + note

# 6) Cheque status:
curl http://127.0.0.1:8000/prediction/model-status | jq
curl http://127.0.0.1:8000/prediction/dataset-info | jq
```

### Agendamento (cron/n8n/APScheduler)

O módulo é stateless. Para receber todo fim de semana automaticamente, agende chamadas a `POST /weekend/notify`:

- **n8n/cron**: `0 18 * * 5,6,0 curl -X POST .../weekend/notify -d '{"session_type":"qualifying"}'` etc.
- **APScheduler** (in-app): adicionar job que chama `process_weekend()` nos horários de cada sessão.

### Trocar fonte de dados

Implemente `WeekendProvider` (ex: `EspnProvider`, `GloboProvider`, `OpenF1Provider`, `MotorsportProvider`) em `app/repositories/` e registre em `app/services/weekend_service.py:14` (`get_provider`/`get_providers`). Use `?provider=motorsport` ou `provider=all` para síntese multi-fonte (Jolpica+ESPN+globo+OpenF1+Motorsport → LLM sintetiza). Nenhum outro arquivo precisa mudar.

### Bot Telegram (fuso local)

O bot sobe no `lifespan` de `app/main.py:1` se `TELEGRAM_BOT_TOKEN` setado. Comandos:
`/news` (Motorsport UOL+com), `/race` (esta semana ou próxima), `/quali` (grid próxima), `/driver <nome>`, `/drivers` (foco LLM), `/help`.
Horários sempre via `app/core/timezone.py:1` (`America/Sao_Paulo` detectado) → `utc_to_local()`.

- Para conectar em um provedor de API como insomina:
http://127.0.0.1:8000/openapi.json

- Para acessar o swagger
http://127.0.0.1:8000/docs

# Arquitetura planejada(pode mudar)

## Endpoints

- GET /drivers
- GET /drivers{id}
- POST /driver
- PUT /drivers{id}
- GET /teams
- GET /races
- GET /circuits
- GET /standings
- DELETE /driver{id}

## Arquitetura
- routers/
- services/
- repositories/
- models/
- schemas/
- database/
- core/

# Como boas práticas:
- Ir documentando
- Escrever descrições claras nos endpoints desde o início
- Separar responsabilidades
- Testes
