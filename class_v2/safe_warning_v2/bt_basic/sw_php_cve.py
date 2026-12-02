#!/usr/bin/python
# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com)  All rights reserved.
# -------------------------------------------------------------------
# PHP CVE-2026-109618 / CVE-2026-109619 安全更新检测
# -------------------------------------------------------------------


import os
import re
import subprocess
import sys

os.chdir('/www/server/panel')
sys.path.append('class/')
import public


_title = 'PHP critical remote code execution vulnerability'
_version = 1.0
_ps = 'Detect CVE-2026-109618|CVE-2026-109619'
_level = 3
_date = '2026-10-22'
_ignore = os.path.exists(
    'data/warning/ignore/sw_php_cve_2026_109618_109619.pl'
)
_tips = [
    'PHP 8.5.12, 8.4.27, 8.3.36, 8.2.35 are the current official latest security versions for their respective branches. Please upgrade to the official latest version first.',
    'For PHP 7.4, 8.1, 8.0, 7.0, 7.3, please upgrade directly in the aaPanel App store to the patched version of the corresponding branch; 7.4.34, 8.1.35, 8.0.31 are patched versions packaged by aaPanel.',
    'After the upgrade, please restart the corresponding PHP service and check whether website, upload, database connection and other business functions are working normally.',
    'For versions below 7.4, please enable WAF+, Anti-intrusion, System hardening, and PHP code security to intercept attacks.'
]
# _help = 'https://docs.bt.cn/notices/php-nodejs-security-update-2026-10-21/'
_help = 'https://www.aapanel.com/forum/d/26249-critical-php-security-update'
_remind = (
    'CVE-2026-109618 and CVE-2026-109619 are both critical remote code execution vulnerabilities, '
    'please upgrade to a secure version and restart the PHP service as soon as possible.'
)
_type = 'web'




PHP_ROOT = '/www/server/php'
PHP_FIX_VERSIONS = {
    (7, 0): (7, 0, 33),
    (7, 3): (7, 3, 33),
    (7, 4): (7, 4, 34),
    (8, 0): (8, 0, 31),
    (8, 1): (8, 1, 35),
    (8, 2): (8, 2, 35),
    (8, 3): (8, 3, 36),
    (8, 4): (8, 4, 27),
    (8, 5): (8, 5, 12)
}
_PHP_VERSION_RE = re.compile(
    r'PHP_VERSION\s*=\s*(\d+)\.(\d+)\.(\d+)',
    re.IGNORECASE
)
_PHP_UPLOAD_PROGRESS_RE = re.compile(
    r'(?mi)^(?P<indent>[ \t]*)session\.upload_progress\.enabled'
    r'[ \t]*=[ \t]*(?P<value>[^\r\n]*)'
)
_PHP_UPLOAD_PROGRESS_SETTING = 'session.upload_progress.enabled = 0'


def _parse_php_version(output):
    """从 php -r 输出中提取受支持的数值版本。"""
    match = _PHP_VERSION_RE.search(output or '')
    if not match:
        return None
    return tuple(int(value) for value in match.groups())


def _version_text(version):
    return '.'.join(str(value) for value in version)


def _apply_upload_progress_mitigation(content):
    """
    将有效配置改为关闭状态。

    注释行不会被修改；没有有效配置时只追加一次。
    返回: (新内容, 是否已有有效配置)
    """
    content = content or ''
    new_content, count = _PHP_UPLOAD_PROGRESS_RE.subn(
        lambda match: '{}{}'.format(
            match.group('indent'),
            _PHP_UPLOAD_PROGRESS_SETTING
        ),
        content
    )
    if count:
        return new_content, True

    newline = '\r\n' if '\r\n' in content else '\n'
    if content and not content.endswith(('\r', '\n')):
        new_content += newline
    new_content += _PHP_UPLOAD_PROGRESS_SETTING + newline
    return new_content, False


def _is_upload_progress_disabled(content):
    """确认至少有一条有效配置，且所有有效配置均为关闭状态。"""
    values = [
        match.group('value').strip().lower()
        for match in _PHP_UPLOAD_PROGRESS_RE.finditer(content or '')
    ]
    if not values:
        return False
    disabled_values = ('0', 'off', 'false', 'no')
    return all(value in disabled_values for value in values)


def _classify_php_version(version):
    """
    按 PHP 小版本分支返回状态和修复版本。

    返回:
        vulnerable: 低于对应安全修复版本
        safe: 已达到对应安全修复版本
        unsupported: 缺少本次修复包且已停止维护
        not_applicable: 不在本次公告分支范围内
    """
    branch = version[:2]
    fixed_version = PHP_FIX_VERSIONS.get(branch)
    if fixed_version:
        if version < fixed_version:
            return 'vulnerable', fixed_version
        return 'safe', fixed_version
    if branch < (7, 4):
        return 'unsupported', None
    return 'not_applicable', None


def _get_php_runtimes(php_root=PHP_ROOT):
    """返回面板已安装 PHP 的目录名和 CLI 二进制路径。"""
    if not os.path.isdir(php_root):
        return []

    runtimes = []
    try:
        dir_names = sorted(os.listdir(php_root))
    except OSError as exc:
        public.print_log('Failed to load PHP directory: {}'.format(exc))
        return []

    for dir_name in dir_names:
        if not re.match(r'^\d{2,3}$', dir_name):
            continue
        version_dir = os.path.join(php_root, dir_name)
        php_bin = os.path.join(version_dir, 'bin', 'php')
        if (
                os.path.isdir(version_dir) and
                os.path.isfile(php_bin) and
                os.access(php_bin, os.X_OK)
        ):
            runtimes.append((dir_name, php_bin))
    return runtimes


