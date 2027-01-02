# AGENTS.md: atlas

Mapa vivo de un harness de agentes: lee un manifiesto YAML y las issues de un repo de datos, y pinta cada pieza en 2D por capas (React Flow y ELK). Trae también la línea de órdenes que valida el manifiesto, genera el catálogo y hace la revisión nocturna.

**Este repo es público y no lleva datos.** El manifiesto real y los estados se leen en el servidor, en tiempo de ejecución. Aquí solo hay código y un manifiesto de ejemplo con nombres genéricos (`tests/datos/harness.yaml`). Ningún archivo nombra repos privados, clientes, IPs ni credenciales reales: `python -m atlas revision --publico` lo comprueba cada noche y abre una issue si encuentra uno.

## Cómo se testea

- Nada se instala ni se construye en el portátil: `npm ci`, los tests y el build corren en GitHub Actions.
- `ci.yml`, con tres checks obligatorios en `main`:
  - `python`: `python -m pytest` y `python -m atlas validar tests/datos/harness.yaml`;
  - `web`: `npm test` (vitest) y `npm run build`;
  - `imagen`: build de Docker y arranque sin root, de solo lectura y con 128 MB, que responde `/salud` y la web.
- `pr-con-issue / validar` también es obligatorio (check de issue y trailers).
- El `package-lock.json` se genera con el workflow `lockfile` y entra en un PR.

## Qué no se toca

- **Datos reales:** ni el manifiesto real, ni issues, ni nombres de repos privados, ni de credenciales, ni IPs. Un ejemplo nuevo usa nombres genéricos.
- **Las credenciales no salen en la web ni en el catálogo.** La web publica los errores de `manifiesto.validar`, así que los de credenciales van en `credenciales.validar`, aparte (`tests/test_credenciales.py`).
- **El ruleset de `main`** (PR y los cuatro checks obligatorios) lo administra el dueño del repo.
- **La lista blanca de los eventos** (`atlas/evento.py`): qué campos y qué valores caben lo decide el dueño en el repo de datos. Un campo o un valor nuevo entra con su caso en `tests/test_evento.py`, y nunca uno donde quepa texto libre.
- **El recolector, apagado por defecto:** sin `ATLAS_EMISORES_FILE`, el servicio responde igual que sin él.
- **El aislamiento del contenedor:** sin root, de solo lectura (con el recolector solo escribe en `/datos`), 128 MB, `127.0.0.1:8790` y publicado solo en la red privada con `tailscale serve`, nunca con Funnel. El token va como secreto de Compose, nunca en la línea de órdenes.
- **El despliegue** es solo por digest (`deploy/desplegar.sh` con el digest que deja `publicar.yml`), y lo hace una persona en el servidor.

## Skills

- **`.agents/skills/frontend-design/`:** la skill `frontend-design` de `anthropics/skills`, copiada sin cambios del commit `c82f95bc9d46711013adb11f692bcd915f559ce0` (2026-12-04), con su licencia Apache 2.0 al lado (`LICENSE.txt`). Se lee antes de diseñar o rehacer la interfaz de `web/`.
- Una skill de terceros no se edita aquí: para cambiarla se copia de nuevo desde otro commit fijado, en su propio PR. `tests/test_skills.py` falla si un archivo no es la copia exacta, si falta la licencia o si este archivo no cita el origen y el commit.
- **`.claude/skills/` es una copia idéntica de `.agents/skills/`**, porque Claude Code solo busca skills ahí. No se edita: se cambia `.agents/skills/` y se copia la carpeta entera en el mismo PR. Lo comprueba el mismo test.

## Issues

Las issues de este repo viven en el repo de datos, que es privado: rama `<n>-slug` y trailers `Issue`, `Actor` y `Sesion` en cada commit, que exige `pr-con-issue / validar`. Por eso aquí no se enlazan.
