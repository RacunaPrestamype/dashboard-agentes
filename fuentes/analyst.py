"""Fuente Agente CS — memoria de Bedrock AgentCore (AWS).

Una consulta = un item de rol USER dentro de un evento de la memoria. Cada
evento es un turno (pregunta + respuesta), así que contar los USER cuenta
preguntas, igual que `turns` en LeIA y `turnos` en GDP.

No hay base que consultar: se llega por API, y son tres llamadas encadenadas —
`list_actors` -> `list_sessions` -> `list_events`. Las de sesiones y las de
eventos son independientes entre sí, así que van en paralelo; en secuencia esto
tarda ~10 s y en paralelo ~1-2 s.

**Los nombres.** El `actorId` es el `sub` de Cognito: un UUID. Un gráfico con
seis UUIDs no dice nada, así que se resuelven contra el user pool, que tiene el
correo de cada uno. Si el pool no se puede leer (permisos, otra cuenta), el
tablero no se cae: muestra el UUID corto y sigue. `actors_map.json`, si existe,
pisa cualquier nombre: es la salida manual para los actores que no están en el
pool (hoy, uno de nueve).

**El uso del LLM** sale de dos lados, los dos de solo lectura:

- `leer_uso_diario()`: los tokens por hora y por modelo de las métricas
  `AWS/Bedrock` de CloudWatch (`GetMetricData`). Es todo lo que la cuenta le
  pidió a cada modelo —incluidas las cuentas internas y los turnos que fallaron—,
  sin usuario.
- `leer_llamadas()`: el item `OTHER[USAGE]` que el runtime agrega a cada turno
  desde el ADR-0069 del agente, con los tokens de cada llamada. Sale de los
  mismos eventos que las consultas, pero **con** las cuentas internas, marcadas:
  el costo es de toda la cuenta, igual que lo que mide CloudWatch.

La memoria es de solo lectura desde acá: todas las llamadas son `list_*`.
"""

from __future__ import annotations

import functools
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import base

NOMBRE = "Agente CS"
DESCRIPCION = "Consultas del equipo de CS · memoria de AgentCore"

MEMORIA_POR_DEFECTO = "prod_analyst_agent_memory-gHFPoM4f9d"
POOL_POR_DEFECTO = "prod-analyst-agent-users"
REGION_POR_DEFECTO = "us-east-1"

# Cuentas internas, las mismas que LeIA deja fuera: no son uso del equipo de CS,
# y `dacuna` sola es cerca de un tercio de las consultas del agente. Se comparan
# contra el nombre ya resuelto (parte local del correo, o el UUID corto si
# Cognito no lo tiene). ANALYST_EXCLUIR_USUARIOS pisa esta lista.
EXCLUIDOS_POR_DEFECTO = "dacuna,dbaldeon"

# Un mapeo a mano actorId -> nombre, para lo que Cognito no resuelve. Opcional.
MAPA_PATH = Path(__file__).resolve().parent.parent / "actors_map.json"

HILOS = int(os.environ.get("ANALYST_HILOS", "16"))


def memoria() -> str:
    return os.environ.get("ANALYST_MEMORY_ID", MEMORIA_POR_DEFECTO)


def region() -> str:
    return os.environ.get("ANALYST_AWS_REGION",
                          os.environ.get("AWS_REGION", REGION_POR_DEFECTO))


def _excluidos() -> set[str]:
    crudo = os.environ.get("ANALYST_EXCLUIR_USUARIOS", EXCLUIDOS_POR_DEFECTO)
    return {e.strip().lower() for e in crudo.split(",") if e.strip()}


def _cliente(servicio: str):
    """Un cliente con las credenciales que hay en ~/.aws EN ESTE MOMENTO.

    `boto3.client()` cuelga de la sesión por defecto del proceso, que lee las
    credenciales una sola vez y se queda con ellas. serve.py corre semanas y la
    sesión MFA de ~/.aws se renueva a diario: /salud seguía usando la del día en
    que arrancó el contenedor y daba ExpiredTokenException con credenciales
    vigentes en disco. Una sesión nueva por cliente relee el archivo cada vez.
    """
    import boto3
    from botocore.config import Config
    return boto3.session.Session().client(servicio, region_name=region(), config=Config(
        max_pool_connections=HILOS, retries={"max_attempts": 5, "mode": "adaptive"}))


def _paginar(metodo, clave, **kw):
    token = None
    while True:
        params = dict(kw)
        if token:
            params["nextToken"] = token
        resp = metodo(**params)
        yield from resp.get(clave, [])
        token = resp.get("nextToken")
        if not token:
            return


