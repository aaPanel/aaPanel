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


_title = 'MySQL 2026-11 high-risk vulnerabilities (CVE-2026-114952, etc.)'
_version = 1.0
_ps = (
    'Detects Oracle MySQL Server, MySQL Cluster, and MySQL Shell in the 2026-11 advisory range'
)
_level = 3
_date = '2026-11-20'
_ignore = os.path.exists(
    'data/warning/ignore/sw_mysql_cve_2026_114952.pl'
)
_tips = [
    'Install the Oracle 2026-11 CPU update or the vendor fixed release',
    'MySQL Server 8.4 affected: 8.4.0-8.4.13',
    'MySQL Server 9.7 affected: 9.7.0-9.7.4; 26.10 initial release is also affected',
    'MySQL Cluster 8.0 affected: 8.0.0-8.0.50',
    'MySQL Shell 26.10.0 must be upgraded separately',
    'Mitigation: restrict public access to 3306, 33060, and related MySQL ports',
    'Update container images or cloud database instances, not only the host client',
]
_help = ''
_remind = (
    'CVE-2026-114952 affects MySQL Server and Cluster client programs (CVSS 9.1) '
    'and can be exploited by unauthenticated network attackers, impacting '
    'confidentiality and integrity. CVE-2026-92392 involves curl in Server Packaging. '
    'MySQL Shell 26.10.0 is also affected by CVE-2026-115557 (CVSS 9.8). '
    'This rule applies to Oracle MySQL only; MariaDB and Percona are not judged by this advisory.'
)


