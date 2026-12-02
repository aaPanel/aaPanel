#coding: utf-8
# +-------------------------------------------------------------------
# | aapanel x3
# +-------------------------------------------------------------------
# | Copyright (c) 2015-2016 aapanel(http://www.aapanel.com) All rights reserved.
# +-------------------------------------------------------------------
# | Author: hwliang <hwl@bt.cn>
# +-------------------------------------------------------------------
import json

import os
import psutil
import public
import re
import time

from public.validate import Param

try:
    from BTPanel import session, cache
except:
    pass

class system:
    setupPath = None
    ssh = None
    shell = None
    _disk_category_du_cpu_quota = '25000 100000'

    def __init__(self):
        self.setupPath = public.GetConfigValue('setup_path')

    def GetConcifInfo(self,get=None):
        #取环境配置信息
        if 'config' not in session:
            session['config'] = public.M('config').where("id=?",('1',)).field('webserver,sites_path,backup_path,status,mysql_root').find()
        if 'email' not in session['config']:
            session['config']['email'] = public.M('users').where("id=?",('1',)).getField('email')
        data = {}
        data = session['config']
        data['webserver'] = public.get_webserver()
        #PHP版本
        phpVersions = public.get_php_versions()

        data['php'] = []

        for version in phpVersions:
            tmp = {}
            tmp['setup'] = os.path.exists(self.setupPath + '/php/'+version+'/bin/php')
            if tmp['setup']:
                phpConfig = self.GetPHPConfig(version)
                tmp['version'] = version
                tmp['max'] = phpConfig['max']
                tmp['maxTime'] = phpConfig['maxTime']
                tmp['pathinfo'] = phpConfig['pathinfo']
                tmp['status'] = os.path.exists('/tmp/php-cgi-' + version + '.sock')
                data['php'].append(tmp)

        tmp = {}
        data['webserver'] = public.get_webserver()
        serviceName = {
            'nginx': 'nginx',
            'apache': 'httpd',
            'openlitespeed': 'openlitespeed',
        }.get(data['webserver'], 'nginx')
        tmp['setup'] = False
        phpversion = "54"
        phpport = '888'
        pstatus = False
        pauth = False
        if data['webserver'] == 'nginx':
            tmp['setup'] = os.path.exists(self.setupPath +'/nginx/sbin/nginx')
            configFile = self.setupPath + '/nginx/conf/nginx.conf'
            try:
                if os.path.exists(configFile):
                    conf = public.readFile(configFile)
                    rep = r"listen\s+([0-9]+)\s*;"
                    rtmp = re.search(rep,conf)
                    if rtmp:
                        phpport = rtmp.groups()[0]

                    if conf.find('AUTH_START') != -1: pauth = True
                    if conf.find(self.setupPath + '/stop') == -1: pstatus = True
                    configFile = self.setupPath + '/nginx/conf/enable-php.conf'
                    conf = public.readFile(configFile)
                    rep = r"php-cgi-([0-9]+)\.sock"
                    rtmp = re.search(rep,conf)
                    if rtmp:
                        phpversion = rtmp.groups()[0]
            except:
                pass

        elif data['webserver'] == 'apache':
            tmp['setup'] = os.path.exists(self.setupPath +'/apache/bin/httpd')
            configFile = self.setupPath + '/apache/conf/extra/httpd-vhosts.conf'
            try:
                if os.path.exists(configFile):
                    conf = public.readFile(configFile)
                    rep = r"php-cgi-([0-9]+)\.sock"
                    rtmp = re.search(rep,conf)
                    if rtmp:
                        phpversion = rtmp.groups()[0]
                    rep = "Listen\\s+([0-9]+)\\s*\n"
                    rtmp = re.search(rep,conf)
                    if rtmp:
                        phpport = rtmp.groups()[0]
                    if conf.find('AUTH_START') != -1: pauth = True
                    if conf.find(self.setupPath + '/stop') == -1: pstatus = True
            except:
                pass
        elif data['webserver'] == 'openlitespeed':
            tmp['setup'] = os.path.exists('/usr/local/lsws/bin/lswsctrl')
            configFile = '/usr/local/lsws/bin/lswsctrl'
            try:
                if os.path.exists(configFile):
                    conf = public.readFile('/www/server/panel/vhost/openlitespeed/detail/phpmyadmin.conf')
                    rep = r"/usr/local/lsws/lsphp(\d+)/bin/lsphp"
                    rtmp = re.search(rep,conf)
                    if rtmp:
                        phpversion = rtmp.groups()[0]
                    conf = public.readFile('/www/server/panel/vhost/openlitespeed/listen/888.conf')
                    rep = r"address\s+\*\:(\d+)"
                    rtmp = re.search(rep,conf)
                    if rtmp:
                        phpport = rtmp.groups()[0]
                    if conf.find('AUTH_START') != -1: pauth = True
                    if conf.find(self.setupPath + '/stop') == -1: pstatus = True
            except:
                pass


        tmp['type'] = data['webserver']
        version_file = self.setupPath + '/' + data['webserver'] + '/version.pl'
        if data['webserver'] == 'openlitespeed':
            version_file = '/usr/local/lsws/VERSION'
        tmp['version'] = public.xss_version(public.readFile(version_file))
        tmp['status'] = False
        if serviceName=="nginx":
            mPID=public.readFile("/www/server/nginx/logs/nginx.pid")
            if mPID:
                isStart="ps ax | awk '{ print $1 }' | grep -e \"^"+mPID+"$\""
                result = public.ExecShell(isStart)[0]
                if "running" in result:
                    tmp['status'] = True
        else:
            result=public.ExecShell("/etc/init.d/"+serviceName+" status")[0]
            if result.find('running') != -1: tmp['status'] = True
        data['web'] = tmp

        tmp = {}
        vfile = self.setupPath + '/phpmyadmin/version.pl'
        tmp['version'] = public.xss_version(public.readFile(vfile))
        if tmp['version']: tmp['version'] = tmp['version'].strip()
        tmp['setup'] = os.path.exists(vfile)
        tmp['status'] = pstatus
        tmp['phpversion'] = phpversion.strip()
        tmp['port'] = phpport
        tmp['auth'] = pauth
        data['phpmyadmin'] = tmp

        tmp = {}
        tmp['setup'] = os.path.exists('/etc/init.d/tomcat')
        tmp['status'] = tmp['setup']
        #if public.ExecShell('ps -aux|grep tomcat|grep -v grep')[0] == "": tmp['status'] = False
        tmp['version'] = public.xss_version(public.readFile(self.setupPath + '/tomcat/version.pl'))
        data['tomcat'] = tmp

        tmp = {}
        tmp['setup'] = os.path.exists(self.setupPath +'/mysql/bin/mysql')
        tmp['version'] = public.xss_version(public.readFile(self.setupPath + '/mysql/version.pl'))
        tmp['status'] = os.path.exists('/tmp/mysql.sock')
        data['mysql'] = tmp

        tmp = {}
        tmp['setup'] = os.path.exists(self.setupPath +'/mongodb/bin/mongod')
        tmp['version'] = public.xss_version(public.readFile(self.setupPath + '/mongodb/version.pl'))
        tmp['status'] = os.path.exists('/www/server/mongodb/log/configsvr.pid')
        data['mongodb'] = tmp

        tmp = {}
        tmp['pgsql_manager_setup'] = os.path.exists('/www/server/panel/plugin/pgsql_manager')
        tmp['setup'] = os.path.exists(self.setupPath +'/pgsql/bin/psql')
        tmp['version'] = public.xss_version(public.readFile(self.setupPath + '/pgsql/data/PG_VERSION'))
        tmp['status'] = os.path.exists('/www/server/pgsql/data/postmaster.pid')
        data['pgsql'] = tmp

        tmp = {}
        tmp['setup'] = os.path.exists(self.setupPath +'/redis/runtest')
        tmp['status'] = os.path.exists('/var/run/redis_6379.pid')
        data['redis'] = tmp

        tmp = {}
        tmp['setup'] = os.path.exists('/usr/local/memcached/bin/memcached')
        tmp['status'] = os.path.exists('/var/run/memcached.pid')
        data['memcached'] = tmp

        tmp = {}
        tmp['setup'] = os.path.exists(self.setupPath +'/pure-ftpd/bin/pure-pw')
        tmp['version'] = public.xss_version(public.readFile(self.setupPath + '/pure-ftpd/version.pl'))
        tmp['status'] = os.path.exists('/var/run/pure-ftpd.pid')
        data['pure-ftpd'] = tmp
        data['panel'] = self.GetPanelInfo()
        data['systemdate'] = public.ExecShell('date +"%Y-%m-%d %H:%M:%S %Z %z"')[0].strip();
        data['show_workorder'] = not os.path.exists('data/not_workorder.pl')
        return data

    def GetPanelInfo(self,get=None):
        #取面板配置
        address = public.GetLocalIp()
        try:
            port = public.GetHost(True)
        except:
            port = '7800'
        domain = ''
        if os.path.exists('data/domain.conf'):
           domain = public.readFile('data/domain.conf')

        try:
            listen_port = public.readFile('data/port.pl')
            if int(listen_port) <= 0: listen_port = '7800'
        except:
            listen_port = '7800'
        autoUpdate = ''
        if os.path.exists('data/autoUpdate.pl'): autoUpdate = 'checked';
        limitip = ''
        if os.path.exists('data/limitip.conf'): limitip = public.readFile('data/limitip.conf');
        admin_path = '/'
        if os.path.exists('data/admin_path.pl'): admin_path = public.readFile('data/admin_path.pl').strip()
        # 取面板访问限制地区
        limitarea = {"allow": [], "deny": []}
        if os.path.exists('data/limit_area.json'):
            try:
                limitarea = json.loads(public.readFile('data/limit_area.json'))
            except:
                limitarea = {"allow": [], "deny": []}
        limitarea_status = 'false'
        if os.path.exists('data/limit_area.pl'): limitarea_status = 'true'

        templates = []
        #for template in os.listdir('BTPanel/templates/'):
        #    if os.path.isdir('templates/' + template): templates.append(template);
        template = public.GetConfigValue('template')

        check502 = ''
        if os.path.exists('data/502Task.pl'): check502 = 'checked';

        # 版本ver
        if os.path.exists('data/is_beta.pl'):
            version_type = 'Beta'
        elif os.path.exists('data/panel_pro.pl'):
            version_type = 'PRO'
        else: # 正式版
            version_type = ''
        return {'port': port,'listen_port':listen_port, 'address': address, 'domain': domain, 'auto': autoUpdate, '502': check502, 'limitip': limitip, 'limitarea_status': limitarea_status, 'limitarea': limitarea,
                'templates': templates, 'template': template, 'admin_path': admin_path, 'version_type': version_type}


    def GetPHPConfig(self,version):
        #取PHP配置
        file = self.setupPath + "/php/"+version+"/etc/php.ini"
        phpini = public.readFile(file)
        file = self.setupPath + "/php/"+version+"/etc/php-fpm.conf"
        phpfpm = public.readFile(file)
        data = {}
        try:
            rep = r"upload_max_filesize\s*=\s*([0-9]+)M"
            tmp = re.search(rep,phpini).groups()
            data['max'] = tmp[0]
        except:
            data['max'] = '50'
        try:
            rep = "request_terminate_timeout\\s*=\\s*([0-9]+)\n"
            tmp = re.search(rep,phpfpm).groups()
            data['maxTime'] = tmp[0]
        except:
            data['maxTime'] = 0

        try:
            rep = r"\n;*\s*cgi\.fix_pathinfo\s*=\s*([0-9]+)\s*\n"
            tmp = re.search(rep,phpini).groups()

            if tmp[0] == '1':
                data['pathinfo'] = True
            else:
                data['pathinfo'] = False
        except:
            data['pathinfo'] = False

        return data


    def GetSystemTotal(self,get,interval = 1):
        #取系统统计信息
        data = self.GetMemInfo()['message']
        cpu = self.GetCpuInfo(interval)
        data['cpuNum'] = cpu[1]
        data['cpuRealUsed'] = cpu[0]
        data['time'] = self.GetBootTime()
        data['system'] = self.GetSystemVersion()
        data['isuser'] = public.M('users').where('username=?',('admin',)).count()
        try:
            data['isport'] = public.GetHost(True) == '8888'
        except:data['isport'] = False

        data['version'] = session['version']
        return public.return_message(0,0,data)

    def GetLoadAverage(self,get):
        try:
            c = os.getloadavg()
        except:
            c = [0,0,0]
        data = {}
        data['one'] = float(c[0])
        data['five'] = float(c[1])
        data['fifteen'] = float(c[2])
        data['max'] = psutil.cpu_count() * 2
        data['limit'] = data['max']
        data['safe'] = data['max'] * 0.75
        return data

    def GetAllInfo(self,get):
        data = {}
        data['load_average'] = self.GetLoadAverage(get)
        data['title'] = self.GetTitle()
        data['network'] = self.GetNetWorkApi(get)
        data['cpu'] = self.GetCpuInfo(1)
        data['time'] = self.GetBootTime()
        data['system'] = self.GetSystemVersion()
        data['mem'] = self.GetMemInfo()['message']
        data['version'] = session['version']
        return data

    def GetTitle(self):
        return public.xss_version(public.GetConfigValue('title'))

    def GetSystemVersion(self):
        #取操作系统版本
        key = 'sys_version'
        version = cache.get(key)
        if version: return version
        version = public.get_os_version()
        cache.set(key,version,600)
        return version

    def GetBootTime(self):
        #取系统启动时间
        key = 'sys_time'
        sys_time = cache.get(key)
        if sys_time: return sys_time
        import public,math
        conf = public.readFile('/proc/uptime').split()
        tStr = float(conf[0])
        min = tStr / 60
        hours = min / 60
        days = math.floor(hours / 24)
        hours = math.floor(hours - (days * 24))
        min = math.floor(min - (days * 60 * 24) - (hours * 60))
        # sys_time = "{} Day(s)".format(int(days))
        sys_time = public.lang("{} Day(s)", int(days))
        cache.set(key,sys_time,1800)
        return sys_time
        #return public.getMsg('SYS_BOOT_TIME',(str(int(days)),str(int(hours)),str(int(min))))

    def GetCpuInfo(self,interval = 1):
        #取CPU信息
        cpuCount = psutil.cpu_count()
        cpuNum = psutil.cpu_count(logical=False)
        c_tmp = public.readFile('/proc/cpuinfo')
        d_tmp = re.findall("physical id.+",c_tmp)
        cpuW = len(set(d_tmp))
        used = cache.get('cpu_used_all')
        if used is None:
            used = self.get_cpu_percent_thead(interval)
        else:
            import threading
            p = threading.Thread(target=self.get_cpu_percent_thead,args=(interval,))
            p.daemon = True
            p.start()

        used_all = psutil.cpu_percent(percpu=True)
        cpu_name = public.getCpuType() + " * {}".format(cpuW)

        return used,cpuCount,used_all,cpu_name,cpuNum,cpuW

    def get_cpu_percent_thead(self,interval):
        used = psutil.cpu_percent(interval)
        cache.set('cpu_used_all',used,10)
        return used


    def get_cpu_percent(self):
        percent = 0.00
        old_cpu_time = cache.get('old_cpu_time')
        old_process_time = cache.get('old_process_time')
        if not old_cpu_time:
            old_cpu_time = self.get_cpu_time()
            old_process_time = self.get_process_cpu_time()
            time.sleep(1)
        new_cpu_time = self.get_cpu_time()
        new_process_time = self.get_process_cpu_time()
        try:
            percent = round(100.00 * ((new_process_time - old_process_time) / (new_cpu_time - old_cpu_time)),2)
        except: percent = 0.00
        cache.set('old_cpu_time',new_cpu_time)
        cache.set('old_process_time',new_process_time)
        if percent > 100: percent = 100
        if percent > 0: return percent
        return 0.00

    def get_process_cpu_time(self):
        pids = psutil.pids()
        cpu_time = 0.00
        for pid in pids:
            try:
                cpu_times = psutil.Process(pid).cpu_times()
                for s in cpu_times: cpu_time += s
            except:continue
        return cpu_time

    def get_cpu_time(self):
        cpu_time = 0.00
        cpu_times = psutil.cpu_times()
        for s in cpu_times: cpu_time += s
        return cpu_time

    def GetMemInfo(self,get=None):
        #取内存信息
        skey = 'memInfo'
        memInfo = cache.get(skey)
        if memInfo: return public.return_message(0,0,memInfo)
        mem = psutil.virtual_memory()
        memInfo = {'memTotal':int(mem.total/1024/1024),'memFree':int(mem.free/1024/1024),'memBuffers':int(mem.buffers/1024/1024),'memCached':int(mem.cached/1024/1024)}
        memInfo['memRealUsed'] = memInfo['memTotal'] - memInfo['memFree'] - memInfo['memBuffers'] - memInfo['memCached']
        cache.set(skey,memInfo,60)
        return public.return_message(0,0,memInfo)

    def GetDiskInfo(self,get=None):
        return self.GetDiskInfo2()
        #取磁盘分区信息
        diskIo = psutil.disk_partitions()
        diskInfo = []
        cuts = ['/mnt/cdrom','/boot','/boot/efi','/dev','/dev/shm','/run/lock','/run','/run/shm','/run/user']
        for disk in diskIo:
            if not cuts: continue
            tmp = {}
            tmp['path'] = disk[1]
            tmp['size'] = psutil.disk_usage(disk[1])
            diskInfo.append(tmp)
        return diskInfo

    def GetDiskInfo2(self, human=True):

        #取磁盘分区信息
        key = f'sys_disk_{human}'
        diskInfo = cache.get(key)
        if diskInfo: return diskInfo
        if human:
            temp = public.ExecShell("df -hT -P|grep '/'|grep -v tmpfs|grep -v 'snap/core'|grep -v udev")[0]
        else:
            temp = public.ExecShell("df -T -P|grep '/'|grep -v tmpfs|grep -v 'snap/core'|grep -v udev")[0]
        tempInodes = public.ExecShell("df -i -P|grep '/'|grep -v tmpfs|grep -v 'snap/core'|grep -v udev")[0]
        temp1 = temp.split('\n')
        tempInodes1 = tempInodes.split('\n')
        diskInfo = []
        n = 0
        cuts = ['/mnt/cdrom','/boot','/boot/efi','/dev','/dev/shm','/run/lock','/run','/run/shm','/run/user']
        for tmp in temp1:
            n += 1
            try:
                inodes = tempInodes1[n-1].split()
                disk = re.findall(r"^(.+)\s+([\w\.]+)\s+([\w\.]+)\s+([\w\.]+)\s+([\w\.]+)\s+([\d%]{2,4})\s+(/.{0,100})$",tmp.strip().replace(',','.'))
                if disk: disk = disk[0]
                if len(disk) < 6: continue
                # if disk[2].find('M') != -1: continue
                if disk[2].find('K') != -1: continue
                if len(disk[6].split('/')) > 10: continue
                if disk[6] in cuts: continue
                if str(disk[6]).startswith("/snap"): continue
                if disk[6].find('docker') != -1: continue
                if disk[1].strip() in ['tmpfs']: continue
                arr = {}
                arr['filesystem'] = disk[0].strip()
                arr['type'] = disk[1].strip()
                arr['path'] = disk[6].replace('/usr/local/lighthouse/softwares/btpanel','/www')
                tmp1 = [disk[2],disk[3],disk[4],disk[5]]
                arr['size'] = tmp1
                arr['inodes'] = [inodes[1],inodes[2],inodes[3],inodes[4]]
                diskInfo.append(arr)
            except Exception as ex:
                public.write_log_gettext('Get Info',str(ex))
                continue
        cache.set(key,diskInfo,10)
        return diskInfo

    # 收集四个磁盘分类对应的原始目录列表，供 unit 生成和刷新流程使用
    def _get_disk_category_paths(self):
        # 初始化项目文件、数据库、备份和系统日志四类目录
        path_info = {
            'project_files_size': [],
            'databases_size': [],
            'backups_size': [],
            'system_logs_size': ['/www/wwwlogs','/www/server/panel/logs','/var/log']
        }

        # 从 sites 表读取所有网站根目录
        try:
            sites = public.M('sites').field('path').select()
            for site in sites:
                if site.get('path'): path_info['project_files_size'].append(site['path'])
        except:
            pass

        # 没有网站记录时使用面板提供的默认网站目录作为兜底
        if not path_info['project_files_size']:
            try:
                path_info['project_files_size'].append(public.get_site_path())
            except:
                pass

        # 读取数据库服务实际使用的数据目录
        try:
            path_info['databases_size'] += self._get_database_data_paths()
        except:
            pass

        # 读取备份根目录，读取失败时使用默认路径
        try:
            path_info['backups_size'].append(public.get_backup_path())
        except:
            path_info['backups_size'].append('/www/backup')

        return path_info

    # 返回接口使用的四个分类字段名称
    def _get_disk_category_fields(self):
        return ('project_files_size','databases_size','backups_size','system_logs_size')

    # 按分类目录生成不重叠的统计单元；父目录覆盖子目录时只保留父单元
    def _get_disk_category_units(self,path_info=None):
        path_info = path_info if isinstance(path_info,dict) else self._get_disk_category_paths()
        candidates = []
        for order,category in enumerate(self._get_disk_category_fields()):
            for path in path_info.get(category,[]):
                path = self._format_disk_path(path)
                if path and os.path.exists(path):
                    candidates.append((len(path.rstrip('/')),order,path,category))
        result = []
        for _,_,path,category in sorted(set(candidates)):
            if any(self._is_path_in_mount(path,current['unit_path']) for current in result): continue
            result.append({'category': category,'unit_path': path})
        return result


    # 将输入路径统一转换为绝对、真实、正斜杠格式
    def _format_disk_path(self,path):
        try:
            path = str(path).strip()
            if not path: return ''
            return os.path.abspath(os.path.realpath(path)).replace('\\','/')
        except:
            return ''

    # 判断一个路径是否位于指定挂载点或统计单元目录之下
    def _is_path_in_mount(self,path,mount_path):
        path = self._format_disk_path(path)
        mount_path = self._format_disk_path(mount_path)
        if not path or not mount_path: return False
        if mount_path == '/': return path.startswith('/')
        mount_path = mount_path.rstrip('/')
        return path == mount_path or path.startswith(mount_path + '/')

    # 按挂载点列表找到路径实际归属的挂载点
    def _get_path_mount(self,path,mount_paths):
        for mount_path in mount_paths:
            if self._is_path_in_mount(path,mount_path): return mount_path
        return None

    # 清理数据库配置文件中的注释、引号和相对路径
    def _format_database_config_path(self,path,base_path=''):
        try:
            path = str(path).strip().strip('"\'')
            if not path: return ''
            path = re.split(r'\s+#|\s+;',path,1)[0].strip().strip('"\'')
            if not path: return ''
            if base_path and not os.path.isabs(path): path = os.path.join(base_path,path)
            return path
        except:
            return ''

    # 获取 MySQL 或 MariaDB 的数据目录
    def _get_mysql_data_paths(self):
        paths = []
        try:
            datadir = public.get_mysql_info().get('datadir','')
            datadir = self._format_database_config_path(datadir)
            if datadir: paths.append(datadir)
        except:
            pass
        if not paths: paths.append('/www/server/data')
        return paths

    # 获取 PostgreSQL 的数据目录配置
    def _get_pgsql_data_paths(self):
        paths = []
        try:
            data_directory_file = os.path.join(public.get_setup_path(),'pgsql/data_directory')
            if os.path.isfile(data_directory_file):
                data_directory = public.readFile(data_directory_file)
                data_directory = self._format_database_config_path(data_directory)
                if data_directory: paths.append(data_directory)
            else:
                paths.append(os.path.join(public.get_setup_path(),'pgsql/data'))
        except:
            pass
        return paths

    # 从 MongoDB 配置文件解析 storage.dbPath
    def _get_mongodb_data_paths(self):
        paths = []
        try:
            config_file = os.path.join(public.get_setup_path(),'mongodb/config.conf')
            if not os.path.exists(config_file): return paths
            conf = public.readFile(config_file)
            try:
                import yaml
                config = yaml.safe_load(conf)
                if isinstance(config,dict):
                    storage = config.get('storage',{})
                    if isinstance(storage,dict) and storage.get('dbPath'):
                        db_path = self._format_database_config_path(storage['dbPath'],os.path.dirname(config_file))
                        if db_path: paths.append(db_path)
            except:
                tmp = re.findall(r'(?m)^\s*(?:dbPath|dbpath)\s*:\s*(.+)$',conf)
                if tmp:
                    db_path = self._format_database_config_path(tmp[0],os.path.dirname(config_file))
                    if db_path: paths.append(db_path)
            if not paths:
                tmp = re.findall(r'(?m)^\s*dbpath\s*=\s*(.+)$',conf)
                if tmp:
                    db_path = self._format_database_config_path(tmp[0],os.path.dirname(config_file))
                    if db_path: paths.append(db_path)
        except:
            pass
        return paths

    # 从 Redis 配置文件解析持久化目录
    def _get_redis_data_paths(self):
        paths = []
        try:
            config_file = os.path.join(public.get_setup_path(),'redis/redis.conf')
            if not os.path.exists(config_file): return paths
            conf = public.readFile(config_file)
            tmp = re.findall(r'(?m)^\s*dir\s+(.+)$',conf)
            if tmp:
                redis_dir = self._format_database_config_path(tmp[-1],os.path.dirname(config_file))
                if redis_dir: paths.append(redis_dir)
        except:
            pass
        return paths

    # 汇总 MySQL、PostgreSQL、MongoDB 和 Redis 的数据目录
    def _get_database_data_paths(self):
        paths = []
        for get_paths in (
            self._get_mysql_data_paths,
            self._get_pgsql_data_paths,
            self._get_mongodb_data_paths,
            self._get_redis_data_paths,
        ):
            try:
                paths += get_paths()
            except:
                pass
        return paths

    # 获取对外磁盘分类统计 JSON 文件路径
    def _get_disk_category_result_path(self):
        return os.path.join(public.get_panel_path(),'data/disk_category_stats.json')

    # 获取磁盘分类统计配置文件路径
    def _get_disk_category_config_path(self):
        return os.path.join(public.get_panel_path(),'config/disk_category_stats.json')

    def is_disk_category_stats_enabled(self):
        from BTTask.disk_category_config import stats_enabled
        return stats_enabled(self._get_disk_category_config_path())

    # 保存磁盘分类统计总开关配置
    def set_disk_category_stats_config(self,get):
        enabled = str(getattr(get,'enabled','')).strip().lower()
        if enabled not in ('0','1','false','true'):
            return public.return_message(-1,0,public.lang('enabled must be 0 or 1'))
        try:
            config_path = self._get_disk_category_config_path()
            config = public.read_config('disk_category_stats') if os.path.exists(config_path) else {}
            config['enabled'] = 1 if enabled in ('1','true') else 0
            if not public.save_config('disk_category_stats',config):
                return public.return_message(-1,0,public.lang('Failed to save configuration'))
            return public.return_message(0,0,"Saved successfully!")
        except Exception as ex:
            return public.return_message(-1,0,str(ex))

    # 获取刷新任务使用的互斥锁文件路径
    def _get_disk_category_lock_path(self):
        return os.path.join(public.get_panel_path(),'data/disk_category_stats.lock')

    # 校验磁盘分类 JSON 是否完整、格式正确且覆盖当前磁盘
    def is_disk_category_stats_valid(self,disk_info=None):
        try:
            result_file = self._get_disk_category_result_path()
            if not os.path.exists(result_file): return False
            result = json.loads(public.readFile(result_file))
            if not isinstance(result,dict) or not result: return False
            fields = ('project_files_size','databases_size','backups_size','system_logs_size','other_files_size')
            for mount_path,disk_stats in result.items():
                if not isinstance(mount_path,str) or not mount_path or not isinstance(disk_stats,dict): return False
                last_full_scan_time = disk_stats.get('last_full_scan_time')
                if (not isinstance(last_full_scan_time,int) or isinstance(last_full_scan_time,bool) or
                        last_full_scan_time <= 0): return False
                for field in fields:
                    value = disk_stats.get(field)
                    if not isinstance(value,int) or isinstance(value,bool) or value < 0: return False
                updated_at = disk_stats.get('updated_at')
                if not isinstance(updated_at,str) or not updated_at: return False
                parsed_time = time.strptime(updated_at,'%Y-%m-%d %H:%M:%S')
                if time.strftime('%Y-%m-%d %H:%M:%S',parsed_time) != updated_at: return False
            if disk_info is None: disk_info = self.GetDiskInfo2(False)
            if not disk_info: return False
            for disk in disk_info:
                mount_path = disk.get('path')
                if mount_path and mount_path not in result: return False
            return True
        except:
            return False

    # 为当前磁盘列表创建四分类和 Other Files 的默认结果
    def _get_disk_category_default_stats(self,disk_info):
        stats = {}
        updated_at = time.strftime('%Y-%m-%d %H:%M:%S',time.localtime())
        for disk in disk_info:
            mount_path = disk.get('path')
            if not mount_path: continue
            stats[mount_path] = {
                'project_files_size': 0,
                'databases_size': 0,
                'backups_size': 0,
                'system_logs_size': 0,
                'other_files_size': 0,
                'updated_at': updated_at
            }
        return stats

    # 读取有效的 JSON 结果，并补齐当前磁盘缺少的默认字段
    def _read_disk_category_stats(self,disk_info):
        try:
            result_file = self._get_disk_category_result_path()
            result = json.loads(public.readFile(result_file)) if self.is_disk_category_stats_valid(disk_info) else {}
        except:
            result = {}

        stats = self._get_disk_category_default_stats(disk_info)
        for mount_path in stats:
            current = result.get(mount_path,{})
            if not isinstance(current,dict): current = {}
            if not current:
                # 尚无完整统计基线，返回等待状态，不把占位零值当成真实统计或估算。
                for field in ('project_files_size','databases_size','backups_size','system_logs_size','other_files_size'):
                    stats[mount_path][field] = None
                stats[mount_path]['updated_at'] = ''
                stats[mount_path]['status'] = 'Pending'
                continue
            for field in ('project_files_size','databases_size','backups_size','system_logs_size','other_files_size'):
                if field not in current: continue
                try:
                    stats[mount_path][field] = max(0,int(current.get(field,0)))
                except:
                    pass
            if isinstance(current.get('updated_at'),str) and current.get('updated_at'):
                stats[mount_path]['updated_at'] = current['updated_at']
        return stats

    def _calculate_disk_category_stats(self, disk_info):
        stats = self._get_disk_category_default_stats(disk_info)
        mount_paths = sorted(stats, key=len, reverse=True)
        # Only the nightly task traverses these non-overlapping roots. A scan
        # error must abort the entire snapshot, preserving its previous date.
        for unit in self._get_disk_category_units():
            path = unit['unit_path']
            mount = self._get_path_mount(path, mount_paths)
            if mount is not None:
                stats[mount][unit['category']] += self._get_disk_path_size(path)

        for disk in disk_info:
            mount = disk.get('path')
            if mount in stats:
                classified = sum(stats[mount][field] for field in self._get_disk_category_fields())
                used = int(disk['size'][1]) * 1024
                stats[mount]['other_files_size'] = max(0, used - classified)
        return stats

    # 读取接口使用的磁盘分类结果，不在接口请求中触发刷新
    def _get_disk_category_stats(self,disk_info):
        return self._read_disk_category_stats(disk_info)

    # Scan one unit at a time using the existing low-priority du policy.
    def _get_disk_path_size(self, path):
        cgroup_path = None
        try:
            import shutil
            import subprocess
            command = ['du','-sB1','--apparent-size','--',path]
            # 顺序扫描，降低 CPU 和 IO 优先级，不限制执行时长
            if shutil.which('nice'): command = ['nice','-n','19'] + command
            if shutil.which('ionice'): command = ['ionice','-c','3'] + command
            # 只限制本次 du：每 100ms 最多使用 25ms CPU，设置失败保留 nice/ionice。
            try:
                shell = shutil.which('sh')
                if shell and os.path.isfile('/sys/fs/cgroup/cgroup.controllers'):
                    with open('/sys/fs/cgroup/cgroup.controllers','r') as fp:
                        if 'cpu' not in fp.read().split(): raise OSError('CPU controller unavailable')
                    import tempfile
                    cgroup_path = tempfile.mkdtemp(prefix='disk-category-du-',dir='/sys/fs/cgroup')
                    # CPU controller 未向子组开放时没有 cpu.max，不能仅凭 v2 文件判断可限流。
                    if not (os.path.isfile(os.path.join(cgroup_path,'cpu.max')) and
                            os.path.isfile(os.path.join(cgroup_path,'cgroup.procs'))):
                        raise OSError('CPU quota unavailable')
                    # 实际创建和写入验证权限；只读、未委派或权限不足均沿用 nice/ionice。
                    with open(os.path.join(cgroup_path,'cpu.max'),'w') as fp:
                        fp.write(self._disk_category_du_cpu_quota)
                    # 子进程先加入 cgroup 再 exec，避免限制父任务或使用线程不安全的 preexec_fn。
                    # 加入失败仍执行原命令；路径和命令通过参数传递，不拼接 shell 字符串。
                    command = [shell,'-c',
                               '{ echo "$$" > "$1/cgroup.procs"; } 2>/dev/null || :; shift; exec "$@"',
                               'disk-category-du',cgroup_path] + command
            except:
                pass
            output = subprocess.check_output(command, stderr=subprocess.DEVNULL)
            return int(output.split(None,1)[0])
        finally:
            # check_output 已等待 du 退出；成功、失败都清理本次临时 cgroup。
            if cgroup_path:
                try:
                    os.rmdir(cgroup_path)
                except:
                    try:
                        public.print_log('[Disk category stats] Failed to remove du cgroup [{}]: {}'.format(
                            cgroup_path,public.get_error_info()),'WARNING')
                    except:
                        pass

    def refresh_disk_category_stats(self, scheduled=False):
        import fcntl
        import tempfile

        if not self.is_disk_category_stats_enabled():
            return True
        try:
            with open(self._get_disk_category_lock_path(), 'a+') as lock_file:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if scheduled:
                    # A BT-Task restart during the scheduling window must not
                    # repeatedly rescan a large tree, even if a scan failed.
                    today = time.strftime('%Y-%m-%d')
                    lock_file.seek(0)
                    if lock_file.readline().strip() == today:
                        return True
                    lock_file.seek(0)
                    lock_file.truncate()
                    lock_file.write(today)
                    lock_file.flush()

                disk_info = self.GetDiskInfo2(False)
                if not disk_info:
                    raise ValueError('No disk information available')
                stats = self._calculate_disk_category_stats(disk_info)
                if not stats:
                    raise ValueError('No mount points available')
                completed = int(time.time())
                updated_at = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(completed))
                for fields in stats.values():
                    fields.update(updated_at=updated_at, last_full_scan_time=completed)

                result_path = self._get_disk_category_result_path()
                with tempfile.NamedTemporaryFile(
                    mode='w', dir=os.path.dirname(result_path), delete=False
                ) as output:
                    temp_path = output.name
                    try:
                        json.dump(stats, output)
                        output.flush()
                        os.fsync(output.fileno())
                        os.replace(temp_path, result_path)
                    finally:
                        if os.path.exists(temp_path):
                            os.unlink(temp_path)
                return True
        except Exception:
            public.print_log('[Disk category stats] Refresh failed: {}'.format(public.get_error_info()), 'ERROR')
            return False

    # 读取指定挂载点的磁盘使用报警配置
    def _get_disk_usage_alarm(self,path):
        data = {'usage_alarm_enabled': False,'usage_alarm_threshold': '80%'}
        try:
            filename = os.path.join(public.get_panel_path(),'data/mod_push_data/task.json')
            if not os.path.exists(filename): return data
            task_list = json.loads(public.readFile(filename))
            for task in task_list:
                if task.get('source') != 'system_disk' or task.get('keyword') != path: continue
                task_data = task.get('task_data',{})
                if int(task_data.get('cycle',0)) == 2:
                    data['usage_alarm_enabled'] = bool(task.get('status',False))
                    data['usage_alarm_threshold'] = '{}%'.format(int(task_data.get('count',80)))
                break
        except:
            pass
        return data
    # 根据磁盘使用率和报警阈值计算接口返回状态
    def _get_disk_status(self,disk,alarm_info):
        try:
            if not alarm_info.get('usage_alarm_enabled'): return 'Normal'
            usage = float(str(disk['size'][3]).replace('%',''))
            threshold = float(str(alarm_info.get('usage_alarm_threshold','80%')).replace('%',''))
            if usage >= threshold: return 'Warning'
        except:
            pass
        return 'Normal'
    # 将内部字节数转换为兼容接口的 GB 字符串
    def _format_disk_size(self,size):
        try:
            return '{}G'.format(round(int(size) / 1073741824,2))
        except:
            return '0.0G'

    # 将五类磁盘大小、更新时间和报警字段写入单个磁盘对象
    def _add_disk_category_fields(self,disk,category_stats):
        stats = category_stats.get(disk.get('path'),{})
        alarm_info = self._get_disk_usage_alarm(disk.get('path'))
        pending = not stats or stats.get('status') == 'Pending'
        for field in ('project_files_size','databases_size','backups_size','system_logs_size','other_files_size'):
            disk[field] = None if pending else self._format_disk_size(stats.get(field,0))
        disk['updated_at'] = stats.get('updated_at','')
        # Pending 供前端提示：将在凌晨 2 点完成首次统计。
        disk['status'] = 'Pending' if pending else self._get_disk_status(disk,alarm_info)
        disk['disk_category_stats_enabled'] = self.is_disk_category_stats_enabled()
        disk['usage_alarm_enabled'] = alarm_info['usage_alarm_enabled']
        disk['usage_alarm_threshold'] = alarm_info['usage_alarm_threshold']


    # 获取磁盘IO开销数据
    def get_disk_iostat(self):
        iokey = 'iostat'
        diskio = cache.get(iokey)
        mtime = int(time.time())
        if not diskio:
            diskio = {}
            diskio['info'] = None
            diskio['time'] = mtime
        diskio_1 = diskio['info']
        stime = mtime - diskio['time']
        if not stime: stime = 1
        diskInfo = {}
        diskInfo['ALL'] = {}
        diskInfo['ALL']['read_count'] = 0
        diskInfo['ALL']['write_count'] = 0
        diskInfo['ALL']['read_bytes'] = 0
        diskInfo['ALL']['write_bytes'] = 0
        diskInfo['ALL']['read_time'] = 0
        diskInfo['ALL']['write_time'] = 0
        diskInfo['ALL']['read_merged_count'] = 0
        diskInfo['ALL']['write_merged_count'] = 0
        try:
            if os.path.exists('/proc/diskstats'):
                diskio_2 = psutil.disk_io_counters(perdisk=True)
                if not diskio_1:
                    diskio_1 = diskio_2
                for disk_name in diskio_2.keys():
                    diskInfo[disk_name] = {}
                    diskInfo[disk_name]['read_count']   = int((diskio_2[disk_name].read_count - diskio_1[disk_name].read_count) / stime)
                    diskInfo[disk_name]['write_count']  = int((diskio_2[disk_name].write_count - diskio_1[disk_name].write_count) / stime)
                    diskInfo[disk_name]['read_bytes']   = int((diskio_2[disk_name].read_bytes - diskio_1[disk_name].read_bytes) / stime)
                    diskInfo[disk_name]['write_bytes']  = int((diskio_2[disk_name].write_bytes - diskio_1[disk_name].write_bytes) / stime)
                    diskInfo[disk_name]['read_time']    = int((diskio_2[disk_name].read_time - diskio_1[disk_name].read_time) / stime)
                    diskInfo[disk_name]['write_time']   = int((diskio_2[disk_name].write_time - diskio_1[disk_name].write_time) / stime)
                    diskInfo[disk_name]['read_merged_count'] = int((diskio_2[disk_name].read_merged_count - diskio_1[disk_name].read_merged_count) / stime)
                    diskInfo[disk_name]['write_merged_count'] = int((diskio_2[disk_name].write_merged_count - diskio_1[disk_name].write_merged_count) / stime)

                    diskInfo['ALL']['read_count'] += diskInfo[disk_name]['read_count']
                    diskInfo['ALL']['write_count'] += diskInfo[disk_name]['write_count']
                    diskInfo['ALL']['read_bytes'] += diskInfo[disk_name]['read_bytes']
                    diskInfo['ALL']['write_bytes'] += diskInfo[disk_name]['write_bytes']
                    if diskInfo['ALL']['read_time'] < diskInfo[disk_name]['read_time']:
                        diskInfo['ALL']['read_time'] = diskInfo[disk_name]['read_time']
                    if diskInfo['ALL']['write_time'] < diskInfo[disk_name]['write_time']:
                        diskInfo['ALL']['write_time'] = diskInfo[disk_name]['write_time']
                    diskInfo['ALL']['read_merged_count'] += diskInfo[disk_name]['read_merged_count']
                    diskInfo['ALL']['write_merged_count'] += diskInfo[disk_name]['write_merged_count']

                cache.set(iokey,{'info':diskio_2,'time':mtime})
        except:
            return diskInfo
        return diskInfo


    #清理系统垃圾
    def ClearSystem(self,get):
        count = total = 0
        tmp_total,tmp_count = self.ClearMail()
        count += tmp_count
        total += tmp_total
        tmp_total,tmp_count = self.ClearOther()
        count += tmp_count
        total += tmp_total
        return count,total

    #清理邮件日志
    def ClearMail(self):
        rpath = '/var/spool'
        total = count = 0
        import shutil
        con = ['cron','anacron','mail']
        for d in os.listdir(rpath):
            if d in con: continue
            dpath = rpath + '/' + d
            time.sleep(0.2)
            num = size = 0
            for n in os.listdir(dpath):
                filename = dpath + '/' + n
                fsize = os.path.getsize(filename)
                size += fsize
                if os.path.isdir(filename):
                    shutil.rmtree(filename)
                else:
                    os.remove(filename)
                print('\t\033[1;32m[OK]\033[0m')
                num += 1
            total += size
            count += num
        return total,count

    #清理其它
    def ClearOther(self):
        clearPath = [
                     {'path':'/www/server/panel','find':'testDisk_'},
                     {'path':'/www/wwwlogs','find':'log'},
                     {'path':'/tmp','find':'panelBoot.pl'},
                     {'path':'/www/server/panel/install','find':'.rpm'}
                     ]

        total = count = 0
        for c in clearPath:
            for d in os.listdir(c['path']):
                if d.find(c['find']) == -1: continue
                filename = c['path'] + '/' + d
                if os.path.isdir(filename): continue
                fsize = os.path.getsize(filename)
                total += fsize
                os.remove(filename)
                count += 1
        public.serviceReload()
        filename = '/www/server/nginx/off'
        if os.path.exists(filename): os.remove(filename)
        public.ExecShell('echo > /tmp/panelBoot.pl')
        return total,count

    # 组装系统概览接口；磁盘分类只读取已落盘 JSON，不在请求中刷新或执行 du
    def GetNetWork(self,get=None):
        cache_timeout = 86400
        otime = cache.get("otime")
        ntime = time.time()
        networkInfo = {}
        networkInfo['hostname'] = public.get_hostname()
        networkInfo['reboot_status'] = self.reboot_status()
        networkInfo['network'] = {}
        networkInfo['upTotal'] = 0
        networkInfo['downTotal'] = 0
        networkInfo['up'] = 0
        networkInfo['down'] = 0
        networkInfo['downPackets'] = 0
        networkInfo['upPackets'] = 0

        try:
            networkIo_list = psutil.net_io_counters(pernic = True)

            for net_key in networkIo_list.keys():
                networkIo = networkIo_list[net_key][:4]
                up_key = "{}_up".format(net_key)
                down_key = "{}_down".format(net_key)
                otime_key = "otime"

                if not otime:
                    otime = time.time()

                    cache.set(up_key,networkIo[0],cache_timeout)
                    cache.set(down_key,networkIo[1],cache_timeout)
                    cache.set(otime_key,otime ,cache_timeout)

                networkInfo['network'][net_key] = {}
                up = cache.get(up_key)
                down = cache.get(down_key)
                time_diff = ntime - otime
                if time_diff <= 0:
                    time_diff = 1
                if not up:
                    up = networkIo[0]
                if not down:
                    down = networkIo[1]
                networkInfo['network'][net_key]['upTotal']   = networkIo[0]
                networkInfo['network'][net_key]['downTotal'] = networkIo[1]
                networkInfo['network'][net_key]['up']        = round(float(networkIo[0] -  up) / 1024 / time_diff,2)
                networkInfo['network'][net_key]['down']      = round(float(networkIo[1] - down) / 1024 / time_diff,2)
                networkInfo['network'][net_key]['downPackets'] =networkIo[3]
                networkInfo['network'][net_key]['upPackets']   =networkIo[2]

                networkInfo['upTotal'] += networkInfo['network'][net_key]['upTotal']
                networkInfo['downTotal'] += networkInfo['network'][net_key]['downTotal']
                networkInfo['up'] += networkInfo['network'][net_key]['up']
                networkInfo['down'] += networkInfo['network'][net_key]['down']
                networkInfo['downPackets'] += networkInfo['network'][net_key]['downPackets']
                networkInfo['upPackets'] += networkInfo['network'][net_key]['upPackets']

                cache.set(up_key,networkIo[0],cache_timeout)
                cache.set(down_key,networkIo[1],cache_timeout)
                cache.set(otime_key, time.time(),cache_timeout)
        except:
            networkInfo['network'] = {}
            networkInfo['upTotal'] = 0
            networkInfo['downTotal'] = 0
            networkInfo['up'] = 0
            networkInfo['down'] = 0
            networkInfo['downPackets'] = 0
            networkInfo['upPackets'] = 0


        if get != False:
            # 获取原始磁盘列表
            networkInfo['cpu'] = self.GetCpuInfo(1)
            networkInfo['cpu_times'] = self.get_cpu_times()
            networkInfo['load'] = self.GetLoadAverage(get)
            networkInfo['mem'] = self.GetMemInfo(get)['message']
            networkInfo['version'] = session['version']
            disk_list = []
            raw_disk_list = self.GetDiskInfo2(False)
            disk_category_stats = self._get_disk_category_stats(raw_disk_list)
            # 格式化原有容量字段
            for disk in raw_disk_list:
                if 'path' in disk and disk['path'] == "/sys/firmware/efi/efivars": continue
                disk = disk.copy()
                disk['size'] = list(disk.get('size',[]))
                disk['inodes'] = list(disk.get('inodes',[]))
                self._add_disk_category_fields(disk,disk_category_stats)
                disk['size'].append(int(disk['size'][0]) - (int(disk['size'][1]) + int(disk['size'][2])))  # 计算系统占用
                disk['size'] = list(map(lambda num: f"{round(int(num) / 1048576, 2)}G" if str(num).isdigit() and str(num).find('G') == -1 else num, disk['size']))
                disk['inodes'] = list(map(lambda num: f"{round(int(num) / 1048576, 2)}G" if str(num).isdigit() and str(num).find('G') == -1 else num, disk['inodes']))
                disk_list.append(disk)
            networkInfo['disk'] = disk_list

        networkInfo['title'] = self.GetTitle()
        networkInfo['time'] = self.GetBootTime()
        networkInfo['site_total'] = public.M('sites').count()
        networkInfo['ftp_total'] = public.M('ftps').count()
        networkInfo['database_total'] = public.M('databases').count()
        networkInfo['system'] = self.GetSystemVersion()
        networkInfo['simple_system'] = networkInfo['system'].split(' ')[0] + ' ' + re.search(r'\d+', networkInfo['system']).group()
        networkInfo['installed'] = self.CheckInstalled()
        import panel_ssl_v2 as panelSSL
        user_info = panelSSL.panelSSL().GetUserInfo(None)
        networkInfo['user_info'] = user_info['message']
        networkInfo['user_info']['status'] = user_info['status']
        networkInfo['up'] = round(float(networkInfo['up']),2)
        networkInfo['down'] = round(float(networkInfo['down']),2)
        networkInfo['iostat'] = self.get_disk_iostat()

        return public.return_message(0,0,networkInfo)


    def get_cpu_times(self):
        skey = 'cpu_times'
        data = cache.get(skey)
        if data:return data
        try:
            data = {}
            cpu_times_p  = psutil.cpu_times_percent()
            data['user'] = cpu_times_p.user
            data['nice'] = cpu_times_p.nice
            data['system'] = cpu_times_p.system
            data['idle'] = cpu_times_p.idle
            data['iowait'] = cpu_times_p.iowait
            data['irq'] = cpu_times_p.irq
            data['softirq'] = cpu_times_p.softirq
            data['steal'] = cpu_times_p.steal
            data['guest'] = cpu_times_p.guest
            data['guest_nice'] = cpu_times_p.guest_nice
            data['total_processes'] = 0
            data['active_processes'] = 0
            for pid in psutil.pids():
                try:
                    p = psutil.Process(pid)
                    if p.status() == 'running':
                        data['active_processes'] += 1
                except:
                    continue
                data['total_processes'] += 1

            cache.set(skey,data,60)
        except: return None
        return data




    # 对外 API 入口，统一转发到系统概览接口
    def GetNetWorkApi(self,get=None):
        return self.GetNetWork()

    #检查是否安装任何
    def CheckInstalled(self):
        import os
        path = os.path.join(public.get_panel_path(), 'data', 'guide_marking.pl')
        if os.path.exists(path):
            return True

        # 如果引导页正在安装，即继续弹窗保持同步
        from panel_site_v2 import panelSite
        res_log = panelSite().get_general_progress(public.to_dict_obj({'type': 'guide_page'}))
        if res_log['status'] == 0 and res_log['message'].get('status') == 0:
            return False

        checks = ['nginx','apache','php','pure-ftpd','mysql']
        for name in checks:
            filename = public.GetConfigValue('root_path') + "/server/" + name
            if os.path.exists(filename):
                return True
        return False

    def GetNetWorkOld(self):
        #取网络流量信息
        import time;
        pnet = public.readFile('/proc/net/dev')
        rep = r'([^\s]+):[\s]{0,}(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)'
        pnetall = re.findall(rep,pnet)
        networkInfo = {}
        networkInfo['upTotal'] = networkInfo['downTotal'] = networkInfo['up'] = networkInfo['down'] = networkInfo['downPackets'] = networkInfo['upPackets'] = 0


        for pnetInfo in pnetall:
            if pnetInfo[0] == 'io': continue
            networkInfo['downTotal'] += int(pnetInfo[1])
            networkInfo['downPackets'] += int(pnetInfo[2])
            networkInfo['upTotal'] += int(pnetInfo[9])
            networkInfo['upPackets'] += int(pnetInfo[10])

        cache_timeout = 86400
        otime = cache.get("otime")
        if not otime:
            otime = time.time()
            cache.set('up',networkInfo['upTotal'],cache_timeout)
            cache.set('down',networkInfo['downTotal'],cache_timeout)
            cache.set('otime',otime ,cache_timeout)

        ntime = time.time()
        time_diff = ntime - otime
        if time_diff <= 0:
            time_diff = 1

        tmpDown = networkInfo['downTotal'] - cache.get("down")
        tmpUp = networkInfo['upTotal'] - cache.get("up")
        networkInfo['down'] = str(round(float(tmpDown) / 1024 / time_diff,2))
        networkInfo['up']   = str(round(float(tmpUp) / 1024 / time_diff,2))
        if networkInfo['down'] < 0: networkInfo['down'] = 0
        if networkInfo['up'] < 0: networkInfo['up'] = 0

        otime = time.time()
        cache.set('up',networkInfo['upTotal'],cache_timeout)
        cache.set('down',networkInfo['downTotal'],cache_timeout)
        cache.set('otime',ntime ,cache_timeout)

        networkInfo['cpu'] = self.GetCpuInfo()
        return networkInfo


    #取IO读写信息
    def get_io_info(self,get = None):
        io_disk = psutil.disk_io_counters()
        ioTotal = {}
        ioTotal['write'] = self.get_io_write(io_disk.write_bytes)
        ioTotal['read'] = self.get_io_read(io_disk.read_bytes)
        return ioTotal

    #取IO写
    def get_io_write(self,io_write):
        disk_io_write = 0
        old_io_write = cache.get('io_write')
        if not old_io_write:
            cache.set('io_write',io_write)
            return disk_io_write

        old_io_time = cache.get('io_time')
        new_io_time = time.time()
        if not old_io_time: old_io_time = new_io_time
        io_end = (io_write - old_io_write)
        time_end = (time.time() - old_io_time)
        if io_end > 0:
            if time_end < 1: time_end = 1
            disk_io_write = io_end / time_end
        cache.set('io_write',io_write)
        cache.set('io_time',new_io_time)
        if disk_io_write > 0: return int(disk_io_write)
        return 0

    #取IO读
    def get_io_read(self,io_read):
        disk_io_read = 0
        old_io_read = cache.get('io_read')
        if not old_io_read:
            cache.set('io_read',io_read)
            return disk_io_read
        old_io_time = cache.get('io_time')
        new_io_time = time.time()
        if not old_io_time: old_io_time = new_io_time
        io_end = (io_read - old_io_read)
        time_end = (time.time() - old_io_time)
        if io_end > 0:
            if time_end < 1: time_end = 1
            disk_io_read = io_end / time_end
        cache.set('io_read',io_read)
        if disk_io_read > 0: return int(disk_io_read)
        return 0

    #检查并修复MySQL目录权限
    def __check_mysql_path(self):
        try:
            #获取datadir路径
            mypath = '/etc/my.cnf'
            if not os.path.exists(mypath): return False
            public.set_mode(mypath,644)
            mycnf = public.readFile(mypath)
            tmp = re.findall(r'datadir\s*=\s*(.+)',mycnf)
            if not tmp: return False
            datadir = tmp[0]

            #可以被启动的权限
            accs = ['755','777']

            #处理data目录权限
            mode_info = public.get_mode_and_user(datadir)
            if not mode_info['mode'] in accs or mode_info['user'] != 'mysql':
                public.ExecShell('chmod 755 ' + datadir)
                public.ExecShell('chown -R mysql:mysql ' + datadir)

            #递归处理父目录权限
            datadir = os.path.dirname(datadir)
            while datadir != '/':
                if datadir == '/': break
                mode_info = public.get_mode_and_user(datadir)
                if not mode_info['mode'] in accs:
                    public.ExecShell('chmod 755 ' + datadir)
                datadir = os.path.dirname(datadir)
        except: pass

    @staticmethod
    def _operate_manual_flag(get) -> None:
        alarm_services = [
            'nginx', 'apache', 'httpd', 'openlitespeed',
            'mysqld', 'mongodb', 'redis', 'memcache',
            'pure-ftpd',
        ]
        if get.name in alarm_services:
            from script.restart_services import manual_flag
            name_map = {
                "mysqld": "mysql",
                "httpd": "apache",
            }
            server_name = name_map[get.name] if name_map.get(get.name) else get.name
            manual_flag(server_name=server_name, open_=get.type)

    def ServiceAdmin(self,get=None):
        # 校验参数
        try:
            get.validate([
                Param('name').String(),
                Param('type').String(),
            ], [
                public.validate.trim_filter(),
            ])
        except Exception as ex:
            public.print_log("error info: {}".format(ex))
            return public.return_message(-1, 0, str(ex))
        # 提前执行Daemon服务标记
        self._operate_manual_flag(get)
        #服务管理
        if get.name == "mysql": # 使用规范服务名
            get.name = "mysqld" # 兼容旧代码

        if get.name == 'mysqld':
            public.CheckMyCnf()
            self.__check_mysql_path()

        if get.name.find('webserver') != -1:
            get.name = public.get_webserver()

        # 各种特殊处理兼容, 提前return

        if get.name == 'fail2ban':
            try:
                public.sys_path_append("plugin/fail2ban")
                from plugin.fail2ban.fail2ban_main import fail2ban_main
                res = fail2ban_main().set_fail2ban_status(get)
                if res.get("status") is True:
                    return public.return_message(0, 0, public.lang("Executed successfully!"))
                return public.return_message(-1, 0, res.get("msg", "Service stop failed!"))
            except Exception as e:
                public.print_log("error info: {}".format(e))
                return public.return_message(-1, 0, str(e))

        if get.name == 'phpmyadmin':
            import ajax_v2
            get.status = 'True'
            ajax_v2.ajax().setPHPMyAdmin(get)
            return public.return_message(0, 0, public.lang("Executed successfully!"))

        if get.name == 'pdns':
            try:
                from ssl_dnsV2.dns_manager import DnsManager
                DnsManager().change_service_status(service_name="pdns", status=get.type)
                return public.return_message(0, 0, public.lang("Executed successfully!"))
            except Exception as e:
                public.print_log("error info: {}".format(e))
                return public.return_message(-1, 0, str(e))

        if get.name == 'openlitespeed':
            if get.type == 'stop':
                public.ExecShell('rm -f /tmp/lshttpd/*.sock* && /usr/local/lsws/bin/lswsctrl stop')
            elif get.type == 'start':
                public.ExecShell('rm -f /tmp/lshttpd/*.sock* && /usr/local/lsws/bin/lswsctrl start')
            elif get.type == 'restart':
                public.ExecShell('rm -f /tmp/lshttpd/*.sock* && /usr/local/lsws/bin/lswsctrl restart')
            else:
                public.ExecShell("/usr/local/lsws/bin/lswsctrl reload")
            return public.return_message(0, 0, public.lang("Executed successfully!"))

        #检查httpd配置文件
        if get.name == 'apache' or get.name == 'httpd':
            get.name = 'httpd'
            if not os.path.exists(self.setupPath+'/apache/bin/apachectl'): return public.return_message(-1, 0, public.lang("Execution failed, check if Apache installed"))
            vhostPath = self.setupPath + '/panel/vhost/apache'
            if not os.path.exists(vhostPath):
                public.ExecShell('mkdir ' + vhostPath)
                public.ExecShell('/etc/init.d/httpd start')

            if get.type == 'start':
                public.ExecShell('/etc/init.d/httpd stop')
                self.kill_port()

            result = public.ExecShell('ulimit -n 8192 ; ' + self.setupPath+'/apache/bin/apachectl -t')
            if result[1].find('Syntax OK') == -1:
                public.write_log_gettext("Software manager",'Execution failed: {}', (str(result),))
                return public.return_message(-1,0,f"Apache rule configuration error: <br><a style='color:red;'>{result[1].replace('\n','<br>')}</a>")

            if get.type == 'restart':
                public.ExecShell('pkill -9 httpd')
                public.ExecShell('/etc/init.d/httpd start')
                time.sleep(0.5)
                public.ExecShell('/etc/init.d/v-httpd restart')
                time.sleep(0.5)

        #检查nginx配置文件
        elif get.name == 'nginx':
            vhostPath = self.setupPath + '/panel/vhost/rewrite'
            if not os.path.exists(vhostPath): public.ExecShell('mkdir ' + vhostPath)
            if not os.path.exists("/dev/shm/nginx-cache/wp"):
                public.ExecShell('mkdir -p /dev/shm/nginx-cache/wp && chown -R www.www /dev/shm/nginx-cache')
            vhostPath = self.setupPath + '/panel/vhost/nginx'
            if not os.path.exists(vhostPath):
                public.ExecShell('mkdir ' + vhostPath)
                public.ExecShell('/etc/init.d/nginx start')

            result = public.ExecShell('ulimit -n 8192 ; '+self.setupPath+'/nginx/sbin/nginx -t -c '+self.setupPath+'/nginx/conf/nginx.conf')
            if result[1].find('perserver') != -1:
                limit = self.setupPath + '/nginx/conf/nginx.conf'
                nginxConf = public.readFile(limit)
                limitConf = "limit_conn_zone $binary_remote_addr zone=perip:10m;\n\t\tlimit_conn_zone $server_name zone=perserver:10m;"
                nginxConf = nginxConf.replace("#limit_conn_zone $binary_remote_addr zone=perip:10m;",limitConf)
                public.writeFile(limit,nginxConf)
                public.ExecShell('/etc/init.d/nginx start')
                return public.return_message(0, 0, public.lang("Configuration file mismatch caused by reinstalling Nginx fixed"))

            if result[1].find('proxy') != -1:
                import panelSite
                panelSite.panelSite().CheckProxy(get)
                public.ExecShell('/etc/init.d/nginx start')
                return public.return_message(0, 0, public.lang("Configuration file mismatch caused by reinstalling Nginx fixed"))

            #return result
            if result[1].find('successful') == -1:
                public.write_log_gettext("Software manager",'Execution failed: {}', (str(result),))
                return public.return_message(-1,0,"Nginx rule configuration error: <br><a style='color:red;'>{}</a>".format(result[1].replace("\n",'<br>'),))

            if get.type == 'start':
                self.kill_port()
                time.sleep(0.5)
        if get.name == 'redis':
            redis_init = '/etc/init.d/redis'
            if os.path.exists(redis_init):
                init_body = public.ReadFile(redis_init)
                if init_body.find('pkill -9 redis') == -1:
                    public.ExecShell("wget -O " + redis_init + " " + public.get_url() + '/init/redis.init')
                    public.ExecShell("chmod +x " + redis_init)

        #执行
        execStr = "/etc/init.d/"+get.name+" "+get.type
        if execStr == '/etc/init.d/pure-ftpd reload': execStr = self.setupPath+'/pure-ftpd/bin/pure-pw mkdb '+self.setupPath+'/pure-ftpd/etc/pureftpd.pdb'
        if execStr == '/etc/init.d/pure-ftpd start': public.ExecShell('pkill -9 pure-ftpd')
        if execStr == '/etc/init.d/tomcat reload': execStr = '/etc/init.d/tomcat stop && /etc/init.d/tomcat start'
        if execStr == '/etc/init.d/tomcat restart': execStr = '/etc/init.d/tomcat stop && /etc/init.d/tomcat start'

        if get.name != 'mysqld':
            result = public.ExecShell(execStr)
        else:
            public.ExecShell(execStr)
            result = []
            result.append('')
            result.append('')

        if result[1].find('nginx.pid') != -1:
            public.ExecShell('pkill -9 nginx && sleep 1')
            public.ExecShell('/etc/init.d/nginx start')
        if get.type != 'test':
            public.write_log_gettext("Software manager", 'Executed successfully [{}]!',(execStr,))

        if get.type != 'stop':
            n = 0
            num = 5
            while not self.check_service_status(get.name):
                time.sleep(0.5)
                n += 1
                if n > num: break

            if not self.check_service_status(get.name):
                if len(result[1]) > 1 and get.name != 'pure-ftpd' and get.name != 'redis':
                    return public.return_message(-1,0, '<p>failed to activate: <p>' + result[1].replace('\n','<br>'))
                else:
                    return public.return_message(-1, 0, public.lang("{} service failed to start", get.name))
        else:
            if self.check_service_status(get.name):
                return public.return_message(-1, 0, public.lang("Service stop failed!"))

        return public.return_message(0, 0, public.lang("Executed successfully!"))

    def check_service_status(self,name):
        '''
            @name 检查服务管理状态
            @author hwliang
            @param name<string> 服务名称
            @return bool
        '''
        if name in ['mysqld','mariadbd']:
            return public.is_mysql_process_exists()
        elif name == 'redis':
            return public.is_redis_process_exists()
        elif name == 'pure-ftpd':
            return public.is_pure_ftpd_process_exists()
        elif name.find('php-fpm') != -1:
            return public.is_php_fpm_process_exists(name)
        elif name == 'nginx':
            return public.is_nginx_process_exists()
        elif name in ['httpd','apache']:
            return public.is_httpd_process_exists()
        elif name == 'memcached':
            return public.is_memcached_process_exists()
        elif name == 'mongodb':
            return public.is_mongodb_process_exists()
        elif name == 'pgsql':
            return public.is_process_exists_by_exe('/www/server/pgsql/bin/postgres')
        else:
            return True

    def RestartServer(self,get):
        if not public.IsRestart(): return public.return_message(-1, 0, public.lang("Please run the program when all install tasks finished!"))
        public.ExecShell("sync && init 6 &")
        return public.return_message(0, 0, public.lang("Command sent successfully!"))

    def kill_port(self):
        public.ExecShell('pkill -9 httpd')
        public.ExecShell('pkill -9 nginx')
        public.ExecShell("kill -9 $(lsof -i :80|grep LISTEN|awk '{print $2}')")
        return True

    #释放内存
    def ReMemory(self,get):
        public.ExecShell('sync')
        scriptFile = 'script/rememory.sh'
        if not os.path.exists(scriptFile):
            public.downloadFile(public.GetConfigValue('home') + '/script/rememory.sh',scriptFile)
        public.ExecShell("/bin/bash " + self.setupPath + '/panel/' + scriptFile)
        return self.GetMemInfo()

    #重启面板
    def ReWeb(self,get):
        # 校验参数
        try:
            get.validate([
                Param('toUpdate').String(),
            ], [
                public.validate.trim_filter(),
            ])
        except Exception as ex:
            public.print_log("error info: {}".format(ex))
            return public.return_message(-1, 0, str(ex))

        public.ExecShell("/etc/init.d/bt start")
        public.writeFile('data/restart.pl','True')
        # 重启面板 默认开启系统监控
        # public.writeFile('data/control.conf', '30')
        return public.return_message(0, 0, public.lang("Panel restarted"))

    # todo 弃用, fun repair_panel 代替
    #修复面板
    def RepPanel(self,get):
        # 校验参数
        try:
            get.validate([
                Param('toUpdate').String(),
            ], [
                public.validate.trim_filter(),
            ])
        except Exception as ex:
            public.print_log("error info: {}".format(ex))
            return public.return_message(-1, 0, str(ex))

        public.writeFile('data/js_random.pl','1')
        public.ExecShell("wget --no-check-certificate -O update.sh " + public.get_url() + "/install/update_panel_en.sh && bash update.sh")
        self.ReWeb(None)
        return public.return_message(0,0,True)

    #升级到专业版
    def UpdatePro(self,get):
        public.ExecShell("wget --no-check-certificate -O update.sh " + public.get_url() + "/install/update_panel_en.sh && bash update.sh")
        self.ReWeb(None)
        return True

    # ============== New 更新,修复面板 ======================
    @staticmethod
    def _has_py313() -> bool:
        import subprocess
        code = "import sys, urllib3, _sqlite3; print('%d.%d' % (sys.version_info.major, sys.version_info.minor))"
        now_env = os.path.join(public.get_panel_path(), "pyenv/bin/python3")
        pre_env = os.path.join(public.get_panel_path(), "pyenv313/bin/python3")
        for env in (now_env, pre_env):
            if not os.path.exists(env):
                continue
            try:
                ver = subprocess.check_output([env, "-c", code], text=True)
                if ver.strip() == "3.13":
                    return True
            except:
                pass
        return False
    
    @staticmethod
    def _normalize_version(version_str: str):
        try:
            tmp = version_str.split(".")
            if len(tmp) < 3:
                tmp += [0] * (3 - len(tmp))
            return int(tmp[0]), int(tmp[1]), int(tmp[2])
        except:
            return 0, 0, 0

    def _get_plugin_for_py313(self):
        config_file = os.path.join(public.get_panel_path(), "data/py313_plugins.json")
        m_time = 0
        if os.path.exists(config_file):
            m_time = os.path.getmtime(config_file)

        if m_time < time.time() - 3600:
            public.downloadFile('{}/install/update/py313_plugins.json'.format(public.get_url()), config_file)

        try:
            data = json.loads(public.readFile(config_file))
        except:
            data = []

        plugins = []
        plugin_path = os.path.join(public.get_panel_path(), "plugin")
        for i in data:
            if_file = os.path.join(plugin_path, i["name"], "info.json")
            if not os.path.exists(if_file):
                continue
            try:
                info = json.loads(public.readFile(if_file))
                lv = self._normalize_version(info.get("versions", "99.99"))
                nv = self._normalize_version(i.get("version", "0.0"))
                if lv < nv:
                    i["local_version"] = info["versions"]
                    plugins.append(i)
            except:
                continue
        plugins.sort(key=lambda x: x["level"])
        return  plugins

    def repair_panel(self, get):
        # ajax_v2 RepPanel
        ...

    def upgrade_panel(self, get):
        # ajax_v2 UpdatePanel
        ...

    def get_upgrade_log(self,get):
        """
        @name 获取更新日志
        """
        logPath = '/tmp/upgrade_panel.log'
        if not os.path.exists(logPath):
            return public.success_v2('')

        logs = public.GetNumLines(logPath, 1000)
        try:
            # 适配旧版的日志
            return json.loads(logs)
        except:
            pass

        if logs.find('Success: Panel updated successfully') != -1:
            return public.success_v2(
                {"msg": public.lang("aaPanel Update Successfully!"), "data": logs}
            )

        return public.success_v2(logs)

    def mark_reboot_read(self, get):
        import os
        status_file = '{}/data/reboot_notification.json'.format(public.get_panel_path())

        if not os.path.exists(status_file):
            return public.return_message(0, 0, public.lang("No reboot record found."))


        try:
            reboot_notification = public.readFile(status_file)
            if not reboot_notification.strip():
                data = {
                    "last_reboot_time": int(psutil.boot_time()),
                    "status": 1 }
            else:
                data = json.loads(reboot_notification)
                data['status'] = 1
            public.writeFile(status_file, json.dumps(data, ensure_ascii=False, indent=2))
            return public.return_message(0, 0, public.lang("Marked as read."))

        except Exception as e:
            return public.return_message(-1, 0, str(e))

    def reboot_status(self):
        """
        检查系统重启状态
        1. 如果是首次访问，记录当前 boot time
        2. 如果 boot time 发生显著变化（>3分钟），说明系统可能重启了，更新状态为未读
        3. 返回最后重启时间和读取状态
        """
        status_file = '{}/data/reboot_notification.json'.format(public.get_panel_path())

        reboot_status = {
            "last_reboot_time": 0,
            "status": 1
        }
        current_boot_time = int(psutil.boot_time())
        if not os.path.exists(status_file):
            initial_data = {
                "last_reboot_time": current_boot_time,
                "status": 1
            }
            try:
                public.writeFile(status_file, json.dumps(initial_data))
            except Exception as e:
                print(f"Failed to create reboot status file: {e}")
            return initial_data

        try:
            reboot_notification = public.readFile(status_file)
            if not reboot_notification or not str(reboot_notification).strip():
                data = {"last_reboot_time": current_boot_time, "status": 1}
                public.writeFile(status_file, json.dumps(data))
                return data
            data = json.loads(reboot_notification)
            last_recorded_time = data.get("last_reboot_time", 0)
            last_status = data.get("status", 1)


            if last_recorded_time > 0:
                diff = abs(current_boot_time - last_recorded_time)
                if diff > 60 * 3:
                    # 认定为系统重启 标记为未读
                    new_data = {
                        "last_reboot_time": current_boot_time,
                        "status": 0
                    }
                    try:
                        public.writeFile(status_file, json.dumps(new_data))
                        reboot_status.update(new_data)
                        return reboot_status
                    except Exception as e:
                        print(f"Failed to update reboot notification: {e}")
                elif diff > 0:  # 有变化才写入
                    new_data = {
                        "last_reboot_time": current_boot_time,
                        "status": last_status if last_status == 0 else 1
                    }
                    try:
                        public.writeFile(status_file, json.dumps(new_data))
                        reboot_status.update(new_data)
                        return reboot_status
                    except Exception as e:
                        print(f"Failed to update boot time (drift): {e}")

            reboot_status["last_reboot_time"] = last_recorded_time
            reboot_status["status"] = last_status

        except Exception as e:
            print(f"Error reading reboot status: {e}")

        return reboot_status
