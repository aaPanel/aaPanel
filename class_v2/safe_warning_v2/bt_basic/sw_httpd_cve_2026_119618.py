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


_title = 'CVE-2026-119618 Apache mod_http2 heap corruption'
_version = 1.0
_ps = 'Detects CVE-2026-119618 RCE risk in Apache HTTP Server'
_level = 3
_date = '2026-11-13'
_ignore = os.path.exists(
    'data/warning/ignore/sw_httpd_cve_2026_119618.pl'
)
_tips = [
    'Upgrade Apache HTTP Server to 2.4.71 or later',
    'For standalone mod_h2, use mod_http2 from Apache 2.4.71 or later',
    'Back up Apache main, virtual host, and site configs before upgrading',
    'Mitigation: remove h2/h2c from all Protocols directives and keep http/1.1',
    'Run apachectl -t before restarting Apache',
]
_help = ''
_remind = (
    'The issue triggers only when mod_http2 is loaded and Protocols enables h2/h2c. '
    'h2 requires a TLS/ALPN listener; cleartext h2c must be explicit. Risk is reported '
    'for the version range plus module and protocol config; reachability is noted. '
    'HTTP/1.1-only instances are not affected. Fixed in Apache 2.4.71; standalone '
    'mod_h2 2.0.8-2.0.42 is also affected.'
)


VULNERABLE_MIN_VERSION = (2, 4, 55)
VULNERABLE_MAX_VERSION = (2, 4, 70)
FIXED_VERSION = (2, 4, 71)
BT_HTTPD = '/www/server/apache/bin/httpd'
BT_APACHE_ROOT = '/www/server/apache'
BT_MAIN_CONFIG = '/www/server/apache/conf/httpd.conf'
V_HTTPD = '/www/server/v-apache/bin/v-httpd'
V_APACHE_ROOT = '/www/server/v-apache'
V_MAIN_CONFIG = '/www/server/v-apache/conf/httpd.conf'
MAX_CONFIG_FILES = 256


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


def _parse_httpd_version(output):
    match = re.search(
        r'Apache/(\d+(?:\.\d+){1,3})',
        output or '',
        re.I,
    )
    if not match:
        match = re.search(r'\b(\d+\.\d+\.\d+)\b', output or '')
    if not match:
        return None
    return _version_to_tuple(match.group(1))


def _is_affected_version(version):
    return bool(
        version
        and VULNERABLE_MIN_VERSION <= version <= VULNERABLE_MAX_VERSION
    )


def _read_file(path):
    try:
        return public.ReadFile(path) or ''
    except Exception:
        return ''


def _dedupe_paths(paths):
    result = []
    seen = set()
    for path in paths:
        if not path:
            continue
        try:
            path = os.path.abspath(path)
        except Exception:
            continue
        identity = os.path.realpath(path)
        if identity in seen or not os.path.isfile(path):
            continue
        seen.add(identity)
        result.append(path)
    return result


def _get_httpd_infos():
    # 同时兼容标准 Apache 与 aaPanel v-apache，并聚合所有可发现实例。
    candidates = []
    if os.path.isfile(BT_HTTPD):
        candidates.append(BT_HTTPD)
    if os.path.isfile(V_HTTPD):
        candidates.append(V_HTTPD)

    for command in ('httpd', 'apache2'):
        path = public.ExecShell('command -v {} 2>/dev/null'.format(
            shlex.quote(command)
        ))[0].strip()
        if path:
            candidates.append(path)

    candidates.extend([
        '/usr/sbin/httpd',
        '/usr/sbin/apache2',
        '/usr/local/apache2/bin/httpd',
    ])

    infos = []
    for httpd_bin in _dedupe_paths(candidates):
        output = public.ExecShell(
            '{} -v 2>&1'.format(shlex.quote(httpd_bin))
        )[0]
        version = _parse_httpd_version(output)
        if version:
            infos.append({
                'binary': httpd_bin,
                'version': version,
                'version_text': _format_version(version),
            })
    if infos:
        return infos

    for root, binary in (
        (BT_APACHE_ROOT, BT_HTTPD),
        (V_APACHE_ROOT, V_HTTPD),
    ):
        version = _parse_httpd_version(
            _read_file(os.path.join(root, 'version.pl'))
        )
        if version:
            return [{
                'binary': binary if os.path.isfile(binary) else '',
                'version': version,
                'version_text': _format_version(version),
            }]
    return []


