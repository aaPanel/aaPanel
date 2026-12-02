# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------

import os
import re
import shlex

import public


_title = 'Nginx CVE-2026-15176 security version'
_version = 1.0
_ps = (
    'Detects heap overflow risk from alias plus rewrite in older Nginx'
)
_level = 3
_date = '2026-10-24'
_ignore = os.path.exists(
    'data/warning/ignore/sw_nginx_cve_2026_15176.pl'
)
_tips = [
    'Nginx stable: upgrade to 1.30.6 or later',
    'Nginx mainline: upgrade to 1.31.7 or later',
    'Back up Nginx config before upgrading; run nginx -t afterwards',
    'Check sites using alias plus rewrite; verify redirects and static assets after upgrade',
]
_help = ''
_remind = (
    'CVE-2026-15176 is reported only when Nginx is below the fixed line and the '
    'config uses both alias and rewrite. Root-only configs are not an explicit trigger.'
)


FIXED_STABLE_VERSION = (1, 30, 6)
FIXED_MAINLINE_VERSION = (1, 31, 7)
NGINX_BIN = '/www/server/nginx/sbin/nginx'


def _parse_nginx_version(output):
    match = re.search(
        r'(?:nginx|openresty)/(\d+(?:\.\d+){1,3})',
        output or '',
        re.I,
    )
    if not match:
        return None
    return _version_to_tuple(match.group(1))


def _version_to_tuple(version):
    parts = []
    for item in version.split('.'):
        try:
            parts.append(int(item))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])


def _format_version(version):
    return '.'.join(str(item) for item in version[:3])


def _is_vulnerable_version(version):
    if not version:
        return False
    if version >= (1, 31, 0):
        return version < FIXED_MAINLINE_VERSION
    return version < FIXED_STABLE_VERSION


def _strip_nginx_comments(config):
    lines = []
    for line in (config or '').splitlines():
        lines.append(line.split('#', 1)[0])
    return '\n'.join(lines)


def _has_alias_rewrite_combination(config):
    clean_config = _strip_nginx_comments(config)
    has_alias = bool(re.search(
        r'(?mi)(?:^|[;{}])\s*alias\s+\S+',
        clean_config,
    ))
    has_rewrite = bool(re.search(
        r'(?mi)(?:^|[;{}])\s*rewrite\s+\S+',
        clean_config,
    ))
    return has_alias and has_rewrite


def _get_nginx_version():
    commands = []
    if os.path.exists(NGINX_BIN):
        commands.append('{} -v 2>&1'.format(shlex.quote(NGINX_BIN)))
    commands.append('nginx -v 2>&1')

    for command in commands:
        output = public.ExecShell(command)[0]
        version = _parse_nginx_version(output)
        if version:
            return version, _format_version(version)
    return None, ''


def _get_nginx_config():
    if not os.path.exists(NGINX_BIN):
        return ''
    return public.ExecShell(
        '{} -T 2>/dev/null'.format(shlex.quote(NGINX_BIN))
    )[0]


def _build_check_result(version, version_text, config):
    if not version:
        return True, 'Nginx version not detected'

    if not _is_vulnerable_version(version):
        return True, 'Nginx {} already includes the security fix'.format(
            version_text
        )

    if not _has_alias_rewrite_combination(config):
        return True, (
            'Nginx {} is below the fixed version, but alias and rewrite are '
            'not both used; not an explicit CVE-2026-15176 trigger'
        ).format(version_text)

    fixed_text = (
        '1.30.6+ or 1.31.7+'
    )
    return False, (
        'Nginx {} is below the secure version and uses both alias and rewrite, '
        'posing CVE-2026-15176 heap overflow risk. Upgrade to {} and run nginx -t.'
    ).format(version_text, fixed_text)


def check_run():
    '''
    检测 Nginx CVE-2026-15176。
    @return tuple (status<bool>, msg<string>)
    '''
    try:
        version, version_text = _get_nginx_version()
        if not version:
            return True, 'Nginx version not detected'

        if not _is_vulnerable_version(version):
            return True, 'Nginx {} already includes the security fix'.format(
                version_text
            )

        config = _get_nginx_config()
        return _build_check_result(version, version_text, config)
    except Exception:
        return True, 'Nginx CVE-2026-15176 check failed; no risk reported'
