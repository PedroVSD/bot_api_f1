"""
Timezone helper — converte datas/horas UTC (Jolpica/OpenF1) para horário local do sistema.
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import os
import time


def get_local_tz() -> ZoneInfo:
    """Detecta TZ local do sistema (ex: America/Sao_Paulo). Fallback UTC."""
    # tenta via TZ env
    tz_name = os.environ.get("TZ")
    if tz_name:
        try:
            return ZoneInfo(tz_name)
        except Exception:
            pass
    # tenta via /etc/timezone ou datetime.now()
    try:
        # datetime.now().astimezone() revela o tz local
        local_tz = datetime.now().astimezone().tzinfo
        if isinstance(local_tz, ZoneInfo):
            return local_tz
        # se for tzfile, pega o nome
        tz_str = time.tzname[0] if time.tzname else "UTC"
        # tenta mapear alguns comuns
        # se astimezone deu offset, usa ZoneInfo via tzname? fallback UTC
        # pega o key do ZoneInfo local
        try:
            # tenta obter via zoneinfo com nome do sistema
            # em Linux, /etc/localtime symlink aponta para zoneinfo
            import pathlib
            p = pathlib.Path("/etc/localtime")
            if p.is_symlink():
                target = os.readlink(p)
                # .../zoneinfo/America/Sao_Paulo
                if "zoneinfo/" in target:
                    name = target.split("zoneinfo/")[-1]
                    return ZoneInfo(name)
        except Exception:
            pass
        # fallback: usa offset como ZoneInfo UTC (não ideal mas funciona)
        return ZoneInfo("UTC")
    except Exception:
        return ZoneInfo("UTC")


def utc_to_local(date_str: str, time_str: str | None) -> tuple[str, str | None]:
    """
    Converte date (YYYY-MM-DD) + time (HH:MM:SSZ) UTC para local.
    Retorna (date_local, time_local) formatados como YYYY-MM-DD e HH:MM:SS TZ.
    Se falhar, retorna originais.
    """
    if not date_str:
        return date_str, time_str
    try:
        # time pode ser "14:00:00Z" ou "14:00:00" ou None
        if time_str:
            t = time_str.strip().replace("Z", "")
            # garante HH:MM:SS
            if len(t.split(":")) == 2:
                t += ":00"
            dt_utc = datetime.strptime(f"{date_str} {t}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        else:
            dt_utc = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        local_tz = get_local_tz()
        dt_local = dt_utc.astimezone(local_tz)
        date_local = dt_local.strftime("%Y-%m-%d")
        time_local = dt_local.strftime("%H:%M:%S %Z") if time_str else None
        return date_local, time_local
    except Exception:
        return date_str, time_str


def format_session_time(session: dict | None) -> str | None:
    """Formata sessão com conversão local: '2026-09-06 14:00:00 BRT'"""
    if not session:
        return None
    d = session.get("date")
    t = session.get("time")
    if not d:
        return None
    dl, tl = utc_to_local(d, t)
    if tl:
        return f"{dl} {tl}"
    return dl
