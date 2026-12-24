# Atlas

Mapa vivo de un harness de agentes: qué piezas hay (agentes, servicios, workflows, almacenes, APIs), cómo se llaman entre sí y en qué estado está cada una. Se pinta en 2D por capas, una columna por capa, con React Flow y la disposición de ELK.

Este repo es público y **no lleva datos**. El manifiesto real y los estados se leen en tiempo de ejecución, en el servidor, con un token de solo lectura. Aquí solo hay código y un manifiesto de ejemplo con nombres genéricos (`tests/datos/harness.yaml`).

## Qué hace la v1

- Lee un manifiesto YAML (nodos y aristas) y las issues del repo de datos, y calcula el estado de cada nodo:
  - con `issue`: cerrada = hecho; abierta con `bloqueado` = bloqueado; abierta con `en-curso` = en curso; el resto = pendiente (si lleva las dos etiquetas, gana `bloqueado`);
  - sin `issue`: hecho si `existe: true`, pendiente si no.
- Web: selector de fase (se ven esa fase y las anteriores), filtros por capa, estado, tipo, cliente y marca `personal`, y aislar uno o varios nodos (o un proyecto entero) con sus vecinos a N saltos.
- Al cambiar los filtros o el aislamiento, el mapa encuadra lo que queda. Con el teclado, Enter o Espacio abren la ficha de una pieza y Escape la cierra.
- Si la primera lectura del mapa falla, la web lo dice y lo vuelve a intentar cada 10 segundos.
- Avisos visibles si los datos tienen más de 15 minutos, si el token caduca en menos de 14 días o si la última lectura falló.
- Línea de comandos para el repo de datos:
  - `python -m atlas validar MANIFIESTO [--issues issues.json] [--local REPO=CARPETA]`: forma del manifiesto, que cada issue tenga su nodo (o la etiqueta `fuera-del-camino-critico`), que cada pieza desplegable del repo esté en algún `cubre`, que `existe` cuadre con esas piezas y que cada credencial que nombran los archivos esté declarada.
  - `python -m atlas catalogo MANIFIESTO SALIDA --url-issues URL`: catálogo de agentes en markdown.
  - `python -m atlas revision MANIFIESTO --salida INFORME [--salida-credenciales INFORME] [--issues issues.json] [--publico REPO] [--datos REPO]`: revisión nocturna de todos los repos del manifiesto. En `--salida`, los desajustes: `cubre` y `existe` frente a los repos, issues sin nodo, repos públicos sin nodo y nombres privados en el repo público. En `--salida-credenciales`, las credenciales sin declarar, las que caducan en menos de 14 días y lo que no se ha podido leer.

Una pieza desplegable es un workflow de Actions, un servicio de Compose, un flujo de n8n exportado (`n8n/*.json`) o una unidad de systemd (`.service`, `.timer`). En `cubre` se escribe como `dueno/repo:ruta` o `dueno/repo:ruta#servicio`.

## Credenciales

La sección `credenciales` del manifiesto declara cada clave con su nombre, dónde vive, qué la usa, sus permisos y su caducidad. **Nunca un valor:** no hay campo para él, y un texto con forma de clave da error sin imprimirse. Los campos y las formas de `vive` están en `atlas/credenciales.py`, y hay un ejemplo en `tests/datos/harness.yaml`.

- Los nombres salen de los archivos: `secrets` de los workflows y su entorno, `secrets` y `env_file` de Compose (en su plantilla `.env.example`, nunca en el `.env`), `LoadCredential` de systemd y los flujos de n8n. No hace falta un permiso para leer secretos.
- Si una credencial no tiene fecha de caducidad, lo dice (`nunca`, `efimera`, `desconocida` o `sin-crear`) y lleva una fecha en `revisar`.
- Lo que no se puede saber (un nombre dinámico, un `env_file` sin plantilla, un repo ilegible) es un aviso, no un visto bueno.
- De una variable de entorno solo se sabe que es un secreto por su nombre (`TOKEN`, `SECRET`, `API_KEY`, `CLAVE`…).
- La web y el catálogo no enseñan nada de esta sección, tampoco sus errores: por eso los da `credenciales.validar` y no `manifiesto.validar`.

## Desarrollo

Nada se instala ni se construye en el portátil: `npm ci`, los tests y el build corren en GitHub Actions (`ci.yml`). El `package-lock.json` se genera con el workflow `lockfile` y se sube en un PR.

- `ci.yml`: `python` (pytest), `web` (vitest y build) e `imagen` (build de Docker y arranque sin root, de solo lectura y con 128 MB; después, el recolector con 50 emisores a la vez, `tests/carga_imagen.py`, y las cifras en el resumen del job). Los tres son obligatorios en `main`.
- `publicar.yml`: en cada push a `main`, publica la imagen en GHCR y deja su digest en el resumen del job.

## Despliegue

Solo por digest, con `deploy/desplegar.sh`, en un contenedor sin root, de solo lectura, con `mem_limit` de 128 MB, escuchando en `127.0.0.1:8790` y publicado solo en la red privada con `tailscale serve` (nunca con Funnel). El token va como secreto de Compose en un archivo `root:atlas 640`.

