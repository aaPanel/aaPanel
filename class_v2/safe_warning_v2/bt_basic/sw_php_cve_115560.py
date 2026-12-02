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


_title = 'PHP CVE-2026-115560 session configuration risk'
_version = 1.0
_ps = (
    'Detects PHP CVE-2026-115560 session configuration risk'
)
_level = 3
_date = '2026-10-30'
_ignore = os.path.exists(
    'data/warning/ignore/sw_php_cve_115560.pl'
)
_tips = [
    'Set session.upload_progress.enabled = 0 in the affected php.ini',
    'Restart the PHP-FPM and all PHP workers after the change',
    'Check site .user.ini, PHP-FPM pool, and runtime ini_set overrides',
    'Upgrade to a fixed PHP release if the app can switch session.serialize_handler',
]
_help = ''
_remind = (
    'CVE-2026-115560 requires session.serialize_handler to be php_binary or '
    'php_serialize, upload progress enabled, and a possible switch to the php '
    'handler. Disabling upload progress is a mitigation, not a replacement for upgrading.'
)


RISKY_SERIALIZE_HANDLERS = ('php_binary', 'php_serialize')
PHP_ROOT = '/www/server/php'


def _is_enabled(value):
    return str(value or '').strip().lower() in (
        '1', 'on', 'yes', 'true'
    )


def _probe_php_runtime(php_bin, php_ini):
    php_code = (
        'echo "BT_SESSION_STATE:" . json_encode(array('
        '"version" => PHP_VERSION,'
        '"handler" => ini_get("session.serialize_handler"),'
        '"upload" => ini_get("session.upload_progress.enabled")'
        ')) . ":BT_SESSION_STATE_END";'
    )
    command = '{} -c {} -d display_errors=0 -r {}'.format(
        shlex.quote(php_bin),
        shlex.quote(php_ini),
        shlex.quote(php_code),
    )
    output = public.ExecShell(command)[0]
    match = re.search(
        r'BT_SESSION_STATE:(.+?):BT_SESSION_STATE_END',
        output or '',
        re.S,
    )
    if not match:
        return None
    try:
        state = json.loads(match.group(1))
    except Exception:
        return None
    if not isinstance(state, dict):
        return None
    return state


def _get_php_runtimes():
    runtimes = []
    unreadable = []
    patterns = (
        os.path.join(PHP_ROOT, '*', 'bin', 'php'),
    )
    binaries = []
    for pattern in patterns:
        binaries.extend(glob.glob(pattern))

    for php_bin in sorted(set(binaries)):
        version_dir = os.path.basename(
            os.path.dirname(os.path.dirname(php_bin))
        )
        php_ini = os.path.join(
            os.path.dirname(os.path.dirname(php_bin)),
            'etc',
            'php.ini',
        )
        if not os.path.isfile(php_ini):
            unreadable.append(version_dir)
            continue
        state = _probe_php_runtime(php_bin, php_ini)
        if not state:
            unreadable.append(version_dir)
            continue
        runtimes.append({
            'version_dir': version_dir,
            'version': state.get('version') or version_dir,
            'handler': state.get('handler') or '',
            'upload': state.get('upload') or '',
            'php_bin': php_bin,
            'php_ini': php_ini,
        })
    return runtimes, unreadable


def _is_risky_config(handler, upload_progress):
    return (
        str(handler or '').strip().lower()
        in RISKY_SERIALIZE_HANDLERS
        and _is_enabled(upload_progress)
    )


def _build_check_result(runtimes=None, unreadable=None):
    runtimes = runtimes or []
    unreadable = unreadable or []
    risky = [
        item for item in runtimes
        if _is_risky_config(item.get('handler'), item.get('upload'))
    ]

    if risky:
        details = []
        for item in risky[:8]:
            details.append(
                'PHP {} ({}, serialize_handler={}, upload_progress=On)'.format(
                    item.get('version', 'unknown'),
                    item.get('version_dir', 'unknown'),
                    item.get('handler', 'unknown'),
                )
            )
        if len(risky) > 8:
            details.append('{} more PHP versions'.format(len(risky) - 8))
        message = (
            'CVE-2026-115560 risky configuration found: {}. '
            'Disable session.upload_progress.enabled and restart PHP-FPM. '
            'Verify runtime handler changes.'
        ).format('; '.join(details))
        if unreadable:
            message += ' {} more PHP versions could not be inspected.'.format(
                len(unreadable)
            )
        return False, message

    if not runtimes and not unreadable:
        return True, 'PHP is not installed'

    if unreadable and not runtimes:
        return True, 'PHP {} found, but session configuration could not be read'.format(
            ', '.join(str(item) for item in unreadable)
        )

    message = 'PHP is installed; no risky CVE-2026-115560 session configuration found'
    if unreadable:
        message += '; session configuration could not be read for: {}'.format(
            ', '.join(str(item) for item in unreadable)
        )
    return True, message


def _disable_upload_progress(php_ini):
    pattern = re.compile(
        r'(?mi)^[ \t]*session\.upload_progress\.enabled'
        r'[ \t]*=[ \t]*([^\r\n;]*)([ \t]*)(\r?\n|$)'
    )
    active_lines = pattern.findall(php_ini or '')
    changed = bool(active_lines)
    if changed:
        php_ini = pattern.sub(
            'session.upload_progress.enabled = 0\\3',
            php_ini,
        )
    else:
        if php_ini and not php_ini.endswith(('\n', '\r')):
            php_ini += '\n'
        php_ini += 'session.upload_progress.enabled = 0\n'
    return php_ini, changed


def check_run():
    '''
    检测 PHP CVE-2026-115560 风险配置。
    @return tuple (status<bool>, msg<string>)
    '''
    try:
        runtimes, unreadable = _get_php_runtimes()
        return _build_check_result(runtimes, unreadable)
    except Exception:
        return True, 'PHP session configuration check failed; no risk reported'
