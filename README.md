# qfx10002-fan

Quieter fans for a **Juniper QFX10002-36Q** in a home lab.

Junos does not let you change this switch's fan curve; the fans idle at 60%
(about 7,500 RPM), which is loud. This repo contains two small tools, built by
reverse engineering the switch's fan-control daemons, that let you:

| Goal | Tool | How it works |
| --- | --- | --- |
| **Persistent quiet curve** (recommended) | [`tools/install.sh`](tools/install.sh) | Installs the curve on the switch with a cron job that re-applies it every minute. It survives reboots and `lcmd` restarts. |
| **Try out a custom curve** | [`tools/curve.py`](tools/curve.py) | Rewrites the fan-step thresholds inside the running `lcmd` daemon and watches temperatures from your workstation. The switch's own controller keeps doing the thermal control, just on your curve. |
| **Minimum speed / fixed speed / curve run off-box** | [`fanguard.py`](fanguard.py) | Overrides fan speed with the hidden `test chassis fan` command and runs its own control loop from your workstation. |

## Quick start: as quiet as possible

```sh
export QFX_HOST=192.0.2.10
tools/install.sh 71,73,75,76,77,78 45,50,55,60,65,70
```

This curve was chosen from a soak test at 40%, the lowest speed the fan
controller accepts:

- At idle with a 33 °C intake, the hottest die (an HMC memory die on the ASIC
  package) settled at **68 °C** after about 12 minutes. The PE/PF ASICs read
  45–52 °C.
- The fans stay at 40% (about 5,000 RPM, down from the factory 7,500) up to
  71 °C on any ASIC/HMC sensor.
- Above 71 °C the switch steps up 10% per threshold. It reaches 100% above
  78 °C, which keeps everything under 80 °C.
- The air thresholds start at 45 °C. The exhaust sits around 36 °C at 40%,
  and `lcmd`'s 5 °C hysteresis would pin the fans at 50% if the first
  exhaust threshold were 40.

If your room is warmer, or you run traffic and optics, re-run the soak (see
`tools/curve.py`) and move the first ASIC threshold to about 3 °C above your
steady state.

Remove it with `tools/install.sh --uninstall`. To pause it, run
`touch /var/fancurve/disable` on the host; cron then enforces the factory
curve until you delete that file.

On the switch, the install consists of:

- `/var/fancurve/lcmd_thres.py`;
- `/etc/cron.d/fancurve`, which runs
  `lcmd_thres.py ensure <asic> <air>` every minute.

`ensure` does nothing when `lcmd` already matches the curve. Otherwise it
patches the sensors that differ and nudges `lcmd`. Every change is logged to
syslog with the tag `fancurve` (`grep fancurve /var/log/messages` on the host).
Both locations are on persistent disks on the host. A Junos/host software
upgrade may wipe them, so re-run the installer afterwards.

> **Warning:** this is unsupported, undocumented and can overheat your switch if
> misused. Run it only on hardware you own and can afford to lose, and not in
> production. Nothing here is endorsed by Juniper. You use it at your own risk.

## Tested on

- QFX10002-36Q, Junos **22.4R3-S6.5** (`-tvp` build: Junos VM on a Wind River
  Linux host), two PSUs, idle, ~30 °C intake.

Other QFX10002 models (`-60C`, `-72Q`) and other Junos releases probably use
the same ELIT platform code, but memory layouts and command behavior may
differ. Run `python /tmp/lcmd_thres.py list` (see below) first and only go
ahead if its output looks like the example.

## Requirements

- SSH to the switch as `root` with **key** authentication. Junos refuses root
  password logins over SSH by default:
  ```
  set system root-authentication ssh-ed25519 "ssh-ed25519 AAAA... you@host"
  ```
- Python 3.8+ on the workstation, with no third-party packages. The host-side
  helper runs under the switch's own Python 2.
- Both PSUs connected while you run with reduced fan speed.

Set the switch address once:

```sh
export QFX_HOST=192.0.2.10
```

## How the switch controls its fans

```
Junos VM (RE)                        Linux host
chassisd  --JDAF/TVP messages-->  lcmd + libplatform_elit.so  --I2C-->  GFC0812 fan controller
```

- `lcmd` polls 35 temperature sensors: intake, exhaust, the PE/PF ASICs, HMC
  memory dies, CPU, and so on.
- Each sensor has six thresholds. A sensor's **step** is the first index *i*
  where `temp <= thr[i]`; above all six thresholds the step is 6.
- The fans run at **40 + 10 × max(step)** percent.
- A sensor must cool 5 °C below a threshold before its step drops back
  (hysteresis).

Factory thresholds:

| Sensors | thr[0..5] (°C) | Shutdown |
| --- | --- | --- |
| Intake / exhaust (`FRU TEMP SENSOR 0/1`) | 30, 40, 50, 60, 65, 70 | 75 |
| ASIC / HMC / CPU (all others) | 50, 60, 70, 80, 90, 100 | 103 |

The fans idle at 60% because the HMC dies sit around 55–60 °C, which puts them
in step 2.

Junos 22.4 has `chassis ... temperature-threshold fans-on-*` config knobs, but
on this platform they do nothing: the config is flagged "unsupported platform",
and `lcmd` discards the values because they arrive as alarm IDs 6–9.

## `tools/curve.py`: native custom curve (recommended)

