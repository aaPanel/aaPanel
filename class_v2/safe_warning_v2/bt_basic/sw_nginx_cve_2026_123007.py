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


_title = 'NGINX2Root nginx vulnerability combination (CVE-2026-123007, etc.)'
_version = 1.0
_ps = (
    'Detects nginx versions and active HTTP/2, HTTP/3, resolver+mirror, and mail proxy trigger surfaces'
)
_level = 3
_date = '2026-11-20'
_ignore = os.path.exists(
    'data/warning/ignore/sw_nginx_cve_2026_123007.pl'
)
_tips = [
    'Nginx 1.31: upgrade to 1.31.9 or later',
    'Nginx 1.30: upgrade to 1.30.7 or later',
    'Run nginx -t and restart; reload does not replace the running binary',
    'If upgrade is delayed, disable HTTP/2 and HTTP/3/QUIC, remove resolver+mirror, and restrict mail proxy to the private network',
    'Rebuild or redeploy container images; upgrading the host nginx does not fix containers',
    'Security Center supports one-click hardening; repair records can roll back Nginx configs',
]
_help = ''
_remind = (
    'This nginx set has five independent paths: CVE-2026-123007 (HTTP/2 flow-control window), '
    'CVE-2026-123633 (HTTP/2 connection reuse), CVE-2026-123634 (resolver subrequest), '
    'CVE-2026-121810 (HTTP/3 + worker_connections), and CVE-2026-113425 (mail proxy). '
    'Disabling HTTP/2 covers only two. Risk is reported only when the version is affected '
    'and the active config has a trigger surface. Attackers can first gain nginx worker '
    'access and may escalate to root if CVE-2026-64564 is unpatched.'
)


VULNERABLE_MIN_VERSION = (1, 9, 5)
FIXED_STABLE_VERSION = (1, 30, 7)
FIXED_MAINLINE_VERSION = (1, 31, 9)
NGINX_BIN = '/www/server/nginx/sbin/nginx'
MAX_INSTANCES = 8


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


def _parse_nginx_version(output):
    match = re.search(
        r'(?:nginx|openresty)/(\d+(?:\.\d+){1,3})',
        output or '',
        re.I,
    )
    if not match:
        return None
    return _version_to_tuple(match.group(1))


def _is_affected_version(version):
    if not version or version < VULNERABLE_MIN_VERSION:
        return False
    if version < FIXED_STABLE_VERSION:
        return True
    return (1, 31, 0) <= version < FIXED_MAINLINE_VERSION


def _exec_output(command):
    try:
        out, err = public.ExecShell(command)
        return '{}\n{}'.format(out or '', err or '')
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
        if len(result) >= MAX_INSTANCES:
            break
    return result


def _get_nginx_binaries():
    candidates = [
        NGINX_BIN,
        '/usr/sbin/nginx',
        '/usr/local/nginx/sbin/nginx',
        '/usr/local/openresty/nginx/sbin/nginx',
    ]
    for command in ('nginx', 'openresty'):
        output = public.ExecShell(
            'command -v {} 2>/dev/null'.format(shlex.quote(command))
        )[0].strip()
        if output:
            candidates.append(output.splitlines()[0].strip())
    return _dedupe_paths(candidates)


def _strip_nginx_comments(config):
    # 只移除引号外的注释，避免把 rewrite 等指令中的 # 当成注释。
    lines = []
    for line in (config or '').splitlines():
        cleaned = []
        quote = ''
        escaped = False
        for char in line:
            if escaped:
                cleaned.append(char)
                escaped = False
                continue
            if char == '\\' and quote:
                cleaned.append(char)
                escaped = True
                continue
            if char in ('"', "'"):
                if quote == char:
                    quote = ''
                elif not quote:
                    quote = char
                cleaned.append(char)
                continue
            if char == '#' and not quote:
                break
            cleaned.append(char)
        lines.append(''.join(cleaned))
    return '\n'.join(lines)


def _has_directive(config, name, value=None):
    pattern = r'(?mi)(?:^|[;{{}}])\s*{}\b[^;]*;'.format(
        re.escape(name)
    )
    if value is None:
        return bool(re.search(pattern, config))
    return bool(re.search(
        r'(?mi)(?:^|[;{{}}])\s*{}\b[^;]*\b{}\b[^;]*;'.format(
            re.escape(name),
            re.escape(value),
        ),
        config,
    ))


