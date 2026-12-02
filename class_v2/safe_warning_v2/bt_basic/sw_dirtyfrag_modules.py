# coding: utf-8
import os
import sys

os.chdir('/www/server/panel')
sys.path.append('class/')
import public

_title = 'Dirty Frag dangerous kernel module detection'
_version = 1.0
_ps = 'Detects CVE-2026-31431 (Dirty Frag) vulnerable kernel modules'
_level = 3
_date = '2026-05-09'
_ignore = os.path.exists("data/warning/ignore/sw_dirtyfrag_modules.pl")
_tips = [
    'Confirm IPsec VPN (strongSwan/Libreswan) and AFS clients are not in use',
    "Mitigation: sudo sh -c \"printf 'install esp4 /bin/false\\ninstall esp6 /bin/false\\ninstall rxrpc /bin/false\\n' > /etc/modprobe.d/dirtyfrag.conf && { rmmod esp4 esp6 rxrpc 2>/dev/null || true; sync; echo 3 > /proc/sys/vm/drop_caches; }\"",
    "Verify: lsmod | grep -E '^(esp4|esp6|rxrpc) ' && echo 'dangerous modules loaded' || echo 'no dangerous modules'",
    'Rollback: sudo rm -f /etc/modprobe.d/dirtyfrag.conf; reboot or reload modules to restore IPsec/AFS'
]
_help = ''
_remind = 'High-severity Linux kernel zero-day (CVE-2026-31431, "Copy Fail") allows local users to escalate to root. Patch or mitigate promptly if these modules are loaded.'

DANGEROUS_MODULES = ('esp4', 'esp6', 'rxrpc')


def _get_loaded_dangerous_modules(lsmod_output):
    loaded = []
    for line in (lsmod_output or '').splitlines():
        parts = line.split()
        if not parts:
            continue
        module_name = parts[0]
        if module_name in DANGEROUS_MODULES and module_name not in loaded:
            loaded.append(module_name)
    return loaded


def check_run():
    try:
        out, err = public.ExecShell('lsmod 2>/dev/null')
        loaded = _get_loaded_dangerous_modules(out)
        if loaded:
            return False, 'Dirty Frag (CVE-2026-31431) dangerous modules are loaded: {}'.format(', '.join(loaded))
        return True, 'No dangerous modules loaded'
    except:
        return True, 'Check failed; no risk reported'
