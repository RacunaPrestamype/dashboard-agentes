# Tablero de uso de los agentes

Un solo tablero para los tres agentes:

| clave     | agente              | qué hace                                  | de dónde salen los datos |
|-----------|---------------------|-------------------------------------------|--------------------------|
| `leia`    | **LeIA**            | consultas a la plataforma Gestora          | SQLite (`gestora.db`)    |
| `gdp`     | **Indicadores GDP** | diseño de indicadores · Gerencia de Datos  | Postgres (rol `tablero`) |
| `analyst` | **Agente CS**       | consultas del equipo de CS                 | memoria de Bedrock AgentCore; el costo del LLM, también CloudWatch |

Es el tablero de LeIA —mismo formato, mismos tres gráficos— con un selector de
agente arriba. Cada agente guarda su uso en otro lado y con otros nombres; acá
se normalizan a lo mismo y se grafican igual, así comparar uno con otro es
cambiar un `<select>` y no leer tres pantallas distintas. Abre en el Agente CS.

No levanta ningún agente ni escribe en ninguna fuente: solo lee.

---

## 1. Qué muestra

Arriba, ocho KPIs de la semana elegida, en dos filas: **consultas**,
**usuarios activos**, **promedio por día**, **tiempo de respuesta promedio**,
**costo del mes**, **costo de la semana**, **costo por llamada** y **llamadas
al LLM**: la segunda fila es la del costo, del mes a la llamada. El mes es el
del lunes de la semana elegida (la del 30/11 al 06/12 muestra noviembre), y
suma todos sus días, también los que caen en las semanas vecinas. Los cinco del uso del LLM
—el tiempo y los cuatro de costo— hoy solo los tiene el Agente CS, y en los
otros agentes quedan en «–». Los KPIs no llevan notas a la vista: lo que hay
que aclarar de uno (que el costo es un estimado, qué mide el tiempo de
respuesta, qué mes es y desde cuándo hay datos) va en su tooltip.

Abajo, a la izquierda:

- **Barras horizontales — % de uso por usuario.** Las 7 personas que más
  usaron el agente en la semana, de mayor a menor, y una octava barra «Otros»
  con el resto. Cada barra dice cantidad y porcentaje; el tooltip suma, si el
  agente registra su uso del LLM, el costo de esa persona en la semana y en el
  mes (ver § Costo estimado). Responde *quién* está usando el agente, y cuánto
  cuesta.
- **Barras horizontales — consultas por semana.** Con el mismo estilo: una
  barra por semana, la más reciente arriba, la elegida resaltada y la cantidad
  al final. Si el agente registra su uso del LLM (hoy, el Agente CS), el rótulo
  es «cantidad - costo de la semana», p. ej. `42 - $3.18`. Muestra 10 semanas
  a la vez, con ‹ › para el resto; clic en una barra la elige. Responde *cómo
  viene la adopción*, y cuánto cuesta.

A la derecha:

- **Líneas — por usuario y día de la semana.** Una línea por persona, de lunes a
  domingo. Si el agente registra su uso del LLM, al fondo va una barra pálida
  por día con el costo estimado total, en su propio eje a la derecha (las
  consultas, a la izquierda), y el tooltip de cada punto dice lo que costó esa
  persona ese día. Responde *cómo se reparte la semana*, quién sostiene el uso
  y qué días cuestan más.

### Cada persona tiene su color

El color de una persona es el mismo en todas las semanas y en los dos gráficos
que la muestran —uso por usuario y líneas—, así se la sigue al cambiar de
semana aunque cambie de puesto. Lo asigna `colores.py`, nunca el ranking de la
semana, con dos reglas:

- **Distinto, con salto.** Las primeras ocho personas reciben la paleta
  categórica validada (se distingue también con daltonismo). Desde la novena,
  cada persona nueva recibe el color **más lejano a todos los que ya están en
  uso**, medido en OKLab. No es al azar a propósito: con 22 colores al azar, el
  par más parecido queda típicamente a ΔE 2.5, indistinguible; así, hasta 24
  personas ningún par baja de ΔE 9.4, lo mismo que separa al par más cercano de
  los ocho validados.
- **Fijo.** Un color dado no se recalcula: queda en `colores.json` y se respeta
  en cada regeneración. Si se recalculara, alguien que entra o sale —en el
  Agente CS los eventos vencen a los 90 días— movería el color de todos los
  demás. El de quien deja de aparecer queda reservado: si vuelve, vuelve con el
  suyo.

