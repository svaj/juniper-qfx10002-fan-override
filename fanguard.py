#!/usr/bin/env python3
"""Guarded manual fan control for a Juniper QFX10002-36Q (Junos 22.4).

Drives the hidden `test chassis fan tray <n> speed <pct|full-speed|normal>`
command from a workstation over SSH, using a temperature curve and a minimum
speed. Every override disables the factory thermal stepping in lcmd, so this
loop is the only thing protecting the ASICs while it runs:

  * hottest monitored sensor >= --panic  -> all trays full-speed until it
    falls to --panic-clear
  * telemetry failure / missing sensors / any chassis alarm -> full-speed
  * on exit (Ctrl-C, SIGTERM) -> trays restored to factory `normal`
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import time

TRAYS = (0, 1, 2)
# PE/PF ASICs, HMC memory, CPU; intake/exhaust/PSU sensors are excluded.
MONITORED = re.compile(r"PE\d|PF\d|HMC|CPU")
# lcmd (elit_fan_set_speed) only accepts 40-100 in 10% steps. Anything else is
# rejected *after* auto mode was already disabled, leaving the fans frozen.
MIN_PCT, MAX_PCT = 40, 100


def quantize(pct):
    """Round up to the next valid fan step."""
    return min(MAX_PCT, max(MIN_PCT, -(-int(pct) // 10) * 10))


def parse_curve(text):
    pts = []
    for item in text.split(","):
        t, p = item.split(":")
        pts.append((float(t), int(p)))
    pts.sort()
    for _, p in pts:
        if not MIN_PCT <= p <= MAX_PCT:
            raise argparse.ArgumentTypeError(f"curve speed {p} outside {MIN_PCT}-{MAX_PCT}")
        if p % 10:
            raise argparse.ArgumentTypeError(f"curve speed {p} must be a multiple of 10")
    return pts


def curve_pct(curve, temp):
    """Linear interpolation; clamps to the end points."""
    if temp <= curve[0][0]:
        return curve[0][1]
    for (t0, p0), (t1, p1) in zip(curve, curve[1:]):
        if temp <= t1:
            return round(p0 + (p1 - p0) * (temp - t0) / (t1 - t0))
    return curve[-1][1]


class Switch:
    def __init__(self, host, timeout):
        self.timeout = timeout
        ctl = f"/tmp/fanguard-{host}.sock"
        self.ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                    "-o", "ServerAliveInterval=2", "-o", "ServerAliveCountMax=2",
                    "-o", "ControlMaster=auto", "-o", f"ControlPath={ctl}",
                    "-o", "ControlPersist=60", f"root@{host}"]

    def cli(self, *cmds):
        remote = " ; ".join(f'cli -c "{c}"' for c in cmds)
        r = subprocess.run(self.ssh + [remote], capture_output=True, text=True,
                           timeout=self.timeout)
        if r.returncode != 0:
            raise RuntimeError(f"ssh rc={r.returncode}: {r.stderr.strip()}")
        return r.stdout

    def read(self):
        out = self.cli("show chassis environment | display xml | no-more",
                       "show chassis alarms | display xml | no-more")
        temps = {}
        for item in re.findall(r"<environment-item>(.*?)</environment-item>", out, re.S):
            name = re.search(r"<name>(.*?)</name>", item).group(1)
            c = re.search(r'celsius="(-?\d+)"', item)
            if c and MONITORED.search(name):
                temps[name.replace("FPC 0 ", "").replace(" Temp Sensor", "")] = int(c.group(1))
        alarms = re.findall(r"<alarm-description>(.*?)</alarm-description>", out)
        return temps, alarms

    def set_trays(self, speed):
        cmds = [f"test chassis fan tray {t} speed {speed}" for t in TRAYS]
        out = self.cli(*cmds)
        if out.count("Action successful") != len(TRAYS):
            raise RuntimeError(f"set {speed} failed: {out.strip()}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.environ.get("QFX_HOST"), required="QFX_HOST" not in os.environ,
                    help="switch management address (default: $QFX_HOST); SSH key auth as root")
    ap.add_argument("--curve", type=parse_curve, default=parse_curve("55:40,65:60,70:80,72:100"),
                    help="temp:pct points, linear between them (default %(default)s)")
    ap.add_argument("--min", dest="floor", type=int, default=MIN_PCT,
                    help="minimum fan speed in percent (40-100, steps of 10)")
    ap.add_argument("--fixed", type=int, help="ignore the curve and hold this percent")
    ap.add_argument("--panic", type=int, default=75,
                    help="sensor temp forcing full speed (must stay below 80)")
    ap.add_argument("--panic-clear", type=int, default=65)
    ap.add_argument("--hysteresis", type=int, default=3,
                    help="degrees a sensor must fall before the speed is lowered")
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--stale", type=float, default=15.0,
                    help="seconds without good telemetry before forcing full speed")
    ap.add_argument("--reassert", type=float, default=30.0,
                    help="seconds between re-sending an unchanged speed")
    ap.add_argument("--duration", type=float, help="stop (and restore normal) after N seconds")
    ap.add_argument("--on-exit", choices=("normal", "full-speed"), default="normal")
    a = ap.parse_args()

    if a.panic >= 80 or a.panic_clear >= a.panic:
        ap.error("need panic-clear < panic < 80")
    for v in (a.floor, a.fixed):
        if v is not None and (not MIN_PCT <= v <= MAX_PCT or v % 10):
            ap.error(f"speeds must be {MIN_PCT}-{MAX_PCT} in steps of 10")

    sw = Switch(a.host, timeout=10)
    state = {"applied": None, "sent_at": 0.0, "panic": False,
             "good_at": time.monotonic(), "sensors": None}

    def log(msg):
        # A dead stdout (e.g. a killed `| tee`) must never kill the guard.
        try:
            print(time.strftime("%H:%M:%S"), msg, flush=True)
        except (OSError, ValueError):
            pass

    def apply(speed, why):
        now = time.monotonic()
        if speed == state["applied"] and now - state["sent_at"] < a.reassert:
            return
        try:
            sw.set_trays(speed)
            if speed != state["applied"]:
                log(f"SET {speed} ({why})")
            state["applied"], state["sent_at"] = speed, now
        except Exception as e:  # keep looping; next tick retries
            log(f"ERROR applying {speed}: {e}")

    def restore(*_):
        for attempt in range(3):
            try:
                sw.set_trays(a.on_exit)
                log(f"restored {a.on_exit}")
                break
            except Exception as e:
                log(f"restore attempt {attempt} failed: {e}")
                time.sleep(1)
        sys.exit(0)

    signal.signal(signal.SIGTERM, restore)
    signal.signal(signal.SIGINT, restore)
    signal.signal(signal.SIGHUP, restore)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)

    try:
        loop(a, sw, state, log, apply, restore)
    except BaseException as e:
        if not isinstance(e, SystemExit):
            log(f"FATAL {e!r}; restoring")
            restore()
        raise


def loop(a, sw, state, log, apply, restore):
    start = time.monotonic()
    while True:
        if a.duration and time.monotonic() - start > a.duration:
            restore()
        tick = time.monotonic()
        try:
            temps, alarms = sw.read()
            if state["sensors"] is None:
                state["sensors"] = set(temps)
                log(f"monitoring {len(temps)} sensors")
            missing = state["sensors"] - set(temps)
            if missing:
                raise RuntimeError(f"sensors missing: {sorted(missing)}")
            state["good_at"] = tick
        except Exception as e:
            log(f"TELEMETRY ERROR: {e}")
            if tick - state["good_at"] > a.stale:
                apply("full-speed", "stale telemetry")
            time.sleep(a.interval)
            continue

        hot_name, tmax = max(temps.items(), key=lambda kv: kv[1])
        if tmax >= a.panic:
            state["panic"] = True
        elif state["panic"] and tmax <= a.panic_clear:
            state["panic"] = False

        if state["panic"]:
            target, why = "full-speed", f"panic {hot_name}={tmax}C"
        elif alarms:
            target, why = "full-speed", f"alarm: {alarms}"
        else:
            def want(t):
                pct = a.fixed if a.fixed is not None else curve_pct(a.curve, t)
                return quantize(max(pct, a.floor))
            up, down = want(tmax), want(tmax + a.hysteresis)
            cur = state["applied"]
            if not isinstance(cur, int) or up > cur:
                pct = up
            elif down < cur:
                # Only slow down once we are `hysteresis` degrees into the lower band.
                pct = down
            else:
                pct = cur
            target, why = pct, f"{hot_name}={tmax}C"

        log(f"max {hot_name}={tmax}C target={target}")
        apply(target, why)
        time.sleep(max(0.0, a.interval - (time.monotonic() - tick)))


if __name__ == "__main__":
    main()
