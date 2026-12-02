# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------

import os
import re

import public


_title = 'Linux kernel KSMBD remote code execution vulnerability'
_version = 1.0
_ps = (
    'Detects KSMBD exposed on TCP 445; '
    'ZDI-CAN-33774 and ZDI-CAN-33549, CVSS 9.0'
)
_level = 3
_date = '2026-10-24'
_ignore = os.path.exists('data/warning/ignore/sw_ksmbd_rce.pl')
_tips = [
    'If file sharing is not needed: systemctl stop ksmbd && systemctl disable ksmbd',
    'Unload the module: modprobe -r ksmbd',
    'Restrict TCP 445 to trusted IPs with the firewall or cloud security group',
    'Samba smbd is not directly affected by these KSMBD issues; do not stop it by mistake',
]
_help = ''
_remind = (
    'KSMBD is a kernel-level SMB service, separate from Samba. '
    'These CVSS 9.0 issues include an unauthenticated RCE and one requiring '
    'RDMA or writable shares. Risk is reported only when KSMBD runs and listens '
    'on a non-loopback TCP 445 address. Confirm cloud and host firewall exposure.'
)


def _is_remote_bind(address):
    address = (address or '').strip().lower()
    if address.startswith('127.'):
        return False
    if address.startswith('[::1]') or address.startswith('::1'):
        return False
    if address.startswith('*%lo:'):
        return False
    return True


def _get_port_445_listeners(ss_output):
    listeners = []
    for line in (ss_output or '').splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue

        address = fields[3]
        if not address.endswith(':445'):
            continue

        listeners.append({
            'address': address,
            'remote': _is_remote_bind(address),
            'raw': line,
        })
    return listeners


def _get_loaded_modules(lsmod_output):
    modules = []
    for line in (lsmod_output or '').splitlines():
        fields = line.split()
        if fields and fields[0] not in modules:
            modules.append(fields[0])
    return modules


def _get_ksmbd_config(kernel_release):
    config_path = '/boot/config-{}'.format(kernel_release)
    if not kernel_release or not os.path.exists(config_path):
        return 'unknown'

    body = public.readFile(config_path) or ''
    match = re.search(r'^CONFIG_SMB_SERVER=([ym])$', body, re.M)
    if not match:
        return 'off'
    return match.group(1)


def _listener_has_process(listener, process_name):
    pattern = r'\b{}\b'.format(re.escape(process_name))
    return bool(re.search(pattern, listener.get('raw', '')))


def _normalize_listener_address(address):
    address = (address or '').strip()
    if address.startswith('*%'):
        return address[2:]
    return address


def _is_virtual_listener_address(address):
    host = _normalize_listener_address(address).rsplit(':445', 1)[0]
    host = host.lower()
    return (
        host in ('lo', 'docker0')
        or host.startswith('br-')
        or host.startswith('virbr')
        or host.startswith('veth')
    )


def _format_listener_summary(listeners):
    addresses = [
        _normalize_listener_address(item.get('address'))
        for item in listeners
    ]
    visible = [
        address for address in addresses
        if not _is_virtual_listener_address(address)
    ]
    if not visible:
        visible = addresses

    shown = visible[:3]
    summary = ', '.join(shown)
    if len(visible) > len(shown):
        summary += ' and {} more addresses'.format(len(visible))
    if len(addresses) > len(visible):
        summary += ' ({} virtual interface listeners)'.format(
            len(addresses) - len(visible)
        )
    return summary


def _build_check_result(runtime):
    kernel_release = runtime.get('kernel_release') or 'unknown'
    loaded_modules = runtime.get('loaded_modules') or []
    listeners = runtime.get('listeners') or []
    config_state = runtime.get('config_state', 'unknown')
    ksmbd_active = bool(runtime.get('ksmbd_active'))
    smbd_active = bool(runtime.get('smbd_active'))

    remote_listeners = [
        item for item in listeners if item.get('remote')
    ]
    remote_ksmbd = [
        item for item in remote_listeners
        if _listener_has_process(item, 'ksmbd')
        or _listener_has_process(item, 'ksmbd.mountd')
    ]
    remote_samba = [
        item for item in remote_listeners
        if _listener_has_process(item, 'smbd')
    ]

    # Samba 与 KSMBD 共用 445。只有普通 Samba 监听时不能误报。
    if (smbd_active or remote_samba) and not remote_ksmbd:
        return True, (
            'TCP 445 is served by Samba smbd and is outside this KSMBD issue'
        )

    has_ksmbd_runtime = (
        'ksmbd' in loaded_modules
        or ksmbd_active
        or bool(remote_ksmbd)
    )

    # CONFIG_SMB_SERVER=y 时模块内建在内核中，lsmod 不会显示。
    # 在没有普通 Samba 证据且存在非回环 445 监听时，按 KSMBD 暴露处理。
    if not has_ksmbd_runtime and config_state == 'y' and remote_listeners:
        has_ksmbd_runtime = True

    if not has_ksmbd_runtime:
        return True, 'KSMBD service, module, or TCP 445 listener not detected'

    if not remote_listeners:
        if listeners:
            return True, 'KSMBD detected, but TCP 445 listens only on loopback'
        return True, 'KSMBD detected, but TCP 445 is not listening'

    addresses = _format_listener_summary(remote_listeners)
    return False, (
        'KSMBD is listening on TCP 445 externally, posing a high-risk RCE exposure. '
        'Kernel: {}; listeners: {}. Stop KSMBD or restrict TCP 445 with host and cloud firewalls.'
    ).format(kernel_release, addresses)


def _collect_runtime():
    kernel_release = public.ExecShell(
        'uname -r 2>/dev/null'
    )[0].strip()
    lsmod_output = public.ExecShell('lsmod 2>/dev/null')[0]
    ksmbd_status = public.ExecShell(
        'systemctl is-active ksmbd 2>/dev/null'
    )[0].strip()
    smbd_status = public.ExecShell(
        'systemctl is-active smbd 2>/dev/null'
    )[0].strip()
    ss_output = public.ExecShell('ss -lntp 2>/dev/null')[0]

    return {
        'kernel_release': kernel_release,
        'loaded_modules': _get_loaded_modules(lsmod_output),
        'listeners': _get_port_445_listeners(ss_output),
        'config_state': _get_ksmbd_config(kernel_release),
        'ksmbd_active': ksmbd_status == 'active',
        'smbd_active': smbd_status == 'active',
    }


def check_run():
    '''
    检测 KSMBD 是否对外提供 SMB 服务。
    @return tuple (status<bool>, msg<string>)
    '''
    try:
        return _build_check_result(_collect_runtime())
    except Exception:
        return True, 'KSMBD check failed; no risk reported'
