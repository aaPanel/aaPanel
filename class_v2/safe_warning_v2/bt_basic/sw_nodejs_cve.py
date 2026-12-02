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


_title = 'Node.js 22.x, 24.x, 26.x security version'
_version = 1.0
_ps = (
    'Detects CVE-2026-111497 in Node.js'
)
_level = 3
_date = '2026-10-24'
_ignore = os.path.exists(
    'data/warning/ignore/sw_nodejs_cve_2026_111497.pl'
)
_tips = [
    'Node.js 22.x: upgrade to 22.23.4 or later',
    'Node.js 24.x: upgrade to 24.22.1 or later',
    'Node.js 26.x: upgrade to 26.12.1 or later',
    'End-of-life Node.js lines have no fix; upgrade to a supported LTS release',
    'Restart PM2, Node.js projects, and dependent services after upgrading',
]
_help = ''
_remind = (
    'CVE-2026-111497 is an out-of-bounds write in the Brotli decoder that may '
    'lead to RCE. It is in the Node.js runtime, not the npm brotli package. '
    'Check and upgrade every installed runtime on the server.'
)


FIXED_VERSIONS = {
    22: (22, 23, 4),
    24: (24, 22, 1),
    26: (26, 12, 1),
}
EOL_VERSION_LINES = (20, 21, 23, 25)
NODE_SCAN_ROOTS = (
    '/www/server/nodejs',
    '/root/.nvm',
    '/opt',
    '/usr/local/bin',
    '/usr/bin',
)


def _parse_node_version(output):
    match = re.search(r'(?:^|\s)v?(\d+)\.(\d+)\.(\d+)', output or '')
    if not match:
        return None
    return tuple(int(item) for item in match.groups())


def _classify_node_version(version):
    major = version[0]
    if major in FIXED_VERSIONS:
        fixed = FIXED_VERSIONS[major]
        if version >= fixed:
            return 'safe', fixed
        return 'vulnerable', fixed

    if major < 22 or major in EOL_VERSION_LINES:
        return 'eol', None

    return 'safe', None


def _get_node_binaries():
    current = public.ExecShell(
        'command -v node 2>/dev/null'
    )[0].strip()
    roots = [path for path in NODE_SCAN_ROOTS if os.path.exists(path)]

    found = [current] if current else []
    if roots:
        command = (
            "find {} -maxdepth 8 "
            "-path '*/node_modules' -prune -o "
            "-path '*/cache' -prune -o "
            "-path '*/.npm' -prune -o "
            "-type f -name node -print "
            '2>/dev/null'
        ).format(' '.join(shlex.quote(path) for path in roots))
        output = public.ExecShell(command)[0]
        found.extend(
            line.strip() for line in (output or '').splitlines()
            if line.strip()
        )

    unique = []
    seen = set()
    for path in found:
        if not path or not os.path.isfile(path):
            continue
        identity = os.path.realpath(path)
        if identity in seen:
            continue
        seen.add(identity)
        unique.append(path)
    return unique


def _probe_node_version(binary):
    output = public.ExecShell(
        '{} -v 2>/dev/null'.format(shlex.quote(binary))
    )[0]
    return _parse_node_version(output)


def _collect_runtime():
    runtimes = []
    unreadable = []

    for binary in _get_node_binaries():
        version = _probe_node_version(binary)
        if not version:
            unreadable.append(binary)
            continue
        runtimes.append({
            'path': binary,
            'version': version,
        })
    return {
        'runtimes': runtimes,
        'unreadable': unreadable,
    }


def _format_version(version):
    return '.'.join(str(item) for item in version)


def _build_check_result(runtimes, unreadable=None):
    unreadable = unreadable or []
    vulnerable = []
    eol = []
    safe = []

    for runtime in runtimes:
        version = runtime.get('version')
        if not version:
            unreadable.append(runtime.get('path', 'unknown path'))
            continue
        status, fixed = _classify_node_version(version)
        item = {
            'path': runtime.get('path', 'unknown path'),
            'version': version,
            'fixed': fixed,
        }
        if status == 'vulnerable':
            vulnerable.append(item)
        elif status == 'eol':
            eol.append(item)
        else:
            safe.append(item)

    problems = []
    if vulnerable:
        details = []
        for item in vulnerable[:5]:
            details.append(
                'v{}: {} (upgrade to {})'.format(
                    _format_version(item['version']),
                    item['path'],
                    _format_version(item['fixed']),
                )
            )
        if len(vulnerable) > 5:
            details.append(
                '{} more affected runtimes'.format(len(vulnerable) - 5)
            )
        problems.append(
            'Affected Node.js runtimes: {}'.format('; '.join(details))
        )

    if eol:
        details = [
            'v{}: {}'.format(
                _format_version(item['version']),
                item['path'],
            )
            for item in eol[:5]
        ]
        if len(eol) > 5:
            details.append('{} more EOL runtimes'.format(len(eol) - 5))
        problems.append(
            'End-of-life Node.js runtimes: {}'.format('; '.join(details))
        )

    if problems:
        if unreadable:
            problems.append(
                '{} Node.js versions could not be identified'.format(len(unreadable))
            )
        return False, (
            'Node.js high-risk vulnerability found. {}. '
            'CVE-2026-111497 may lead to RCE; upgrade and restart Node.js '
            'projects and PM2 services.'
        ).format('; '.join(problems))

    if not runtimes and not unreadable:
        return True, 'Node.js not detected'

    if unreadable and not safe:
        return True, '{} Node.js runtimes found, but versions could not be identified'.format(
            len(unreadable)
        )

    return True, 'Node.js runtimes meet the secure version for their release line'


def check_run():
    '''
    检测 Node.js 受影响版本。
    @return tuple (status<bool>, msg<string>)
    '''
    try:
        runtime = _collect_runtime()
        return _build_check_result(
            runtime.get('runtimes') or [],
            runtime.get('unreadable') or [],
        )
    except Exception:
        return True, 'Node.js check failed; no risk reported'