1. Una vez, con sudo: `sudo bash deploy/preparar.sh DUENO/REPO-DE-DATOS ruta/al/manifiesto.yaml`. Crea el usuario `atlas`, `/srv/atlas`, el archivo vacío del token y `tailscale serve` en el 8443.
2. Una persona rellena el token sin que pase por la línea de comandos: `sudo sh -c 'cat > /srv/atlas/secrets/github_token'`, pega, Intro y Ctrl-D.
3. Cada versión, sin sudo, desde un usuario del grupo docker: `/srv/atlas/desplegar.sh ghcr.io/DUENO/atlas@sha256:…`, con el digest que deja `publicar.yml`.

## Recolector de eventos

El mismo servicio puede recibir lo que va pasando y enseñarlo en vivo. **Viene apagado:** sin `ATLAS_EMISORES_FILE` no hay rutas nuevas ni base de datos, y todo responde como antes (`test_sin_configurar_todo_responde_igual_que_antes`).

| Ruta | Qué hace |
|---|---|
| `POST /evento` | Guarda un evento. `Authorization: Bearer <token del emisor>`. 201 si es nuevo y 200 si ya estaba. |
| `GET /flujo` | Los eventos según llegan, por SSE. Al reconectar sigue donde estaba (`Last-Event-ID` o `?desde=ID`). |
| `GET /estado` | El resumen de las últimas `?horas=` (24; hasta 720): coste por modelo, reglas del router, piezas y emisores. |

**Qué cabe en un evento.** Solo los 16 campos de `atlas/evento.py`, y cada uno con sus valores: listas cerradas, números con tope o identificadores cortos. Un campo de más o un valor que no encaja rechaza el evento entero, y la respuesta no repite lo que se mandó. Lo que no se sabe se omite; un cero quiere decir cero.

```json
{"ts": "2026-01-01T10:00:00.123Z", "origen": "agente-x", "destino": "servicio-y", "tipo": "llamada", "resultado": "ok", "latencia_ms": 84}
```

**Quién puede mandar.** El archivo de emisores es un secreto, con una línea por emisor: nombre, token y los orígenes en cuyo nombre puede hablar. Se vuelve a leer cuando cambia. Un archivo mal escrito cierra la puerta a todos.

**Repetir un envío no lo duplica.** La identidad de un evento es el SHA-256 del emisor y del propio evento, así que no hace falta un campo más. A cambio, `ts` lleva milésimas como mínimo (mejor, millonésimas): dos eventos iguales hasta en eso son el mismo.

**Los fallos no llegan al mapa.** Con el disco lleno, sin permisos o con la base dañada, `/evento` da 503 y lo demás sigue. Una base dañada se aparta como `eventos.db.apartada`, sin borrarla, y se empieza otra. Los eventos se borran a los 30 días o al pasar de un millón.

**Encenderlo.** Con el Atlas ya desplegado, `sudo bash deploy/recolector.sh EMISOR origen-1,origen-2` da de alta un emisor y deja su token en un archivo, sin enseñarlo. La primera vez crea también la carpeta de datos e instala `compose.recolector.yaml`; hace falta un `desplegar.sh` después. Para apagarlo se quita `/srv/atlas/compose.recolector.yaml` y se vuelve a desplegar.

**Retirar o cambiar un token.** `sudo bash deploy/recolector.sh --quitar EMISOR` lo da de baja y borra su token; `--rotar EMISOR` le da uno nuevo con los mismos orígenes. Las dos valen al momento, sin reiniciar, y la orden comprueba que el contenedor en marcha ya lo ve. El archivo de emisores no se edita a mano: `sed -i` y casi todos los editores lo cambian por otro, y el contenedor seguiría con el viejo, con el token retirado todavía válido.

**En la web.** Con el recolector encendido, la pieza que hace algo y su conexión se iluminan durante 8 segundos, con el modelo y el coste estimado, y un panel cuenta la actividad, el coste por modelo y qué regla del router eligió. Lo que no se sabe sale como «sin datos», nunca como cero. Una pieza que no está en el manifiesto aparece en la columna «Faltan por declarar». Si el flujo se corta, el mapa sigue, lo dice y se reconecta solo desde el último evento visto. Al abrir, recargar o reconectar solo se enciende lo que aún lo estaría, lo de los últimos 8 segundos según la hora que da el servidor en `/estado`, y no la del móvil. Lo anterior se apunta en la lista sin luz. Con «reducir movimiento» se ilumina igual, sin animación.

**El mapa sigue a la actividad.** Se acerca solo a lo último que se enciende y a su conexión, hasta que se leen los nombres. Si las dos puntas están muy lejos, caben las dos y sus nombres salen en grande encima. No salta con cada evento: si lo nuevo ya se ve, se queda, y entre un movimiento y otro pasan 6 segundos como mínimo (20 si lo que hay delante sigue activo). Si alguien mueve o acerca el mapa, deja de moverse solo hasta que pulse «Seguir la actividad». Con «reducir movimiento» en el sistema, cambia de sitio sin animación.

| Escritorio | iPhone |
|---|---|
| ![Un mapa de 150 piezas, acercado a los dos agentes que trabajan, y el panel de actividad](docs/en-vivo-escritorio.png) | ![Lo mismo en un iPhone, con el panel debajo del mapa](docs/en-vivo-iphone.png) |

Las capturas son con 150 piezas y cifras inventadas.

**Variables:** `ATLAS_EMISORES_FILE` lo enciende, `ATLAS_DATOS` es la carpeta de la base (`/datos`) y `ATLAS_MODELOS` suma nombres de modelo que la lista de `atlas/evento.py` no conoce, separados por comas.
