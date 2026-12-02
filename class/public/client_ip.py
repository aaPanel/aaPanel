# coding: utf-8
import os
import re
import ipaddress

from flask import current_app, has_request_context, request, session

import public


INVALID_PROXY_IP = object()
PANEL_TRUSTED_PROXIES = ['127.0.0.1', '::1']


def get_cdn_config_path():
    return os.path.join(public.get_panel_path(), 'config', 'cdn.conf')


def _set_default_config(app, mtime=0):
    app.config['CDN_PROXY'] = False
    app.config['TRUSTED_PROXIES'] = []
    app.config['CLOUDFLARE_PROXIES'] = []
    app.config['CDN_CONFIG_MTIME'] = mtime


def _split_config_list(value):
    if isinstance(value, str):
        value = re.split(r'[\s,]+', value)
    return [i.strip() for i in value if i and i.strip()]


def _parse_cdn_config(content):
    config = {
        'CDN_PROXY': False,
        'TRUSTED_PROXIES': [],
        'CLOUDFLARE_PROXIES': [],
    }
    for line in content.splitlines():
        line = line.strip()
        if not line or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip()
        if key == 'CDN_PROXY':
            config['CDN_PROXY'] = value == 'True'
        elif key == 'TRUSTED_PROXIES':
            config['TRUSTED_PROXIES'] = _split_config_list(value)
        elif key == 'CLOUDFLARE_PROXIES':
            config['CLOUDFLARE_PROXIES'] = _split_config_list(value)
    if content.strip() == 'CDN_PROXY=True':
        config['CDN_PROXY'] = True
    return config


def read_cdn_config():
    config_path = get_cdn_config_path()
    try:
        with open(config_path, 'r') as f:
            return _parse_cdn_config(f.read().strip())
    except:
        return {
            'CDN_PROXY': False,
            'TRUSTED_PROXIES': [],
            'CLOUDFLARE_PROXIES': [],
        }


def _check_cdn_config_write_auth():
    if not has_request_context():
        return
    if session.get('uid') != 1:
        raise Exception('Permission denied!')


def write_cdn_config(cdn_proxy=None, trusted_proxies=None, cloudflare_proxies=None, app=None, check_auth=True):
    if check_auth:
        _check_cdn_config_write_auth()
    config_path = get_cdn_config_path()
    config_dir = os.path.dirname(config_path)
    if not os.path.exists(config_dir):
        os.makedirs(config_dir)

    config = read_cdn_config()
    if cdn_proxy is not None:
        config['CDN_PROXY'] = bool(cdn_proxy)
    if trusted_proxies is not None:
        config['TRUSTED_PROXIES'] = _split_config_list(trusted_proxies)
    if cloudflare_proxies is not None:
        config['CLOUDFLARE_PROXIES'] = _split_config_list(cloudflare_proxies)

    with open(config_path, 'w') as f:
        f.write('CDN_PROXY={}\n'.format('True' if config['CDN_PROXY'] else 'False'))
        f.write('TRUSTED_PROXIES={}\n'.format(','.join(config['TRUSTED_PROXIES'])))
        f.write('CLOUDFLARE_PROXIES={}\n'.format(','.join(config['CLOUDFLARE_PROXIES'])))

    if app is not None:
        init_cdn_config(app)
    return config


def init_cdn_config(app):
    config_path = get_cdn_config_path()
    config_dir = os.path.dirname(config_path)
    if not os.path.exists(config_dir):
        _set_default_config(app)
        return
    if not os.path.exists(config_path):
        write_cdn_config(cdn_proxy=False, check_auth=False)
        _set_default_config(app, os.path.getmtime(config_path))
        return
    try:
        with open(config_path, 'r') as f:
            content = f.read().strip()
        mtime = os.path.getmtime(config_path)
    except:
        _set_default_config(app)
        return
    try:
        config = _parse_cdn_config(content)
        app.config['CDN_PROXY'] = config['CDN_PROXY']
        app.config['TRUSTED_PROXIES'] = config['TRUSTED_PROXIES']
        app.config['CLOUDFLARE_PROXIES'] = config['CLOUDFLARE_PROXIES']
        app.config['CDN_CONFIG_MTIME'] = mtime
    except:
        _set_default_config(app, mtime)


def reload_cdn_config():
    try:
        mtime = os.path.getmtime(get_cdn_config_path())
    except:
        mtime = 0
    if current_app.config.get('CDN_CONFIG_MTIME', None) != mtime:
        init_cdn_config(current_app)