La primera vez, los colores se reparten de mayor a menor uso, así los ocho
validados van a quienes más se buscan en el gráfico. Con muchas personas algún
par se va a parecer; el nombre en el eje dice siempre quién es cada una.

### Costo estimado del LLM (solo Agente CS)

Son los cinco KPIs del uso del LLM de arriba, el costo de cada persona en los
tooltips de «% de uso por usuario» y de las líneas, el costo al lado de cada
semana en «Consultas por semana» y las barras de fondo de las líneas (ver § 1).
Todo es de la semana elegida, salvo los costos del mes.

**El tiempo de respuesta es por consulta**: la suma de la latencia de las
llamadas al LLM de cada turno, que van una tras otra. Es un piso: no incluye lo
que tardan las herramientas (las consultas a la base), porque el runtime guarda
la latencia de cada llamada al modelo y no la del turno entero. Sale del
detalle por llamada: con las cuentas internas (el tiempo es del agente, no de
quién pregunta) y desde que el agente guarda ese detalle. Todo esto, y desde qué
fecha hay detalle, va en el tooltip del KPI: a la vista queda solo el número. Un turno con alguna llamada sin
latencia no entra en el promedio.

Es un **estimado**: tokens medidos × el precio de lista de `costos.py`. No es
la factura de AWS. Si cambia un precio, se corrige ahí y la próxima
regeneración recalcula toda la historia, porque lo que se guarda son tokens.

Todo el bloque de costo es de **toda la cuenta**, cuentas internas incluidas:
lo que cuesta una pregunta de prueba se paga igual. Las consultas de arriba, en
cambio, son solo del equipo de CS.

Las dos partes salen de fuentes distintas y no suman lo mismo a propósito:

- **El costo de la semana, del mes, de cada semana y de cada día, el costo por
  llamada y las llamadas** salen de las métricas `AWS/Bedrock` de CloudWatch:
  todo lo que la cuenta de prod le pidió a cada modelo. Incluye las cuentas
  internas y los turnos que fallaron, y no dice de quién es cada llamada.
- **El tiempo de respuesta y el costo de cada persona** salen de la memoria del
  agente: el detalle de cada llamada, con su usuario y las cuentas internas
  incluidas. Solo cubre los turnos desde que el runtime guarda ese detalle
  (ítem `OTHER[USAGE]`, ADR-0069 de `analyst-agent`, en prod desde el
  17/12/2026). Los turnos que fallaron no quedan en la memoria: CloudWatch los
  cuenta y estos no. Por eso las personas no suman el costo de la semana:
  faltan las cuentas internas, que no tienen barra, y lo que falló. Para un
  rango sin detalle el tooltip muestra «–», y si el rango arranca antes del
  detalle, el encabezado lo dice: «Costo (desde el 17/12):».

### La unidad es la consulta

Todo el tablero cuenta **consultas**: preguntas que una persona le hizo al
agente. Los KPIs de costo son la excepción: cuentan llamadas al LLM y dólares,
y lo dicen en su título. El costo se cruza con las consultas en dos lugares,
siempre marcado como dólares para que no se lea como otra cantidad de
consultas: el rótulo de «Consultas por semana», que suma el costo de la semana
al lado de la cantidad con «$» (la barra sigue midiendo consultas), y las
barras pálidas detrás de las líneas, en su propio eje a la derecha. Ojo al
dividir uno por otro: el costo incluye las cuentas internas y las consultas
no. La consulta es lo único que significa lo mismo en los tres, aunque cada uno la
guarde distinto —una fila de `turns`, una de `turnos`, un mensaje de rol USER en
la memoria de AgentCore—. No hay selector de métrica: un tablero donde el mismo
gráfico puede estar contando dos cosas distintas se lee mal apenas alguien manda
una captura sin decir qué tenía elegido.

### Las semanas

La **Semana 1** arranca el lunes del registro más viejo **de cualquiera de los
tres agentes**, y de ahí van de lunes a domingo hasta la semana en curso. El
ancla es compartida a propósito: si cada agente numerara desde su propio primer
registro, «Semana 5» sería una fecha distinta según cuál esté elegido y el
selector mentiría al cambiar de uno a otro. El costo es que el agente que
arrancó después abre con semanas vacías al principio; el tablero abre parado en
la última semana **con movimiento**, no en la última del calendario.

