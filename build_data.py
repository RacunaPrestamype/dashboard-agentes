#!/usr/bin/env python3
# ============================================================================
# build_data.py — genera data.js leyendo la base de cada agente
#
# Un solo tablero para los tres agentes: LeIA (SQLite), Indicadores GDP
# (Postgres) y Agente CS (memoria de Bedrock AgentCore). Cada fuente vive en
# `fuentes/` y devuelve la misma lista de consultas; acá se agregan por semana,
# por usuario y por día, y se escribe el archivo que consume index.html.
#
# Una fuente caída NO tumba el tablero: el agente queda marcado `ok: false` con
# el motivo, los demás se muestran igual y el front avisa en pantalla. Un tablero
# que no abre porque una base de tres no responde no sirve de nada.
#
# Semanas: la Semana 1 arranca el LUNES del evento más viejo de CUALQUIER agente,
# y van de lunes a domingo hasta la semana en curso. El ancla es compartida para
# que «Semana 5» sea la misma semana en los dos agentes.
#
# USO:
#   python3 build_data.py               # contra las bases
#   python3 build_data.py --demo        # sin bases, datos fabricados
#   python3 build_data.py --solo leia   # una sola fuente
# ============================================================================

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import colores
import costos
from fuentes import AGENTES, base

OUT_PATH = Path(__file__).resolve().parent / "data.js"

def _total(semanas: dict) -> int:
    return sum(sum(sum(v) for v in s["usuarios"].values()) for s in semanas.values())


def _por_uso(semanas: dict) -> list[str]:
    """Usuarios de mayor a menor uso en toda la historia del agente; a igual
    total, el que apareció primero. Es el orden en que reciben color los que
    todavía no tienen: así la primera vez los ocho colores validados van a
    quienes más se buscan en el gráfico."""
    totales: dict[str, int] = {}
    for s in semanas.values():
        for u, dias in s["usuarios"].items():
            totales[u] = totales.get(u, 0) + sum(dias)
    return sorted(base.usuarios_de(semanas), key=lambda u: -totales[u])


def recolectar(claves: list[str]) -> tuple[dict, dict]:
    """Lee cada fuente. Devuelve los eventos por agente y el estado de cada una."""
    eventos, estado = {}, {}
    for clave in claves:
        modulo = AGENTES[clave]
        try:
            eventos[clave] = modulo.leer()
            estado[clave] = {"ok": True, "detalle": ""}
        except Exception as exc:                             # noqa: BLE001
            eventos[clave] = []
            estado[clave] = {"ok": False,
                             "detalle": f"{type(exc).__name__}: {exc}"}
            print(f"   aviso: {clave} sin datos -> {estado[clave]['detalle']}",
                  file=sys.stderr)
    return eventos, estado


def recolectar_uso_llm(claves: list[str], eventos: dict, ahora: datetime) -> dict:
    """El uso del LLM de los agentes que lo exponen (hoy, el Agente CS).

    Son dos lecturas independientes —el total diario de CloudWatch y el detalle
    por llamada de la memoria— y una puede fallar sin la otra: se muestra lo que
    haya, con el motivo de lo que falte. Se pide desde el lunes del evento más
    viejo, que es donde arrancan las semanas del tablero."""
    fechas = [e["cuando"].date() for evs in eventos.values() for e in evs]
    desde = base.lunes_de(min(fechas) if fechas else (ahora - timedelta(days=90)).date())
    uso = {}
    for clave in claves:
        modulo = AGENTES[clave]
        if not hasattr(modulo, "leer_uso_diario"):
            continue
        r = {"dias": [], "llamadas": [], "fallas": []}
        for campo, leer in (("dias", lambda: modulo.leer_uso_diario(costos.modelos(), desde)),
                            ("llamadas", modulo.leer_llamadas)):
            try:
                r[campo] = leer()
            except Exception as exc:                         # noqa: BLE001
                r["fallas"].append(f"{campo}: {type(exc).__name__}: {exc}")
                print(f"   aviso: {clave} sin uso del LLM ({campo}) -> {exc}",
                      file=sys.stderr)
        uso[clave] = r
    return uso


