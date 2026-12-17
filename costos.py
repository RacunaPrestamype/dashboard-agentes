"""El costo estimado del LLM: precios por modelo y armado por semana.

Es un **estimado**: tokens medidos × precio de lista. No es la factura de AWS
(que puede traer descuentos, créditos o redondeos) y los precios de acá se
actualizan a mano. Se guardan los tokens y el precio se aplica al armar el
data.js: si cambia un precio, la próxima regeneración recalcula toda la historia.

Una fuente con uso del LLM entrega dos listas (ver `fuentes/analyst.py`):

    dias      {"fecha": date, "modelo", "llamadas", "input", "cache_read",
               "cache_write", "output"}   — el total de la cuenta, sin usuario
    llamadas  {"usuario", "interna", "cuando": datetime(Lima), "turno", "n", "de",
               "modelo", "input", "cache_read", "cache_write", "output",
               "latencia_ms"}   — `interna`: cuenta de las que no cuentan como uso

`input` es la entrada SIN caché: los cuatro tipos suman sin contar dos veces.
"""

from __future__ import annotations

from datetime import date

from fuentes import base

TIPOS = ("input", "cache_read", "cache_write", "output")

# US$ por millón de tokens, por ModelId de Bedrock (us-east-1). Un modelo que no
# está acá no se pide a CloudWatch, y sus llamadas salen sin costo.
PRECIOS = {
    "us.openai.gpt-6.1-terra": {
        "nombre": "GPT-6.1 Terra",
        # Lista de OpenAI (US$ 1 / 0,05 / 5) + 10% del inference profile `us.`
        # de Bedrock. Sale de fuentes de terceros: confirmar en la página de
        # precios de Bedrock. La caché escrita va al precio de la entrada.
        "input": 1.10, "cache_read": 0.055, "cache_write": 1.10, "output": 5.50,
    },
    "minimax.minimax-m2.5": {
        "nombre": "MiniMax M2.5",
        # Página de precios de Bedrock, us-east-1. Sin caché.
        "input": 0.30, "cache_read": 0.30, "cache_write": 0.30, "output": 1.20,
    },
}


def modelos() -> list[str]:
    return list(PRECIOS)


def costo(modelo: str, tokens: dict) -> dict | None:
    """US$ por tipo de token y el total. `None` si el modelo no tiene precio."""
    precio = PRECIOS.get(modelo)
    if precio is None:
        return None
    c = {t: tokens.get(t, 0) * precio[t] / 1e6 for t in TIPOS}
    c["total"] = sum(c.values())
    return c


def _vacio() -> dict:
    return {"llamadas": 0, "tokens": {t: 0 for t in TIPOS},
            "costo": {**{t: 0.0 for t in TIPOS}, "total": 0.0}}


def _redondear(v):
    """Floats a 6 decimales (un millonésimo de dólar), en cualquier anidamiento:
    sin esto data.js arrastra colas como 0.13570480000000001."""
    if isinstance(v, float):
        return round(v, 6)
    if isinstance(v, dict):
        return {k: _redondear(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_redondear(x) for x in v]
    return v


def por_semana(dias: list[dict], llamadas: list[dict], ancla: date,
               etiquetas: list[str]) -> dict:
    """{etiqueta de semana: {"dias": [7 x {llamadas, tokens, costo}], "llamadas": [...]}}.

    Usa el ancla de las semanas de consultas, así «Semana 5» es la misma semana
    en los dos bloques del tablero. Lo de antes del ancla o después de la
    semana en curso queda afuera, igual que las consultas."""
    semanas = {e: {"dias": [_vacio() for _ in range(7)], "llamadas": []}
               for e in etiquetas}

    def semana_de(d: date) -> dict | None:
        n = base.indice_semana(d, ancla)
        return semanas.get(base.etiqueta_semana(n, ancla)) if n >= 1 else None

    for f in dias:
        s = semana_de(f["fecha"])
        c = costo(f["modelo"], f)
        if s is None or c is None:
            continue
        dia = s["dias"][f["fecha"].weekday()]
        dia["llamadas"] += f["llamadas"]
        for t in TIPOS:
            dia["tokens"][t] += f[t]
            dia["costo"][t] += c[t]
        dia["costo"]["total"] += c["total"]

    # El turno más reciente primero y, dentro de cada turno, sus llamadas en
    # orden (1, 2, 3): el sort es estable también con reverse=True.
    en_orden = sorted(llamadas, key=lambda f: f["n"])
    for f in sorted(en_orden, key=lambda f: f["cuando"], reverse=True):
        s = semana_de(f["cuando"].date())
        if s is None:
            continue
        c = costo(f["modelo"], f)
        s["llamadas"].append({
            "cuando": f["cuando"].strftime("%d/%m %H:%M"),
            "dia": f["cuando"].weekday(),
            "usuario": f["usuario"],
            "interna": bool(f.get("interna")),
            "turno": f["turno"],
            "n": f["n"],
            "de": f["de"],
            "modelo": PRECIOS.get(f["modelo"], {}).get("nombre", f["modelo"]),
            **{t: f[t] for t in TIPOS},
            "latencia_ms": f["latencia_ms"],
            "costo": round(c["total"], 6) if c else None,
        })

    return {e: _redondear(s) for e, s in semanas.items()}


def armar(dias: list[dict], llamadas: list[dict], ancla: date,
          etiquetas: list[str]) -> dict:
    """Lo que viaja en data.js como `DATA[agente].costo`."""
    return {
        "precios": {m: {k: v for k, v in p.items()} for m, p in PRECIOS.items()},
        "semanas": por_semana(dias, llamadas, ancla, etiquetas),
    }