---

## 2. Correrlo

### Local

```bash
cp .env.example .env          # y completar lo que haga falta
pip install -r requirements.txt   # psycopg (GDP) y boto3 (Agente CS)
make datos                    # genera data.js leyendo las tres fuentes
make servir                   # http://localhost:8095
```

Sin ninguna fuente a mano:

```bash
make demo                     # data.js con datos fabricados; el tablero lo avisa
```

### Docker

```bash
docker compose up -d --build  # o: make tablero
```

El contenedor regenera `data.js` al arrancar y en cada `/regenerar`, así lo que
se sirve nace fresco de las fuentes.

### Que una fuente no responda no es un problema del tablero

Si una fuente falla —la base caída, la sesión de AWS vencida— ese agente queda
marcado *sin datos* con el motivo en pantalla y **los otros se muestran igual**.
Un tablero que no abre porque una fuente de tres no contesta no le sirve a
nadie. `GET /salud` dice cuál está viva.

---

## 3. Configuración

Todo por variables de entorno; ninguna es obligatoria.

| variable                   | por defecto                                   | qué hace |
|----------------------------|-----------------------------------------------|----------|
| `LEIA_DB_PATH`             | `../LeIA/db/gestora.db`                       | el archivo SQLite de LeIA |
| `LEIA_EXCLUIR_USUARIOS`    | `dacuna,admin,cpardave,dbaldeon`              | cuentas internas; se comparan contra la parte local del correo |
| `GDP_BD_URL`               | *(vacío)*                                     | Postgres del agente GDP, con el rol `tablero` |
| `GDP_EXCLUIR_EMAILS`       | `evaluacion@prestamype.com,qa@prestamype.com` | cuentas de QA y de la batería de evaluación |
| `AWS_PROFILE`              | `prod`                                        | la sesión de AWS para el Agente CS |
| `ANALYST_MEMORY_ID`        | `prod_analyst_agent_memory-gHFPoM4f9d`        | la memoria de AgentCore que se lee |
| `ANALYST_COGNITO_POOL`     | *(se busca por nombre)*                       | el user pool del que salen los nombres |
| `ANALYST_EXCLUIR_USUARIOS` | `dacuna,dbaldeon`                             | ver abajo |
| `HOST` / `PORT`            | `0.0.0.0` / `8080`                            | dónde escucha `serve.py` |
| `PUERTO_TABLERO`           | `8095`                                        | puerto publicado por compose |
| `COLORES_PATH`             | `./colores.json`                              | dónde se guarda el color de cada persona; en Docker, `/srv/estado/colores.json`, en el volumen `tablero-estado` |
| `UID_HOST` / `GID_HOST`    | `1000`                                        | con qué usuario corre el contenedor, para poder leer `~/.aws` |

**El Agente CS excluye `dacuna` y `dbaldeon`**, las mismas cuentas internas que
deja fuera LeIA: no son uso del equipo de CS, y `dacuna` sola es cerca de un
tercio de las consultas del agente. Se comparan contra el nombre ya resuelto (la
parte local del correo); un actor que Cognito no resuelve se excluye por su UUID
corto o poniéndole nombre en `actors_map.json`. En el bloque de costo sí se
cuentan, marcadas: el costo es de toda la cuenta.

**El Agente CS solo tiene los últimos 90 días.** La memoria de AgentCore borra
cada evento a los 90 días (`eventExpiryDuration`), y el tablero no guarda copia:
las semanas más viejas de ese agente se van vaciando solas.

### El tablero nunca escribe

Cada fuente se conecta con lo mínimo para leer:

- **LeIA** abre el archivo con `mode=ro`. A propósito **sin** `immutable=1`: la
  base está en WAL, e ignorar el `-wal` deja fuera todo lo escrito desde el
  último checkpoint, o sea las consultas de hoy. Por eso el volumen se monta
  `rw` aunque no se escriba — SQLite necesita tocar el `-shm` para leer el
  `-wal`; la conexión sigue siendo de solo lectura.
- **GDP** usa el rol `tablero`, que solo tiene `SELECT` (`db/04_rol_tablero.sh`
  en ese repo). Nunca el rol `agente`: ese escribe, y un proceso de reporting no
  tiene por qué poder.
