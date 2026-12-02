#!/usr/bin/python
# coding: utf-8
import os
import re
import sys

os.chdir('/www/server/panel')
sys.path.append('class/')
import public

_title = 'CVE-2026-42945 Nginx rewrite engine vulnerability'
_version = 1.0
_ps = 'Detects Nginx versions affected by CVE-2026-42945'
_level = 2
_date = '2026-05-15'
_ignore = os.path.exists("data/warning/ignore/sw_nginx_cve_2026_42945.pl")
_tips = [
    'Check version: nginx -v',
    'Upgrade Nginx to 1.30.1 or later in App Store',
    'Verify configuration after upgrade: nginx -t'
]
_help = ''
_remind = 'Nginx rewrite engine issue involving rewrite captures, literal set questions, and inherited rewrite context in chained if/rewrite blocks.'

VULNERABLE_MIN_VERSION = (0, 6, 27)
FIXED_STABLE_VERSION = (1, 30, 1)
FIXED_MAINLINE_VERSION = (1, 31, 0)


def _parse_nginx_version(output):
    match = re.search(r'nginx/(\d+(?:\.\d+){1,3})', output or '')
    if not match:
        return None
    return _version_to_tuple(match.group(1))


def _version_to_tuple(version):
    parts = []
    for item in version.split('.'):
        try:
            parts.append(int(item))
        except:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])


def _is_vulnerable_version(version):
    if not version:
        return False
    if version < VULNERABLE_MIN_VERSION:
        return False
    if version >= FIXED_MAINLINE_VERSION:
        return False
    if version >= FIXED_STABLE_VERSION and version < FIXED_MAINLINE_VERSION:
        return False
    return True


def _get_nginx_version():
    nginx_bin = '/www/server/nginx/sbin/nginx'
    commands = []
    if os.path.exists(nginx_bin):
        commands.append('{} -v 2>&1'.format(nginx_bin))
    commands.append('nginx -v 2>&1')
    for command in commands:
        out, err = public.ExecShell(command)
        version = _parse_nginx_version('{}\n{}'.format(out or '', err or ''))
        if version:
            return version, '.'.join([str(i) for i in version[:3]])
    return None, ''


def _has_suspicious_rewrite_config():
    nginx_bin = '/www/server/nginx/sbin/nginx'
    if not os.path.exists(nginx_bin):
        return False
    try:
        out, err = public.ExecShell('{} -T 2>/dev/null'.format(nginx_bin))
        conf = out or ''
        if not conf:
            return False
        return bool(re.search(r'(?mi)(^|[;{\n]\s*)(?!#)\s*rewrite\s+[^;]*\$\d+', conf))
    except:
        return False


def check_run():
    try:
        version, version_text = _get_nginx_version()
        if not version:
            return True, 'Nginx version not detected'
        if _is_vulnerable_version(version):
            msg = 'Nginx {} is affected by CVE-2026-42945. Upgrade to 1.30.1 or later.'.format(version_text)
            if _has_suspicious_rewrite_config():
                msg += ' Suspicious rewrite capture configuration found; prioritize it.'
            return False, msg
        return True, 'Nginx {} is not affected'.format(version_text)
    except:
        return True, 'Check failed; no risk reported'
