"""Un color por persona: distinto de los demás y el mismo para siempre.

Lo que se le pide al color en este tablero es poder seguir a alguien de una
semana a otra. Para eso tiene que cumplir dos cosas:

- **Distinto, con salto.** A una persona nueva no le toca un color al azar: al
  azar, dos colores salen casi iguales enseguida (con 22 personas, el par más
  parecido queda típicamente a ΔE 2.5, indistinguible). Le toca el color que
  queda más lejos de todos los que ya están en uso, medido en OKLab: el salto más
  grande posible. Los primeros ocho son la paleta categórica validada (que se
  distingue también con daltonismo); desde el noveno se buscan así, y hasta 24
  personas ningún par queda más cerca que el par más cercano de esos ocho
  (ΔE 9.4).
- **Fijo.** Un color asignado no se recalcula: se guarda en `colores.json` y se
  respeta en cada regeneración. Si se recalculara, alguien que entra o sale —en
  el Agente CS los eventos vencen a los 90 días— movería el color de todos los
  demás. El de quien deja de aparecer queda reservado: si vuelve, vuelve con el
  suyo, y nadie más lo hereda.

Perder `colores.json` no rompe nada: se vuelve a asignar desde cero, en el mismo
orden y con el mismo resultado que la primera vez.
"""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from pathlib import Path

RUTA = Path(os.environ.get("COLORES_PATH",
                           Path(__file__).resolve().parent / "colores.json"))

# La paleta categórica validada, en su orden: el orden es parte de lo que la hace
# distinguible con daltonismo. La reciben las primeras ocho personas del agente.
BASE = ["#257de0", "#f47230", "#00b894", "#f2a600",
        "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]

# De dónde salen los colores del noveno en adelante: una grilla en OKLCH acotada a
# lo que se lee sobre blanco sin pasar por texto (luminosidad 0.48–0.72) y que no
# se ve gris (croma >= 0.10).
_LUMINOSIDADES = (0.48, 0.56, 0.64, 0.72)
_CROMAS = (0.10, 0.14, 0.18)
_PASO_TONO = 6                                    # grados


# ---- OKLab (Björn Ottosson). Es el espacio donde la distancia se parece a la
#      diferencia que ve el ojo; en RGB dos colores "lejos" pueden verse iguales.

def _a_lineal(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _a_srgb(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _oklab(hexa: str) -> tuple[float, float, float]:
    r, g, b = (_a_lineal(int(hexa[i:i + 2], 16) / 255) for i in (1, 3, 5))
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _hex(lum: float, croma: float, tono: float) -> str | None:
    """OKLCH -> #rrggbb, o None si el color no existe en sRGB."""
    a, b = croma * math.cos(math.radians(tono)), croma * math.sin(math.radians(tono))
    l = (lum + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (lum - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (lum - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
           -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
    if any(c < -1e-4 or c > 1 + 1e-4 for c in rgb):
        return None
    return "#" + "".join(f"{round(min(max(_a_srgb(max(c, 0.0)), 0.0), 1.0) * 255):02x}"
                         for c in rgb)


_candidatos: list[str] | None = None


def candidatos() -> list[str]:
    global _candidatos
    if _candidatos is None:
        grilla = {_hex(lum, cr, t) for lum in _LUMINOSIDADES for cr in _CROMAS
                  for t in range(0, 360, _PASO_TONO)}
        _candidatos = sorted(grilla - {None})     # orden fijo: mismo resultado siempre
    return _candidatos


def distancia(a: str, b: str) -> float:
    """ΔE en OKLab ×100, la misma escala que usa el validador de la paleta."""
    return 100 * math.dist(_oklab(a), _oklab(b))


def siguiente(usados: list[str]) -> str:
    """El color para una persona nueva, dados los que ya están tomados."""
    usados = [u.lower() for u in usados]
    for c in BASE:
        if c not in usados:
            return c
    libres = [c for c in candidatos() if c not in usados]
    if not libres:                                # cientos de personas: no pasa
        return BASE[len(usados) % len(BASE)]
    return max(libres, key=lambda c: min(distancia(c, u) for u in usados))


def asignar(previos: dict[str, str], usuarios: list[str]) -> dict[str, str]:
    """Respeta tal cual los colores ya asignados; a cada usuario que no tiene,
    en el orden dado, le da el siguiente. Devuelve el mapa completo, con los
    previos que ya no aparecen incluidos (su color sigue reservado)."""
    colores = dict(previos)
    for u in usuarios:
        if u not in colores:
            colores[u] = siguiente(list(colores.values()))
    return colores


# ---- colores.json: {agente: {usuario: color}} ----

def cargar() -> dict[str, dict[str, str]]:
    try:
        return json.loads(RUTA.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        print(f"   aviso: no se pudo leer {RUTA} ({exc}); los colores se asignan "
              "desde cero", file=sys.stderr)
        return {}


def guardar(todos: dict[str, dict[str, str]]) -> None:
    """Escritura atómica: dos /regenerar a la vez no dejan el archivo a medias.
    Si no se puede escribir, el tablero sigue: los colores de esta corrida salen
    igual, solo que los nuevos no quedan fijos."""
    temporal = None
    try:
        RUTA.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=RUTA.parent,
                                         prefix=".colores-", suffix=".json",
                                         delete=False) as tmp:
            temporal = Path(tmp.name)
            json.dump(todos, tmp, ensure_ascii=False, indent=2, sort_keys=True)
        os.chmod(temporal, 0o666)       # el contenedor puede correr con otro uid
        os.replace(temporal, RUTA)
    except OSError as exc:
        if temporal is not None:
            temporal.unlink(missing_ok=True)
        print(f"   aviso: no se pudo guardar {RUTA} ({exc}); los colores nuevos "
              "no quedan fijos", file=sys.stderr)