```sh
# Quieter curve: 40% until an ASIC passes 62 C, 100% from 79 C. Watch for 30 min.
python3 tools/curve.py --asic 62,68,72,75,77,79 --air 40,45,50,55,60,65 --duration 1800
```

What it does:

1. It copies [`tools/lcmd_thres.py`](tools/lcmd_thres.py) to the Linux host
   (`/tmp`) through `vhclient`.
2. It finds every `elit_tsensor_t` in `lcmd`'s heap and writes your six
   thresholds into `cfg_thres.temp_threshold[]`, using `--asic` for the
   PE/PF/HMC/CPU sensors and `--air` for intake/exhaust.
3. It **nudges** `lcmd`. `lcmd` only recalculates the fan speed when a sensor
   changes step, and it never lowers a pending fan request. The helper flips
   the coolest sensor up one step and back down so the lower speed takes
   effect.
4. Unless `--leave` is given, it watches temperatures. If any ASIC reaches
   `--limit` (default 75 °C), it restores the factory curve and forces
   full-speed until temperatures drop below `--clear`. On exit or
   `--duration` it restores the factory curve.

Rules enforced by the script:

- The last `--asic` threshold must be below 80. Above it `lcmd` itself runs
  100%, so the switch protects itself even if your workstation goes away.
- Thresholds must be six strictly increasing values.
- Alarm and shutdown thresholds are never touched.

`--leave` installs the curve and exits. The curve then lasts until `lcmd`
restarts (reboot, or a Junos/host upgrade), after which the switch is back on
factory thresholds. This is the "quiet switch" mode. With a curve whose top
step is below 80 °C, the switch's own controller handles the protection.

Measured with the example curve above (idle, ~30 °C intake):

- Fans dropped from 60% (7,500/6,600 RPM) to 40% (5,000/4,400 RPM).
- The hottest HMC rose from 59 °C to 63 °C. `lcmd` stepped to 50%
  (6,500/5,720 RPM) by itself and held 62–63 °C.

### `tools/lcmd_thres.py` (runs on the switch's Linux host)

You can also run it by hand. From the Junos root shell (`start shell`,
or SSH as root), `vhclient '<command>'` runs a command on the Linux host:

```sh
# on the Junos shell, after curve.py has copied the helper once:
vhclient 'python /tmp/lcmd_thres.py list'
# or, on the host itself:
python /tmp/lcmd_thres.py list                                  # read-only
python /tmp/lcmd_thres.py set 'SENSOR ([2-9]|[1-9][0-9])$' 62,68,72,75,77,79
python /tmp/lcmd_thres.py nudge
python /tmp/lcmd_thres.py ensure 71,73,75,76,77,78 45,50,55,60,65,70   # idempotent, used by cron
```

Example `list` output:

```
08116ac0 FRU TEMP SENSOR 23   temp= 59 step=2 shut=103 thr=50,60,70,80,90,100
08110a80 FRU TEMP SENSOR 0    temp= 30 step=1 shut=75 thr=30,40,50,60,65,70
```

It reads and writes `/proc/<lcmd>/mem`. It only writes the six fan thresholds
of the matched sensors, and only when the values are strictly increasing and
no higher than 120. Field offsets come from the DWARF info shipped in
`libplatform_elit.so` for 22.4R3-S6.5.

## `fanguard.py`: off-box minimum, fixed speed or curve

```sh
python3 fanguard.py --min 50                       # never below 50%, default curve above that
python3 fanguard.py --curve 55:40,65:60,70:80,72:100
python3 fanguard.py --fixed 40 --panic 70 --panic-clear 62
```

This uses the hidden operational command
`test chassis fan tray <0-2> speed <40..100|full-speed|normal>`.

A manual speed **disables the switch's own thermal stepping**. `fanguard.py`
is then the only thing protecting the ASICs, so it:

- polls all PE/PF/HMC/CPU sensors every `--interval` seconds (3 by default)
  and sets speed from your curve, never below `--min`;
- goes to full-speed at `--panic` (75 °C by default; must be below 80), when
  any chassis alarm is active, or when telemetry goes stale or a sensor
  disappears;
- restores `normal` (factory auto) on Ctrl-C, SIGTERM, SIGHUP, any crash, or
  after `--duration`.

**Limitation:** if the workstation, network or SSH dies, the fans stay at the
last manual speed with no thermal control. Prefer `tools/curve.py` for
unattended use.

The controller only accepts **40–100% in steps of 10**. Any other value is
rejected *after* auto mode has already been disabled, which freezes the fans.
`fanguard.py` refuses such values.

## Recovery

Any of these returns the switch to stock behavior:

```
cli> test chassis fan tray 0 speed normal   (repeat for trays 1 and 2)
host# python /tmp/lcmd_thres.py set 'SENSOR ([2-9]|[1-9][0-9])$' 50,60,70,80,90,100
host# python /tmp/lcmd_thres.py set 'SENSOR [01]$' 30,40,50,60,65,70
tools/install.sh --uninstall                (removes the persistent install)
reboot                                      (restores factory unless install.sh is installed)
```

## Background

[`PLAN.md`](PLAN.md) is the full research log: how the control path was
traced (Ghidra on `chassisd` and the ELIT/PVI libraries), live test results,
and open questions. No Juniper binaries or decompiled code are included in this
repository.