# ------------------------------------------------------------------ nombres
def _de_cognito() -> dict[str, str]:
    """`sub` -> parte local del correo, leyendo el user pool.

    Best-effort: si falla —no hay permisos, el pool cambió de nombre— devuelve
    vacío y los actores salen con su UUID corto. Que los nombres no se puedan
    resolver no es motivo para no mostrar el uso.
    """
    try:
        cog = _cliente("cognito-idp")
        pool_id = os.environ.get("ANALYST_COGNITO_POOL", "")
        if not pool_id:
            buscado = os.environ.get("ANALYST_COGNITO_POOL_NOMBRE", POOL_POR_DEFECTO)
            for p in cog.list_user_pools(MaxResults=60).get("UserPools", []):
                if p["Name"] == buscado:
                    pool_id = p["Id"]
                    break
        if not pool_id:
            return {}

        nombres, token = {}, None
        while True:
            kw = {"UserPoolId": pool_id, "Limit": 60}
            if token:
                kw["PaginationToken"] = token
            r = cog.list_users(**kw)
            for u in r.get("Users", []):
                at = {a["Name"]: a["Value"] for a in u.get("Attributes", [])}
                sub, correo = at.get("sub"), at.get("email", "")
                if sub and correo:
                    nombres[sub] = correo.split("@")[0]
            token = r.get("PaginationToken")
            if not token:
                return nombres
    except Exception:                                        # noqa: BLE001
        return {}


def _del_archivo() -> dict[str, str]:
    if not MAPA_PATH.exists():
        return {}
    try:
        return {k: v for k, v in json.loads(
            MAPA_PATH.read_text(encoding="utf-8")).items() if v}
    except Exception:                                        # noqa: BLE001
        return {}


def nombres() -> dict[str, str]:
    """Cognito primero, y el archivo pisa: es la corrección manual."""
    mapa = _de_cognito()
    mapa.update(_del_archivo())
    return mapa


# -------------------------------------------------------------- la memoria
@functools.lru_cache(maxsize=1)
def _eventos() -> tuple[tuple[str, datetime, dict, bool], ...]:
    """(nombre, cuándo, evento, interna) de toda la memoria.

    `interna` marca las cuentas de ANALYST_EXCLUIR_USUARIOS. Cada lectura decide
    qué hacer con ellas: las consultas las dejan fuera (no son uso del equipo de
    CS) y el detalle por llamada las incluye, marcadas (el costo es de toda la
    cuenta).

    Las consultas y el detalle por llamada salen de los mismos eventos: se leen
    una vez por corrida de build_data. Si AWS falla no queda nada en caché y la
    próxima llamada reintenta."""
    mem = memoria()
    cli = _cliente("bedrock-agentcore")

    def sesiones_de(actor_id):
        return list(_paginar(cli.list_sessions, "sessionSummaries",
                             memoryId=mem, actorId=actor_id, maxResults=100))

    def eventos_de(sesion):
        return list(_paginar(cli.list_events, "events", memoryId=mem,
                             actorId=sesion["actorId"], sessionId=sesion["sessionId"],
                             includePayloads=True, maxResults=100))

    actores = [a["actorId"] for a in _paginar(cli.list_actors, "actorSummaries",
                                              memoryId=mem, maxResults=100)]
    with ThreadPoolExecutor(max_workers=HILOS) as pool:
        sesiones = [s for lote in pool.map(sesiones_de, actores) for s in lote]
        eventos = [e for lote in pool.map(eventos_de, sesiones) for e in lote]

    mapa = nombres()
    excluidos = _excluidos()
    salida = []
    for ev in eventos:
        nombre = mapa.get(ev["actorId"]) or ev["actorId"][:8]
        cuando = ev["eventTimestamp"]
        if isinstance(cuando, str):
            cuando = datetime.fromisoformat(cuando)
        salida.append((nombre, cuando, ev, nombre.lower() in excluidos))
    return tuple(salida)


def _items(ev: dict, rol: str):
    """Los textos de los items de un rol dado, en el orden del evento."""
    for p in ev.get("payload", []):
        conv = p.get("conversational")
        if conv and conv.get("role") == rol:
            yield ((conv.get("content") or {}).get("text") or "")


def leer() -> list[dict]:
    """Los eventos del Agente CS, sin las cuentas internas. Levanta si AWS no
    responde."""
    return [base.evento(nombre, cuando)
            for nombre, cuando, ev, interna in _eventos() if not interna
            for _ in _items(ev, "USER")]