- **Agente CS** solo hace llamadas `list_*` a AgentCore y a Cognito, y
  `cloudwatch:GetMetricData` para los tokens. Las credenciales son las del
  host, montadas en `/aws` en solo lectura. Si CloudWatch o la memoria no
  responden, el bloque de costo muestra lo que haya y avisa qué faltó; las
  consultas no se ven afectadas.

Lo único que este proceso escribe es su propio `data.js` y `colores.json`, el
color que ya se le dio a cada persona.

---

## 4. De dónde sale cada número

|              | LeIA                                 | GDP | Agente CS |
|--------------|--------------------------------------|-----|---------|
| una consulta | fila de `turns`                      | fila de `turnos` con `estado <> 'en_curso'` | item de rol `USER` en un evento |
| usuario      | `chats.user_id` → `users`            | `conversaciones.usuario_id` → `usuarios` | `actorId` (el `sub` de Cognito) |
| nombre       | `display_name`, si no el correo sin dominio | `usuarios.nombre`, si no el correo sin dominio | el correo del user pool, si no el UUID corto |
| hora         | `created_at` es UTC → se pasa a Lima | `timestamptz` → `AT TIME ZONE 'America/Lima'` | `eventTimestamp` trae tz → se pasa a Lima |

Cuatro decisiones que vale explicitar:

- **Ningún turno se filtra por estado en LeIA**, y en GDP solo se dejan fuera los
  `en_curso`. Un turno que terminó en error igual fue una pregunta que alguien
  hizo. Los `en_curso` de GDP son corridas abiertas —o colgadas porque el
  proceso murió—, no preguntas atendidas.
- **La hora es siempre la de Lima.** Sin convertir, todo lo de después de las
  19:00 cae en el día siguiente y los días pico salen corridos.
- **Los nombres del Agente CS se resuelven contra Cognito**, porque el `actorId` es
  un UUID y un gráfico con seis UUIDs no dice nada. Si el pool no se puede leer, el
  tablero muestra el UUID corto y sigue: que no se resuelva un nombre no es
  motivo para no mostrar el uso.
- **`actors_map.json` pisa cualquier nombre.** Es la salida manual para los
  actores que no están en el pool (hoy, tres de nueve): un JSON plano de
  `actorId` a nombre, en la raíz del repo.

---

## 5. Los archivos

```
index.html        el tablero (Chart.js por CDN). Lee window.DASHBOARD_DATA.
data.js           lo genera build_data.py. El versionado está vacío a propósito.
build_data.py     orquesta: lee cada fuente, agrega y escribe data.js.
colores.py        el color de cada persona: distinto de los demás y fijo.
costos.py         precios del LLM por modelo y el costo armado por semana y día.
colores.json      lo genera build_data.py; no se versiona. Borrarlo reasigna.
serve.py          sirve la carpeta + /regenerar y /salud.
fuentes/
  base.py         semanas, agregación y el formato del evento. No sabe de fuentes.
  leia.py         SQLite de LeIA        -> consultas
  gdp.py          Postgres de GDP       -> consultas
  analyst.py      AgentCore + Cognito   -> consultas  (Agente CS)
                  CloudWatch + AgentCore -> uso del LLM: tokens por día y por llamada
```

El corte es ese: **una fuente sabe de su origen y de nada más**, y devuelve
siempre lo mismo:

```python
{"usuario": "czelada", "cuando": datetime(hora Lima)}
```

`base.py` agrega esos eventos por semana, usuario y día. El front no sabe de
dónde salieron.

### Agregar un agente

1. Un módulo en `fuentes/` con `NOMBRE`, `DESCRIPCION`, `leer()` y
   `disponible()`.
2. Su línea en `AGENTES`, en `fuentes/__init__.py`.

Nada más: selector, semanas, colores, KPIs y los tres gráficos salen solos.

Para que muestre el bloque de costo, el módulo suma `leer_uso_diario(modelos,
desde)` y `leer_llamadas()`, con las formas que describe `costos.py`, y sus
modelos van en `PRECIOS`.

---

## 6. Endpoints

| ruta         | qué hace |
|--------------|----------|
| `/`          | el tablero |
| `/regenerar` | relee las fuentes y reescribe `data.js`. Es el botón «Actualizar» |
| `/salud`     | si responde la fuente de cada agente, y si hay `data.js` |

```bash
make salud     # curl /salud formateado
```

---

Analítica Avanzada & AI · Prestamype Holding