def _parse_compile_setting(version_output, name):
    match = re.search(
        r'-D\s+{}\s*=\s*"([^"]+)"'.format(re.escape(name)),
        version_output or '',
    )
    return match.group(1) if match else ''


def _get_httpd_layout(httpd_bin):
    version_output = ''
    if httpd_bin:
        version_output = public.ExecShell(
            '{} -V 2>&1'.format(shlex.quote(httpd_bin))
        )[0]

    binary_root = os.path.dirname(
        os.path.dirname(os.path.abspath(httpd_bin))
    ) if httpd_bin else ''
    server_root = _parse_compile_setting(version_output, 'HTTPD_ROOT')
    config_file = _parse_compile_setting(
        version_output, 'SERVER_CONFIG_FILE'
    )

    if not server_root:
        server_root = binary_root
    if not config_file:
        config_file = os.path.join('conf', 'httpd.conf')
    if not os.path.isabs(config_file):
        config_file = os.path.join(server_root, config_file)

    candidates = []
    for root, config_path in (
        (binary_root, os.path.join(binary_root, 'conf', 'httpd.conf')),
        (server_root, config_file),
        (BT_APACHE_ROOT, BT_MAIN_CONFIG),
        (V_APACHE_ROOT, V_MAIN_CONFIG),
        ('/etc/httpd', '/etc/httpd/conf/httpd.conf'),
        ('/etc/apache2', '/etc/apache2/apache2.conf'),
    ):
        if root and config_path and os.path.isfile(config_path):
            candidates.append((root, config_path))

    if candidates:
        return candidates[0]
    return server_root or binary_root, config_file


def _is_comment_line(line):
    return line.lstrip().startswith('#')


def _expand_include_path(raw_path, server_root):
    raw_path = raw_path.strip()
    if len(raw_path) >= 2 and raw_path[0] == raw_path[-1]:
        if raw_path[0] in ('"', "'"):
            raw_path = raw_path[1:-1]

    raw_path = raw_path.replace('${SERVER_ROOT}', server_root)
    raw_path = raw_path.replace('${HTTPD_ROOT}', server_root)
    if not os.path.isabs(raw_path):
        raw_path = os.path.join(server_root, raw_path)
    return raw_path


def _collect_config_files(main_config, server_root):
    # 只沿实际 Include/IncludeOptional 链读取配置，避免扫描禁用配置。
    pending = [main_config]
    seen = set()
    result = []

    while pending and len(result) < MAX_CONFIG_FILES:
        config_path = os.path.abspath(pending.pop(0))
        if config_path in seen or not os.path.isfile(config_path):
            continue
        seen.add(config_path)

        config_text = _read_file(config_path)
        if not config_text:
            continue
        result.append((config_path, config_text))

        for line in config_text.splitlines():
            if _is_comment_line(line):
                continue
            match = re.match(
                r'^\s*(IncludeOptional|Include)\s+(.+?)\s*$',
                line,
                re.I,
            )
            if not match:
                continue

            include_path = _expand_include_path(
                match.group(2), server_root
            )
            matches = glob.glob(include_path)
            if not matches and os.path.isfile(include_path):
                matches = [include_path]
            for path in sorted(matches):
                if os.path.isfile(path):
                    pending.append(path)
    return result


def _http2_module_loaded(httpd_bin, config_files, server_root=''):
    if httpd_bin:
        layout_arg = ''
        if server_root:
            layout_arg = ' -d {}'.format(shlex.quote(server_root))
        module_output = public.ExecShell(
            '{}{} -M 2>&1'.format(
                shlex.quote(httpd_bin), layout_arg
            )
        )[0]
        if re.search(
            r'(?mi)^\s*http2_module\s+\((?:shared|static)\)',
            module_output or '',
        ):
            return True

        static_output = public.ExecShell(
            '{}{} -l 2>&1'.format(
                shlex.quote(httpd_bin), layout_arg
            )
        )[0]
        if re.search(
            r'(?mi)^\s*(?:mod_)?http2_module(?:\.c)?\s*$',
            static_output or '',
        ):
            return True

    for _, config_text in config_files:
        for line in config_text.splitlines():
            if _is_comment_line(line):
                continue
            if re.match(
                r'^\s*LoadModule\s+http2_module\s+\S+',
                line,
                re.I,
            ):
                return True
    return False