# ------------------------------------------------------------- uso del LLM
USAGE = "[USAGE]\n"
TIPOS = ("input", "cache_read", "cache_write", "output")


def leer_llamadas() -> list[dict]:
    """Una fila por llamada al LLM, desde el item `OTHER[USAGE]` de cada turno.

    Incluye las cuentas internas, con `interna: True`. Los turnos de antes de
    que el runtime guardara el uso no lo traen y no aportan filas. Un item que
    no se puede leer se saltea: es medición, no motivo para dejar al agente sin
    datos."""
    filas = []
    for nombre, cuando, ev, interna in _eventos():
        for texto in _items(ev, "OTHER"):
            if not texto.startswith(USAGE):
                continue
            try:
                llamadas = json.loads(texto[len(USAGE):]).get("calls") or []
            except (ValueError, AttributeError):
                continue
            for n, c in enumerate(llamadas, start=1):
                filas.append({
                    "usuario": nombre,
                    "interna": interna,
                    "cuando": base.evento(nombre, cuando)["cuando"],
                    "turno": ev.get("eventId", ""),
                    "n": n,
                    "de": len(llamadas),
                    "modelo": c.get("model") or "",
                    "input": int(c.get("input_tokens") or 0),
                    "cache_read": int(c.get("cache_read_tokens") or 0),
                    "cache_write": int(c.get("cache_write_tokens") or 0),
                    "output": int(c.get("output_tokens") or 0),
                    "latencia_ms": c.get("latency_ms"),
                })
    return filas


# Métrica de CloudWatch de cada tipo de token, y la de llamadas.
_METRICAS = {
    "llamadas": "Invocations",
    "input": "InputTokenCount",
    "cache_read": "CacheReadInputTokenCount",
    "cache_write": "CacheWriteInputTokenCount",
    "output": "OutputTokenCount",
}


def leer_uso_diario(modelos: list[str], desde: date) -> list[dict]:
    """Tokens y llamadas por día de Lima y por modelo, desde `desde`.

    Se piden por HORA y se suman acá: los períodos de un día de CloudWatch
    cortan a la medianoche UTC, las 19:00 de Lima, y el uso de la tarde caería
    en el día siguiente. Con más de 63 días de antigüedad CloudWatch solo
    guarda datos por hora, y hasta 455 días.

    `modelos` son los `ModelId` a pedir: las métricas son de toda la cuenta, y
    con SEARCH solo aparecen las que tuvieron datos en las últimas dos semanas,
    así que un modelo que se dejó de usar se perdería."""
    ahora = datetime.now(timezone.utc)
    inicio = datetime.combine(desde, datetime.min.time(), base.LIMA)
    inicio = max(inicio.astimezone(timezone.utc), ahora - timedelta(days=455))
    consultas, claves = [], {}
    for i, modelo in enumerate(modelos):
        for tipo, metrica in _METRICAS.items():
            qid = f"m{i}_{tipo}"
            claves[qid] = (modelo, tipo)
            consultas.append({"Id": qid, "MetricStat": {
                "Metric": {"Namespace": "AWS/Bedrock", "MetricName": metrica,
                           "Dimensions": [{"Name": "ModelId", "Value": modelo}]},
                "Period": 3600, "Stat": "Sum"}})
    if not consultas:
        return []

    por_dia: dict[tuple[date, str], dict] = {}
    paginas = _cliente("cloudwatch").get_paginator("get_metric_data").paginate(
        MetricDataQueries=consultas, StartTime=inicio, EndTime=ahora)
    for pagina in paginas:
        for r in pagina.get("MetricDataResults", []):
            modelo, tipo = claves[r["Id"]]
            for ts, valor in zip(r.get("Timestamps", []), r.get("Values", [])):
                dia = ts.astimezone(base.LIMA).date()
                fila = por_dia.setdefault((dia, modelo), {
                    "fecha": dia, "modelo": modelo, "llamadas": 0,
                    **{t: 0 for t in TIPOS}})
                fila[tipo] += int(valor)
    return sorted(por_dia.values(), key=lambda f: (f["fecha"], f["modelo"]))


def disponible() -> tuple[bool, str]:
    """¿Responde la memoria? Para /salud, sin traerse los eventos."""
    try:
        _cliente("bedrock-agentcore").list_actors(memoryId=memoria(), maxResults=1)
        return True, "ok"
    except Exception as exc:                                 # noqa: BLE001
        return False, f"{type(exc).__name__}: {str(exc)[:160]}"
