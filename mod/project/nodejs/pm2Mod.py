# coding: utf-8
# -------------------------------------------------------------------
# aapanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aapanel(http://www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# Author: wzz <wzz@aapanel.com>
# -------------------------------------------------------------------
import json
import os
import re
import sys
import time
import pwd
import hashlib
import datetime
import psutil
# ------------------------------
# pm2项目功能模型
# ------------------------------

if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")

os.chdir("/www/server/panel")
import public

if "/www/server/panel" not in sys.path:
    sys.path.insert(0, "/www/server/panel")
from mod.project.nodejs import base

class main(base.NodeJs):
    # get_jlist 全量结果短期缓存（类级），避免同一请求内多次扫描 PM2 实例/多次 sudo pm2 jlist
    _jlist_cache = {'ts': 0, 'data': []}
    _jlist_ttl = 5

    def __init__(self):
        super(main, self).__init__()

    # 2024/7/11 下午8:07 获取pm2的监控数据
    def _imported_pm2_keys(self):
        '''
            @name 已导入面板的 PM2 项目关联键集合（instance_id|pm2_name）
        '''
        keys = set()
        try:
            rows = public.M('sites').where('project_type=?', ('Node',)).field(
                'project_config').select() or []
            for row in rows:
                try:
                    cfg = json.loads(row.get('project_config', '{}'))
                    if cfg.get('start_type') == 'pm2' or cfg.get('import_source') == 'pm2':
                        iid = str(cfg.get('pm2_instance_id', '') or '')
                        name = str(cfg.get('pm2_name', '') or '')
                        if iid and name:
                            keys.add('{}|{}'.format(iid, name))
                except:
                    pass
        except:
            pass
        return keys

    def _panel_created_pm2_names(self):
        '''
            @name 面板创建的 PM2 项目（ecosystem 方式）run_user -> pm2_name 集合
            面板自建项目无 pm2_instance_id, Monitor 判定「已导入」时
            通过 run_user 与实例 user 匹配
        '''
        by_user = {}
        try:
            rows = public.M('sites').where('project_type=?', ('Node',)).field(
                'project_config').select() or []
            for row in rows:
                try:
                    cfg = json.loads(row.get('project_config', '{}'))
                    if cfg.get('project_type') != 'pm2':
                        continue
                    if cfg.get('start_type') == 'pm2' or cfg.get('import_source') == 'pm2':
                        continue
                    name = str(cfg.get('pm2_name', '') or '').strip()
                    user = str(cfg.get('run_user', '') or '').strip()
                    if not name or not user:
                        continue
                    by_user.setdefault(user, set()).add(name)
                except:
                    pass
        except:
            pass
        return by_user

    def _collect_child_pids(self, pid):
        '''
            @name 递归收集进程及其子进程 PID
            PM2 fork 包装 npm/yarn 时，真正监听端口的可能是子/孙进程，
            仅顶层 pid 探测不到端口
        '''
        try:
            p = psutil.Process(int(pid))
            pids = [int(pid)]
            for child in p.children(recursive=True):
                try:
                    if child.status() != 'zombie':
                        pids.append(child.pid)
                except:
                    continue
            return sorted(list(set(pids)))
        except:
            if os.path.exists('/proc/{}'.format(pid)):
                return [int(pid)]
        return []

    def _get_listen_info_by_pids(self, pids):
        '''
            @name 探测一组 PID 的监听端口（LISTEN 状态）
            @return list[{pid, local_addr, port}]
        '''
        listen_info = {}
        listen_status = getattr(psutil, 'CONN_LISTEN', 'LISTEN')
        for pid in pids:
            try:
                p = psutil.Process(int(pid))
                try:
                    connects = p.connections(kind='inet')
                except TypeError:
                    connects = p.connections()
                for conn in connects:
                    if conn.status != listen_status and conn.status != 'LISTEN':
                        continue
                    laddr = conn.laddr
                    if not laddr:
                        continue
                    local_addr = getattr(laddr, 'ip', None)
                    local_port = getattr(laddr, 'port', None)
                    if local_addr is None:
                        try:
                            local_addr = laddr[0]
                            local_port = laddr[1]
                        except:
                            continue
                    if not local_port:
                        continue
                    listen_info[int(local_port)] = {
                        'pid': int(pid),
                        'local_addr': local_addr,
                        'port': int(local_port),
                    }
            except:
                continue
        return [listen_info[i] for i in sorted(listen_info.keys())]

    def _get_primary_listen(self, listen_info):
        if not listen_info:
            return {}
        for item in listen_info:
            if item.get('local_addr') in ('0.0.0.0', '::', '*'):
                return item
        return listen_info[0]

    def get_pm2_monit(self, get):
        '''
            @name 获取 pm2 的监控数据（多实例 + 全状态：online/stopped/errored/launching 等）
            @param get<dict_obj> {instance_id?: str 可选，指定只返回该实例项目}
            @return dict 每个项目一行，含实例关联 + 导入状态 + 运行状态
        '''
        try:
            instance_id = ''
            try:
                instance_id = str(get.get('instance_id', '') or '')
            except:
                instance_id = ''
            instances = self.scan_pm2_instances()
            imported_keys = self._imported_pm2_keys()
            panel_pm2_by_user = self._panel_created_pm2_names()
            data = []
            for instance in instances:
                if instance_id and instance.get('instance_id') != instance_id:
                    continue
                jlist, reason = self.get_pm2_instance_jlist(instance)
                if reason:
                    continue
                # 按 name 分组（cluster 模式多个 pm_id 共享同名）
                groups = {}
                order = []
                for jl in jlist:
                    if not isinstance(jl, dict):
                        continue
                    name = jl.get('name', '')
                    if name in ('pm2-sysmonit', 'pm2-logrotate'):
                        continue
                    if name not in groups:
                        groups[name] = []
                        order.append(name)
                    groups[name].append(jl)
                for name in order:
                    entries = groups[name]
                    rep = entries[0]
                    pm2_env = rep.get('pm2_env') or {}
                    exec_mode = pm2_env.get('exec_mode', 'fork_mode') or 'fork_mode'
                    status = pm2_env.get('status', '')
                    cpu = 0.0
                    memory = 0
                    pids = []
                    for e in entries:
                        monit = e.get('monit') or {}
                        try:
                            cpu += float(monit.get('cpu', 0) or 0)
                        except:
                            pass
                        try:
                            memory += int(monit.get('memory', 0) or 0)
                        except:
                            pass
                        pid = e.get('pid', 0)
                        if pid:
                            pids.extend(self._collect_child_pids(int(pid)))
                    pids = sorted(set(pids))
                    listen_info = self._get_listen_info_by_pids(pids)
                    primary_listen = self._get_primary_listen(listen_info)
                    imported = '{}|{}'.format(instance.get('instance_id'), name) in imported_keys
                    if not imported:
                        imported = name in panel_pm2_by_user.get(instance.get('user', ''), set())
                    data.append({
                        'id': rep.get('pm_id', 0),
                        'name': name,
                        'pm2_name': name,
                        'namespace': pm2_env.get('namespace', 'default'),
                        'pm_id': rep.get('pm_id', 0),
                        'pid': pids[0] if pids else 0,
                        'pids': pids,
                        'user': instance.get('user', ''),
                        'pm2_home': instance.get('pm2_home', ''),
                        'pm2_version': instance.get('pm2_version', ''),
                        'node_version': self._match_node_version_by_realpath(pm2_env.get('exec_interpreter', '') or '') or pm2_env.get('node_version', '') or instance.get('node_version', ''),
                        'node_path': instance.get('node_path', ''),
                        'instance_id': instance.get('instance_id', ''),
                        'exec_mode': exec_mode,
                        'instances': len(entries),
                        'exec_path': pm2_env.get('pm_exec_path', '') or '',
                        'interpreter': pm2_env.get('exec_interpreter', '') or '',
                        'args': pm2_env.get('args', '') or '',
                        'cwd': pm2_env.get('pm_cwd', '') or '',
                        'restart': pm2_env.get('restart_time', 0),
                        'uptime': pm2_env.get('pm_uptime', 0),
                        'cpu': cpu,
                        'memory': memory,
                        'port': int(primary_listen.get('port', 0)) if primary_listen else 0,
                        'ports': [i['port'] for i in listen_info],
                        'listen_addr': primary_listen.get('local_addr', '') if primary_listen else '',
                        'listen_info': listen_info,
                        'auto_restart': pm2_env.get('autorestart', False),
                        'status': status,
                        'imported': imported,
                        'pm2_env': pm2_env,
                    })
            public.set_module_logs('node_site', 'get_pm2_monit')
            return public.return_message(0, 0, data)
        except:
            return public.return_message(-1, 0, public.lang('Failed to obtain PM2 monitoring data'))

    def import_pm2_project(self, get):
        '''
            @name 将 PM2 项目导入 Node.js 项目管理（PM2 Monitor 内导入）
            复用 v2 projectModelV2.nodejsModel.create_pm2_import_project
        '''
        panel_path = public.get_panel_path()
        class_v2_path = os.path.join(panel_path, 'class_v2')
        if class_v2_path not in sys.path:
            sys.path.insert(0, class_v2_path)
        try:
            from projectModelV2.nodejsModel import main as nodejsMod
        except Exception:
            return public.return_message(-1, 0, 'Node.js v2 model is unavailable.')
        public.set_module_logs('node_site', 'import_pm2_project')
        return nodejsMod().create_pm2_import_project(get)

    # =========================================================
    # 开机自启（PM2 迭代 3.5）—— 每个实例独立 systemd 服务
    # =========================================================

    def _pm2_service_name(self, instance):
        '''
            @name 生成实例专属 systemd 服务名（同用户多 PM2_HOME 不互相覆盖）
        '''
        user = instance.get('user', 'root')
        sid = instance.get('instance_id', '') or hashlib.sha1(
            '{}:{}'.format(instance.get('uid'), instance.get('pm2_home')).encode('utf-8')).hexdigest()[:8]
        return 'pm2-{}-{}'.format(user, sid[:6])

    def _pm2_startup_env(self, instance):
        '''
            @name 构造 pm2 startup 执行环境前缀（sudo -u user + PM2_HOME + PATH）
        '''
        pm2_path = instance.get('pm2_path', '')
        pm2_home = instance.get('pm2_home', '')
        user = instance.get('user', 'root')
        user_home = instance.get('user_home', '/root' if user == 'root' else '/home/' + user)
        node_path = instance.get('node_path', '')
        node_bin_dir = os.path.dirname(node_path) if node_path else ''
        path_prefix = 'PATH={}:$PATH '.format(node_bin_dir) if node_bin_dir else ''
        return pm2_path, pm2_home, user, user_home, path_prefix

    def get_pm2_startup_status(self, instance):
        '''
            @name 检测实例开机自启状态（systemd 服务 enabled）
            @return dict {enabled, service_name, saved}
        '''
        service_name = self._pm2_service_name(instance)
        enabled = False
        try:
            _, out = public.ExecShell('systemctl is-enabled {} 2>/dev/null'.format(service_name))
            if out and 'enabled' in str(out).lower():
                enabled = True
        except:
            pass
        # 项目列表是否已保存（dump 文件存在且非空）
        saved = False
        try:
            dump = os.path.join(instance.get('pm2_home', ''), 'dump.pm2')
            if os.path.exists(dump) and os.path.getsize(dump) > 2:
                saved = True
        except:
            pass
        return {
            'enabled': enabled,
            'service_name': service_name,
            'saved': saved,
        }

    def save_pm2_process_list(self, get):
        '''
            @name 保存当前 PM2 项目列表（pm2 save）
        '''
        try:
            instance_id = str(get.get('instance_id', '') or '')
        except:
            instance_id = ''
        instance = self._resolve_instance(instance_id, None)
        if not instance:
            return public.return_message(-1, 0, 'PM2 instance not found.')
        pm2_path, pm2_home, user, user_home, path_prefix = self._pm2_startup_env(instance)
        if not pm2_path or not os.path.exists(pm2_path):
            return public.return_message(-1, 0, 'PM2 executable not found for this instance.')
        cmd = "sudo -u {u} -n env PM2_HOME={h} {path}{p} save".format(
            u=user, h=pm2_home, path=path_prefix, p=pm2_path)
        stdout, stderr = public.ExecShell(cmd)
        if stderr and 'sudo:' in stderr:
            return public.return_message(-1, 0, 'Insufficient permissions for user {}'.format(user))
        public.set_module_logs('node_site', 'save_pm2_process_list')
        return public.return_message(0, 0, 'PM2 process list saved.')

    def set_pm2_startup(self, get):
        '''
            @name 开启实例开机自启（pm2 startup + systemctl enable + pm2 save）
        '''
        try:
            instance_id = str(get.get('instance_id', '') or '')
        except:
            instance_id = ''
        instance = self._resolve_instance(instance_id, None)
        if not instance:
            return public.return_message(-1, 0, 'PM2 instance not found.')
        pm2_path, pm2_home, user, user_home, path_prefix = self._pm2_startup_env(instance)
        if not pm2_path or not os.path.exists(pm2_path):
            return public.return_message(-1, 0, 'PM2 executable not found for this instance.')
        service_name = self._pm2_service_name(instance)
        # 1. 生成 systemd 启动服务
        cmd = "sudo -u {u} -n env PM2_HOME={h} {path}{p} startup systemd -u {u} --hp {hp} --service-name {svc}".format(
            u=user, h=pm2_home, path=path_prefix, p=pm2_path, hp=user_home, svc=service_name)
        stdout, stderr = public.ExecShell(cmd)
        if stderr and 'sudo:' in stderr:
            return public.return_message(-1, 0, 'Insufficient permissions for user {}'.format(user))
        # 2. 启用服务
        public.ExecShell('systemctl enable {} 2>/dev/null'.format(service_name))
        # 3. 保存项目列表
        public.ExecShell("sudo -u {u} -n env PM2_HOME={h} {path}{p} save".format(
            u=user, h=pm2_home, path=path_prefix, p=pm2_path))
        public.set_module_logs('node_site', 'set_pm2_startup')
        return public.return_message(0, 0, {
            'service_name': service_name,
            'startup_enabled': True,
        })

    def disable_pm2_startup(self, get):
        '''
            @name 关闭实例开机自启（systemctl disable + 停止服务）
        '''
        try:
            instance_id = str(get.get('instance_id', '') or '')
        except:
            instance_id = ''
        instance = self._resolve_instance(instance_id, None)
        if not instance:
            return public.return_message(-1, 0, 'PM2 instance not found.')
        service_name = self._pm2_service_name(instance)
        public.ExecShell('systemctl disable {} 2>/dev/null'.format(service_name))
        public.ExecShell('systemctl stop {} 2>/dev/null'.format(service_name))
        public.set_module_logs('node_site', 'disable_pm2_startup')
        return public.return_message(0, 0, {
            'service_name': service_name,
            'startup_enabled': False,
        })

    def get_pm2_cmd(self, version: str = None):
        if version is None:
            import PluginLoader
            nodejs_version = PluginLoader.plugin_run("nodejs", "get_default_env", None)
        else:
            nodejs_version = version
        if nodejs_version is None:
            return None
        args = public.dict_obj()
        args.nodejs_version = nodejs_version
        self.set_pm2_cmd(args.nodejs_version)

    # 2024/7/9 下午12:07 获取pm2的所有进程列表
    def get_jlist(self, loop: bool = False, instance_id: str = None):
        '''
            @name 获取所有 PM2 实例的项目列表（实例驱动，不依赖 DB run_user 反推）
            @param instance_id: 可选，指定实例时只返回该实例项目
            @return list 每个进程附带 system_user / pm2_instance_id / _pm2_instance
        '''
        # 全量查询命中短期缓存直接返回
        if not instance_id:
            try:
                _now = time.time()
                if main._jlist_cache['data'] and (_now - main._jlist_cache['ts']) < main._jlist_ttl:
                    return list(main._jlist_cache['data'])
            except Exception:
                pass
        all_processes = []
        try:
            for instance in self.scan_pm2_instances():
                if instance_id and instance.get('instance_id') != instance_id:
                    continue
                jlist, reason = self.get_pm2_instance_jlist(instance)
                if reason:
                    continue
                for proc in jlist:
                    if not isinstance(proc, dict):
                        continue
                    proc['system_user'] = instance.get('user', '')
                    proc['pm2_instance_id'] = instance.get('instance_id', '')
                    proc['_pm2_instance'] = instance
                    all_processes.append(proc)
        except Exception:
            pass
        if not instance_id:
            main._jlist_cache['ts'] = time.time()
            main._jlist_cache['data'] = all_processes
        return all_processes

    def _resolve_instance(self, instance_id=None, name=None):
        '''
            @name 通过 instance_id 定位实例；或根据 name 反查已导入项目的实例
        '''
        instances = self.scan_pm2_instances()
        if instance_id:
            for it in instances:
                if it.get('instance_id') == instance_id:
                    return it
            return None
        if name:
            try:
                rows = public.M('sites').where('project_type=?', ('Node',)).field(
                    'name,project_config').select() or []
                for site in rows:
                    cfg = json.loads(site.get('project_config', '{}'))
                    if cfg.get('pm2_name') == name and cfg.get('pm2_instance_id'):
                        for it in instances:
                            if it.get('instance_id') == cfg['pm2_instance_id']:
                                return it
            except:
                pass
        return None

    def _exec_pm2(self, instance, action, target):
        '''
            @name 在指定实例的用户 / PM2_HOME / PATH 环境下执行 pm2 命令
            @return (stdout, stderr) 实例不可用时返回 (None, reason)
        '''
        pm2_path = instance.get('pm2_path', '')
        pm2_home = instance.get('pm2_home', '')
        user = instance.get('user', 'root')
        node_path = instance.get('node_path', '')
        if not pm2_path or not os.path.exists(pm2_path):
            return None, 'pm2_not_found'
        node_bin_dir = os.path.dirname(node_path) if node_path else ''
        path_prefix = 'PATH={}:$PATH '.format(node_bin_dir) if node_bin_dir else ''
        cmd = "sudo -u {u} -n env PM2_HOME={h} {path}{p} {action} {target}".format(
            u=user, h=pm2_home, path=path_prefix, p=pm2_path, action=action, target=target)
        try:
            return public.ExecShell(cmd)
        except Exception:
            return None, 'exec_error'

    def get_jlist_(self):
        sites_list = public.M('sites').where('project_type=?',('Node',)).field('project_config').select()
        user_list = []
        if not sites_list:
            return []
        for site in sites_list:
            try:
                project_config = site['project_config']
                run_user = json.loads(project_config).get('run_user', '')
                if run_user and run_user not in user_list:
                    user_list.append(run_user)
            except Exception as e:
                pass
        return user_list

    # =========================================================
    # PM2 实例发现（多 PM2_HOME / 多用户） —— PM2 迭代底座
    # 唯一键 = uid + PM2_HOME；实例列表为运行时状态，落盘 JSON 缓存
    # =========================================================

    def _pm2_instances_file(self):
        return '{}/.pm2_instances.json'.format(self.nodejs_path)

    def _read_proc_environ(self, pid):
        '''
            @name 读取 /proc/{pid}/environ 为 dict（处理 \0 分隔）
        '''
        env = {}
        try:
            environ_file = '/proc/{}/environ'.format(pid)
            with open(environ_file, 'rb') as fp:
                data = fp.read()
            if data:
                for item in data.split(b'\0'):
                    if not item:
                        continue
                    item = item.decode('utf-8', 'ignore')
                    if '=' in item:
                        key, value = item.split('=', 1)
                        env[key] = value
        except:
            pass
        return env

    def _read_proc_exe(self, pid):
        try:
            exe_link = '/proc/{}/exe'.format(pid)
            if os.path.islink(exe_link):
                return os.path.realpath(os.readlink(exe_link))
        except:
            pass
        return ''

    def _extract_pm2_path_from_cmdline(self, cmdline):
        '''
            @name 从 God Daemon 命令行解析 pm2 可执行文件路径
            node /path/to/node_modules/pm2/lib/God.js -> /path/to/node_modules/pm2/bin/pm2
        '''
        for arg in cmdline:
            arg = str(arg or '')
            if '/pm2/' not in arg:
                continue
            idx = arg.find('/pm2/')
            pm2_root = arg[:idx] + '/pm2'
            bin_pm2 = os.path.join(pm2_root, 'bin', 'pm2')
            if os.path.exists(bin_pm2):
                return bin_pm2
        return ''

    def _extract_node_version_from_path(self, node_path):
        m = re.search(r'/(v\d+(?:\.\d+){1,3})/', str(node_path or ''))
        if m:
            return m.group(1)
        return ''

    def _read_pm2_version(self, pm2_path, cmd_text=''):
        '''
            @name 优先从进程标题 "PM2 v7.0.1: God Daemon" 解析，失败读 pm2 模块 package.json
        '''
        m = re.search(r'PM2\s+v?([\d.]+)', cmd_text or '')
        if m:
            return m.group(1)
        try:
            pm2_root = os.path.dirname(os.path.dirname(pm2_path))
            pkg = os.path.join(pm2_root, 'package.json')
            if os.path.exists(pkg):
                info = json.loads(public.readFile(pkg))
                if isinstance(info, dict) and info.get('version'):
                    return str(info['version'])
        except:
            pass
        return ''

    def _write_pm2_instances_cache(self, instances):
        try:
            payload = {
                'last_scan_time': int(time.time()),
                'instances': instances,
            }
            public.writeFile(self._pm2_instances_file(), json.dumps(payload))
        except:
            pass

    def _read_pm2_instances_cache(self):
        try:
            f = self._pm2_instances_file()
            if os.path.exists(f):
                data = json.loads(public.readFile(f))
                if isinstance(data, dict):
                    return (data.get('instances') or []), int(data.get('last_scan_time') or 0)
        except:
            pass
        return [], 0

    def scan_pm2_instances(self):
        '''
            @name 扫描服务器上所有 PM2 God Daemon，建立实例列表
            识别信号：命令行含 "God Daemon"（PM2 会重写 argv 标题），
            避免匹配到普通 pm2 托管的 Node 应用进程
            @return list[dict] 实例列表，字段见 doc 4.1 PM2 实例
        '''
        instances = {}
        try:
            pids = psutil.pids()
        except:
            pids = []
        for pid in pids:
            try:
                p = psutil.Process(pid)
            except:
                continue
            try:
                cmdline = [str(i) for i in p.cmdline()]
            except:
                cmdline = []
            if not cmdline:
                continue
            cmd_text = ' '.join(cmdline)
            # 只认 PM2 God Daemon 本体（进程标题 "PM2 vX.Y.Z: God Daemon"），避免误匹配普通进程
            if 'God' not in cmd_text or 'PM2' not in cmd_text.upper():
                continue
            env = self._read_proc_environ(pid)
            pm2_home = env.get('PM2_HOME', '')
            # 用户与 home
            try:
                uid = p.uids().real
                pw = pwd.getpwuid(uid)
                username = pw.pw_name
                user_home = pw.pw_dir
            except:
                username = env.get('USER', 'root') or 'root'
                user_home = '/root' if username == 'root' else '/home/' + username
            if not pm2_home:
                pm2_home = os.path.join(user_home, '.pm2')
            # node 解释器路径
            node_path = self._read_proc_exe(pid)
            if not node_path:
                try:
                    node_path = os.path.realpath(p.exe())
                except:
                    node_path = ''
            # pm2 可执行文件
            pm2_path = self._extract_pm2_path_from_cmdline(cmdline)
            if not pm2_path and node_path:
                pm2_path = os.path.join(os.path.dirname(node_path), 'pm2')
            pm2_version = self._read_pm2_version(pm2_path, cmd_text)
            instance_id = hashlib.sha1('{}:{}'.format(uid, pm2_home).encode('utf-8')).hexdigest()[:16]
            key = '{}:{}'.format(uid, pm2_home)
            instances[key] = {
                'instance_id': instance_id,
                'uid': int(uid),
                'user': username,
                'user_home': user_home,
                'pm2_home': pm2_home,
                'daemon_pid': int(pid),
                'pm2_version': pm2_version,
                'pm2_path': pm2_path,
                'node_version': self._extract_node_version_from_path(node_path),
                'node_path': node_path,
                'startup_enabled': False,
                'service_name': '',
            }
        result = list(instances.values())
        self._write_pm2_instances_cache(result)
        return result

    def _pm2_instance_health(self, instance):
        '''
            @name 检查 PM2 实例健康状态（daemon / RPC socket / pm2 / node）
            @return dict {daemon_online, rpc_socket, pm2_valid, node_valid, error}
        '''

        # 先不进行健康检查
        health = {
            'daemon_online': True,
            'rpc_socket': True,
            'pm2_valid': True,
            'node_valid': True,
            'error': '',
        }
        return health

        health = {
            'daemon_online': False,
            'rpc_socket': False,
            'pm2_valid': False,
            'node_valid': False,
            'error': '',
        }
        daemon_pid = instance.get('daemon_pid', 0)
        if daemon_pid and os.path.exists('/proc/{}'.format(daemon_pid)):
            health['daemon_online'] = True
        else:
            health['error'] = 'daemon_exited'
        pm2_home = instance.get('pm2_home', '')
        if pm2_home and (os.path.exists(os.path.join(pm2_home, 'rpc.sock')) or
                         os.path.exists(os.path.join(pm2_home, 'pub.sock'))):
            health['rpc_socket'] = True
        if instance.get('pm2_path') and os.path.exists(instance['pm2_path']):
            health['pm2_valid'] = True
        if instance.get('node_path') and os.path.exists(instance['node_path']):
            health['node_valid'] = True
        return health

    def get_pm2_instances(self, get):
        '''
            @name 获取 PM2 实例列表（含健康状态），实例选择器 API
            @param get<dict_obj> {force?: '1'} 强制重扫
            @return dict {data: [{instance...  + health}], last_scan_time}
        '''
        force = str(get.get('force', '') or '') == '1'
        instances, last_scan = [], 0
        if not force:
            instances, last_scan = self._read_pm2_instances_cache()
        if not instances or force:
            instances = self.scan_pm2_instances()
            last_scan = int(time.time())
        # 隐藏健康检查
        for item in instances:
            item['health'] = self._pm2_instance_health(item)
        public.set_module_logs('node_site', 'get_pm2_instance_list')
        return public.return_message(0, 0, {
            'data': instances,
            'last_scan_time': last_scan,
        })

    def get_pm2_instance_jlist(self, instance):
        '''
            @name 读取指定 PM2 实例的项目列表（结构化 JSON）
            所有查询在目标实例的用户 / PM2_HOME / PATH 环境执行
            @param instance dict scan_pm2_instances 返回项
            @return (list, reason) reason 为空表示成功
        '''
        pm2_path = instance.get('pm2_path', '')
        pm2_home = instance.get('pm2_home', '')
        user = instance.get('user', 'root')
        node_path = instance.get('node_path', '')
        if not pm2_path or not os.path.exists(pm2_path):
            return [], 'pm2_not_found'
        if not node_path or not os.path.exists(node_path):
            return [], 'node_invalid'
        if not pm2_home or not os.path.exists(pm2_home):
            return [], 'pm2_home_missing'
        if not (os.path.exists(os.path.join(pm2_home, 'rpc.sock')) or
                os.path.exists(os.path.join(pm2_home, 'pub.sock'))):
            return [], 'rpc_socket_missing'
        node_bin_dir = os.path.dirname(node_path)
        cmd = 'sudo -u {u} -n env PM2_HOME={h} PATH={b}:$PATH {p} jlist'.format(
            u=user, h=pm2_home, b=node_bin_dir, p=pm2_path)
        try:
            stdout, stderr = public.ExecShell(cmd)
        except Exception:
            return [], 'exec_error'
        if stderr and 'sudo:' in stderr:
            return [], 'permission_denied'
        if not stdout or not stdout.strip():
            return [], 'empty_output'
        try:
            data = json.loads(stdout)
            if isinstance(data, list):
                return data, ''
        except:
            pass
        return [], 'parse_error'

    def get_logs(self, mode: str = None, id: str = None, name: str = None, log_type: str = "all", instance_id: str = None, *args, **kwargs):
        '''
            @name 获取指定pm2项目的日志（实例驱动）
        '''
        if log_type != "all":
            log_type = "--{}".format(log_type)
        else:
            log_type = ""
        target = name or (id if mode == "fork_mode" else None)
        if not target:
            return public.return_message(-1, 0, public.lang('Missing parameter: ID or name is empty'))
        instance = self._resolve_instance(instance_id, name)
        if instance:
            stdout, stderr = self._exec_pm2(instance, 'logs', '{} --lines 100 {} --nostream'.format(target, log_type))
            if stderr and 'sudo:' in stderr:
                return public.return_message(-1, 0, public.lang('Insufficient permissions for user {}'.format(instance.get('user'))))
            if stderr and 'sudo:' not in stderr:
                return public.return_message(-1, 0, stderr)
            return public.return_message(0, 0, stdout)

        self.get_pm2_cmd()
        if self.pm2_cmd is None:
            return public.return_message(-1,0, public.lang('PM2 has not been detected. Please install PM2 or switch to a different Node version before trying again.'))

        if mode == "fork_mode":
            stdout, stderr = public.ExecShell("sudo {} logs {} --lines 100 {} --nostream".format(self.pm2_cmd, id, log_type))
        elif mode == "cluster_mode":
            stdout, stderr = public.ExecShell(
                "sudo {} logs {} --lines 100 {} --nostream".format(self.pm2_cmd, name, log_type))
        else:
            return public.return_message(-1,0, public.lang('Incorrect "mode" parameter'))
        if stderr and "sudo:" not in stderr:
            return public.return_message(-1,0, stderr)
        return public.return_message(0,0, stdout)

    # 2024/7/11 下午5:55 重启pm2项目
    def restart(self, mode: str = None, id: str = None, name: str = None, project_name: str = None, run_user = 'root', instance_id: str = None, *args, **kwargs):
        '''
            @name 重启pm2项目（实例驱动，优先在目标实例环境执行）
        '''
        target = name or (id if mode == "fork_mode" else None)
        if not target:
            return public.return_message(-1, 0, public.lang('Incorrect parameters: name or id is missing'))
        instance = self._resolve_instance(instance_id, name)
        if instance:
            stdout, stderr = self._exec_pm2(instance, 'restart', target)
            if stderr and 'sudo:' in stderr:
                return public.return_message(-1, 0, public.lang('Insufficient permissions for user {}'.format(instance.get('user'))))
            if stderr and 'sudo:' not in stderr:
                return public.return_message(-1, 0, stderr)
            return public.return_message(0, 0, public.lang("Reboot successful"))
        self.get_pm2_cmd()
        if self.pm2_cmd is None:
            return public.return_message(-1, 0, public.lang('PM2 has not been detected. Please install PM2 or switch to a different Node version before trying again.'))
        user_home = '/root' if run_user == 'root' else '/home/' + run_user
        cmd = "sudo -u {u_name} -n -E PM2_HOME={u_home}/.pm2 {pm2} restart {target}".format(
            u_name=run_user, u_home=user_home, pm2=self.pm2_cmd, target=target)
        stdout, stderr = public.ExecShell(cmd)
        if stderr and "sudo:" not in stderr:
            return public.return_message(-1 , 0, stderr)
        return public.return_message(0 , 0,  public.lang("Reboot successful"))

    # 2024/7/11 下午5:56 停止pm2项目
    def stop(self, mode: str = None, id: str = None, name: str = None, project_name: str = None, run_user: str = 'root', instance_id: str = None, *args, **kwargs):
        '''
            @name 停止pm2项目（实例驱动）
        '''
        target = name or (id if mode == "fork_mode" else None)
        if not target:
            return public.return_message(-1, 0, public.lang('Missing parameter: ID or name is empty'))
        instance = self._resolve_instance(instance_id, name)
        if instance:
            stdout, stderr = self._exec_pm2(instance, 'stop', target)
            if stderr and 'sudo:' in stderr:
                return public.return_message(-1, 0, public.lang('Insufficient permissions for user {}'.format(instance.get('user'))))
            if stderr and 'sudo:' not in stderr:
                return public.return_message(-1, 0, stderr)
            self._pm2_disable_power_on(project_name, name)
            return public.return_message(0, 0, public.lang("Stop success"))
        self.get_pm2_cmd()
        if self.pm2_cmd is None:
            return public.return_message(-1 ,0, public.lang('PM2 has not been detected. Please install PM2 or switch to a different Node version before trying again.'))
        user_home = '/root' if run_user == 'root' else '/home/' + run_user
        cmd = "sudo -u {u_name} -n -E PM2_HOME={u_home}/.pm2 {pm2} stop {target}".format(
            u_name=run_user, u_home=user_home, pm2=self.pm2_cmd, target=target)
        stdout, stderr = public.ExecShell(cmd)
        if stderr and "sudo:" not in stderr:
            return public.return_message(-1, 0, stderr)
        self._pm2_disable_power_on(project_name, name)
        return public.return_message(0, 0, public.lang("Stop success"))

    def _pm2_disable_power_on(self, project_name, name):
        '''
            @name 停止 pm2 项目后关闭其自启标记
        '''
        try:
            project_name = name if not project_name else project_name
            project_config = self.get_project_find(project_name)
            if not project_config:
                return
            data = project_config['project_config']
            if data.get('is_power_on') in [True, 'true', 0]:
                data['is_power_on'] = False
                data['watch'] = False
                public.M('sites').where('name=?',(project_name,)).update({'project_config':json.dumps(data)})
        except:
            pass

    # 2024/7/11 下午5:56 启动pm2项目
    def start(self, mode: str = None, id: str = None, name: str = None, project_name: str = None, run_user: str = 'root', instance_id: str = None, *args, **kwargs):
        '''
            @name 启动pm2项目（实例驱动）
        '''
        target = name or (id if mode == "fork_mode" else None)
        if not target:
            return public.return_message(-1, 0, public.lang('Missing parameter: ID or name is empty'))
        instance = self._resolve_instance(instance_id, name)
        if instance:
            stdout, stderr = self._exec_pm2(instance, 'start', target)
            if stderr and 'sudo:' in stderr:
                return public.return_message(-1, 0, public.lang('Insufficient permissions for user {}'.format(instance.get('user'))))
            if stderr and 'sudo:' not in stderr:
                return public.return_message(-1, 0, stderr)
            return public.return_message(0, 0, public.lang("Start success"))
        get = public.dict_obj()
        get.project_name = name if not project_name else project_name
        return self.start_project(get)

    # 2024/7/11 下午5:56 删除pm2项目
    def delete(self, mode: str = None, id: str = None, name: str = None, instance_id: str = None, *args, **kwargs):
        '''
            @name 一次性删除 PM2 项目（实例驱动）
        '''
        target = name or (id if mode == "fork_mode" else None)
        if not target:
            return public.return_message(-1, 0, public.lang('Missing parameter: ID or name is empty'))
        instance = self._resolve_instance(instance_id, name)
        if instance:
            stdout, stderr = self._exec_pm2(instance, 'delete', target)
            if stderr and 'not found' not in stderr.lower() and 'is not running' not in stderr.lower() and 'sudo:' not in stderr:
                return public.return_message(-1, 0, stderr)
            return public.return_message(0, 0, public.lang("Operation successful"))
        try:
            project_find = self.get_project_find(name)
            project_config = project_find['project_config']
            run_user = project_config.get('run_user', 'root')
            nodejs_version = project_config.get('nodejs_version')
        except Exception as e:
            run_user = 'www'
            nodejs_version = None

        self.get_pm2_cmd(nodejs_version)
        if not self.pm2_cmd:
            return public.return_message(-1, 0, 'PM2 path not found.')

        user_home = '/root' if run_user == 'root' else '/home/' + run_user
        exec_cmd = 'sudo -u {u} PM2_HOME={h}/.pm2 {p} delete {t}'.format(
            u=run_user, h=user_home, p=self.pm2_cmd, t=target)
        stdout, stderr = public.ExecShell(exec_cmd)
        if stderr and "not found" not in stderr.lower() and "is not running" not in stderr.lower():
            return public.return_message(-1, 0, stderr)
        return public.return_message(0, 0, public.lang("Operation successful"))

    # 2024/7/18 下午6:00 从指定ecosystem.config删除pm2
    def delete_for_ecosystem(self, nodejs_version, config_file, run_user='root'):
        '''
            @name 从指定ecosystem.config删除pm2 (直接执行版)
            @param config_file: string 配置文件路径
            @param run_user: string 运行用户
        '''
        self.set_pm2_cmd(nodejs_version)
        if not os.path.exists(config_file):
            return public.return_message(-1, 0, public.lang('Configuration file does not exist'))

        # 自动计算该用户的 HOME 路径
        user_home = '/root' if run_user == 'root' else '/home/' + run_user

        cmd = "sudo -u {u_name} -n PM2_HOME={u_home}/.pm2 {pm2} delete {config}".format(
            u_name=run_user,
            u_home=user_home,
            pm2=self.pm2_cmd,
            config=config_file
        )

        stdout, stderr = public.ExecShell(cmd)

        if stderr and "not found" not in stderr.lower():
            if "sudo:" not in stderr:
                return public.return_message(-1, 0, stderr)

        return public.return_message(0, 0, public.lang('Operation successful'))

    # 2024/7/18 下午6:03 从指定ecosystem.config启动pm2
    def start_for_ecosystem(self, nodejs_version, config_file, project_script=None):
        '''
            @name 从指定ecosystem.config启动pm2
            @param config_file: string 配置文件路径
        '''
        self.set_pm2_cmd(nodejs_version)
        # 优先执行脚本
        if project_script and project_script.strip():
            stdout, stderr = public.ExecShell(project_script)
            if stderr:
                return public.return_message(-1, 0, stderr)
            return public.return_message(0, 0, public.lang("Operation successful"))

        if not os.path.exists(config_file):
            return public.return_message(-1, 0, public.lang('The specified project configuration file does not exist.'))
        if not os.path.isfile(config_file):
            return public.return_message(-1, 0,  public.lang('The specified project configuration file is not a file.'))
        dir_path = os.path.dirname(config_file)
        stdout, stderr = public.ExecShell("cd {} && sudo {} start {}".format(dir_path, self.pm2_cmd, config_file))
        if stderr and "sudo:" not in stderr:
            return public.return_message(-1, 0, stderr)
        return public.return_message(0, 0, public.lang("Operation successful"))

    # 2024/7/11 下午2:44 创建项目
    def create_project(self, get):
        '''
            @name 创建项目
            @param get: dict_obj {}
                    get.project_type string 项目类型 nodejs/pm2/general 必传
                    get.project_name string 项目名称 my_project 必传
                    get.nodejs_version string node版本 v20.15.0 必传
                    get.project_file string 项目启动文件 /www/wwwroot/my_project/server.js 自定义添加时必传
                    get.project_cwd string 项目路径 /www/wwwroot/my_project 自定义添加时必传
                    get.cluster int 实例数量 1 必传，默认1
                    get.max_memory_limit int 最大内存限制 1024 必传，默认1024，mb
                    get.watch 自动重载 bool True/False 必传，默认False
                    get.pkg_manager string 包管理器 none/npm/yarn/pnpm/... 必传，默认none
                    get.not_install_pkg bool 是否安装依赖包 True/False 非必传
                    get.run_user string 运行用户 www/root/... 必传
                    get.config_file string 配置文件路径 /www/wwwroot/remix_app/ecosystem.config.cjs 配置文件方式添加时必传
                    get.config_body string 配置文件内容 非必传 可以单独传config_body，如果选了config_file，这里就是必传，也要传config_body
                    get.port string 端口 4001 非必传
                    get.release_firewall bool 是否放行防火墙 True/False 非必传
                    get.is_power_on bool 是否开机启动 True/False 非必传
                    get.bind_extranet bool 是否绑定外网 True/False 依赖于get.port 非必传
                    get.domains list 域名列表 ["www.bt.cn", "bt.cn", ...] 非必传
                    get.project_ps string 备注 ps 非必传
        '''
        self.set_self_get(get)
        self.set_def_name(get.def_name)
        get.config_file = get.get("config_file", "")
        get.config_body = get.get("config_body", "")
        get.project_cwd = get.get("project_cwd", "")
        get.project_file = get.get("project_file", "")
        get.add_type = get.get("add_type/d", 0)

        if get.config_file != "" or get.config_body != "":
            get.add_type = 1
            if get.config_file != "":
                if not os.path.exists(get.config_file):
                    self.ws_err_exit(False, '{} The specified project configuration file does not exist.'.format(get.config_file), code=2)
                if not os.path.isfile(get.config_file):
                    self.ws_err_exit(False, '{} The specified project configuration file is not a file.'.format(get.config_file), code=2)
            if get.config_body == "":
                if get.config_file != "":
                    get.config_body = public.readFile(get.config_file)
                if get.config_body == "":
                    self.ws_err_exit(False, '{} The configuration file format is incorrect. Please check.'.format(get.config_file), code=2)
                if not "module.exports" in get.config_body and not "apps:" in get.config_body:
                    self.ws_err_exit(False, '{} The configuration file format is incorrect. Please check.'.format(get.config_file), code=2)
        else:
            if get.project_file == "":
                self.ws_err_exit(False, 'The "project_file" parameter cannot be left blank.', code=2)
            if not os.path.exists(get.project_file):
                self.ws_err_exit(False, '{} The specified project startup file does not exist.'.format(get.project_file), code=2)
            if not os.path.isfile(get.project_file):
                self.ws_err_exit(False, '{} The designated project startup file is not a file.'.format(get.project_file), code=2)

        if get.project_cwd == "":
            self.ws_err_exit(False, 'The "project_cwd" parameter cannot be left blank.', code=2)
        if not os.path.exists(get.project_cwd):
            self.ws_err_exit(False, '{} The specified project directory does not exist.'.format(get.project_cwd), code=2)
        if not os.path.isdir(get.project_cwd):
            self.ws_err_exit(False, '{} The designated project directory is not a directory.'.format(get.project_cwd), code=2)

        get.project_name = get.get("project_name", None)
        get.pm2_name = get.project_name
        if get.project_name is None:
            self.ws_err_exit(False, 'The "project_name" parameter cannot be left blank.', code=2)
        get.project_name = public.xssencode2(get.project_name)
        get.project_type = get.get("project_type", None)
        if get.project_type is None:
            self.ws_err_exit(False, 'project_type parameter cannot be empty', code=2)
        if get.project_type != "pm2":
            self.ws_err_exit(False, 'This model only supports the "general" project.', code=2)
        get.run_user = get.get("run_user", "www")
        get.project_args = get.get("project_args", "")
        get.env = get.get("env", "")
        if get.env != "":
            env = get.env.split("\n")
            for e in env:
                if not "=" in e:
                    self.ws_err_exit(False, "Environment variable: {} Format error.".format(e), code=2)

        self.set_pm2_cmd(get.nodejs_version)
        if self.pm2_cmd is None:
            self.ws_err_exit(False, "Please install pm2 in the 【node {}】 first, and then create.".format(get.nodejs_version), code=2)

        get.not_install_pkg = get.get("not_install_pkg", False)
        get.release_firewall = get.get("release_firewall", False)
        get.is_power_on = get.get("is_power_on", True)
        get.max_memory_limit = get.get("max_memory_limit", 1024)
        get.max_memory_restart = "{}M".format(get.max_memory_limit)
        get.project_ps = get.get("project_ps", "")

        get.watch = get.get("watch", False)
        get.cluster = get.get("cluster/d", 1)

        package_file = "{}/package.json".format(get.project_cwd)
        get.package_info = {}
        if os.path.exists(package_file):
            try:
                get.package_info = json.loads(public.readFile(package_file))
            except:
                pass

        if get.package_info:
            self.check_node_version(get)
            if not get.not_install_pkg:
                from mod.project.nodejs.packageManage import PackageManage
                PackageManage().install_package(get=get, manager=get.pkg_manager, path=get.project_cwd)

        if get.config_file != "" and get.config_body != "":
            # config_body = public.readFile(get.config_file)
            if not "module.exports" in get.config_body and not "apps:" in get.config_body:
                self.ws_err_exit(False, '{} The configuration file format is incorrect. Please check.'.format(get.config_file), code=2)

            self.structure_ecosystem_for_config_body(get)
        else:
            self.structure_ecosystem(get)
            # 临时补丁实际上疑似存在问题 project_file 不是 pm2配置文件？
            project_file_body = public.readFile(get.project_file)
            if "module.exports" in project_file_body and "apps:" in project_file_body:
                name_re = re.compile(r'name:.*?,')
                name = name_re.search(project_file_body).group()
                get.pm2_name = name.split(":")[1].strip().replace("'", "").replace('"', "").replace(",", "")

        get._ws.send(json.dumps(self.wsResult(True, "The configuration file format is incorrect. Please check.", code=0)))
        self.structure_start_script(get)
        get._ws.send(json.dumps(self.wsResult(True, "The startup script is being constructed...", code=0)))
        get._ws.send(json.dumps(self.wsResult(True, "The necessary configuration files for the project are being written...", code=1)))
        project_id = self.create_site(get)
        if project_id is None:
            self.ws_err_exit(False, 'The website creation failed and it is unable to write data to the database properly. Please try to add it again!', code=2)
        self.set_config(get.project_name)
        get._ws.send(json.dumps(self.wsResult(True, "Configuration file has been written successfully.\r\nStarting the project...", code=1)))
        start_result = self.start_project(get)
        if start_result["status"] != 0 :
            self.ws_err_exit(False, start_result["message"]['result'], code=5)
        import traceback
        # ================ git start ======================
        try:
            if get.get('deploy_type') in ['ssh', 'github']:
                if get.get('deploy_type') == 'ssh':
                    from git_tools import GitTools
                    git_obj = GitTools()

                    # 已clone项目，使用.git导入
                    res = git_obj.get_git_directory(public.to_dict_obj({"site_id": project_id}))
                    if res['status'] != 0:
                        self.ws_err_exit(False,res['message'], code=5)

                    res = res['message']
                    res = git_obj.import_existing_repository(
                        public.to_dict_obj({"site_id": project_id, "repo": res['repo'],
                                            "branch": res['branch'], "key_path": res['key_path'], "project_type":'node'}))
                    if res['status'] != 0:
                        self.ws_err_exit(False, res['message'], code=5)
        except Exception as e:
            print(traceback.format_exc())
            # 失败不删除项目
            self.ws_err_exit(False, public.lang("There was an error while configuring Git tools!"), code=5)
        # ================ git end ======================

        get._ws.send(json.dumps(self.wsResult(True, "Project created successfully!", code=-1)))
        get._ws.close()

    # 2024/7/16 上午9:31 从config_body构造 ecosystem
    def structure_ecosystem_for_config_body(self, get):
        '''
            @name 从config_body构造 ecosystem
        '''
        log_path = os.path.join(self.pm2_logs_path, get.project_name)
        if not os.path.exists(log_path):
            os.makedirs(log_path, 493, True)
        out_file = os.path.join(str(log_path), "out.log")

        if os.path.exists(out_file) and os.path.isfile(out_file):
            public.writeFile(out_file, "")
        err_file = os.path.join(str(log_path), "err.log")
        if os.path.exists(err_file) and os.path.isfile(err_file):
            public.writeFile(err_file, "")

        public.ExecShell("chown -R {user}:{user} {project_cwd}".format(user=get.run_user, project_cwd=log_path))
        public.ExecShell("chmod 755 -R {}".format(log_path))
        public.set_own(out_file, get.run_user, get.run_user)
        public.set_mode(out_file, 755)
        public.set_own(err_file, get.run_user, get.run_user)
        public.set_mode(err_file, 755)

        user_field = "user: '{}',".format(get.run_user)
        cwd_field = 'cwd: "{}",'.format(get.project_cwd)
        out_file_field = 'out_file: "{}",'.format(out_file)
        error_file_field = 'error_file: "{}",'.format(err_file)
        log_date_format_field = 'log_date_format: "YYYY-MM-DD HH:mm:ss",'
        merge_logs_field = 'merge_logs: true,'

        name_re = re.compile(r'name:.*?,')
        name = name_re.search(get.config_body).group()
        get.pm2_name = name.split(":")[1].strip().replace("'", "").replace('"', "").replace(",", "")

        user_re = re.compile(r'user:.*?,')
        cwd_re = re.compile(r'cwd:.*?,')
        out_file_re = re.compile(r'out_file:.*?,')
        error_file_re = re.compile(r'error_file:.*?,')
        log_date_format_re = re.compile(r'log_date_format:.*?,')
        merge_logs_re = re.compile(r'merge_logs:.*?,')

        get.config_body = self.replace_or_add_field(get.config_body, user_re, user_field)
        get.config_body = self.replace_or_add_field(get.config_body, cwd_re, cwd_field)
        get.config_body = self.replace_or_add_field(get.config_body, out_file_re, out_file_field)
        get.config_body = self.replace_or_add_field(get.config_body, error_file_re, error_file_field)
        get.config_body = self.replace_or_add_field(get.config_body, log_date_format_re, log_date_format_field)
        get.ecosystem = self.replace_or_add_field(get.config_body, merge_logs_re, merge_logs_field)

    # 2024/7/15 下午3:19 构造 ecosystem
    def structure_ecosystem(self, get):
        '''
            @name 构造 ecosystem
        '''
        log_path = os.path.join(self.pm2_logs_path, get.project_name)
        if not os.path.exists(log_path):
            os.makedirs(log_path, 493, True)
        out_file = os.path.join(str(log_path), "out.log")
        if os.path.exists(out_file) and os.path.isfile(out_file):
            public.writeFile(out_file, "")
        err_file = os.path.join(str(log_path), "err.log")
        if os.path.exists(err_file) and os.path.isfile(err_file):
            public.writeFile(err_file, "")

        public.ExecShell("chown -R {user}:{user} {project_cwd}".format(user=get.run_user, project_cwd=log_path))
        public.ExecShell("chmod 755 -R {}".format(log_path))
        public.set_own(out_file, get.run_user, get.run_user)
        public.set_mode(out_file, 755)
        public.set_own(err_file, get.run_user, get.run_user)
        public.set_mode(err_file, 755)

        exec_mode = "\"fork\","
        instances = ""
        if get.cluster > 1:
            exec_mode = "\"cluster\","
            instances = "\n            instances: \"{instances}\",".format(instances=get.cluster)

        env = ""
        if get.env != "":
            env = "\n            env: {env},".format(env=json.dumps(dict([i.split("=") for i in get.env.split("\n")])))
        get.ecosystem = '''module.exports = {{
    apps: [
        {{
            name: "{project_name}",
            namespace: "{project_name}",
            max_memory_restart: "{max_memory_restart}",
            user: "{run_user}",
            exec_mode: {exec_mode}{instances}{env}
            cwd: "{project_cwd}",
            script: "{project_file}",
            args: "{project_args}",
            watch: {watch},
            out_file: {out_file},
            error_file: {error_file},
            log_date_format: "YYYY-MM-DD HH:mm:ss",
            merge_logs: true,
            interpreter: "{project_node}",
        }}
    ]
}}'''.format(
            project_name=get.project_name,
            max_memory_restart=get.max_memory_restart,
            run_user=get.run_user,
            exec_mode=exec_mode,
            instances=instances,
            env=env,
            project_cwd=get.project_cwd,
            project_file=get.project_file,
            project_args=get.project_args,
            watch="true" if get.watch else "false",
            out_file="\"{}/out.log\"".format(log_path),
            error_file="\"{}/err.log\"".format(log_path),
            project_node="/www/server/nodejs/{}/bin/node".format(get.nodejs_version),
        )

    # 2024/7/13 上午10:21 构造传统项目的启动脚本
    def structure_start_script(self, get):
        '''
            @name 构造传统项目的启动脚本
        '''
        last_env = self.get_last_env(get.nodejs_version)
        command = '''{last_env}
export NODE_PROJECT_NAME="{project_name}"
export HOME={user_home}
export PM2_HOME={user_home}/.pm2
export LC_ALL=C
export LANG=C
export LANGUAGE=C
cd {project_cwd}
sudo -u {run_user} {pm2_cmd} start {ecosystem_config_file} --name "{project_name}"'''.format(
            last_env=last_env,
            project_name=get.project_name,
            project_cwd=get.project_cwd,
            ecosystem_config_file=get.project_file,
            pm2_cmd=self.pm2_cmd,
            run_user=get.run_user,
            user_home='/root' if get.run_user == 'root' else '/home/' + get.run_user
        )
        get.config_file = get.project_file
        get.config_body = get.ecosystem
        get.project_script = command

    def start_script(self, get):
        '''
            @name 生成强制性启动脚本
        '''
        last_env = self.get_last_env(get.nodejs_version)
        self.set_pm2_cmd(get.nodejs_version)
        node_bin = self.get_node_bin(get.nodejs_version)

        command = '''{last_env}
export NODE_PROJECT_NAME="{project_name}"
export HOME={user_home}
export PM2_HOME={user_home}/.pm2
export LC_ALL=C
export LANG=C
export LANGUAGE=C
cd {project_cwd}

sudo -u {run_user} {pm2_cmd} start {ecosystem_config_file} --name "{project_name}" --interpreter {node_bin}'''.format(
            last_env=last_env,
            project_name=get.project_name,
            project_cwd=get.project_cwd,
            ecosystem_config_file=get.project_file,
            pm2_cmd=self.pm2_cmd,
            run_user=get.run_user,
            node_bin=node_bin,
            user_home='/root' if get.run_user == 'root' else '/home/' + get.run_user
        )
        return command

    # 2024/7/13 上午10:12 启动项目
    def start_project(self, get):
        '''
            @name 启动项目
        '''
        # 检测pm2项目已存在,则先停止
        self.stop_project(get)
        project_find = self.get_project_find(get.project_name)
        if not project_find: return public.return_message(-1, 0, public.lang("The project does not exist."))
        project_find = self.get_project_find(get.project_name)
        if project_find['edate'] != "0000-00-00" and project_find['edate'] < datetime.datetime.today().strftime("%Y-%m-%d"):
            return public.return_message(-1, 0, public.lang('The current project has expired. Please set the project expiration date again.'))

        self._update_project(get.project_name, project_find)
        if not os.path.exists(project_find['path']):
            error_msg = 'The startup failed. The Nodejs project {} does not exist in the running directory {}.'.format(get.project_name, project_find['path'])
            public.WriteLog(self.log_name, error_msg)
            return public.return_message(-1, 0, error_msg)

        # 前置准备
        project_script = project_find['project_config']['project_script'].strip().replace('  ', ' ')
        log_file = "{}/{}.log".format(project_find['project_config']["log_path"], project_find["name"])
        if not project_script: return public.return_message(0, 0, public.lang('No startup script has been configured.'))

        public.writeFile(log_file, '')
        public.ExecShell('chmod 777 {}'.format(log_file))
        # 生成启动脚本
        start_cmd = project_script
        script_file = "{}/{}.sh".format(self.node_run_scripts, get.project_name)
        public.writeFile(script_file, start_cmd)

        # 执行脚本文件
        stdout, stderr = public.ExecShell("bash {}".format(script_file), env=os.environ.copy())
        public.writeFile(log_file, stdout + stderr)

        if stderr:
            return public.return_message(-1, 0, public.lang('Startup failed: {}' , stderr))
        self.start_by_user(project_find["id"])
        return public.return_message(0, 0, public.lang('Startup successful'))

    # 2024/7/12 上午9:58 停止项目
    def stop_project(self, get):
        '''
            @name 停止项目
            @author hwliang<2021-08-09>
            @param get<dict_obj>{
                project_name: string<项目名称>
            }
            @return dict
        '''
        project_find = self.get_project_find(get.project_name)
        if not project_find: return public.return_message(-1, 0, public.lang("The project does not exist."))
        if project_find['edate'] != "0000-00-00" and project_find['edate'] < datetime.datetime.today().strftime("%Y-%m-%d"):
            return public.return_message(-1, 0, public.lang('The current project has expired. Please set the project expiration date again.'))
        project_script = project_find['project_config']['project_script'].strip().replace('  ', ' ')
        project_script = project_script.replace('pm2 start', 'pm2 stop')
        stdout, stderr = public.ExecShell(project_script)
        public.writeFile("{}/{}.log".format(project_find['project_config']["log_path"], project_find["name"]),
                         stdout + stderr)
        if stderr:
            return public.return_message(-1, 0, public.lang('Startup failed: {}' , stderr))
        return public.return_message(0, 0, public.lang('Stop success'))

    # 2024/7/17 上午11:09 重启项目
    def restart_project(self, get):
        '''
            @name 重启项目
            @author hwliang<2021-08-09>
            @param get<dict_obj>{
                project_name: string<项目名称>
            }
            @return
        '''
        project_find = self.get_project_find(get.project_name)
        if project_find:
            if project_find['edate'] != "0000-00-00" and project_find['edate'] < datetime.datetime.today().strftime("%Y-%m-%d"):
                return public.return_message(-1, 0, public.lang('The current project has expired. Please set the project expiration date again.'))
        res = self.stop_project(get)
        if not res['status']: return res
        res = self.start_project(get)
        if not res['status']: return res
        return public.return_message(0, 0, public.lang('Reboot successful'))


