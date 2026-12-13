#!/usr/bin/python
# Runs on the QFX10002 Linux host (python2). Locates elit_tsensor_t objects in
# lcmd memory and reads or patches cfg_thres.temp_threshold[0..5] (fan steps).
#   lcmd_thres.py list
#   lcmd_thres.py set <name-regex> t0,t1,t2,t3,t4,t5
#   lcmd_thres.py nudge   (force lcmd to re-evaluate the fan step)
#   lcmd_thres.py ensure <asic t0..t5> <air t0..t5>
#       idempotent: patch only sensors that differ, nudge if anything was
#       lowered. Run from cron so the curve survives reboots / lcmd restarts.
#       If /var/fancurve/disable exists, the factory curve is ensured instead.
import fcntl, os, re, struct, subprocess, sys, time

FACTORY_ASIC = [50, 60, 70, 80, 90, 100]
FACTORY_AIR = [30, 40, 50, 60, 65, 70]
AIR = re.compile(r'SENSOR [01]$')
DISABLE = '/var/fancurve/disable'
LOCK = '/var/run/fancurve.lock'

OFF_TEMP = 420
OFF_THR = 428
OFF_SHUT = 452
OFF_STEP = 480
SZ = 504


def lcmd_pid():
    for p in os.listdir('/proc'):
        if p.isdigit():
            try:
                if open('/proc/%s/comm' % p).read().strip() == 'lcmd':
                    return int(p)
            except IOError:
                pass
    raise SystemExit('lcmd not running')


def regions(pid):
    for line in open('/proc/%d/maps' % pid):
        f = line.split()
        if 'rw' not in f[1] or not (len(f) > 5 and f[5] == '[heap]'):
            continue
        a, b = [int(x, 16) for x in f[0].split('-')]
        yield a, b


def rd(mem, addr, n):
    mem.seek(addr)
    return mem.read(n)


def find(pid):
    mem = open('/proc/%d/mem' % pid, 'rb')
    maps = list(regions(pid))

    def valid(p):
        return any(a <= p < b for a, b in maps)

    out = []
    for a, b in maps:
        try:
            buf = rd(mem, a, b - a)
        except (IOError, OverflowError, ValueError):
            continue
        for base in range(0, len(buf) - SZ, 4):
            thr = struct.unpack_from('<6i', buf, base + OFF_THR)
            if not all(0 < thr[i] < thr[i + 1] <= 120 for i in range(5)):
                continue
            shut = struct.unpack_from('<i', buf, base + OFF_SHUT)[0]
            if not thr[5] <= shut <= 130:
                continue
            finfo = struct.unpack_from('<I', buf, base)[0]
            if not valid(finfo):
                continue
            try:
                name = rd(mem, finfo + 8, 128).split('\0')[0]
            except (IOError, OverflowError, ValueError):
                continue
            if not name.startswith('FRU TEMP SENSOR'):
                continue
            temp = struct.unpack_from('<i', buf, base + OFF_TEMP)[0]
            step = struct.unpack_from('<I', buf, base + OFF_STEP)[0]
            out.append((a + base, name, temp, thr, step, shut))
    mem.close()
    return out


def poke(pid, addr, thr):
    mem = open('/proc/%d/mem' % pid, 'r+b')
    mem.seek(addr + OFF_THR)
    mem.write(struct.pack('<6i', *thr))
    mem.close()


