# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------

import glob
import json
import os
import re
import shlex

import public


_title = 'PHP 2026-11 critical vulnerabilities (CVE-2026-126714, etc.)'
_version = 1.0
_ps = (
    'Detects PHP 8.2, 8.3, 8.4, 8.5, and 8.6 below the 2026-11 security releases'
)
_level = 3
_date = '2026-11-20'
_ignore = os.path.exists(
    'data/warning/ignore/sw_php_cve_2026_126714.pl'
)
_tips = [
    'PHP 8.2: upgrade to 8.2.36 or later',
    'PHP 8.3: upgrade to 8.3.37 or later',
    'PHP 8.4: upgrade to 8.4.28 or later',
    'PHP 8.5: upgrade to 8.5.13 or later',
    'PHP 8.6: upgrade to 8.6.0 or later',
    'Restart the PHP-FPM and all PHP workers after upgrading',
    'Mitigation: set session.upload_progress.enabled = 0 in php.ini; upgrading is still required',
    'Check PHP-FPM pool, site .user.ini, and runtime ini_set overrides',
    'Rebuild or pull fixed PHP images for containers',
    'Security Center can disable upload_progress and restart PHP-FPM; repair records can roll back php.ini',
]
_help = ''
_remind = (
    'This PHP update fixes 7 CVSS 9.2 critical and 1 CVSS 8.8 high-risk issues '
    'in session serialization/file writes, UAF, PHP-FPM request parsing, and local '
    'privilege escalation. The check covers installed CLI and FPM binaries; container '
    'images must be rebuilt or pulled.'
)


PHP_ROOT = '/www/server/php'
SESSION_SERIALIZE_HANDLERS = ('php_binary', 'php_serialize')
FIXED_VERSIONS = {
    (8, 2): (8, 2, 36),
    (8, 3): (8, 3, 37),
    (8, 4): (8, 4, 28),
    (8, 5): (8, 5, 13),
    (8, 6): (8, 6, 0),
}
CVE_LIST = [
    'CVE-2026-115560',
    'CVE-2026-129182',
    'CVE-2026-126714',
    'CVE-2026-129289',
    'CVE-2026-129474',
    'CVE-2026-129481',
    'CVE-2026-129496',
    'CVE-2026-129291',
]


def _version_to_tuple(version):
    parts = []
    for item in (version or '').split('.'):
        match = re.match(r'^(\d+)', item)
        if not match:
            break
        parts.append(int(match.group(1)))
        if len(parts) == 4:
            break
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])


def _format_version(version):
    return '.'.join(str(item) for item in version[:3])


def _parse_php_version(output):
    match = re.search(
        r'PHP\s+(\d+(?:\.\d+){1,3})',
        output or '',
        re.I,
    )
    if not match:
        return None
    return _version_to_tuple(match.group(1))


def _exec_output(command):
    try:
        out, err = public.ExecShell(command)
        return '{}\n{}'.format(out or '', err or '')
    except Exception:
        return ''


def _get_binary_version(binary):
    return _parse_php_version(
        _exec_output('{} -v 2>&1'.format(shlex.quote(binary)))
    )


def _get_version_dir(binary):
    path = os.path.realpath(binary)
    parent = os.path.dirname(path)
    if os.path.basename(parent) in ('bin', 'sbin'):
        return os.path.dirname(parent)
    return parent


def _get_cli_binary(version_dir):
    candidate = os.path.join(version_dir, 'bin', 'php')
    return candidate if os.path.isfile(candidate) else ''


def _probe_session_config(php_bin, php_ini=''):
    if not php_bin:
        return {}
    php_code = (
        'echo "BT_PHP_STATE:" . json_encode(array('
        '"version" => PHP_VERSION,'
        '"handler" => ini_get("session.serialize_handler"),'
        '"upload" => ini_get("session.upload_progress.enabled"),'
        '"ini" => php_ini_loaded_file()'
        ')) . ":BT_PHP_STATE_END";'
    )
    ini_arg = ''
    if php_ini and os.path.isfile(php_ini):
        ini_arg = ' -c {}'.format(shlex.quote(php_ini))
    command = '{} -d display_errors=0{} -r {}'.format(
        shlex.quote(php_bin),
        ini_arg,
        shlex.quote(php_code),
    )
    output = _exec_output(command)
    match = re.search(
        r'BT_PHP_STATE:(.+?):BT_PHP_STATE_END',
        output,
        re.S,
    )
    if not match:
        return {}
    try:
        state = json.loads(match.group(1))
    except Exception:
        return {}
    return state if isinstance(state, dict) else {}


def _is_enabled(value):
    return str(value or '').strip().lower() in (
        '1', 'on', 'yes', 'true'
    )


def _add_runtime(entries, binary, sapi):
    if not binary or not os.path.isfile(binary):
        return
    version = _get_binary_version(binary)
    if not version:
        return
    version_dir = _get_version_dir(binary)
    key = (version_dir, version)
    entry = entries.get(key)
    if entry is None:
        entry = {
            'version_dir': version_dir,
            'version': version,
            'version_text': _format_version(version),
            'sapies': set(),
            'binaries': [],
        }
        entries[key] = entry
    entry['sapies'].add(sapi)
    identity = os.path.realpath(binary)
    if identity not in entry['binaries']:
        entry['binaries'].append(identity)


