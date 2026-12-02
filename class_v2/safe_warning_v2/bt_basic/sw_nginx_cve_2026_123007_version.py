# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------

import os

import public

try:
    import sw_nginx_cve_2026_123007 as base
except Exception:
    base = None


_title = 'NGINX2Root affected nginx version reminder'
_version = 1.0
_ps = (
    'nginx is in the NGINX2Root range, but no active high-risk trigger surface was found'
)
_level = 2
_date = '2026-11-20'
_ignore = os.path.exists(
    'data/warning/ignore/sw_nginx_cve_2026_123007_version.pl'
)
_tips = [
    'Nginx 1.31: upgrade to 1.31.9 or later',
    'Nginx 1.30: upgrade to 1.30.7 or later',
    'Run nginx -t and restart; reload does not replace the running binary',
    'If only HTTP/1.1 is served, upgrade soon to avoid high-risk exposure after enabling HTTP/2 or HTTP/3',
]
_help = ''
_remind = (
    'This reminder covers versions in the affected range with no active trigger surface. '
    'HTTP/2, HTTP/3/QUIC, resolver+mirror, or mail proxy findings are reported separately as high risk.'
)


def _format_instance_detail(info):
    return '{} (version {})'.format(
        info.get('binary') or 'nginx',
        info.get('version_text') or 'unknown',
    )


def _build_check_result(instances=None):
    instances = instances or []
    affected = []
    exposed = []
    unknown_version = []

    for info in instances:
        version = info.get('version')
        if not version:
            unknown_version.append(info)
            continue
        if not base._is_affected_version(version):
            continue
        affected.append(info)
        if base._enabled_cves(info):
            exposed.append(info)

    covered = {id(info) for info in exposed}
    remaining = [
        info for info in affected
        if id(info) not in covered
    ]

    if affected and not remaining:
        return True, (
            'nginx is in an affected version and has an active trigger surface; '
            'reported by the high-risk NGINX2Root item'
        )

    if remaining:
        details = [
            _format_instance_detail(info)
            for info in remaining[:5]
        ]
        if len(remaining) > 5:
            details.append('{} more instances'.format(len(remaining) - 5))
        exposure_note = ''
        if exposed:
            exposure_note = (
                '{} instances have an active trigger surface and are reported by '
                'the high-risk item; the following instances do not.'
            ).format(len(exposed))
        return False, (
            '{} nginx instances are in the NGINX2Root range: {}. '
            '{}'
            'No active HTTP/2, HTTP/3/QUIC, resolver+mirror, or mail proxy trigger '
            'surface was found, so this is not raised as high risk; the version is '
            'still affected by CVE-2026-123007 and others. Upgrade to 1.31.9+ '
            '(mainline) or 1.30.7+ (stable) and restart; reload does not replace '
            'the running binary.'
        ).format(
            len(remaining),
            '; '.join(details),
            exposure_note,
        )

    if not instances:
        return True, 'nginx not detected'
    if unknown_version and len(unknown_version) == len(instances):
        return True, 'nginx found, but version could not be identified'
    return True, '{} nginx instances detected; none are in the NGINX2Root range'.format(
        len(instances)
    )


def check_run():
    """
    提醒 NGINX2Root 受影响 nginx 版本。
    @return tuple (status<bool>, msg<string>)
    """
    if base is None:
        return True, 'NGINX2Root version reminder failed to load'
    try:
        instances = [
            base._get_nginx_info(binary)
            for binary in base._get_nginx_binaries()
        ]
        return _build_check_result(instances)
    except Exception:
        return True, 'NGINX2Root version reminder failed; no risk reported'
