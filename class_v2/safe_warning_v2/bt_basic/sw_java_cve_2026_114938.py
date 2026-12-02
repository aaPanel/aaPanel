# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------

import glob
import os
import platform
import re
import shlex

import public


_title = 'Java4Shell OpenJDK Base64 decode vulnerability (CVE-2026-114938)'
_version = 1.0
_ps = (
    'Checks JDK/JRE versions, x86-64 AVX-512 support, and running JVM mitigations'
)
_level = 3
_date = '2026-11-20'
_ignore = os.path.exists(
    'data/warning/ignore/sw_java_cve_2026_114938.pl'
)
_tips = [
    'Upgrade to the fixed release from your JDK vendor 2026-11 security update',
    'OpenJDK 17 affected: 17.0.6 to 17.0.21.0.3',
    'OpenJDK 21 affected: up to 21.0.13.0.3; 25/27 use advisory upper bounds',
    'Check Oracle Java SE 8u511b33-perf and earlier; standard 8u non-perf builds are not listed',
    'Mitigation: add -XX:-UseBASE64Intrinsics or use -XX:UseAVX=2',
    'Mitigation may reduce Base64 throughput; remove it after upgrading',
    'Upgrade container base images, bundled JDKs, and locally packed runtimes',
]
_help = ''
_remind = (
    'CVE-2026-114938 (Java4Shell) affects the JDK Base64 decodeBlock intrinsic. '
    'It triggers only on x86-64 CPUs with AVX-512 VBMI/BW/BMI2 when code reaches that path. '
    'This rule checks both JDK versions and CPU flags to avoid false positives on ARM, '
    'LoongArch, or CPUs without AVX-512 VBMI.'
)


REQUIRED_CPU_FLAGS = (
    'avx512f',
    'avx512bw',
    'avx512vbmi',
    'bmi2',
)
OPENJDK_AFFECTED_RANGES = {
    17: ((17, 0, 6, 0, 0), (17, 0, 21, 0, 3)),
    21: ((21, 0, 0, 0, 0), (21, 0, 13, 0, 3)),
    25: ((25, 0, 0, 0, 0), (25, 0, 5, 0, 3)),
    27: ((27, 0, 0, 0, 0), (27, 0, 1, 0, 3)),
}
GRAALVM_EE_MAX_VERSION = (21, 3, 20, 0, 3)


def _pad_version(parts):
    while len(parts) < 5:
        parts.append(0)
    return tuple(parts[:5])


def _version_to_tuple(raw):
    value = (raw or '').strip().strip('"')
    match = re.match(r'^1\.8\.0_(\d+)', value)
    if match:
        return (8, 0, int(match.group(1)), 0, 0)
    match = re.match(r'^(\d+(?:\.\d+)*)', value)
    if not match:
        return None
    parts = []
    for item in match.group(1).split('.'):
        try:
            parts.append(int(item))
        except ValueError:
            break
    return _pad_version(parts)


def _format_version(version):
    if not version:
        return ''
    if version[0] == 8:
        return '1.8.0_{}'.format(version[2])
    values = list(version)
    while values and values[-1] == 0:
        values.pop()
    return '.'.join(str(item) for item in values)


def _exec_output(command):
    try:
        out, err = public.ExecShell(command)
        return '{}\n{}'.format(out or '', err or '')
    except Exception:
        return ''


def _extract_java_version(output):
    text = output or ''
    match = re.search(
        r'(?m)^\s*java\.version\s*=\s*(\S+)',
        text,
    )
    if match:
        return match.group(1).strip()
    match = re.search(
        r'(?:java|openjdk)\s+version\s+"([^"]+)"',
        text,
        re.I,
    )
    return match.group(1).strip() if match else ''


