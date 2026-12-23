#!/usr/bin/env bash
# Enciende el recolector de eventos y da de alta, quita o rota un emisor. Con sudo, desde la carpeta de
# deploy/, y despues de preparar.sh:
#
#   sudo bash recolector.sh EMISOR ORIGEN[,ORIGEN...]   alta
#   sudo bash recolector.sh --quitar EMISOR             su token deja de valer y se borra
#   sudo bash recolector.sh --rotar EMISOR              token nuevo, con los mismos origenes
#
# El primer alta crea /srv/atlas/datos (la base, atlas:atlas 750) y el archivo de emisores (root:atlas
# 640), y copia compose.recolector.yaml y desplegar.sh. Surte efecto en el siguiente desplegar.sh. Con el
# recolector ya en marcha, las tres ordenes valen desde ese momento, sin reiniciar.
# El token se genera aqui y no sale por pantalla: queda en /srv/atlas/secrets/emisor-EMISOR (root:root
# 600), para llevarlo al emisor.
#
# El archivo de emisores no se toca a mano. El contenedor tiene montado ese archivo, no su nombre:
# `sed -i` y casi todos los editores lo cambian por otro, y el contenedor seguiria con el viejo y con el
# token retirado todavia valido. Aqui se reescribe el mismo, y al acabar se comprueba que el contenedor ve
# lo nuevo. Antes de escribir se revisa entero con las reglas de atlas/emisores.py, porque una linea mala
# cierra la puerta a todos; tests/test_recolector_sh.py comprueba que las dos versiones dicen lo mismo.
set -euo pipefail
export LC_ALL=C  # con otro idioma, [a-z] puede incluir mayusculas y letras con tilde

DIR=/srv/atlas
ARCHIVO="$DIR/secrets/atlas_emisores"

# ---------- las reglas de atlas/evento.py (es_id) y atlas/emisores.py (interpretar) ----------

