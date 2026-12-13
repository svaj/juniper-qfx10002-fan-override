#!/usr/bin/env python3
"""Install a custom fan curve into lcmd's live threshold tables and watch it.

lcmd's EM policy picks fan step i (speed 40 + 10*i %) as the first i where
temp <= thr[i] across six per-sensor thresholds, taking the max over sensors.
Junos 22.4 cannot change those thresholds via config (the PVI plugin ignores
chassisd's fan thresholds), so this patches them in /proc/<lcmd>/mem.

The patch is volatile: an lcmd restart or reboot restores factory values.
While running, temps are polled; at --limit the factory curve is restored and
fans are forced to full speed until temps drop below --clear.
"""
import argparse
import os
import base64
import pathlib
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from fanguard import Switch  # noqa: E402

FACTORY = {"asic": "50,60,70,80,90,100", "air": "30,40,50,60,65,70"}
# FRU TEMP SENSOR 0/1 are intake/exhaust; all others are PE/PF/HMC/CPU.
SELECT = {"asic": r"SENSOR ([2-9]|[1-9][0-9])$", "air": r"SENSOR [01]$"}
HELPER = pathlib.Path(__file__).resolve().parent / "lcmd_thres.py"


def host_sh(sw, script):
    b = base64.b64encode(script.encode()).decode()
    remote = f"vhclient 'echo {b} | base64 -d > /tmp/.ct.sh; sh /tmp/.ct.sh 2>&1; rm -f /tmp/.ct.sh'"
    r = subprocess.run(sw.ssh + [remote], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout


def install_helper(sw):
    b = base64.b64encode(HELPER.read_bytes()).decode()
    host_sh(sw, f"echo {b} | base64 -d > /tmp/lcmd_thres.py")


def set_curve(sw, asic, air):
    out = host_sh(sw, f"python /tmp/lcmd_thres.py set '{SELECT['asic']}' {asic}\n"
                      f"python /tmp/lcmd_thres.py set '{SELECT['air']}' {air}\n"
                      "python /tmp/lcmd_thres.py nudge\n")
    if "nudge:" not in out or "Error" in out or "Traceback" in out:
        raise RuntimeError(out)
    return out


def check(vals):
    v = [int(x) for x in vals.split(",")]
    if len(v) != 6 or any(b <= a for a, b in zip(v, v[1:])):
        raise argparse.ArgumentTypeError("need 6 strictly increasing temps")
    return vals


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.environ.get("QFX_HOST"), required="QFX_HOST" not in os.environ,
                    help="switch management address (default: $QFX_HOST); SSH key auth as root")
    ap.add_argument("--asic", type=check, default=FACTORY["asic"],
                    help="6 thresholds for PE/PF/HMC/CPU sensors (40..90%% steps)")
    ap.add_argument("--air", type=check, default=FACTORY["air"],
                    help="6 thresholds for intake/exhaust sensors")
    ap.add_argument("--limit", type=int, default=75, help="restore factory + full speed at this ASIC temp")
    ap.add_argument("--clear", type=int, default=65, help="re-apply custom curve below this")
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--duration", type=float, help="restore factory after N seconds")
    ap.add_argument("--leave", action="store_true",
                    help="install the curve and exit without watching (no off-box guard)")
    a = ap.parse_args()
    if a.limit >= 80:
        ap.error("--limit must be below 80")
    if int(a.asic.split(",")[-1]) >= 80:
        ap.error("last ASIC threshold must be below 80 so lcmd itself goes to 100% before 80C")

    sw = Switch(a.host, 30)

    def log(msg):
        try:
            print(time.strftime("%H:%M:%S"), msg, flush=True)
        except OSError:
            pass

    install_helper(sw)
    log(set_curve(sw, a.asic, a.air).strip())
    if a.leave:
        return

    state = {"panic": False, "done": False}

    def restore(*_):
        if state["done"]:
            return
        state["done"] = True
        try:
            set_curve(sw, FACTORY["asic"], FACTORY["air"])
            log("factory curve restored")
        except Exception as e:  # noqa: BLE001
            log(f"RESTORE FAILED: {e}; forcing full-speed")
            for t in (0, 1, 2):
                sw.cli(f"test chassis fan tray {t} speed full-speed")
        sys.exit(0)

    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, restore)
    start = time.time()
    try:
        while not a.duration or time.time() - start < a.duration:
            try:
                temps, alarms = sw.read()
                fans = sw.cli("show chassis fan | no-more")
            except Exception as e:  # noqa: BLE001
                log(f"read failed: {e}")
                time.sleep(a.interval)
                continue
            hot = max(temps.values())
            rpm = "/".join(l.split()[8] for l in fans.splitlines()[1:] if "Tray" in l)
            log(f"max={hot}C ({max(temps, key=temps.get)}) rpm={rpm} alarms={len(alarms)}"
                + (" PANIC" if state["panic"] else ""))
            if not state["panic"] and hot >= a.limit:
                state["panic"] = True
                set_curve(sw, FACTORY["asic"], FACTORY["air"])
                for t in (0, 1, 2):
                    sw.cli(f"test chassis fan tray {t} speed full-speed")
                log("limit reached: factory curve + full-speed")
            elif state["panic"] and hot < a.clear:
                state["panic"] = False
                for t in (0, 1, 2):
                    sw.cli(f"test chassis fan tray {t} speed normal")
                set_curve(sw, a.asic, a.air)
                log("cooled: custom curve re-applied")
            time.sleep(a.interval)
    finally:
        restore()


if __name__ == "__main__":
    main()
