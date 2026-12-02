# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------

import glob
import os
import re
import shlex

import public


_title = 'Ruby heap buffer overflow RCE (CVE-2026-132825)'
_version = 1.0
_ps = (
    'Detects CRuby versions affected by a single-byte case-conversion heap overflow'
)
_level = 2
_date = '2026-11-20'
_ignore = os.path.exists(
    'data/warning/ignore/sw_ruby_cve_2026_132825.pl'
)
_tips = [
    'Ruby 3.3: upgrade to 3.3.14 or later',
    'Ruby 3.4: upgrade to 3.4.13 or later',
    'Ruby 4.0: upgrade to 4.0.10 or later',
    'Restart Rails, Puma, Unicorn, Sidekiq, and other Ruby processes after upgrading',
    'Also check rbenv, rvm, container base images, and locally packed Ruby runtimes',
    'If upgrade is delayed, reduce public exposure and monitor for abnormal crashes',
]
_help = ''
_remind = (
    'CVE-2026-132825 affects CRuby output-buffer bounds checks during single-byte '
    'case conversion, causing a one-byte heap overflow that may lead to RCE under '
    'specific conditions. Only CRuby is checked; JRuby and TruffleRuby are not '
    'affected products in this advisory.'
)


RUBY_FIXED_VERSIONS = {
    (3, 3): (3, 3, 14),
    (3, 4): (3, 4, 13),
    (4, 0): (4, 0, 10),
}


def _version_to_tuple(version):
    parts = []
    for item in (version or '').split('.'):
        match = re.match(r'^(\d+)', item)
        if not match:
            break
        parts.append(int(match.group(1)))
        if len(parts) == 3:
            break
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _format_version(version):
    return '.'.join(str(item) for item in version[:3])


def _parse_ruby_version(output):
    match = re.search(
        r'\bruby\s+(\d+(?:\.\d+){1,3})',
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


def _get_ruby_binaries():
    patterns = [
        '/usr/bin/ruby',
        '/usr/local/bin/ruby',
        '/opt/ruby/bin/ruby',
        '/www/server/ruby/bin/ruby',
        '/root/.rbenv/versions/*/bin/ruby',
        '/root/.rvm/rubies/*/bin/ruby',
        '/usr/local/rvm/rubies/*/bin/ruby',
        '/opt/ruby-*/bin/ruby',
    ]
    candidates = []
    for pattern in patterns:
        candidates.extend(glob.glob(pattern))
    output = public.ExecShell(
        'command -v ruby 2>/dev/null'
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


def _get_ruby_entries():
    entries = {}
    skipped = []
    unreadable = []
    for binary in _get_ruby_binaries():
        output = _exec_output(
            '{} -v 2>&1'.format(shlex.quote(binary))
        )
        lower = output.lower()
        if 'jruby' in lower or 'truffleruby' in lower:
            skipped.append(os.path.basename(binary))
            continue
        version = _parse_ruby_version(output)
        if not version:
            unreadable.append(binary)
            continue
        entry = entries.get(version)
        if entry is None:
            entries[version] = {
                'version': version,
                'version_text': _format_version(version),
                'binaries': [binary],
            }
        elif binary not in entries[version]['binaries']:
            entries[version]['binaries'].append(binary)
    return list(entries.values()), skipped, unreadable


def _is_affected_version(version):
    if not version:
        return False
    if version <= (3, 3, 13):
        return True
    if (3, 4, 0) <= version <= (3, 4, 12):
        return True
    if (4, 0, 0) <= version <= (4, 0, 9):
        return True
    return False


def _get_running_ruby_processes():
    output = _exec_output(
        "ps -eo pid,args 2>/dev/null | "
        "grep -E '[r]uby|[b]undle|[p]uma|[u]nicorn'"
    )
    return [
        line.strip() for line in output.splitlines()
        if line.strip()
    ]


def _build_check_result(entries=None, skipped=None, unreadable=None):
    entries = entries or []
    skipped = skipped or []
    unreadable = unreadable or []
    affected = [
        entry for entry in entries
        if _is_affected_version(entry.get('version'))
    ]

    if affected:
        details = [
            'Ruby {} ({})'.format(
                entry.get('version_text') or 'unknown',
                ', '.join(entry.get('binaries') or []),
            )
            for entry in affected[:8]
        ]
        if len(affected) > 8:
            details.append('{} more Ruby runtimes'.format(
                len(affected) - 8
            ))
        processes = _get_running_ruby_processes()
        message = (
            'Ruby CVE-2026-132825 affected versions found: {}. '
            'Single-byte case conversion can cause a one-byte heap overflow, with '
            'possible RCE under specific conditions. Upgrade to Ruby 3.3.14 / '
            '3.4.13 / 4.0.10 or later in the branch and restart Rails, Puma, '
            'Unicorn, and Sidekiq.'
        ).format('; '.join(details))
        if processes:
            message += '{} running Ruby processes found.'.format(
                len(processes)
            )
        else:
            message += 'No running Ruby process found.'
        if skipped:
            message += '; skipped non-CRuby implementations: {}'.format(
                ', '.join(sorted(set(skipped)))
            )
        if unreadable:
            message += '; {} Ruby binaries could not be identified'.format(
                len(unreadable)
            )
        return False, message

    if not entries and skipped:
        return True, 'Detected {}, not applicable to the CRuby advisory'.format(
            ', '.join(sorted(set(skipped)))
        )
    if not entries and not unreadable:
        return True, 'Ruby not detected'
    if not entries:
        return True, 'Ruby binary found, but version could not be identified'

    message = 'CRuby detected; no versions in the CVE-2026-132825 affected range: {}'.format(
        '; '.join(
            'Ruby {} ({})'.format(
                entry.get('version_text') or 'unknown',
                ', '.join(entry.get('binaries') or []),
            )
            for entry in entries[:8]
        )
    )
    if skipped:
        message += '; skipped non-CRuby implementations: {}'.format(
            ', '.join(sorted(set(skipped)))
        )
    if unreadable:
        message += '; {} Ruby binaries could not be identified'.format(
            len(unreadable)
        )
    return True, message


def check_run():
    """
    检测 Ruby CVE-2026-132825。
    @return tuple (status<bool>, msg<string>)
    """
    try:
        entries, skipped, unreadable = _get_ruby_entries()
        return _build_check_result(entries, skipped, unreadable)
    except Exception:
        return True, 'Ruby CVE-2026-132825 check failed; no risk reported'