def construir(eventos: dict, estado: dict, ahora: datetime,
              asignados: dict, uso_llm: dict | None = None) -> tuple[dict, dict]:
    """Los eventos de todas las fuentes -> (datos, meta) tal como los lee el front.

    `asignados` es {agente: {usuario: color}} con los colores ya fijados (lo que
    hay en colores.json). Se actualiza en el lugar con los usuarios nuevos; quien
    llama decide si guardarlo. `uso_llm` es lo de `recolectar_uso_llm`: solo los
    agentes que aparecen ahí llevan el bloque de costo."""
    uso_llm = uso_llm or {}
    por_semana, ancla = base.agregar(eventos, ahora)

    datos, agentes = {}, {}
    for clave, semanas in por_semana.items():
        modulo = AGENTES[clave]
        usuarios = base.usuarios_de(semanas)
        asignados[clave] = colores.asignar(asignados.get(clave, {}), _por_uso(semanas))
        datos[clave] = {
            "nombre": modulo.NOMBRE,
            "descripcion": modulo.DESCRIPCION,
            "semanas": semanas,
        }
        agentes[clave] = {
            "nombre": modulo.NOMBRE,
            "descripcion": modulo.DESCRIPCION,
            "ok": estado[clave]["ok"],
            "detalle": estado[clave]["detalle"],
            "usuarios": len(usuarios),
            "consultas": _total(semanas),
            # solo los que aparecen: los reservados no le sirven al front
            "colores": {u: asignados[clave][u] for u in usuarios},
        }
        if clave in uso_llm:
            u = uso_llm[clave]
            datos[clave]["costo"] = costos.armar(u["dias"], u["llamadas"], ancla,
                                                 list(semanas))
            agentes[clave]["costo"] = {
                "ok": not u["fallas"],
                "detalle": " · ".join(u["fallas"]),
                "llamadas_detalle": len(u["llamadas"]),
            }

    meta = {
        "generado": ahora.strftime("%d/%m/%Y %H:%M"),
        "ancla": ancla.strftime("%d/%m/%Y"),
        "agentes": agentes,
        "demo": False,
    }
    return datos, meta


def escribir(datos: dict, meta: dict) -> None:
    js = ("/* Generado por build_data.py — NO editar a mano. "
          f"Actualizado: {meta['generado']} (hora Lima) */\n"
          "window.DASHBOARD_DATA = "
          + json.dumps(datos, ensure_ascii=False, indent=2) + ";\n"
          "window.DASHBOARD_META = "
          + json.dumps(meta, ensure_ascii=False, indent=2) + ";\n")
    OUT_PATH.write_text(js, encoding="utf-8")


