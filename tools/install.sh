#!/bin/sh
# Install (or remove) a persistent fan curve on a QFX10002-36Q.
#
#   QFX_HOST=192.0.2.10 tools/install.sh 66,70,73,75,77,79 40,45,50,55,60,65
#   QFX_HOST=192.0.2.10 tools/install.sh --uninstall
#
# Copies lcmd_thres.py to /var/fancurve on the switch's Linux host and adds
# /etc/cron.d/fancurve, which every minute re-applies the curve to lcmd if it
# differs (after a reboot, lcmd restart, or anything else resetting it).
# Pause without uninstalling: `touch /var/fancurve/disable` on the host
# (cron then enforces the factory curve).
set -eu
: "${QFX_HOST:?set QFX_HOST to the switch management address}"
cd "$(dirname "$0")"

host_sh() {
    b=$(base64 -w0)
    ssh -o BatchMode=yes "root@$QFX_HOST" \
        "vhclient 'echo $b | base64 -d > /tmp/.fc.sh; sh /tmp/.fc.sh 2>&1; rm -f /tmp/.fc.sh'"
}

if [ "${1:-}" = "--uninstall" ]; then
    host_sh <<'EOF'
rm -f /etc/cron.d/fancurve
python /var/fancurve/lcmd_thres.py ensure 50,60,70,80,90,100 30,40,50,60,65,70 || true
rm -rf /var/fancurve
echo "fancurve removed; factory curve restored"
EOF
    exit 0
fi

[ $# -eq 2 ] || { sed -n '2,12p' "$0"; exit 2; }
asic=$1 air=$2
case "$asic$air" in *[!0-9,]*) echo "thresholds must be comma-separated integers" >&2; exit 2;; esac

helper=$(base64 -w0 lcmd_thres.py)
host_sh <<EOF
set -e
mkdir -p /var/fancurve
echo $helper | base64 -d > /var/fancurve/lcmd_thres.py
python /var/fancurve/lcmd_thres.py ensure $asic $air
cat > /etc/cron.d/fancurve <<CRON
# Custom QFX10002 fan curve (installed by qfx10002-fan tools/install.sh)
PATH=/sbin:/bin:/usr/sbin:/usr/bin
* * * * * root python /var/fancurve/lcmd_thres.py ensure $asic $air >/dev/null 2>&1
CRON
chmod 644 /etc/cron.d/fancurve
sync
echo "installed: asic=$asic air=$air"
EOF