def get_raw_remote_addr():
    remote_addr = request.environ.get('REMOTE_ADDR', '') or request.remote_addr or ''
    return remote_addr.strip()


def _ip_address(ip):
    try:
        ip_obj = ipaddress.ip_address(str(ip or '').strip())
        if getattr(ip_obj, 'ipv4_mapped', None):
            return ip_obj.ipv4_mapped
        return ip_obj
    except:
        return None


def _ip_network(ip):
    try:
        network = ipaddress.ip_network(str(ip or '').strip(), strict=False)
        if network.version == 6 and getattr(network.network_address, 'ipv4_mapped', None) \
                and getattr(network.broadcast_address, 'ipv4_mapped', None):
            prefixlen = max(0, network.prefixlen - 96)
            return ipaddress.ip_network(
                '{}/{}'.format(network.network_address.ipv4_mapped, prefixlen),
                strict=False
            )
        return network
    except:
        return None


def _load_proxies(config_key):
    return _split_config_list(current_app.config.get(config_key, []))


def _ip_in_proxies(ip_obj, proxies):
    if ip_obj is None:
        return False
    for proxy in proxies:
        try:
            if '/' in proxy:
                network = _ip_network(proxy)
                if network and ip_obj in network:
                    return True
            elif ip_obj == _ip_address(proxy):
                return True
        except:
            continue
    return False


def is_trusted_proxy(remote_addr=None):
    remote_ip = _ip_address(remote_addr or get_raw_remote_addr())
    return _ip_in_proxies(remote_ip, _load_proxies('TRUSTED_PROXIES'))


def is_cloudflare_proxy(remote_addr=None):
    remote_ip = _ip_address(remote_addr or get_raw_remote_addr())
    return _ip_in_proxies(remote_ip, _load_proxies('CLOUDFLARE_PROXIES'))


def is_panel_trusted_proxy(remote_addr=None):
    remote_ip = _ip_address(remote_addr or get_raw_remote_addr())
    return _ip_in_proxies(remote_ip, PANEL_TRUSTED_PROXIES)


def _normalize_header_ip(ip):
    ip_obj = _ip_address(ip)
    if ip_obj is None or not public.check_ip(str(ip_obj)):
        return INVALID_PROXY_IP
    return str(ip_obj)


def _trusted_chain_proxies():
    return _load_proxies('TRUSTED_PROXIES') + _load_proxies('CLOUDFLARE_PROXIES')


def _get_x_forwarded_for_client_ip():
    header = request.headers.get('X-Forwarded-For', '')
    ip_list = [i.strip() for i in header.split(',') if i.strip()]
    if not ip_list:
        return ''
    for ip in ip_list:
        if _ip_address(ip) is None:
            return INVALID_PROXY_IP
    trusted_proxies = _trusted_chain_proxies()
    for ip in reversed(ip_list):
        ip_obj = _ip_address(ip)
        if not _ip_in_proxies(ip_obj, trusted_proxies):
            return str(ip_obj)
    return ''


def _get_external_proxy_client_ip(remote_addr):
    if 'CF-Connecting-IP' in request.headers and is_cloudflare_proxy(remote_addr):
        return _normalize_header_ip(request.headers.get('CF-Connecting-IP', ''))
    if not is_trusted_proxy(remote_addr):
        return ''
    if 'X-Forwarded-For' in request.headers:
        return _get_x_forwarded_for_client_ip()
    if 'X-Real-Ip' in request.headers:
        return _normalize_header_ip(request.headers.get('X-Real-Ip', ''))
    return ''


def get_proxy_client_ip():
    reload_cdn_config()
    remote_addr = get_raw_remote_addr()
    if is_panel_trusted_proxy(remote_addr) and 'X-Real-Ip' in request.headers:
        panel_client_ip = _normalize_header_ip(request.headers.get('X-Real-Ip', ''))
        if panel_client_ip is INVALID_PROXY_IP:
            return INVALID_PROXY_IP
        if current_app.config.get('CDN_PROXY', False):
            proxy_client_ip = _get_external_proxy_client_ip(panel_client_ip)
            if proxy_client_ip:
                return proxy_client_ip
        return panel_client_ip
    if not current_app.config.get('CDN_PROXY', False):
        return ''
    return _get_external_proxy_client_ip(remote_addr)


def apply_client_ip(client_ip):
    request.remote_addr = client_ip
    request.environ['REMOTE_ADDR'] = client_ip
    request.environ.setdefault('REMOTE_PORT', public.get_remote_port())