def _get_http2_protocol_config(config_files):
    for config_path, config_text in config_files:
        for line in config_text.splitlines():
            if _is_comment_line(line):
                continue
            match = re.match(
                r'^\s*Protocols\s+(.+?)\s*$',
                line,
                re.I,
            )
            if not match:
                continue
            protocols = [
                item.strip('"\'').lstrip('+-').lower()
                for item in match.group(1).split()
            ]
            if 'h2' in protocols or 'h2c' in protocols:
                return set(protocols), config_path
    return set(), ''


def _has_tls_listener(config_files):
    for _, config_text in config_files:
        for line in config_text.splitlines():
            if _is_comment_line(line):
                continue
            if re.match(r'^\s*SSLEngine\s+on\b', line, re.I):
                return True
            match = re.match(r'^\s*Listen\s+(.+?)\s*$', line, re.I)
            if match and re.search(
                r'(?i)\b(?:https|ssl)\b',
                match.group(1),
            ):
                return True
    return False


def _inspect_httpd(httpd_info):
    server_root, main_config = _get_httpd_layout(
        httpd_info.get('binary')
    )
    config_files = _collect_config_files(main_config, server_root)
    protocols, protocol_config = _get_http2_protocol_config(
        config_files
    )
    tls_enabled = _has_tls_listener(config_files)
    http2_configured = bool(protocols)
    # h2 需要 TLS/ALPN；明文场景必须显式启用 h2c。
    http2_reachable = (
        'h2c' in protocols or ('h2' in protocols and tls_enabled)
    )
    if 'h2c' in protocols:
        http2_mode = 'h2c'
    elif 'h2' in protocols and tls_enabled:
        http2_mode = 'h2(TLS)'
    elif protocols:
        http2_mode = 'h2(config only)'
    else:
        http2_mode = ''
    result = dict(httpd_info)
    result.update({
        'module_loaded': _http2_module_loaded(
            httpd_info.get('binary'), config_files, server_root
        ),
        'http2_configured': http2_configured,
        'http2_reachable': http2_reachable,
        'http2_mode': http2_mode,
        'tls_enabled': tls_enabled,
        'protocol_config': protocol_config,
    })
    return result


def _build_check_result(instances=None):
    # 多实例聚合，任一实例满足触发条件即返回高风险。
    instances = instances or []
    risky = []
    version_only = []

    for item in instances:
        version = item.get('version')
        if not _is_affected_version(version):
            continue
        if not item.get('module_loaded') or not item.get('http2_configured'):
            version_only.append(item)
            continue
        risky.append(item)

    if risky:
        details = []
        for item in risky[:5]:
            details.append(
                '{} (version {}, {}, {}, {})'.format(
                    item.get('binary') or 'Apache',
                    item.get('version_text') or 'unknown',
                    item.get('protocol_config') or 'HTTP/2 config',
                    item.get('http2_mode') or 'HTTP/2',
                    'reachable'
                    if item.get('http2_reachable')
                    else 'reachability not confirmed',
                )
            )
        if len(risky) > 5:
            details.append('{} more affected instances'.format(len(risky) - 5))
        return False, (
            'CVE-2026-119618 high-risk environment found: {}. '
            'These Apache 2.4.55-2.4.70 instances load mod_http2 and enable h2/h2c. '
            'Unauthenticated concurrent HTTP/2 requests can trigger heap corruption and '
            'possibly RCE. If reachability is not confirmed, check TLS/ALPN and h2c entry points. '
            'Upgrade to Apache {} or later; as a mitigation, remove h2/h2c from Protocols, '
            'keep http/1.1, and restart Apache.'
        ).format(
            '; '.join(details),
            _format_version(FIXED_VERSION),
        )

    if not instances:
        return True, 'Apache HTTP Server not detected'
    if version_only:
        return True, (
            '{} Apache instances are in the CVE-2026-119618 version range, '
            'but do not load mod_http2 with h2/h2c configured; no risk reported'
        ).format(len(version_only))
    return True, '{} Apache instances detected; none are in the CVE-2026-119618 range'.format(
        len(instances)
    )


def check_run():
    """
    检测 Apache HTTP Server CVE-2026-119618。
    @return tuple (status<bool>, msg<string>)
    """
    try:
        instances = [
            _inspect_httpd(info)
            for info in _get_httpd_infos()
        ]
        return _build_check_result(instances)
    except Exception:
        return True, 'Apache CVE-2026-119618 check failed; no risk reported'