SERVER_AFFECTED_RANGES = [
    ((8, 4, 0), (8, 4, 13)),
    ((9, 7, 0), (9, 7, 4)),
    ((26, 10, 0), (26, 10, 0)),
]
CLUSTER_AFFECTED_RANGES = [
    ((8, 0, 0), (8, 0, 50)),
    ((8, 4, 0), (8, 4, 13)),
    ((9, 7, 0), (9, 7, 4)),
    ((26, 10, 0), (26, 10, 0)),
]
SHELL_AFFECTED_RANGES = [
    ((26, 10, 0), (26, 10, 0)),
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


def _parse_mysql_version(output):
    text = output or ''
    match = re.search(
        r'\bDistrib\s+(\d+(?:\.\d+){1,3})',
        text,
        re.I,
    )
    if match:
        return _version_to_tuple(match.group(1))

    match = re.search(
        r'\b(?:mysqlsh|MySQL\s+Shell)\s+(?:Ver\s+)?'
        r'(\d+(?:\.\d+){1,3})',
        text,
        re.I,
    )
    if match:
        return _version_to_tuple(match.group(1))

    match = re.search(
        r'\bVer\s+(\d+(?:\.\d+){1,3})',
        text,
        re.I,
    )
    if match:
        return _version_to_tuple(match.group(1))
    return None


def _exec_output(command):
    try:
        out, err = public.ExecShell(command)
        return '{}\n{}'.format(out or '', err or '')
    except Exception:
        return ''


def _cluster_running():
    for path in (
        '/www/server/mysql/bin/ndbd',
        '/www/server/mysql/bin/ndbmtd',
        '/usr/sbin/ndbd',
        '/usr/sbin/ndbmtd',
    ):
        if os.path.isfile(path):
            return True
    output = _exec_output(
        "ps -eo args 2>/dev/null | grep -E '[m]ysqld|[n]dbd'"
    )
    return bool(re.search(
        r'(?:--ndb|ndbcluster|ndbd|mysql\s+cluster)',
        output,
        re.I,
    ))


def _classify_product(binary, output, cluster_running):
    text = output or ''
    lower = text.lower()
    basename = os.path.basename(binary).lower()
    if 'mariadb' in lower:
        return 'MariaDB'
    if 'percona' in lower:
        return 'Percona'
    if 'mysqlsh' in basename or 'mysql shell' in lower:
        return 'Shell'
    if 'cluster' in lower or cluster_running:
        return 'Cluster'
    return 'Server'


def _candidate_binaries():
    candidates = [
        '/www/server/mysql/bin/mysqld',
        '/www/server/mysql/bin/mysql',
        '/www/server/mysql/bin/mysqlsh',
        '/usr/sbin/mysqld',
        '/usr/bin/mysql',
        '/usr/bin/mysqlsh',
        '/usr/local/mysql/bin/mysqld',
        '/usr/local/mysql/bin/mysql',
        '/usr/local/mysql/bin/mysqlsh',
        '/usr/local/bin/mysqlsh',
    ]
    for command in ('mysqld', 'mysql', 'mysqlsh'):
        output = public.ExecShell(
            'command -v {} 2>/dev/null'.format(shlex.quote(command))
        )[0].strip()
        if output:
            candidates.append(output.splitlines()[0].strip())

    result = []
    seen = set()
    for path in candidates:
        if not path or not os.path.isfile(path):
            continue
        identity = os.path.realpath(path)
        if identity in seen:
            continue
        seen.add(identity)
        result.append(identity)
    return result


def _in_ranges(version, ranges):
    normalized = tuple(version[:3])
    return any(
        lower <= normalized <= upper
        for lower, upper in ranges
    )


def _is_affected(entry):
    product = entry.get('product')
    version = entry.get('version')
    if not version:
        return False
    if product == 'Shell':
        return _in_ranges(version, SHELL_AFFECTED_RANGES)
    if product == 'Cluster':
        return _in_ranges(version, CLUSTER_AFFECTED_RANGES)
    return _in_ranges(version, SERVER_AFFECTED_RANGES)


def _get_mysql_entries():
    entries = {}
    skipped = []
    unreadable = []
    cluster_running = _cluster_running()

    for binary in _candidate_binaries():
        output = _exec_output(
            '{} --version 2>&1'.format(shlex.quote(binary))
        )
        if not output.strip():
            unreadable.append(binary)
            continue
        product = _classify_product(binary, output, cluster_running)
        if product in ('MariaDB', 'Percona'):
            skipped.append(product)
            continue
        version = _parse_mysql_version(output)
        if not version:
            unreadable.append(binary)
            continue
        key = (product, version)
        entry = entries.get(key)
        if entry is None:
            entry = {
                'product': product,
                'version': version,
                'version_text': _format_version(version),
                'binaries': [],
            }
            entries[key] = entry
        if binary not in entry['binaries']:
            entry['binaries'].append(binary)

    return list(entries.values()), skipped, unreadable


def _format_entry(entry):
    return '{} {} ({})'.format(
        'MySQL Shell' if entry.get('product') == 'Shell'
        else 'MySQL Cluster' if entry.get('product') == 'Cluster'
        else 'MySQL Server/Client',
        entry.get('version_text') or 'unknown',
        ', '.join(entry.get('binaries') or []),
    )


def _build_check_result(entries=None, skipped=None, unreadable=None):
    entries = entries or []
    skipped = skipped or []
    unreadable = unreadable or []
    affected = [entry for entry in entries if _is_affected(entry)]

    if affected:
        cves = []
        for entry in affected:
            if entry.get('product') == 'Shell':
                cves.append('CVE-2026-115557')
            else:
                cves.extend([
                    'CVE-2026-114952',
                    'CVE-2026-92392',
                ])
        cves = list(dict.fromkeys(cves))
        details = [_format_entry(entry) for entry in affected[:8]]
        if len(affected) > 8:
            details.append('{} more instances'.format(len(affected) - 8))
        message = (
            'Oracle MySQL 2026-11 high-risk versions found: {}. '
            'Involves {}. Install the Oracle 2026-11 CPU update or the vendor '
            'fixed release. Restrict public access to 3306, 33060, and related MySQL ports.'
        ).format('; '.join(details), ', '.join(cves))
        if skipped:
            message += '; detected {}, not judged by the Oracle MySQL advisory'.format(
                ', '.join(sorted(set(skipped)))
            )
        if unreadable:
            message += '; {} MySQL binaries could not be identified'.format(
                len(unreadable)
            )
        return False, message

    if not entries and not skipped and not unreadable:
        return True, 'Oracle MySQL not detected'

    if not entries and skipped:
        return True, 'Detected {}, not judged by the Oracle MySQL advisory'.format(
            ', '.join(sorted(set(skipped)))
        )

    if entries:
        message = 'Oracle MySQL detected; no versions in the 2026-11 advisory range: {}'.format(
            '; '.join(_format_entry(entry) for entry in entries[:8])
        )
        if skipped:
            message += '; also detected {}, not judged by Oracle MySQL'.format(
                ', '.join(sorted(set(skipped)))
            )
        if unreadable:
            message += '; {} binaries could not be identified'.format(
                len(unreadable)
            )
        return True, message

    return True, 'MySQL binary found, but version could not be identified'


def check_run():
    """
    检测 Oracle MySQL 2026-11 高危漏洞。
    @return tuple (status<bool>, msg<string>)
    """
    try:
        entries, skipped, unreadable = _get_mysql_entries()
        return _build_check_result(entries, skipped, unreadable)
    except Exception:
        return True, 'MySQL 2026-11 check failed; no risk reported'
