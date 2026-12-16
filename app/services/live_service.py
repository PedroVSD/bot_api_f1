"""Acompanhamento ao vivo: posições pela ESPN, direção de prova pela OpenF1 quando liberada."""

import logging

from app.core.config import get_settings
from app.core.timezone import get_local_tz
from app.repositories.espn_provider import EspnProvider
from app.repositories.openf1_provider import OpenF1Provider
from app.schemas.weekend import LiveSession

log = logging.getLogger(__name__)

LAPS_BETWEEN_UPDATES = 10


async def get_live(with_events: bool = True) -> LiveSession | None:
    s = get_settings()
    session = await EspnProvider(s.espn_api_url).get_live()
    if session and with_events and session.status != "scheduled":
        try:
            session.track_events = await OpenF1Provider(s.openf1_base_url).get_track_events(session.start, limit=5)
        except Exception as e:
            log.warning("Direção de prova indisponível: %r", e)
    return session


def format_live(session: LiveSession | None, top: int = 10, title: str | None = None) -> str:
    if not session:
        return "Nenhuma sessão de F1 encontrada no momento."
    start = session.start.astimezone(get_local_tz()).strftime("%d/%m/%Y %H:%M")
    title = title or {
        "live": "🟢 **AO VIVO**",
        "finished": "🏁 **Nenhuma sessão ao vivo** — última encerrada:",
        "scheduled": "🗓️ **Nenhuma sessão ao vivo** — próxima:",
    }[session.status]
    lines = [title, f"**{session.race_name}** — {session.session_label}", f"Início: {start}"]
    if session.status == "live":
        if session.lap:
            lines.append(f"Volta {session.lap}")
        if session.detail:
            lines.append(f"Situação: {session.detail}")
    if session.positions:
        lines.append("")
        lines += [f"{p.position}. {p.driver}" for p in session.positions[:top]]
    if session.track_events:
        lines += ["", "**Direção de prova:**", *[f"• {e}" for e in session.track_events]]
    return "\n".join(lines)


class LiveTracker:
    """Compara leituras sucessivas e decide quando há novidade para avisar."""

    def __init__(self) -> None:
        self.last: LiveSession | None = None
        self.last_lap_sent = 0

    def prime(self, session: LiveSession | None) -> None:
        """Define o ponto de partida sem gerar aviso."""
        self.last = session
        self.last_lap_sent = (session.lap or 0) if session else 0

    def update(self, session: LiveSession | None) -> str | None:
        if session is None:
            return None
        previous, self.last = self.last, session
        same = previous is not None and previous.id == session.id

        if session.status != "live":
            if same and previous and previous.status == "live" and session.status == "finished":
                return format_live(session, title="🏁 **Sessão encerrada!**")
            return None

        if not same or not previous or previous.status != "live":
            self.last_lap_sent = session.lap or 0
            return format_live(session, title="🟢 **Sessão começou!**")
        if previous.detail != session.detail and not session.lap:
            return format_live(session, top=3, title="ℹ️ **Mudança na sessão**")
        if [p.driver for p in previous.positions[:3]] != [p.driver for p in session.positions[:3]]:
            return format_live(session, top=3, title="🔄 **Mudança no top 3!**")
        if (session.lap or 0) - self.last_lap_sent >= LAPS_BETWEEN_UPDATES:
            self.last_lap_sent = session.lap or 0
            return format_live(session, title="📊 **Parcial**")
        return None