def _get_runtime_entries():
    entries = {}
    for version_dir in sorted(glob.glob(os.path.join(PHP_ROOT, '*'))):
        if not os.path.isdir(version_dir):
            continue
        _add_runtime(
            entries,
            os.path.join(version_dir, 'sbin', 'php-fpm'),
            'FPM',
        )
        _add_runtime(
            entries,
            os.path.join(version_dir, 'bin', 'php'),
            'CLI',
        )

    candidates = [
        '/usr/bin/php',
        '/usr/local/bin/php',
        '/usr/sbin/php-fpm',
        '/usr/local/sbin/php-fpm',
    ]
    for command in ('php', 'php-fpm'):
        output = public.ExecShell(
            'command -v {} 2>/dev/null'.format(shlex.quote(command))
        )[0].strip()
        if output:
            candidates.append(output.splitlines()[0].strip())

    for path in candidates:
        if not os.path.isfile(path):
            continue
        sapi = 'FPM' if 'php-fpm' in os.path.basename(path) else 'CLI'
        _add_runtime(entries, path, sapi)

    result = []
    for entry in entries.values():
        cli_bin = _get_cli_binary(entry['version_dir'])
        php_ini = os.path.join(entry['version_dir'], 'etc', 'php.ini')
        state = _probe_session_config(cli_bin, php_ini)
        entry['handler'] = state.get('handler') or ''
        entry['upload'] = state.get('upload') or ''
        entry['php_ini'] = state.get('ini') or ''
        entry['sapies'] = sorted(entry['sapies'])
        result.append(entry)
    return result


def _get_fixed_version(version):
    if not version:
        return None
    return FIXED_VERSIONS.get((version[0], version[1]))


def _is_affected_version(version):
    fixed = _get_fixed_version(version)
    return bool(fixed and version < fixed)


def _format_runtime_detail(entry):
    parts = [
        'PHP {}'.format(entry.get('version_text') or 'unknown'),
        '/'.join(entry.get('sapies') or []),
    ]
    if entry.get('php_ini'):
        parts.append(entry['php_ini'])
    if entry.get('upload'):
        parts.append('upload_progress={}'.format(
            'On' if _is_enabled(entry['upload']) else entry['upload']
        ))
    if entry.get('handler'):
        parts.append('serialize_handler={}'.format(entry['handler']))
    return '({})'.format(', '.join(parts))


def _build_check_result(entries=None, unreadable=None):
    entries = entries or []
    unreadable = unreadable or []
    affected = [
        entry for entry in entries
        if _is_affected_version(entry.get('version'))
    ]

    if affected:
        details = [
            '{}{}'.format(
                entry.get('version_dir') or 'PHP',
                _format_runtime_detail(entry),
            )
            for entry in affected[:8]
        ]
        if len(affected) > 8:
            details.append('{} more PHP runtimes'.format(
                len(affected) - 8
            ))

        upload_enabled = any(
            _is_enabled(entry.get('upload'))
            for entry in affected
        )
        handler_risky = any(
            str(entry.get('handler') or '').strip().lower()
            in SESSION_SERIALIZE_HANDLERS
            for entry in affected
        )
        message = (
            'PHP 2026-11 critical vulnerable versions found: {}. '
            'Involves {}. Includes 7 CVSS 9.2 critical and 1 CVSS 8.8 high-risk issue. '
            'Upgrade to 8.2.36 / 8.3.37 / 8.4.28 / 8.5.13 / 8.6.0 and restart '
            'PHP-FPM and workers.'
        ).format(
            '; '.join(details),
            ', '.join(CVE_LIST),
        )
        if upload_enabled:
            message += (
                ' session.upload_progress.enabled=On was found; set it to 0 and '
                'restart PHP-FPM as a temporary mitigation, but upgrading is still required.'
            )
        if handler_risky:
            message += (
                ' php_binary/php_serialize serialization handler was also found; '
                'check whether the app switches handlers at runtime.'
            )
        if unreadable:
            message += '; {} PHP versions could not be identified'.format(
                len(unreadable)
            )
        return False, message

    if not entries and not unreadable:
        return True, 'PHP not detected'
    if unreadable and not entries:
        return True, 'PHP {} found, but runtime information could not be identified'.format(
            ', '.join(str(item) for item in unreadable)
        )

    message = 'PHP is installed; no versions in the 2026-11 advisory range found'
    if unreadable:
        message += '; PHP versions could not be identified: {}'.format(
            ', '.join(str(item) for item in unreadable)
        )
    return True, message


def check_run():
    """
    检测 PHP 2026-11 多个严重漏洞。
    @return tuple (status<bool>, msg<string>)
    """
    try:
        entries = _get_runtime_entries()
        return _build_check_result(entries)
    except Exception:
        return True, 'PHP 2026-11 check failed; no risk reported'
