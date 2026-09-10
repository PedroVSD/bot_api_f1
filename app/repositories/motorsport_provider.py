"""
Provider Motorsport — UOL + Motorsport.com

Fontes:
- Notícias: https://motorsport.uol.com.br/f1/  (PT-BR)
- Notícias: https://www.motorsport.com/f1/news/ (EN)
- Standings 2026: https://www.motorsport.com/f1/standings/2026/
- Schedule 2026: https://www.motorsport.com/f1/schedule/2026/

Implementa WeekendProvider + métodos extras get_news(), get_standings(), get_schedule().
Scraping leve com httpx + regex/bs4, com fallbacks.
"""

import re
from datetime import datetime

import httpx

from app.schemas.weekend import SessionResultItem, SessionType, WeekendInfo

MOTORSPORT_NEWS_URL = "https://www.motorsport.com/f1/news/"
MOTORSPORT_UOL_URL = "https://motorsport.uol.com.br/f1/"
MOTORSPORT_STANDINGS_URL = "https://www.motorsport.com/f1/standings/2026/"
MOTORSPORT_SCHEDULE_URL = "https://www.motorsport.com/f1/schedule/2026/"

TIMEOUT = 15.0
HEADERS = {"User-Agent": "Mozilla/5.0 (RaceHub F1 API - Motorsport)"}