def nudge(pid, sensors):
    # lcmd only recomputes the fan step when some sensor's step changes, and a
    # pending fan action is only ever raised, never lowered. After lowering the
    # thresholds, flip the coolest sensor up one step and back so the global
    # step is re-evaluated against the new curve.
    idle = [s for s in sensors if s[4] == 0 and 5 < s[2] < s[3][0] - 6]
    if not idle:
        log('nudge: skipped (no sensor idle at step 0)')
        return
    addr, name, temp, thr, step, shut = min(idle, key=lambda s: s[2])
    poke(pid, addr, [temp - 5, temp + 20, temp + 21, temp + 22, temp + 23, temp + 24])
    try:
        for _ in range(30):
            time.sleep(1)
            if [s for s in find(pid) if s[0] == addr][0][4] >= 1:
                break
        else:
            print('nudge: %s never changed step' % name)
        # Let the fan task consume the raised request first, otherwise the
        # lower request that follows is discarded.
        time.sleep(15)
    finally:
        poke(pid, addr, thr)
    for _ in range(30):
        time.sleep(1)
        if [s for s in find(pid) if s[0] == addr][0][4] == 0:
            log('nudge: %s ok' % name)
            return
    print('nudge: %s did not return to step 0' % name)


def log(msg):
    print(msg)
    subprocess.call(['logger', '-t', 'fancurve', msg])


def parse(vals, top):
    v = [int(x) for x in vals.split(',')]
    if len(v) != 6 or not all(0 < v[i] < v[i + 1] for i in range(5)) or v[5] > top:
        raise SystemExit('need 6 strictly increasing values, last <= %d' % top)
    return v


def ensure(pid, sensors, asic, air):
    if os.path.exists(DISABLE):
        asic, air = FACTORY_ASIC, FACTORY_AIR
    lock = open(LOCK, 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except IOError:
        return
    # lcmd builds its sensor list during init; don't patch a partial set.
    n_air = len([s for s in sensors if AIR.search(s[1])])
    if n_air != 2 or len(sensors) < 30:
        log('ensure: unexpected sensor set (%d total, %d air); not touching lcmd'
            % (len(sensors), n_air))
        return
    lowered = False
    mem = open('/proc/%d/mem' % pid, 'r+b')
    changed = 0
    for addr, name, temp, thr, step, shut in sensors:
        want = air if AIR.search(name) else asic
        if list(thr) == want:
            continue
        lowered |= any(w < t for w, t in zip(want, thr))
        mem.seek(addr + OFF_THR)
        mem.write(struct.pack('<6i', *want))
        mem.flush()
        changed += 1
    mem.close()
    if changed:
        log('ensure: applied asic=%s air=%s to %d sensors' % (
            ','.join(map(str, asic)), ','.join(map(str, air)), changed))
        if lowered:
            time.sleep(3)
            nudge(pid, find(pid))


def main():
    pid = lcmd_pid()
    sensors = find(pid)
    if len(sys.argv) < 2 or sys.argv[1] == 'list':
        for addr, name, temp, thr, step, shut in sensors:
            print('%08x %-20s temp=%3d step=%d shut=%d thr=%s' % (addr, name, temp, step, shut, ','.join(map(str, thr))))
        return
    if sys.argv[1] == 'set':
        pat = re.compile(sys.argv[2])
        new = [int(x) for x in sys.argv[3].split(',')]
        if len(new) != 6 or not all(0 < new[i] < new[i + 1] <= 120 for i in range(5)):
            raise SystemExit('need 6 strictly increasing values in 1..120')
        hit = [s for s in sensors if pat.search(s[1])]
        if not hit:
            raise SystemExit('no sensor matched')
        mem = open('/proc/%d/mem' % pid, 'r+b')
        for addr, name, temp, thr, step, shut in hit:
            mem.seek(addr + OFF_THR)
            mem.write(struct.pack('<6i', *new))
            mem.flush()
            print('%s: %s -> %s' % (name, ','.join(map(str, thr)), ','.join(map(str, new))))
        mem.close()
        return
    if sys.argv[1] == 'nudge':
        nudge(pid, sensors)
        return
    if sys.argv[1] == 'ensure':
        # Keep the top fan step below 80 C so lcmd itself runs 100% before then.
        ensure(pid, sensors, parse(sys.argv[2], 79), parse(sys.argv[3], 70))
        return
    raise SystemExit(__doc__)


if __name__ == '__main__':
    main()