def demo() -> tuple[dict, dict]:
    """Datos fabricados, sin tocar ninguna base. Para trabajar el front o ver
    cómo se comporta el tablero antes de conectarlo. Queda marcado en el meta y
    el front lo avisa en pantalla."""
    import random
    rnd = random.Random(7)
    ahora = base.ahora_lima()
    ancla = base.lunes_de(ahora.date()) - timedelta(weeks=5)
    gente = {
        "leia": ["Ana Lucía Acuña", "czelada", "mfelix", "Bruno Dongo",
                 "Silvia Arrascue", "jllacza", "Pamela Rojas"],
        "gdp": ["Ana Lucía Acuña", "Bruno Dongo", "jllacza", "Pamela Rojas"],
        "analyst": ["nterrazas", "jacuna", "gcastro", "vvicuna", "rochoa"],
    }
    eventos = {}
    for clave, personas in gente.items():
        evs = []
        for semana in range(6):
            lunes = ancla + timedelta(weeks=semana)
            for _ in range(rnd.randint(20, 70)):
                cuando = (datetime.combine(lunes + timedelta(days=rnd.randint(0, 4)),
                                           datetime.min.time())
                          + timedelta(hours=rnd.randint(9, 18), minutes=rnd.randint(0, 59)))
                evs.append(base.evento(rnd.choice(personas), cuando))
        eventos[clave] = evs

    # Uso del LLM del Agente CS: ~3 llamadas por consulta, con la forma de los
    # tokens que se ven en Prod (casi toda la entrada en caché).
    dias, llamadas = {}, []
    for i, e in enumerate(eventos["analyst"]):
        n_llamadas = rnd.randint(1, 5)
        for n in range(1, n_llamadas + 1):
            # Todas con la hora del evento, como en la memoria: el uso va en el
            # mismo evento que la pregunta.
            fila = {"usuario": e["usuario"], "cuando": e["cuando"],
                    "turno": f"demo-{i}", "n": n, "de": n_llamadas,
                    "modelo": "us.openai.gpt-6.1-terra",
                    "input": rnd.randint(1, 30), "cache_read": rnd.randint(2000, 15000),
                    "cache_write": rnd.randint(500, 8000), "output": rnd.randint(40, 900),
                    "latencia_ms": rnd.randint(700, 9000)}
            llamadas.append(fila)
            d = dias.setdefault(fila["cuando"].date(), {
                "fecha": fila["cuando"].date(), "modelo": fila["modelo"], "llamadas": 0,
                **{t: 0 for t in costos.TIPOS}})
            d["llamadas"] += 1
            for t in costos.TIPOS:
                d[t] += fila[t]
    uso = {"analyst": {"dias": list(dias.values()), "llamadas": llamadas, "fallas": []}}

    estado = {c: {"ok": True, "detalle": "datos fabricados"} for c in gente}
    datos, meta = construir(eventos, estado, ahora, asignados={}, uso_llm=uso)  # no se guardan
    meta["demo"] = True
    return datos, meta


def main() -> None:
    if "--demo" in sys.argv:
        datos, meta = demo()
        escribir(datos, meta)
        print(f"OK (DEMO, datos fabricados) -> {OUT_PATH}")
        return

    claves = list(AGENTES)
    if "--solo" in sys.argv:
        pedido = sys.argv[sys.argv.index("--solo") + 1]
        claves = [c.strip() for c in pedido.split(",") if c.strip() in AGENTES]
        if not claves:
            print(f"--solo: agentes válidos: {', '.join(AGENTES)}", file=sys.stderr)
            raise SystemExit(2)

    eventos, estado = recolectar(claves)
    ahora = base.ahora_lima()
    uso_llm = recolectar_uso_llm(claves, eventos, ahora)
    # Se carga el archivo entero aunque se pida --solo: solo cambian los agentes
    # leídos, los demás se guardan como estaban.
    asignados = colores.cargar()
    datos, meta = construir(eventos, estado, ahora, asignados, uso_llm)
    escribir(datos, meta)
    colores.guardar(asignados)

    print(f"OK -> {OUT_PATH}")
    print(f"   semanas: {len(next(iter(datos.values()))['semanas']) if datos else 0}"
          f" | ancla: {meta['ancla']}")
    for clave, a in meta["agentes"].items():
        marca = "ok       " if a["ok"] else "SIN DATOS"
        print(f"   {clave:8} {marca} consultas: {a['consultas']:5} | "
              f"usuarios: {a['usuarios']:3}"
              + (f" | {a['detalle']}" if not a["ok"] else ""))
        if "costo" in a:
            total = sum(d["costo"]["total"] for s in datos[clave]["costo"]["semanas"].values()
                        for d in s["dias"])
            print(f"   {'':8} costo LLM estimado: US$ {total:,.2f} | llamadas con "
                  f"detalle: {a['costo']['llamadas_detalle']}"
                  + (f" | {a['costo']['detalle']}" if not a["costo"]["ok"] else ""))


if __name__ == "__main__":
    main()