class MotorsportProvider:
    """Scraping Motorsport.com + UOL Esporte."""

    def __init__(
        self,
        news_url: str = MOTORSPORT_NEWS_URL,
        uol_url: str = MOTORSPORT_UOL_URL,
        standings_url: str = MOTORSPORT_STANDINGS_URL,
        schedule_url: str = MOTORSPORT_SCHEDULE_URL,
    ):
        self.news_url = news_url
        self.uol_url = uol_url
        self.standings_url = standings_url
        self.schedule_url = schedule_url

    async def _fetch(self, url: str) -> str:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=HEADERS) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.text

    # ---------- Notícias ----------

    def _parse_news_generic(self, html: str, base_url: str = "") -> list[dict]:
        """Tenta extrair títulos/links de notícias via regex + bs4 fallback."""
        noticias: list[dict] = []
        # 1) JSON headlines
        headlines = re.findall(r'"headline"\s*:\s*"([^"]{15,150})"', html)
        links = re.findall(r'href="([^"]*(?:news|noticia)[^"]*)"', html, re.IGNORECASE)
        seen = set()
        uniq = []
        for h in headlines:
            try:
                h = h.encode("utf-8").decode("unicode_escape")
            except Exception:
                pass
            h = h.strip()
            if h and h not in seen and len(h) > 15:
                seen.add(h)
                uniq.append(h)
            if len(uniq) >= 20:
                break

        if uniq:
            for i, title in enumerate(uniq[:12]):
                link = links[i] if i < len(links) else ""
                if link and not link.startswith("http"):
                    link = base_url.rstrip("/") + "/" + link.lstrip("/")
                noticias.append({"title": title.strip(), "link": link, "source": base_url})
            return noticias

        # 2) bs4 fallback — procura <a> com títulos longos
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "lxml")
            for a in soup.select("a[href]"):
                txt = a.get_text(strip=True)
                href = a.get("href", "")
                if len(txt) >= 25 and len(txt) <= 140 and txt not in seen:
                    # filtra navegação
                    low = txt.lower()
                    if any(x in low for x in ["cookie", "subscribe", "motorsport", "formula 1"]):
                        continue
                    if "news" in href.lower() or "noticia" in href.lower() or "f1" in href.lower():
                        seen.add(txt)
                        if href and not href.startswith("http"):
                            href = base_url.rstrip("/") + "/" + href.lstrip("/")
                        noticias.append({"title": txt, "link": href, "source": base_url})
                        if len(noticias) >= 12:
                            break
        except Exception:
            pass
        return noticias[:12]

    async def get_news(self, limit: int = 10) -> list[dict]:
        """Busca notícias combinadas UOL + Motorsport.com."""
        all_news: list[dict] = []
        for url, base in [(self.uol_url, "https://motorsport.uol.com.br"), (self.news_url, "https://www.motorsport.com")]:
            try:
                html = await self._fetch(url)
                parsed = self._parse_news_generic(html, base)
                for n in parsed:
                    n["source_url"] = url
                all_news.extend(parsed)
            except Exception:
                continue
        # dedup por título
        seen = set()
        dedup = []
        for n in all_news:
            key = n["title"].lower()
            if key not in seen:
                seen.add(key)
                dedup.append(n)
            if len(dedup) >= limit:
                break
        return dedup[:limit]

    def _news_to_results(self, noticias: list[dict]) -> list[SessionResultItem]:
        out = []
        for idx, n in enumerate(noticias, start=1):
            title = n.get("title", "")[:65]
            out.append(
                SessionResultItem(
                    position=str(idx),
                    driver=title,
                    team=n.get("source", "Motorsport")[:30],
                    time=n.get("link"),
                    points=None,
                    status=None,
                )
            )
        return out

    # ---------- Standings (pontuação campeonato) ----------

    def _parse_standings(self, html: str) -> list[SessionResultItem]:
        """Extrai classificação de pilotos da página standings 2026."""
        results: list[SessionResultItem] = []
        # tenta regex: posição + nome + pontos
        # padrão visto motorsport.com: <span class="...">1</span> ... driver name ... <span>PTS</span>
        # fallback: procura blocos com nome de piloto conhecido
        # usa regex genérica para tabela
        # 1) procura JSON com drivers
        drivers = re.findall(r'"driver"\s*:\s*"([^"]+)"', html)
        points = re.findall(r'"points"\s*:\s*"?(\d+)"?', html)
        if drivers and points and len(drivers) == len(points):
            for i, (d, p) in enumerate(zip(drivers, points), start=1):
                results.append(SessionResultItem(position=str(i), driver=d.strip(), team="", points=str(p).strip()))
            if results:
                return results[:20]

        # 2) bs4: procura tabela standings
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "lxml")
            # motorsport standings table costuma ter <tr> com <td> posição, nome, pontos
            for tr in soup.select("tr"):
                tds = [td.get_text(strip=True) for td in tr.select("td")]
                if len(tds) >= 3:
                    # tenta identificar linha com número posição + nome piloto
                    if tds[0].isdigit() and any(c.isalpha() for c in tds[1]) and any(c.isdigit() for c in tds[-1]):
                        pos = tds[0]
                        # nome piloto geralmente é tds[1] ou junção de 1-2
                        driver = tds[1]
                        pts = tds[-1]
                        if len(driver) >= 3 and pts.isdigit():
                            results.append(SessionResultItem(position=pos, driver=driver, team=tds[2] if len(tds) > 3 else "", points=pts))
            if results:
                return results[:20]
        except Exception:
            pass

        # 3) fallback regex simples para standings
        # procura "Verstappen ... 123" "Leclerc ... 98"
        pattern = re.compile(r'(Verstappen|Leclerc|Norris|Piastri|Hamilton|Russell|Antonelli|Bortoleto|Sainz|Alonso)[^0-9]*(\d{1,3})', re.IGNORECASE)
        matches = pattern.findall(html)
        if matches:
            for idx, (name, pts) in enumerate(matches[:20], start=1):
                results.append(SessionResultItem(position=str(idx), driver=name.title(), team="", points=pts))
            if results:
                return results

        return []

    async def get_standings(self) -> list[SessionResultItem]:
        try:
            html = await self._fetch(self.standings_url)
            parsed = self._parse_standings(html)
            if parsed:
                return parsed
        except Exception:
            pass
        return []

    # ---------- Schedule / Calendar ----------

    def _parse_schedule(self, html: str) -> list[WeekendInfo]:
        """Extrai calendário 2026 da página schedule."""
        weekends: list[WeekendInfo] = []
        # tenta JSON com raceName / circuit
        # procura por blocos de corrida: "Australian GP", "Bahrain GP" etc
        # 1) regex para GP names
        gps = re.findall(r'GP (?:da|de|do)?\s*([A-Za-zÀ-ÿ0-9\s\-]+?)(?:\s*Gran Prix|\s*Grand Prix|\s*GP)?\s*(?:2026)?', html)
        # alternativa: procura via bs4 por links /schedule
        if not gps:
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html, "lxml")
                texts = [a.get_text(strip=True) for a in soup.select("a[href*='schedule'], a[href*='grand-prix'], h3, h2, .event-title")]
                for t in texts:
                    if "GP" in t or "Grand Prix" in t:
                        gps.append(t)
            except Exception:
                pass

        # limpa e dedup
        seen = set()
        uniq = []
        for g in gps:
            g = g.strip().split("<")[0].split('"')[0].strip()
            g = re.sub(r'\s+de Fórmula 1.*', '', g, flags=re.IGNORECASE)
            g = re.sub(r'\s+\d{4}.*', '', g)
            g = g.strip(" -–—")
            if len(g) < 3 or len(g) > 60:
                continue
            key = g.lower()
            if key not in seen and "motorsport" not in key and "cookie" not in key:
                seen.add(key)
                uniq.append(g)
            if len(uniq) >= 24:
                break

        # tenta extrair datas associadas: procura YYYY-MM-DD perto de GP
        dates = re.findall(r'(\d{4}-\d{2}-\d{2})', html)
        # cria WeekendInfo
        for idx, gp in enumerate(uniq[:24], start=1):
            date = dates[idx-1] if idx-1 < len(dates) else "2026"
            # tenta extrair localização: procura "Monza", "Silverstone" etc perto
            weekends.append(
                WeekendInfo(
                    season="2026",
                    round=str(idx),
                    race_name=f"GP de {gp}" if not gp.lower().startswith("gp") else gp,
                    circuit_name=gp,
                    locality="",
                    country="",
                    date=date[:10],
                    time=None,
                    sessions={"source": "motorsport.com/schedule"},
                )
            )

        if weekends:
            return weekends

        # fallback genérico: lista conhecida 2026 (se scraping bloqueado por JS)
        fallback_2026 = [
            ("Bahrain GP", "Bahrain International Circuit", "Sakhir", "Bahrain", "2026-03-08"),
            ("Saudi Arabian GP", "Jeddah Corniche Circuit", "Jeddah", "Saudi Arabia", "2026-03-15"),
            ("Australian GP", "Albert Park Circuit", "Melbourne", "Australia", "2026-03-29"),
            ("Japanese GP", "Suzuka Circuit", "Suzuka", "Japan", "2026-04-05"),
            ("Chinese GP", "Shanghai International Circuit", "Shanghai", "China", "2026-04-19"),
            ("Miami GP", "Miami International Autodrome", "Miami", "USA", "2026-05-03"),
            ("Emilia Romagna GP", "Imola Circuit", "Imola", "Italy", "2026-05-17"),
            ("Monaco GP", "Circuit de Monaco", "Monte Carlo", "Monaco", "2026-05-24"),
            ("Canadian GP", "Circuit Gilles Villeneuve", "Montreal", "Canada", "2026-06-07"),
            ("Spanish GP", "Circuit de Barcelona-Catalunya", "Barcelona", "Spain", "2026-06-14"),
            ("Austrian GP", "Red Bull Ring", "Spielberg", "Austria", "2026-06-28"),
            ("British GP", "Silverstone Circuit", "Silverstone", "UK", "2026-07-05"),
            ("Belgian GP", "Circuit de Spa-Francorchamps", "Stavelot", "Belgium", "2026-07-19"),
            ("Hungarian GP", "Hungaroring", "Budapest", "Hungary", "2026-07-26"),
            ("Dutch GP", "Circuit Zandvoort", "Zandvoort", "Netherlands", "2026-08-23"),
            ("Italian GP", "Autodromo Nazionale di Monza", "Monza", "Italy", "2026-09-06"),
            ("Azerbaijan GP", "Baku City Circuit", "Baku", "Azerbaijan", "2026-09-19"),
            ("Singapore GP", "Marina Bay Street Circuit", "Singapore", "Singapore", "2026-10-11"),
            ("United States GP", "Circuit of the Americas", "Austin", "USA", "2026-10-25"),
            ("Mexican GP", "Autodromo Hermanos Rodriguez", "Mexico City", "Mexico", "2026-11-01"),
            ("Brazilian GP", "Autódromo José Carlos Pace", "São Paulo", "Brazil", "2026-11-08"),
            ("Las Vegas GP", "Las Vegas Strip Circuit", "Las Vegas", "USA", "2026-11-21"),
            ("Qatar GP", "Lusail International Circuit", "Lusail", "Qatar", "2026-11-29"),
            ("Abu Dhabi GP", "Yas Marina Circuit", "Yas Island", "UAE", "2026-12-06"),
        ]
        for idx, (name, circuit, locality, country, date) in enumerate(fallback_2026, start=1):
            weekends.append(WeekendInfo(season="2026", round=str(idx), race_name=name, circuit_name=circuit, locality=locality, country=country, date=date, sessions={"source": "motorsport-fallback"}))
        return weekends

    async def get_current_schedule(self) -> list[WeekendInfo]:
        try:
            html = await self._fetch(self.schedule_url)
            w = self._parse_schedule(html)
            if w:
                return w
        except Exception:
            pass
        # fallback direto para lista conhecida
        return self._parse_schedule("")

    # ---------- WeekendProvider impl (para síntese multi-fonte) ----------

    async def get_next_weekend(self) -> WeekendInfo:
        sched = await self.get_current_schedule()
        if not sched:
            return WeekendInfo(season="2026", round="?", race_name="F1 — Motorsport", circuit_name="", locality="", country="", date="2026", sessions={})
        # procura próxima corrida com data >= hoje
        today = datetime.utcnow().date().isoformat()
        future = [w for w in sched if w.date >= today]
        if future:
            return sorted(future, key=lambda w: w.date)[0]
        # se todas passadas, retorna primeira do próximo ano/fallback
        # tenta achar Monza/Itália como próximo relevante
        for w in sched:
            if "italia" in w.race_name.lower() or "monza" in w.circuit_name.lower() or "italian" in w.race_name.lower():
                return w
        return sched[0]

    async def get_weekend(self, year: str, round: str) -> WeekendInfo:
        sched = await self.get_current_schedule()
        if round.isdigit():
            idx = int(round) - 1
            if 0 <= idx < len(sched):
                return sched[idx]
            for w in sched:
                if w.round == round:
                    return w
        return await self.get_next_weekend()

    async def get_session_results(self, year: str, round: str, session: SessionType) -> list[SessionResultItem]:
        """
        Motorsport não tem resultados por sessão em tempo real; retorna:
        - race/sprint -> standings (pontuação campeonato)
        - qualifying/sprint_qualifying -> standings top10 como grid placeholder
        - fp1/fp2/fp3 -> notícias
        """
        if session in (SessionType.race, SessionType.sprint):
            standings = await self.get_standings()
            if standings:
                return standings
            # fallback notícias
            news = await self.get_news(limit=10)
            return self._news_to_results(news) if news else []
        if session in (SessionType.qualifying, SessionType.sprint_qualifying):
            standings = await self.get_standings()
            if standings:
                return standings[:10]
            news = await self.get_news(limit=10)
            return self._news_to_results(news) if news else []
        # treinos -> notícias
        news = await self.get_news(limit=10)
        return self._news_to_results(news) if news else []
