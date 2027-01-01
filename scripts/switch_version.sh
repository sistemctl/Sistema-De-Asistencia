#!/bin/bash
# Pone en uso una versión del código y su entorno de Python. Si el sistema no responde, deja todo como estaba.
# Uso: sudo bash scripts/switch_version.sh <rama o versión> <entorno en venvs/>
set -uo pipefail
REF="${1:?Falta la versión}"; ENV_NAME="${2:?Falta el entorno}"
DIR="${SWITCH_DIR:-/opt/sistema-de-asistencias}"; OWNER="${SWITCH_OWNER:-ubuntu}"
URL="${SWITCH_URL:-http://127.0.0.1:8000}"; UNIT="${SWITCH_UNIT:-/etc/systemd/system/asistencia.service}"
NEW="$DIR/venvs/$ENV_NAME"
as_owner() { sudo -u "$OWNER" "$@"; }
repo() { as_owner git -C "$DIR" "$@"; }

[ "$(id -u)" = 0 ] || { echo "Ejecútalo con sudo."; exit 1; }
[ -x "$NEW/bin/python" ] || { echo "No existe el entorno $NEW"; exit 1; }
[ -z "$(repo status --porcelain --untracked-files=no)" ] || { echo "Hay cambios sin guardar en $DIR. No se cambió nada."; exit 1; }
BEFORE="$(repo rev-parse HEAD)"
TARGET="$(repo rev-parse --verify "$REF^{commit}")" || { echo "No existe la versión $REF"; exit 1; }
repo merge-base --is-ancestor "$BEFORE" "$TARGET" || { echo "La versión $REF no continúa la actual. No se cambió nada."; exit 1; }

# El entorno actual es una carpeta la primera vez y después un enlace
if [ -L "$DIR/venv" ]; then OLD="$(readlink -f "$DIR/venv")"; else OLD="$DIR/venvs/anterior"; fi
[ -L "$DIR/venv" ] || [ ! -e "$OLD" ] || { echo "Ya existe $OLD. No se cambió nada."; exit 1; }
SAVED_UNIT="$(mktemp)"; cp "$UNIT" "$SAVED_UNIT"

answers() { for _ in $(seq "${SWITCH_WAIT:-60}"); do curl -fs -m 3 "$URL/api/health" >/dev/null && curl -fs -m 3 "$URL/app" >/dev/null && return 0; sleep 1; done; return 1; }
point_to() { as_owner ln -sfn "$1" "$DIR/venv"; }

systemctl stop asistencia
OK=1
[ -L "$DIR/venv" ] || as_owner mv "$DIR/venv" "$OLD" || OK=0
if [ $OK = 1 ]; then
  point_to "$NEW" && repo merge -q --ff-only "$TARGET" && cp "$DIR/asistencia.service" "$UNIT" && systemctl daemon-reload && systemctl start asistencia && answers || OK=0
fi
if [ $OK = 1 ]; then
  rm -f "$SAVED_UNIT"
  echo "Listo. Versión en uso: $(repo log -1 --format='%h %s')"
  exit 0
fi

echo "La versión nueva no respondió. Se vuelve a la anterior."
journalctl -u asistencia -n 25 --no-pager -o cat
systemctl stop asistencia
repo reset -q --keep "$BEFORE"
[ ! -d "$OLD" ] || point_to "$OLD"
# La configuración anterior podía llamar a uvicorn por su ruta; así funciona aunque la carpeta se haya movido
sed 's#^ExecStart=.*/uvicorn #ExecStart='"$DIR"'/venv/bin/python -m uvicorn #' "$SAVED_UNIT" > "$UNIT"; rm -f "$SAVED_UNIT"
systemctl daemon-reload
systemctl start asistencia
if answers; then echo "El sistema volvió a la versión anterior y está funcionando."; else echo "ATENCIÓN: el sistema no responde. Avisa al administrador."; fi
exit 1
