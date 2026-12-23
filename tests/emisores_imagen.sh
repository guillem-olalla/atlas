#!/usr/bin/env bash
# Alta, rotacion y baja de un emisor con deploy/recolector.sh contra la imagen de verdad. Con sudo; la corre
# `ci.yml` (job imagen). Usa /srv/atlas y el usuario atlas, como un servidor, asi que se niega a empezar si
# ya hay algo ahi. Los tokens no pasan por la linea de ordenes: curl lee la cabecera de un archivo.
#
#   sudo bash tests/emisores_imagen.sh IMAGEN
set -euo pipefail

IMAGEN="${1:?falta la imagen}"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SEC=/srv/atlas/secrets
[[ ! -e /srv/atlas ]] || { echo "ya hay un /srv/atlas: esta prueba es para una maquina de usar y tirar" >&2; exit 1; }
docker rm -f atlas > /dev/null 2>&1 || true  # el del paso anterior tiene otros emisores, y recolector.sh avisaria
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

id atlas > /dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin atlas
install -d -o root -g root -m 755 /srv/atlas
install -d -o root -g atlas -m 711 "$SEC"
echo token-de-prueba > "$TMP/github"
chmod 644 "$TMP/github"

fallo() { echo "FALLA: $*" >&2; exit 1; }
recolector() {
  local codigo=0
  bash "$RAIZ/deploy/recolector.sh" "$@" > "$TMP/salida" 2>&1 || codigo=$?
  cat "$TMP/salida" >> "$TMP/salidas"
  return "$codigo"
}
arrancado() { docker inspect -f '{{.State.StartedAt}} {{.RestartCount}}' atlas; }

encender() {
  docker rm -f atlas > /dev/null 2>&1 || true
  docker run -d --name atlas --user "$(id -u atlas):$(id -g atlas)" --read-only --tmpfs /tmp:size=16m --cap-drop ALL \
    --security-opt no-new-privileges:true --memory 128m \
    -e ATLAS_REPO=ejemplo/datos -e ATLAS_MANIFIESTO=harness.yaml -e ATLAS_TOKEN_FILE=/run/secrets/github_token \
    -e ATLAS_EMISORES_FILE=/run/secrets/atlas_emisores -v "$TMP/github:/run/secrets/github_token:ro" \
    -v "$SEC/atlas_emisores:/run/secrets/atlas_emisores:ro" -v /srv/atlas/datos:/datos -p 127.0.0.1:8790:8790 "$IMAGEN" > /dev/null
  for _ in $(seq 1 60); do curl -s -o /dev/null http://127.0.0.1:8790/salud && return; sleep 0.5; done
  fallo "el servicio no arranca"
}