PARTE='([0-9]{0,3}[a-z]{1,16}|[a-z0-9]{1,6})'
es_id() {
  local empieza='^[0-9]{0,3}[a-z]' entero="^$PARTE(-$PARTE){0,4}\$"
  [[ ${#1} -le 40 && "$1" =~ $empieza && "$1" =~ $entero ]]
}

son_origenes() {  # ids separados por comas, sin ninguno vacio
  local resto="$1,"
  while [[ -n "$resto" ]]; do
    es_id "${resto%%,*}" || return 1
    resto="${resto#*,}"
  done
}

# Revisa un archivo de emisores. Si algo falla dice la linea y el motivo, nunca lo que pone.
revisar() {
  local n=0 linea emisor token origenes sobra vistos=" " re_token='^[A-Za-z0-9_-]{32,128}$'
  iconv -f UTF-8 -t UTF-8 "$1" > /dev/null 2>&1 || { echo "no es texto UTF-8" >&2; return 1; }
  [[ "$(tr -d '\11\12\15\40-\176\200-\377' < "$1" | wc -c)" -eq 0 ]] || { echo "lleva caracteres de control" >&2; return 1; }
  while IFS= read -r linea || [[ -n "$linea" ]]; do
    n=$((n + 1))
    read -r emisor token origenes sobra <<< "${linea//$'\r'/ }" || true
    [[ -z "$emisor" || "$emisor" == "#"* ]] && continue
    [[ -n "$origenes" && -z "$sobra" ]] || { echo "linea $n: tiene que ser emisor, token y origenes" >&2; return 1; }
    es_id "$emisor" || { echo "linea $n: el emisor no tiene forma de id" >&2; return 1; }
    [[ "$token" =~ $re_token ]] || { echo "linea $n: el token no tiene de 32 a 128 letras, cifras, - o _" >&2; return 1; }
    son_origenes "$origenes" || { echo "linea $n: un origen no tiene forma de id" >&2; return 1; }
    [[ "$vistos" != *" e:$emisor "* && "$vistos" != *" t:$token "* ]] || { echo "linea $n: emisor o token repetido" >&2; return 1; }
    vistos+="e:$emisor t:$token "
  done < "$1"
}

# ---------- las ordenes ----------

# Con `""` se compara como texto: para awk, 1e3 y 1e03 son el mismo numero.
esta() { awk -v e="$1" '$1 "" == e "" {hay = 1} END {exit !hay}' "$ARCHIVO"; }

nuevo_token() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# Deja el contenido de $1 en el archivo de emisores, sin cambiarlo por otro.
escribir() { cat "$1" > "$ARCHIVO"; }

# El contenedor en marcha tiene que ver lo mismo que hay en el disco. Si no, lo dice y sale con 1.
comprobar_contenedor() {
  local dentro
  if ! grep -qx atlas <<< "$(docker ps --format '{{.Names}}' 2> /dev/null)"; then
    echo "el Atlas no esta en marcha: valdra cuando arranque"; return 0
  fi
  if ! dentro="$(docker exec atlas sha256sum /run/secrets/atlas_emisores 2> /dev/null)"; then
    echo "el recolector no esta encendido en el contenedor: valdra en el siguiente desplegar.sh"; return 0
  fi
  if [[ "${dentro%% *}" != "$(sha256sum < "$ARCHIVO" | cut -d' ' -f1)" ]]; then
    echo "OJO: el contenedor sigue con el archivo de antes, y sus tokens valen todavia." >&2
    echo "Alguien cambio el archivo por otro. Se arregla con: sudo docker restart atlas" >&2
    return 1
  fi
  echo "el contenedor ya lo ve, sin reiniciar"
}

principal() {
  local orden=alta emisor origenes="" aqui
  aqui="$(cd "$(dirname "$0")" && pwd)"
  case "${1:-}" in
    --quitar | --rotar) orden="${1#--}"; shift ;;
    -*) echo "no conozco esa orden: solo --quitar y --rotar" >&2; exit 2 ;;
  esac
  emisor="${1:?falta el nombre del emisor}"
  if [[ "$orden" == alta ]]; then
    origenes="${2:?faltan sus origenes, separados por comas}"
    [[ $# -eq 2 ]] || { echo "los origenes van juntos, separados por comas y sin espacios" >&2; exit 2; }
    es_id "$emisor" || { echo "el emisor no tiene forma de id (atlas/evento.py)" >&2; exit 2; }
    son_origenes "$origenes" || { echo "un origen no tiene forma de id (atlas/evento.py)" >&2; exit 2; }
  else
    [[ $# -eq 1 ]] || { echo "solo hace falta el nombre del emisor" >&2; exit 2; }
    # Mas abierto que un id: una linea escrita a mano con un nombre malo tambien hay que poder quitarla.
    [[ "$emisor" =~ ^[A-Za-z0-9_][A-Za-z0-9._-]*$ ]] || { echo "ese nombre no puede ser de un emisor" >&2; exit 2; }
  fi

  [[ "$(id -u)" == 0 ]] || { echo "ejecutalo con sudo" >&2; exit 1; }
  if [[ ! -d "$DIR/secrets" ]] || ! id atlas > /dev/null 2>&1; then
    echo "falta $DIR: ejecuta antes preparar.sh" >&2; exit 1
  fi
  if [[ "$orden" == alta ]]; then
    [[ -f "$ARCHIVO" ]] || install -o root -g atlas -m 640 /dev/null "$ARCHIVO"
  fi
  [[ -f "$ARCHIVO" ]] || { echo "no hay ningun emisor dado de alta" >&2; exit 1; }

  local suyo="$DIR/secrets/emisor-$emisor" token=""
  umask 077
  exec 9< "$ARCHIVO"
  flock 9  # dos ordenes a la vez se pisarian
  NUEVO="$(mktemp "$DIR/secrets/.nuevo.XXXXXX")"
  trap 'rm -f "$NUEVO"' EXIT

  case "$orden" in
    alta)
      if esta "$emisor"; then echo "$emisor ya esta de alta: para cambiar su token, --rotar" >&2; exit 1; fi
      token="$(nuevo_token)"
      { awk 1 "$ARCHIVO"; printf '%s %s %s\n' "$emisor" "$token" "$origenes"; } > "$NUEVO"
      ;;
    rotar)
      esta "$emisor" || { echo "$emisor no esta de alta" >&2; exit 1; }
      token="$(nuevo_token)"
      # El token entra por la entrada estandar: en la linea de ordenes se veria con ps.
      printf '%s\n' "$token" | awk -v e="$emisor" 'NR == FNR {t = $0; next} $1 "" == e "" {$2 = t} {print}' - "$ARCHIVO" > "$NUEVO"
      ;;
    quitar)
      if ! esta "$emisor" && [[ ! -e "$suyo" ]]; then echo "$emisor no esta de alta" >&2; exit 1; fi
      awk -v e="$emisor" '$1 "" != e ""' "$ARCHIVO" > "$NUEVO"
      ;;
  esac

  if ! revisar "$NUEVO"; then
    # Quitar nunca empeora el archivo, y puede ser justo lo que lo arregla.
    [[ "$orden" == quitar ]] || { echo "no se ha cambiado nada: arregla antes $ARCHIVO" >&2; exit 1; }
    echo "OJO: el archivo sigue mal escrito, y asi no entra ningun emisor" >&2
  fi
  [[ -z "$token" ]] || printf '%s\n' "$token" > "$suyo"
  escribir "$NUEVO"
  [[ "$orden" != quitar ]] || rm -f "$suyo"

  case "$orden" in
    alta)
      install -d -o atlas -g atlas -m 750 "$DIR/datos"
      install -o root -g root -m 644 "$aqui/compose.recolector.yaml" "$DIR/compose.recolector.yaml"
      install -o root -g root -m 755 "$aqui/desplegar.sh" "$DIR/desplegar.sh"
      echo "--- $emisor dado de alta para: $origenes"
      echo "su token esta en $suyo"
      stat -c '%U:%G %a %n' "$DIR/datos" "$ARCHIVO" "$suyo" "$DIR/compose.recolector.yaml"
      ;;
    rotar) echo "--- $emisor tiene token nuevo en $suyo; hasta que lo lleves al emisor, sus eventos no entran" ;;
    quitar) echo "--- $emisor quitado, y borrado su $suyo" ;;
  esac
  comprobar_contenedor
}

# Con `source` solo se cargan las reglas, que es lo que hacen los tests.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  principal "$@"
fi