def _probe_php_version(php_bin, timeout=3):
    """使用不加载 php.ini 的方式获取实际 PHP 版本。"""
    process = None
    try:
        process = subprocess.Popen(
            [php_bin, '-n', '-r', 'echo "PHP_VERSION=" . PHP_VERSION;'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if process is not None:
            process.kill()
            process.communicate()
        public.print_log('Failed to fetch PHP version (timeout): {}'.format(php_bin))
        return None
    except Exception as exc:
        public.print_log('Failed to fetch PHP version {}: {}'.format(php_bin, exc))
        return None

    stdout_text = (stdout or b'').decode('utf-8', errors='replace')
    stderr_text = (stderr or b'').decode('utf-8', errors='replace')
    version = _parse_php_version(stdout_text)
    if version:
        return version

    public.print_log(
        'Unrecognized PHP version {}: stdout={!r}, stderr={!r}'.format(
            php_bin,
            stdout_text[:200],
            stderr_text[:200]
        )
    )
    return None


def _build_check_result(records, unreadable=None, mitigated=None):
    """
    根据实际版本记录生成首页风险结果。

    records: [(安装目录, 版本字符串), ...]
    unreadable: 无法读取版本的安装目录列表
    mitigated: {安装目录: 是否已关闭Session上传进度}
    """
    vulnerable = {}
    unsupported = {}
    not_applicable = {}
    affected_dirs = []
    mitigated = mitigated or {}

    for dir_name, version_text in records:
        try:
            version = tuple(
                int(value) for value in version_text.split('.')[:3]
            )
            if len(version) != 3:
                raise ValueError('invalid version')
        except (AttributeError, TypeError, ValueError):
            unsupported.setdefault(version_text, []).append('unknown directory')
            continue

        status, fixed_version = _classify_php_version(version)
        version_key = _version_text(version)
        if status == 'vulnerable':
            vulnerable[version_key] = fixed_version
            affected_dirs.append(dir_name)
        elif status == 'unsupported':
            unsupported[version_key] = None
            affected_dirs.append(dir_name)
        elif status == 'not_applicable':
            not_applicable[version_key] = None

    if vulnerable or unsupported:
        details = []
        for version_text in sorted(vulnerable):
            fixed_version = _version_text(vulnerable[version_text])
            details.append(
                'PHP {} (requires upgrade to {})'.format(version_text, fixed_version)
            )
        for version_text in sorted(unsupported):
            details.append(
                'PHP {} (update recommended)'.format(
                    version_text
                )
            )

        all_mitigated = (
            bool(affected_dirs) and
            not unreadable and
            all(mitigated.get(dir_name) for dir_name in affected_dirs)
        )
        if all_mitigated:
            return True, (
                'The following PHP versions have completed security hardening: {}. '
                'It is recommended to upgrade to the corresponding secure version to completely fix the version vulnerability.'
            ).format(', '.join(details))

        message = (
            'The following PHP versions are at risk of CVE-2026-109618, '
            'CVE-2026-109619: {}. Please upgrade PHP through the App store, '
            'and restart the corresponding PHP service after the upgrade.'
        ).format(', '.join(details))
        message += (
            '<br><a class="btlink" style="display: contents;" '
            'href="{}" target="_blank" rel="noopener noreferrer">'
            '>>View the fixed version and upgrade method</a>'
        ).format(_help)
        if unreadable:
            message += 'There are also PHP installation directories whose versions cannot be identified: {}.'.format(
                ', '.join(sorted(set(unreadable)))
            )
        return False, message

    if not_applicable:
        return True, 'The installed PHP versions are not within the scope of this security advisory: {}'.format(
            ', '.join(sorted(not_applicable))
        )

    if unreadable:
        return True, 'Some PHP installation directories cannot have their versions identified, please confirm manually: {}'.format(
            ', '.join(sorted(set(unreadable)))
        )

    if records:
        return True, 'All installed PHP versions already include this security fix'
    return True, 'PHP is not installed'


def check_run():
    """检测所有已安装 PHP 的 CLI 实际版本。"""
    try:
        runtimes = _get_php_runtimes()
        if not runtimes:
            return True, 'PHP is not installed'

        records = []
        unreadable = []
        mitigated = {}
        for dir_name, php_bin in runtimes:
            version = _probe_php_version(php_bin)
            if not version:
                unreadable.append(dir_name)
                continue
            records.append((dir_name, _version_text(version)))
            status, _ = _classify_php_version(version)
            if status in ('vulnerable', 'unsupported'):
                php_ini = os.path.join(
                    PHP_ROOT,
                    dir_name,
                    'etc',
                    'php.ini'
                )
                php_ini_content = public.readFile(php_ini) or ''
                mitigated[dir_name] = _is_upload_progress_disabled(
                    php_ini_content
                )

        return _build_check_result(records, unreadable, mitigated)
    except Exception as exc:
        public.print_log(
            'PHP security version check failed: {}'.format(exc)
        )
        return True, 'PHP security version detection exception, please check manually'
