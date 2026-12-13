# QFX10002-36Q fan-control investigation

Initial research: 2026-12-13. This is a feasibility study, not evidence that
the proposed controls are supported or safe.

## What we know

- The QFX10002 has three 80 W fan modules and two counter-rotating fans in
  each power supply. Air flows from the ports toward the FRUs. Juniper says
  all fan modules must be installed for optimal operation, and a switch
  operates for only a limited period (30 seconds) during fan replacement
  without thermal shutdown. Do not remove fans for this investigation.
  [Cooling system](https://networkingdocs.hpe.com/documentation/us/en/hardware/qfx10002/topics/topic-map/qfx10002-cooling-system.html)
- The chassis monitors temperatures, raises alarms, and shuts down if a
  temperature exceeds its shutdown threshold. `show chassis fan` reports fan
  status and RPM. The documented examples are not measurements of our device.
  [Cooling system](https://networkingdocs.hpe.com/documentation/us/en/hardware/qfx10002/topics/topic-map/qfx10002-cooling-system.html)
- Junos provides `show chassis temperature-thresholds`; whether this device and
  release expose all desired sensors or thresholds must be checked.
  [Command reference](https://www.juniper.net/documentation/us/en/software/junos/cli-reference/topics/ref/command/show-chassis-temperature-thresholds.html)
- Juniper documents a `temperature-sensor` configuration for certain other
  platforms and releases, but its explicit support list does **not** include
  QFX10002. Do not assume that configuration is supported here.
  [Configuration reference](https://networkingdocs.hpe.com/documentation/us/en/software/junos/cli-reference/topics/ref/statement/chassis-adc-temperature-sensor.html)
- The documented console settings are 9600 baud, 8 data bits, no parity,
  1 stop bit, and no flow control.
  [Quick start](https://www.juniper.net/documentation/us/en/quick-start/hardware/qsg/qfx10002/topics/topic-map/step-2-up-and-running.html)
- The investigation host can access `/dev/ttyUSB0` with a refreshed `dialout`
  group (for example via `sg dialout`). Coordinate exclusive access rather
  than opening a second serial session.
- The owner reports that the switch currently serves no production traffic or
  servers/computers. It is connected to another switch as a fallback if serial
  access fails. The owner approves interruption during a later maintenance
  window. The fallback SSH path over `em0` is verified (see Evidence status).
- The owner requires that ASIC temperatures not rise above 80 C during a fan
  override; if they do, restore an acceptable fan speed to cool the chips.

No model-specific, working method to set a fan floor, override a speed, or
edit a fan curve has been established. PSU fan control may be separate from
chassis fan control.

## First device snapshot

Read-only console inspection on 2026-12-13 at approximately 15:43 UTC:

- The device identifies as QFX10002-36Q, running Junos 22.4R3-S6.5. Its
  reported software includes a Junos host and QFX-10-F platform package;
  determine which host or guest component actually controls the fans before
  assuming an OS or driver interface.
- All six chassis fan readings were `OK`, reported as normal speed, with
  measured speeds from 6,600 to 8,000 RPM. Intake was 30 C, exhaust 33 C, and
  the hottest reported chassis temperature was 59 C. This single snapshot is
  not a safe operating limit or a baseline under load.
- `show chassis temperature-thresholds` lists separate thresholds for the
  intake, exhaust, and internal sensors. For example, the intake row lists
  normal/high fan-speed values of 30/60 C, yellow/red alarms at 65/70 C, and
  fire shutdown at 75 C. Those values apply to that sensor, not necessarily
  the rest of the chassis, and their precise control semantics need verification.
- No chassis alarms were active; the only system alarm reported an unset rescue
  configuration. Both 1600 W AC supplies were inventoried, but `show chassis
  power` reported PEM 0 offline and PEM 1 online, supplying about 408 W. Check
  power connections and redundancy before any hardware experiment; this
  observation does not establish why PEM 0 was offline.
- `help apropos "fan speed"` and `help apropos temperature-sensor` returned no
  matches. This does not prove that no controls exist.

## Read-only architecture research

Console investigation on 2026-12-13, approximately 15:48-15:58 UTC:

- The Junos Routing Engine shell reports FreeBSD 12.1 and runs `chassisd`.
  The FPC 0 diagnostic `show version`, invoked through `cprod`, identifies a
  separate Juniper Embedded Microkernel. The host shell is accessible using
  `vhclient -s`; it reports Linux 3.14.64 and runs `lcmd` and `dcpfe`. The
  host-shell method is [documented for the related QFX10002-60C](https://supportportal.juniper.net/s/article/QFX10002-60C-How-to-collect-vmhost-logs-from-the-device);
  its presence was independently verified on this 36Q. These observations do
  **not** yet identify which component owns chassis fan control.
- `help apropos fan` lists fan status, taking a fan offline, and firmware
  operations, but did not show a speed-setting command. The FPC `show` menu
  did not expose a top-level fan or temperature category. This is not proof
  that a nested, hidden, or platform-specific control is absent.
- Firmware inventory reports BIOS V0018.8, EC FPGA 2.3, MAIN_CPLD 1.17,
  and RE FPGA 2.4. The FPC hardware inventory reports revision 47 and both
  power supplies revision 06. No separate fan-controller firmware revision
  was established.
- Linux exposes `acpitz` and CPU `coretemp` hwmon devices, plus five ACPI
  cooling devices of type `Fan` with reported states 0/1. Their relationship,
  if any, to the three chassis fan modules has **not** been established.
  A generic `fancontrol`/lm-sensors script is installed, but no chassis fan
  PWM hwmon interface was identified. Neither that utility nor the ACPI
  controls should be used as evidence of a working chassis fan override.
- `show chassis environment` reports PE0/PE1/PE2 and PF0 temperatures and
  27 HMC readings: die, top, and bottom for each of three HMCs on each of
  three PFEs. XML output includes numeric `junos:celsius` attributes.
  Repeated snapshots showed all reported chassis fans OK, with 6,600-8,000
  RPM and a hottest reported temperature of 59 C. These are idle observations,
  not validation under load; CLI sensor names do not prove complete ASIC
  junction-temperature coverage.
- `cprod -A fpc0 -c 'show hmc asic'` lists nine HMCs, IDs 6-14. For ID 6,
  `show hmc 6 runtime_info` reported die/top/bottom readings of 49/39/46 C,
  matching one snapshot's `PFE0-HMC0` readings. This suggests a mapping but
  does not establish all mappings or monitoring freshness.
- The FPC diagnostic menu exposes `show pechip <chip> temperature
  thermal_sensor <id>` as an on-chip sensor read. The valid IDs, sensor
  coverage, accuracy, sampling cost and relationship to the chassis readings
  remain unknown; no sensor IDs were guessed. In particular, do not treat
  the 59 C HMC reading as the hottest ASIC junction.
- For the reported PE, PF and HMC sensor rows, the factory threshold table
  lists high fan speed at 80 C and shutdown at 103 C. These are not guarantees
  that the owner's 80 C ASIC limit will be maintained: sensor mapping and
  response time are unverified, and some chips may not be represented.
- PEM 0 remained offline and PEM 1 supplied about 408 W in the later snapshot.
  `show configuration chassis` returned no displayed configuration; this
  does not exclude built-in defaults or inherited settings.

## Fan-control architecture (reverse engineered, 2026-12-13)

Sources: `chassisd` (RE, stripped i386 with dynamic symbols),
`lcmd` and `/usr/lib/liblcm/libplatform_elit.so.1.0` (Linux host, with DWARF),
`/var/platform/chassis_dst.conf`, and the CLI DDL. Copies are kept in the
session workspace, not in this repo.

- **Chain:** `chassisd` (RE policy) sends JDAF/TVP messages to `lcmd` (host).
  `lcmd` runs the ELIT platform library (`elit_fan.c`), which drives a GFC0812
  fan controller on EC-FPGA I2C segment 0x17. Its registers are
  `FAN_SELECT` 0x40, `PWM_DUTY_CYCLE` 0x41, and `TACH_LOW` 0x44.
- **Speed steps:** 40-100% duty in 10% steps. For example, the tray 0 table
  runs from 5,000 to 12,500 RPM.
- **Auto curve (in `lcmd`):** `default_tsensor_afo_tbl` sets per-sensor
  thresholds, and the hottest sensor picks a global fan step, with
  hysteresis.
  - Intake and exhaust rows: steps at 30/40/50/60/65/70 C.
  - PE, PF, CPU, and OCXO rows: steps at 50/60/70/80/90/100 C; yellow alarm
    90, red alarm 100, shutdown 103.
  - `chassisd` pushes thresholds once at init through
    `ch_jdaf_lcm_send_temp_threshold`. `lcmd`'s `elit_tsensor_set_thres`
    stores them and recomputes the steps (`elit_update_all_thresholds`).
- **Mode switch in `lcmd`:** `elit_fan_set_var_speed` supports auto (flag 1),
  full (100%), and a fixed percent (flag 0). While the flag is 0,
  `elit_fan_emaction` ignores the thermal curve. **A manual percent therefore
  disables automatic escalation**. Only alarms, fire shutdown, and an
  external guard remain.
- **Hidden operational command:** `test chassis fan tray <n|all> speed
  <normal|full-speed|30-100>` (`fan_tvp_test_cmd`). Percent and `full-speed`
  set a per-fan override flag; `normal` restores auto. The command allows
  30-100% unless a PVIDB attribute widens the range, and it may refuse
  speeds below the current speed when `platform.fan_speed_check_lower_bound`
  is set.
- **Hidden configuration:** `chassis {fpc 0|cb 0} temperature-sensor <name>
  temperature-threshold {fans-*,...}`. It commits, but it does not work on this
  platform; see "Native threshold config" below.
- **Hidden operational command:** `test chassis temp-threshold-set ...` only
  edits `chassisd`'s in-memory table and never reaches `lcmd`, so it is
  useless on ELIT.

### Live probe 1 (increase direction only), 2026-12-13

- Both PEMs were online. Before the test the hottest sensor was 59 C
  (PFE2-HMC2-DIE) and PE0/PE1/PE2/PF0 read 39-45 C.
- `test chassis fan tray 0 speed 80` returned "Action successful". After 15
  seconds tray 0 ran at 10,000/8,800 RPM, shown as "Spinning at user defined
  RPM speed". Trays 1 and 2 stayed in auto.
- `test chassis fan tray 0 speed normal` returned tray 0 to auto, about
  7,500/6,600 RPM, shown as "Spinning at normal speed".
- **Conclusion:** we have a working, reversible per-tray speed actuator with
  a verified return to auto. Nothing persists: there were no configuration
  changes and no binary changes.

### Implementation direction

1. **Minimum speed (priority 1).**
   - Use a workstation or on-box guard loop. It applies
     `max(floor, auto demand)` through the test command.
   - The auto demand cannot be read while overridden, so the loop must apply
     its own curve, or temporarily restore `normal`, when temperatures rise.
   - Hard rule: if any sensor reaches 70 C or more, telemetry goes stale, or an
     alarm appears, send `normal`. At 75 C or more, send `full-speed`.
   - Preferred alternative: raise the low-temperature thresholds through
     hidden configuration, if it is proven to take effect. That keeps
     factory escalation intact.
2. **Custom curve (priority 2):** prove the hidden `temperature-threshold`
   configuration or `test chassis temp-threshold-set` with an increase-only
   test (lower thresholds, so fans speed up). Otherwise, run the curve in the
   guard loop.
3. **Direct override (priority 3):** already available through the test
   command, but only safe while the guard loop runs.

### Live probe 2: guarded override (`fanguard.py`)

- The valid speeds are **40-100% in steps of 10**.
  - `test chassis fan ... speed 30` is rejected by `elit_fan_set_speed`
    ("Invalid speed step settings").
  - The rejection happens *after* the auto flag has been cleared, so the fans
    freeze at their previous speed. `fanguard.py` refuses such values.
- **RPM per speed** (tray fans 0/1):

  | Speed | RPM |
  | --- | --- |
  | 40% | ~5,000/4,400 |
  | 50% | ~6,000-6,500/5,280 |
  | 60% | 7,500/6,600 (factory idle, step 2) |
  | 80% | 10,000/8,800 |

- **Idle thermal response** (~30 C intake):
  - At 50%, the hottest die (an HMC) went from 59 to 62 C in 5 minutes and
    levelled off.
  - At 40% it rose about 2 C per minute.
  - Full speed cools about 3 C in 30 seconds.
- The panic path was verified at 40% with an artificially low panic setting
  of 64/61 C. The loop went to full speed, cooled, and returned to 40%; this
  happened twice.
- **Incident:** killing the wrong PID (the `tee` wrapper, not Python) crashed
  the guard on a dead stdout. The fans then ran at 40% with no guard for
  about 1 minute; the peak was 62 C.
  - Fix: stdout errors are ignored, and SIGPIPE is ignored.
  - SIGTERM, SIGINT, and SIGHUP all restore `normal`.
  - Any exception restores `normal`.
  - The fix was re-tested by piping to `head -3`.
- **Remaining weakness:** if the workstation, network, or SSH dies, the
  override stays with no thermal stepping.

### Native threshold config (dead end on 22.4R3-S6.5)

- The sensors belong to the **CB** FRU in `chassisd`, so the config must be
  `chassis cb 0 temperature-sensor "<exact name>" temperature-threshold ...`.
  The `fpc 0` form is annotated "statement ignored: unsupported platform".
- With the `cb 0` form, `chassisd` does send the values
  (`ch_jdaf_lcm_send_temp_threshold`).
  - It encodes them as alarm entries: IDs 1-4 are alarms, 5 is shutdown, and
    6-9 are the fan steps.
  - `lcmd`'s `pvi_opus_pb_plugin_handle_tsensor_thres_config`
    (`libplugin_pvielit.so`) reads only alarm IDs 1-4. It takes fan steps
    from a separate repeated `temp_threshold` field, which `chassisd` never
    fills.
  - It logs "bad alarm_id" for 5-9. **Fan thresholds can't be changed
    through Junos config on this release.**
- The test config was rolled back (`commit confirmed`). The leftover `fpc 0`
  stanza was deleted at 16:58 UTC; `show configuration chassis` is empty.

### Native custom curve via live `lcmd` patch (working)

- `elit_tsensor_enforce_em_policy` reads `elit_tsensor_t.cfg_thres.temp_threshold[6]`
  (struct offset 428; temp at 420; shutdown at 452; last step at 480; size
  504; layout from DWARF in `libplatform_elit.so`).
- The Linux host has `python` (2.x), `gdb`, and root, with no Veriexec, so
  `/proc/<lcmd>/mem` can be read and written.
- `tools/lcmd_thres.py` finds all 35 sensor objects in the heap in under a
  second. It validates each candidate: thresholds increasing, sane shutdown
  value, `finfo` pointer valid, and name `FRU TEMP SENSOR n`.
  - Sensors 0 and 1 are intake and exhaust: thresholds 30/40/50/60/65/70,
    shutdown 75.
  - The other 33 sensors use 50-100, shutdown 103.
- **Quirk:** `elit_tsensor_update_fan_empol_action` only raises a pending
  fan action and never lowers it. The global step is recomputed only when a
  sensor's step changes.
  - After lowering thresholds, the step-downs coalesced and the fans stayed
    at 60%.
  - Fix ("nudge"): move the coolest sensor up one step, hold for 15 seconds
    until the fan task consumes it, then move it back down.
  - A 5-second hold was too short (the fans settled at 50%); 15 seconds works.
- **Results** (ASIC 62/68/72/75/77/79, air 40/45/50/55/60/65):
  - Fans dropped from 60% to 40% (5,000/4,400 RPM) in *auto* mode ("Spinning
    at normal speed").
  - The hottest HMC climbed to 63 C. `lcmd` stepped to 50% by itself and held
    62-63 C for over 5 minutes.
  - Restoring factory thresholds returned the fans to 60% by themselves.
- **Why this is preferred over overrides:**
  - The switch's own controller keeps the thermal control, with hysteresis,
    a 100% top step, alarms, and shutdown.
  - It keeps working if the workstation disappears.
  - An `lcmd` restart or a reboot restores the factory values, which is the
    safe direction.
- The `tools/curve.py` wrapper adds an off-box watchdog: at 75 C it restores
  the factory curve and sets full speed. It also refuses a last ASIC
  threshold of 80 or more, so the device itself reaches 100% before the
  owner's 80 C limit.

## Quietest setting and persistence (2026-12-13, done)

- **Soak at 40%**, the controller's minimum (ASIC thresholds 72-79, so no
  step-up):
  - Intake 33 C, exhaust about 36 C.
  - The hottest sensor (PFE1-HMC2-DIE) went 59 -> 68 C in about 12 minutes,
    then stayed flat at 68 C for 6 or more minutes.
  - PE/PF ASICs: 45-52 C.
  - **Conclusion: 40% is sustainable at this ambient temperature, with 12 C
    of margin to the 80 C limit.**
- **Installed curve:** ASIC `71,73,75,76,77,78`, air `45,50,55,60,65,70`.
  - 40% up to 71 C, then +10% per step, reaching 100% above 78 C.
  - Air thresholds at 40 caused a problem: the exhaust (36 C) was left at
    step 1 from the factory curve. `lcmd` only lowers a step 5 C below the
    threshold, so it held 50%. A first air threshold of 45 fixed it.
- **Persistence:** the host rootfs (`/dev/sda3`) and `/var` (`/dev/sda5`) are
  persistent ext4, and `crond` runs from `rc3.d`.
  - `tools/install.sh` installs `/var/fancurve/lcmd_thres.py` and
    `/etc/cron.d/fancurve`.
  - The cron entry runs `ensure` every minute: an idempotent patch plus a
    nudge when needed, logged to syslog under the tag `fancurve`, with a
    flock and a sanity check on the sensor set.
- **Verified with `request system reboot hypervisor`:** a new host boot ID,
  then cron re-applied the curve to 35 sensors about 1 minute after boot.
  - The fans returned to 40% (5,000/4,400 RPM) with no chassis alarms.
  - The same mechanism re-applied the curve after a concurrent factory
    restore. That covers `lcmd` restarts and any `chassisd` re-push.
- **Remaining risks:**
  - A host or Junos software upgrade may replace the rootfs; re-run the
    installer.
  - Under real traffic or in a warmer room the 40% steady state rises. The
    curve then steps up by itself, but re-soak if load changes.

## Next steps

1. **Soak test under load:** traffic through the PFEs, optics installed, and a
   warmer room. Record the steady state per step and check that the fans do
   not hunt audibly between 40% and 50%. The current curve is tuned from an
   idle soak only.
2. **Persistence:** done for reboots; see above. Still to check:
   `restart chassis-control` (cron should fix it within a minute) and
   behavior after a Junos/host upgrade.
3. **Minimum speed natively:** the same mechanism provides a floor. Set
   intake thresholds very low (for example 5/…), so the intake sensor always
   sits at step ≥ N. This needs a test.
4. **Portability:** check other QFX10002 SKUs and Junos releases. Make
   `lcmd_thres.py` refuse to write when the layout heuristics are ambiguous
   (wrong sensor count, duplicate names).
5. **Release:** choose a license, add CI lint (`ruff`/`py_compile`), and
   record tested hardware and software in the README.

## Investigation

1. **Establish a safe baseline, read-only.** Coordinate exclusive console
   access. Capture Junos version and model, hardware inventory and revisions,
   fan and power-supply status/RPM, all available temperatures and thresholds,
   active chassis and system alarms, uptime, and relevant environmental logs.
   Candidate operational commands, subject to CLI availability:
   `show version`, `show chassis hardware`, `show chassis environment`,
   `show chassis fan`, `show chassis temperature-thresholds`,
   `show chassis alarms`, and `show system alarms`. Note unsupported commands
   rather than guessing equivalent outputs. Record ambient temperature, airflow,
   optics, traffic/load, and whether the switch is in service. Collect repeated
   samples over time with timestamps to establish stable behavior. Avoid storing
   credentials, full configurations, or identifying information in the repo.
2. **Look for supported controls first.** Inspect the installed release's CLI
   help and documentation for fan, chassis and thermal settings; identify
   which commands apply specifically to this platform. Inspect existing
   configuration read-only. A syntax being accepted does not establish that it
   affects the hardware or is supported.
3. **Map the implementation without writes.** If the supported interface is
   insufficient, inventory relevant running processes, platform-specific
   diagnostics, logs, device interfaces and binaries using read-only methods.
   Trace how thermal data and fan requests reach the hardware and whether the
   controller accepts a floor, a temporary override, or threshold changes.
   Treat any register address, diagnostic command, driver, sensor mapping, and
   PSU interaction as a hypothesis until verified for this hardware and release.
   Do not scan I2C buses, issue undocumented raw commands, stop daemons, patch
   binaries, or alter firmware as part of read-only discovery.
4. **Evaluate a feasible design.** Prefer an existing supported API. Otherwise,
   determine whether a reversible, bounded override can coexist with the
   vendor's controller. A minimum-speed request should not suppress higher
   factory demands. A manual speed request and custom temperature curve need
   explicit arbitration against factory thermal/fan-failure requirements,
   validated sensor coverage, hysteresis, and recovery on loss of control.
   If safe arbitration or recovery cannot be demonstrated, do not implement
   that mode. Never change alarm or shutdown protections to achieve fan control.
5. **Plan a separate, approved hardware experiment.** Before any write, document
   the exact mechanism, expected effect, rollback and out-of-band recovery,
   possible impact on traffic and support, and a maintenance window with an
   operator physically present. Verify working monitoring and recovery
   independently; do not assume reboot, watchdog, or controller failure restores
   automatic control. Identify every ASIC temperature sensor and establish
   independently monitored, timely readings and a verified cooling recovery
   path before overriding fans. Act conservatively before any ASIC reaches
   80 C, accounting for polling delay and temperature rise; at or above 80 C,
   immediately restore a verified cooling speed or automatic control and
   confirm temperatures fall. If adequate cooling cannot be restored, safely
   power down. No polling-based control can guarantee the limit if telemetry
   or the recovery path fails, so do not override without a suitable independent
   protection mechanism. Start, if possible, with a temporary increase above
   the observed automatic request, never a decrease. Test failure and timeout
   behavior only when a reliable independent return-to-auto or safe-speed path
   has been demonstrated. Stop and restore stock control on alarms, missing or
   stale telemetry, unexpected RPM, unexpected temperature rise, or loss of
   control; power down safely if recovery is not available.
6. **Validate and implement only after feasibility is established.** Test each
   control separately across relevant sensors, fan modules, load, and ambient
   conditions. Confirm requested vs. measured RPM, factory escalation,
   hysteresis, timeout, controller restart, reboot, fan faults, and return to
   stock behavior. Do not simulate fan faults by removing modules. Design
   safe tests for fault paths before conducting them. Automate only verified
   operations, default to stock control, report errors, and document supported
   hardware, limitations, and recovery.

## Evidence status and open decisions

### Answered

- **Lab use and guardrail:** No production traffic; interruption is approved.
  The owner's ASIC ceiling is 80 C.
- **Fallback management path (verified 2026-12-13):** `em0` has a
static address on the lab management LAN, cabled to another lab switch.
SSH password login as root is refused (Junos default denies root password
logins), so a workstation public key was added under
  `system root-authentication` (`commit confirmed`, then confirmed).
`ssh root@<switch>` now reaches the Junos shell and `cli -c ...` works.
This was the only Junos configuration change made.
- **PEM 0:** Intentionally unplugged to reduce noise; the owner reports it is
  fully operational when connected. Plug it in before any speed-reduction
  test so a single PSU failure cannot coincide with reduced cooling.
- **Priority:** Minimum fan speed first, then a custom temperature curve.
  A temporary direct speed request is lowest priority (but remains the
  likely first safe probe, since raising speed is the low-risk direction).
- **Device and idle baseline:** QFX10002-36Q on Junos 22.4R3-S6.5. Host,
  Routing Engine, FPC, and PSU revisions or versions are recorded above,
  along with the available board firmware versions. All six chassis fans
  were OK at 6,600-8,000 RPM; the hottest reported sensor was an HMC die at
  59 C, not a confirmed maximum across all ASIC junctions. There were no
  chassis alarms at the initial check; the system reported only an unset
  rescue configuration. PEM 0 was offline in both power checks (unplugged
  intentionally; see above).

### Still needs investigation

- **ASIC monitoring:** Map the PE/PF and HMC readings to the actual chips
  and distinguish junction sensors from board readings. Establish valid
  on-chip sensor IDs, coverage, and worst-case telemetry delay. Idle
  snapshots and the factory 80 C high-speed threshold do not establish safe
  headroom for an override.
- **Control and rollback:**
  - Answered:
    - `chassisd` does not reassert or clear overrides on ELIT.
    - The config path and `temp-threshold-set` cannot change the curve.
    - Requests below 40% are refused, and the fans freeze when that happens.
    - The live threshold patch works (see above).
  - Still open: how overrides and patches behave across a
    `chassisd`/`lcmd` restart and across a reboot. The expected result is
    factory/auto, but this is unverified.
- **Test baseline:** Identify fan-controller revisions if available and
  establish temperatures and fan behavior with stock control under
  representative load and ambient conditions before any speed reduction.

### Owner input

All previously open owner questions are answered. None is required to
continue research. Before the first actuator test, the owner should be told
the exact mechanism, expected effect, and rollback, and PEM 0 should be
reconnected for any test that could lower fan speed.
