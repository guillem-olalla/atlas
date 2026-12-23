#!/usr/bin/env bash
# Enciende el recolector de eventos y da de alta un emisor. Con sudo, desde la carpeta de deploy/, y
# despues de preparar.sh:
#
#   sudo bash recolector.sh EMISOR ORIGEN[,ORIGEN...]
#
# La primera vez crea /srv/atlas/datos (la base, atlas:atlas 750) y el archivo de emisores (root:atlas
# 640), y copia compose.recolector.yaml y desplegar.sh. Surte efecto en el siguiente desplegar.sh.
# Cada vez suma una linea al archivo de emisores. El token se genera aqui y no sale por pantalla: queda
# en /srv/atlas/secrets/emisor-EMISOR (root:root 600), para llevarlo al emisor. Con el recolector ya
# en marcha, el alta vale desde ese momento, sin reiniciar.
# Para rotar o quitar un emisor se borra su linea del archivo; para rotar, se vuelve a ejecutar esto.
set -euo pipefail

[[ "$(id -u)" == 0 ]] || { echo "ejecutalo con sudo" >&2; exit 1; }
EMISOR="${1:?falta el nombre del emisor}"
ORIGENES="${2:?faltan sus origenes, separados por comas}"
ORIGEN_ARCHIVOS="$(cd "$(dirname "$0")" && pwd)"
DIR=/srv/atlas
ARCHIVO="$DIR/secrets/atlas_emisores"
ID='[a-z0-9]+(-[a-z0-9]+)*'

[[ "$EMISOR" =~ ^$ID$ && "$ORIGENES" =~ ^$ID(,$ID)*$ ]] || { echo "emisor y origenes van en minusculas, cifras y guiones" >&2; exit 2; }
if [[ ! -d "$DIR/secrets" ]] || ! id atlas >/dev/null 2>&1; then
  echo "falta $DIR: ejecuta antes preparar.sh" >&2; exit 1
fi

install -d -o atlas -g atlas -m 750 "$DIR/datos"
[[ -f "$ARCHIVO" ]] || install -o root -g atlas -m 640 /dev/null "$ARCHIVO"
if grep -qE "^${EMISOR}[[:space:]]" "$ARCHIVO"; then
  echo "$EMISOR ya esta de alta: para rotarlo, borra antes su linea de $ARCHIVO" >&2; exit 1
fi

umask 077
TOKEN="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
printf '%s\n' "$TOKEN" > "$DIR/secrets/emisor-$EMISOR"
# Se anade a la misma copia del archivo: si se cambiara por otro, el contenedor seguiria viendo el viejo.
printf '%s %s %s\n' "$EMISOR" "$TOKEN" "$ORIGENES" >> "$ARCHIVO"
install -o root -g root -m 644 "$ORIGEN_ARCHIVOS/compose.recolector.yaml" "$DIR/compose.recolector.yaml"
install -o root -g root -m 755 "$ORIGEN_ARCHIVOS/desplegar.sh" "$DIR/desplegar.sh"

echo "--- $EMISOR dado de alta para: $ORIGENES"
echo "su token esta en $DIR/secrets/emisor-$EMISOR"
stat -c '%U:%G %a %n' "$DIR/datos" "$ARCHIVO" "$DIR/secrets/emisor-$EMISOR" "$DIR/compose.recolector.yaml"