# espera CODIGO CABECERA ORIGEN: manda un evento con ese token y mira la respuesta.
espera() {
  local ts codigo
  ts="$(date -u +%Y-%m-%dT%H:%M:%S.%6NZ)"
  codigo="$(curl -s -o /dev/null -w '%{http_code}' -H "@$2" -d "{\"ts\":\"$ts\",\"origen\":\"$3\",\"tipo\":\"llamada\"}" http://127.0.0.1:8790/evento)"
  [[ "$codigo" == "$1" ]] || fallo "se esperaba $1 y da $codigo (${2##*/})"
}
guardar_token() { { printf 'Authorization: Bearer '; cat "$SEC/emisor-$1"; } > "$TMP/$2"; }

recolector 7mares agente-x,24horas || fallo "el alta: $(cat "$TMP/salida")"
recolector emisor-dos servicio-y
encender
desde="$(arrancado)"
inodo="$(stat -c %i "$SEC/atlas_emisores")"
guardar_token 7mares uno
guardar_token emisor-dos dos
espera 201 "$TMP/uno" agente-x
espera 201 "$TMP/uno" 24horas
espera 201 "$TMP/dos" servicio-y

# Un alta que el servicio no entenderia no se escribe, y los demas siguen entrando.
antes="$(sha256sum "$SEC/atlas_emisores")"
if recolector 1234palabras agente-x; then fallo "acepta un emisor que el servicio rechaza"; fi
if recolector emisor-tres agente-x,1234palabras; then fallo "acepta un origen que el servicio rechaza"; fi
if recolector 7mares agente-x; then fallo "da de alta dos veces al mismo"; fi
grep -q -- "--rotar" "$TMP/salida" || fallo "no dice que para eso esta --rotar"
[[ "$(sha256sum "$SEC/atlas_emisores")" == "$antes" ]] || fallo "un alta rechazada ha cambiado el archivo"
espera 201 "$TMP/uno" agente-x

# Alta con el servicio en marcha.
recolector emisor-tres tarea-z
grep -q "ya lo ve" "$TMP/salida" || fallo "no comprueba el contenedor"
guardar_token emisor-tres tres
espera 201 "$TMP/tres" tarea-z

# Rotar: vale el nuevo, el viejo no, y los origenes son los mismos.
recolector --rotar 7mares
guardar_token 7mares uno-nuevo
espera 401 "$TMP/uno" agente-x
espera 201 "$TMP/uno-nuevo" agente-x
espera 201 "$TMP/uno-nuevo" 24horas
espera 403 "$TMP/uno-nuevo" servicio-y

# Quitar: 401 al momento, sin su archivo, y los demas igual.
recolector --quitar 7mares
espera 401 "$TMP/uno-nuevo" agente-x
[[ ! -e "$SEC/emisor-7mares" ]] || fallo "queda el token del emisor quitado"
espera 201 "$TMP/dos" servicio-y
if recolector --quitar 7mares; then fallo "quita dos veces al mismo"; fi

# Dos nombres que como numero son el mismo no son el mismo emisor.
recolector 1e3 agente-x
recolector 1e03 agente-x
guardar_token 1e03 numero
recolector --quitar 1e3
espera 201 "$TMP/numero" agente-x

# Con una linea mala escrita a mano no entra nadie. No se da de alta a otro encima, y quitarla lo arregla.
echo "Puesto-A-Mano corto agente-x" >> "$SEC/atlas_emisores"
espera 503 "$TMP/dos" servicio-y
antes="$(sha256sum "$SEC/atlas_emisores")"
if recolector emisor-cuatro agente-x; then fallo "da de alta sobre un archivo roto"; fi
[[ "$(sha256sum "$SEC/atlas_emisores")" == "$antes" && ! -e "$SEC/emisor-emisor-cuatro" ]] || fallo "ha escrito sobre un archivo roto"
recolector --quitar Puesto-A-Mano
espera 201 "$TMP/dos" servicio-y

[[ "$(arrancado)" == "$desde" ]] || fallo "el contenedor se ha reiniciado"
[[ "$(stat -c %i "$SEC/atlas_emisores")" == "$inodo" ]] || fallo "el archivo de emisores ya no es el mismo"
[[ "$(stat -c '%U:%G %a' "$SEC/atlas_emisores")" == "root:atlas 640" ]] || fallo "han cambiado los permisos"
[[ -z "$(find "$SEC" -name '.nuevo.*')" ]] || fallo "queda una copia del archivo de emisores"

# Si alguien lo edito con sed -i, el contenedor sigue con el viejo: la orden lo tiene que decir.
sed -i '/^emisor-tres /d' "$SEC/atlas_emisores"
espera 201 "$TMP/tres" tarea-z
if recolector --quitar emisor-tres; then fallo "da por quitado un token que todavia vale"; fi
grep -q "docker restart atlas" "$TMP/salida" || fallo "no dice como arreglarlo"
docker restart atlas > /dev/null
for _ in $(seq 1 60); do curl -s -o /dev/null http://127.0.0.1:8790/salud && break; sleep 0.5; done
espera 401 "$TMP/tres" tarea-z

if grep -qF -f <(cut -d' ' -f3 "$TMP/uno" "$TMP/dos" "$TMP/tres") <(docker logs atlas 2>&1; cat "$TMP/salidas"); then fallo "un token sale en los registros"; fi
echo "emisores: alta, rotacion y baja al momento, sin reiniciar; un token retirado da 401"