def _analyze_config(config_text, build_output):
    clean_config = _strip_nginx_comments(config_text)
    config_paths = re.findall(
        r'(?mi)^#\s*configuration file\s+(.+?):\s*$',
        config_text or '',
    )
    load_modules = re.findall(
        r'(?mi)^\s*load_module\s+(\S+)\s*;',
        clean_config,
    )
    worker_match = re.search(
        r'(?mi)(?:^|[;{}])\s*worker_connections\s+(\d+)\s*;',
        clean_config,
    )

    http2_enabled = bool(
        _has_directive(clean_config, 'listen', 'http2')
        or re.search(
            r'(?mi)(?:^|[;{}])\s*http2\s+on\s*;',
            clean_config,
        )
    )
    http3_enabled = bool(
        _has_directive(clean_config, 'listen', 'quic')
        or _has_directive(clean_config, 'listen', 'http3')
        or re.search(
            r'(?mi)(?:^|[;{}])\s*http3\s+on\s*;',
            clean_config,
        )
    )
    resolver_enabled = _has_directive(clean_config, 'resolver')
    mirror_enabled = _has_directive(clean_config, 'mirror')
    mail_proxy_enabled = bool(re.search(
        r'(?mi)^\s*mail\s*\{',
        clean_config,
    ))

    build_text = '{} {}'.format(build_output or '', ' '.join(load_modules))
    return {
        'config_paths': config_paths,
        'worker_connections': int(worker_match.group(1))
        if worker_match else None,
        'http2_enabled': http2_enabled,
        'http3_enabled': http3_enabled,
        'resolver_enabled': resolver_enabled,
        'mirror_enabled': mirror_enabled,
        'resolver_mirror_enabled': resolver_enabled and mirror_enabled,
        'mail_proxy_enabled': mail_proxy_enabled,
        'http_v2_module': (
            '--with-http_v2_module' in build_text
            or 'ngx_http_v2_module' in build_text
        ),
        'http_v3_module': (
            '--with-http_v3_module' in build_text
            or 'ngx_http_v3_module' in build_text
        ),
        'mail_module': (
            '--with-mail' in build_text
            or 'ngx_mail_module' in build_text
        ),
    }


def _get_nginx_info(binary):
    version_output = _exec_output(
        '{} -v 2>&1'.format(shlex.quote(binary))
    )
    version = _parse_nginx_version(version_output)
    build_output = _exec_output(
        '{} -V 2>&1'.format(shlex.quote(binary))
    )
    config_output = _exec_output(
        '{} -T 2>&1'.format(shlex.quote(binary))
    )
    info = {
        'binary': binary,
        'version': version,
        'version_text': _format_version(version) if version else '',
    }
    info.update(_analyze_config(config_output, build_output))
    return info


def _enabled_cves(info):
    result = []
    if info.get('http2_enabled'):
        result.extend(['CVE-2026-123007', 'CVE-2026-123633'])
    if info.get('resolver_mirror_enabled'):
        result.append('CVE-2026-123634')
    if info.get('http3_enabled'):
        result.append('CVE-2026-121810')
    if info.get('mail_proxy_enabled'):
        result.append('CVE-2026-113425')
    return result


def _format_instance_detail(info):
    parts = ['version {}'.format(info.get('version_text') or 'unknown')]
    if info.get('http2_enabled'):
        parts.append('HTTP/2 enabled')
    if info.get('http3_enabled'):
        parts.append('HTTP/3/QUIC enabled')
    if info.get('resolver_mirror_enabled'):
        parts.append('resolver+mirror')
    if info.get('mail_proxy_enabled'):
        parts.append('mail proxy configured')
    worker_connections = info.get('worker_connections')
    if worker_connections:
        parts.append('worker_connections={}'.format(worker_connections))
    return '{} ({})'.format(
        info.get('binary') or 'nginx',
        ', '.join(parts),
    )


def _build_check_result(instances=None):
    instances = instances or []
    risky = []
    version_only = []
    unknown_version = []

    for info in instances:
        version = info.get('version')
        if not version:
            unknown_version.append(info)
            continue
        if not _is_affected_version(version):
            continue
        if _enabled_cves(info):
            risky.append(info)
        else:
            version_only.append(info)

    if risky:
        details = [_format_instance_detail(info) for info in risky[:5]]
        if len(risky) > 5:
            details.append('{} more affected instances'.format(len(risky) - 5))
        cves = []
        for info in risky:
            for cve in _enabled_cves(info):
                if cve not in cves:
                    cves.append(cve)
        return False, (
            'NGINX2Root high-risk environment found: {}. '
            'These instances are in the nginx 1.9.5-1.31.8 range and the active '
            'config has matching trigger surfaces: {}. '
            'Attackers can first gain nginx worker access and may escalate further '
            'if the kernel is unpatched. Upgrade to 1.31.9+ (mainline) or 1.30.7+ '
            '(stable) and restart; reload does not replace the running binary. '
            'If upgrade is not possible, disable HTTP/2, HTTP/3/QUIC, '
            'resolver+mirror, or mail proxy exposure as applicable.'
        ).format('; '.join(details), ', '.join(cves))

    if not instances:
        return True, 'nginx not detected'

    if version_only:
        details = [_format_instance_detail(info) for info in version_only[:5]]
        if len(version_only) > 5:
            details.append('{} more instances'.format(len(version_only) - 5))
        return True, (
            '{} nginx instances are in the NGINX2Root range, but no active HTTP/2, '
            'HTTP/3/QUIC, resolver+mirror, or mail proxy trigger surface was found; '
            'no risk reported: {}. Upgrading to 1.31.9+ or 1.30.7+ is still recommended.'
        ).format(len(version_only), '; '.join(details))

    if unknown_version and len(unknown_version) == len(instances):
        return True, 'nginx found, but version could not be identified; no risk reported'

    message = '{} nginx instances detected; none are in the NGINX2Root range'.format(
        len(instances)
    )
    if unknown_version:
        message += '; {} instances have an unknown version'.format(
            len(unknown_version)
        )
    return True, message


def check_run():
    """
    检测 NGINX2Root nginx 漏洞组合。
    @return tuple (status<bool>, msg<string>)
    """
    try:
        instances = [
            _get_nginx_info(binary)
            for binary in _get_nginx_binaries()
        ]
        return _build_check_result(instances)
    except Exception:
        return True, 'nginx NGINX2Root check failed; no risk reported'