def _get_java_binaries():
    patterns = [
        '/www/server/java/*/bin/java',
        '/www/server/java/*/*/bin/java',
        '/usr/lib/jvm/*/bin/java',
        '/usr/local/*/bin/java',
        '/usr/local/*/*/bin/java',
        '/opt/*/bin/java',
        '/opt/*/*/bin/java',
    ]
    candidates = []
    for pattern in patterns:
        candidates.extend(glob.glob(pattern))
    output = public.ExecShell(
        'command -v java 2>/dev/null'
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


def _get_java_info(binary):
    output = _exec_output(
        '{} -XshowSettings:properties -version 2>&1'.format(
            shlex.quote(binary)
        )
    )
    version_text = _extract_java_version(output)
    if not version_text:
        output = _exec_output(
            '{} -version 2>&1'.format(shlex.quote(binary))
        )
        version_text = _extract_java_version(output)
    version = _version_to_tuple(version_text)
    if not version:
        return None

    lower = output.lower()
    if 'graalvm' in lower and (
        'enterprise' in lower or 'graalvm ee' in lower
    ):
        product = 'GraalVM EE'
    elif 'graalvm' in lower:
        product = 'GraalVM'
    elif 'openjdk' in lower:
        product = 'OpenJDK'
    elif 'java(tm)' in lower or 'oracle' in lower:
        product = 'Oracle Java'
    else:
        product = 'Java'
    return {
        'binary': binary,
        'version': version,
        'version_text': version_text,
        'product': product,
        'output': output,
    }


def _get_java_entries():
    entries = {}
    unreadable = []
    for binary in _get_java_binaries():
        info = _get_java_info(binary)
        if not info:
            unreadable.append(binary)
            continue
        key = (
            info['version'],
            'graalvm_ee'
            if info['product'] == 'GraalVM EE' else 'jdk',
        )
        entry = entries.get(key)
        if entry is None:
            entries[key] = info
            info['binaries'] = [binary]
        else:
            if binary not in entry['binaries']:
                entry['binaries'].append(binary)
    return list(entries.values()), unreadable


def _is_java8_perf_affected(version, output):
    if version[0] != 8:
        return False
    if 'perf' not in (output or '').lower():
        return False
    update = version[2]
    if update < 511:
        return True
    if update > 511:
        return False
    build_match = re.search(r'1\.8\.0_511-b(\d+)', output or '')
    if not build_match:
        return True
    return int(build_match.group(1)) <= 33


def _is_affected(entry):
    version = entry.get('version')
    if not version:
        return False
    product = entry.get('product')
    output = entry.get('output') or ''
    if product == 'GraalVM EE':
        return version <= GRAALVM_EE_MAX_VERSION
    if version[0] == 8:
        return _is_java8_perf_affected(version, output)
    affected_range = OPENJDK_AFFECTED_RANGES.get(version[0])
    if not affected_range:
        return False
    lower, upper = affected_range
    return lower <= version <= upper


def _get_cpu_info():
    arch = platform.machine().lower()
    if arch == 'amd64':
        arch = 'x86_64'
    text = ''
    try:
        text = public.ReadFile('/proc/cpuinfo') or ''
    except Exception:
        text = ''
    if not text:
        text = _exec_output('lscpu 2>/dev/null')

    flags = set()
    for line in text.splitlines():
        if line.lower().startswith('flags'):
            flags.update(line.split(':', 1)[-1].split())
    return arch, flags


def _get_running_java_processes():
    output = _exec_output(
        "ps -eo pid,args 2>/dev/null | grep -E '[j]ava|[j]avaw'"
    )
    return [
        line.strip() for line in output.splitlines()
        if line.strip()
    ]


def _process_has_mitigation(command):
    if '-XX:-UseBASE64Intrinsics' in (command or ''):
        return True
    match = re.search(r'-XX:UseAVX=(\d+)', command or '')
    return bool(match and int(match.group(1)) <= 2)


def _build_check_result(entries=None, unreadable=None):
    entries = entries or []
    unreadable = unreadable or []
    if not entries:
        if unreadable:
            return True, 'Java binary found, but version could not be identified'
        return True, 'Java not detected'

    arch, flags = _get_cpu_info()
    if arch not in ('x86_64', 'amd64'):
        return True, (
            'Java detected, but architecture {} does not meet the x86-64 '
            'trigger condition for CVE-2026-114938'
        ).format(arch)

    missing_flags = [
        flag for flag in REQUIRED_CPU_FLAGS if flag not in flags
    ]
    affected = [entry for entry in entries if _is_affected(entry)]
    if not affected:
        message = (
            'Java detected; no JDK in the CVE-2026-114938 affected range: {}'
        ).format('; '.join(
            '{} {} ({})'.format(
                entry.get('product') or 'Java',
                entry.get('version_text') or 'unknown',
                ', '.join(entry.get('binaries') or []),
            )
            for entry in entries[:8]
        ))
        if missing_flags:
            message += '; CPU is missing: {}'.format(
                ', '.join(missing_flags)
            )
        return True, message

    if missing_flags:
        details = [
            '{} {} ({})'.format(
                entry.get('product') or 'Java',
                entry.get('version_text') or 'unknown',
                ', '.join(entry.get('binaries') or []),
            )
            for entry in affected[:8]
        ]
        return True, (
            '{} JDKs are in the affected range, but this x86-64 CPU lacks {}; '
            'the full hardware trigger for CVE-2026-114938 is not met, so no risk '
            'is reported: {}. Upgrading is still recommended.'
        ).format(
            len(affected),
            ', '.join(missing_flags),
            '; '.join(details),
        )

    processes = _get_running_java_processes()
    unmitigated = [
        cmd for cmd in processes
        if not _process_has_mitigation(cmd)
    ]
    details = [
        '{} {} ({})'.format(
            entry.get('product') or 'Java',
            entry.get('version_text') or 'unknown',
            ', '.join(entry.get('binaries') or []),
        )
        for entry in affected[:8]
    ]
    message = (
        'Java4Shell high-risk environment found: {}. '
        'This x86-64 CPU meets the {} requirement and the JDK version is affected. '
        'Base64 decode paths can trigger an out-of-bounds heap write and possibly RCE.'
    ).format(
        '; '.join(details),
        ', '.join(REQUIRED_CPU_FLAGS),
    )
    if unmitigated:
        message += '{} running Java processes lack the temporary mitigation.'.format(
            len(unmitigated)
        )
    elif processes:
        message += (
            '{} Java processes include -XX:-UseBASE64Intrinsics or '
            '-XX:UseAVX<=2, but the JDK is still unfixed.'
        ).format(len(processes))
    else:
        message += 'No running Java process found, but installed JDKs still need upgrading.'
    message += (
        ' Upgrade to the 2026-11 security release; temporary mitigation is '
        '-XX:-UseBASE64Intrinsics or -XX:UseAVX=2, remove it after upgrading.'
    )
    if unreadable:
        message += '; {} Java binaries could not be identified'.format(
            len(unreadable)
        )
    return False, message


def check_run():
    """
    检测 Java4Shell CVE-2026-114938。
    @return tuple (status<bool>, msg<string>)
    """
    try:
        entries, unreadable = _get_java_entries()
        return _build_check_result(entries, unreadable)
    except Exception:
        return True, 'Java4Shell check failed; no risk reported'
