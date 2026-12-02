#coding: utf-8
# +-------------------------------------------------------------------
# | aaPanel
# +-------------------------------------------------------------------
# | Copyright (c) 2015-2016 aaPanel(www.aapanel.com) All rights reserved.
# +-------------------------------------------------------------------
# | Author: hwliang <hwl@aapanel.com>
# +-------------------------------------------------------------------
import sys,os,re,time,json,shlex
from datetime import datetime, timedelta

import requests

if not 'class/' in sys.path:
    sys.path.insert(0,'class/')
import db,public,panelMysql
import json
import public
from public.validate import Param

try:
    from BTPanel import cache
except:
    cache = None

class data:
    __ERROR_COUNT = 0
    #自定义排序字段
    __SORT_DATA = ['site_ssl','php_version','backup_count']
    DB_MySQL = None
    web_server = None
    setupPath = '/www/server'
    siteorder_path = '/www/server/panel/data/siteorder.pl'
    limit_path = '/www/server/panel/data/limit.pl'

    # 删除排序记录
    def del_sorted(self, get):
        public.ExecShell("rm -rf {}".format(self.siteorder_path))
        return public.returnMsg(True, public.lang("Clear sorting successfully"))


    '''
     * 设置备注信息
     * @param String _GET['tab'] 数据库表名
     * @param String _GET['id'] 条件ID
     * @return Bool
    '''
    def setPs(self,get):
        # 校验参数
        try:
            get.validate([
                Param('table').Require().String(),
                Param('ps').Require().String(),
                Param('id').Require().Integer(),
            ], [
                public.validate.trim_filter(),
            ])
        except Exception as ex:
            public.print_log("error info: {}".format(ex))
            return public.return_message(-1, 0, str(ex))

        id = get.id
        get.ps = public.xssencode2(get.ps)
        if public.M(get.table).where("id=?",(id,)).setField('ps',get.ps):
            # public.get_msg_gettext(True, public.lang("Setup successfully!"))
            return public.return_message(0, 0, public.lang("Setup successfully"))
        # public.get_msg_gettext(False, public.lang("Failed to modify"))
        return public.return_message(-1, 0, public.lang("Failed to modify"))

    #端口扫描
    def CheckPort(self,port):
        import socket
        localIP = '127.0.0.1'
        temp = {}
        temp['port'] = port
        temp['local'] = True
        try:
            s = socket.socket()
            s.settimeout(0.01)
            s.connect((localIP,port))
            s.close()
        except:
            temp['local'] = False

        result = 0
        if temp['local']: result +=2
        return result

    # 转换时间
    def strf_date(self, sdate):
        return time.strftime('%Y-%m-%d', time.strptime(sdate, '%Y%m%d%H%M%S'))

    def get_cert_end(self,pem_file):
        try:
            import OpenSSL
            result = {}
            x509 = OpenSSL.crypto.load_certificate(
                OpenSSL.crypto.FILETYPE_PEM, public.readFile(pem_file))
            # 取产品名称
            issuer = x509.get_issuer()
            result['issuer'] = ''
            if hasattr(issuer, 'CN'):
                result['issuer'] = issuer.CN
            if not result['issuer']:
                is_key = [b'0', '0']
                issue_comp = issuer.get_components()
                if len(issue_comp) == 1:
                    is_key = [b'CN', 'CN']
                for iss in issue_comp:
                    if iss[0] in is_key:
                        result['issuer'] = iss[1].decode()
                        break
            # 取到期时间
            result['notAfter'] = self.strf_date(
                bytes.decode(x509.get_notAfter())[:-1])
            # 取申请时间
            result['notBefore'] = self.strf_date(
                bytes.decode(x509.get_notBefore())[:-1])
            # 取可选名称
            result['dns'] = []
            for i in range(x509.get_extension_count()):
                s_name = x509.get_extension(i)
                if s_name.get_short_name() in [b'subjectAltName', 'subjectAltName']:
                    s_dns = str(s_name).split(',')
                    for d in s_dns:
                        result['dns'].append(d.split(':')[1])
            subject = x509.get_subject().get_components()
            # 取主要认证名称
            if len(subject) == 1:
                result['subject'] = subject[0][1].decode()
            else:
                result['subject'] = result['dns'][0]
            return result
        except:
            return public.get_cert_data(pem_file)


    def get_site_ssl_info(self,siteName):
        try:
            s_file = 'vhost/nginx/{}.conf'.format(siteName)
            is_apache = False
            if not os.path.exists(s_file):
                s_file = 'vhost/apache/{}.conf'.format(siteName)
                is_apache = True

            if not os.path.exists(s_file):
                return -1

            s_conf = public.readFile(s_file)
            if not s_conf: return -1
            ssl_file = None
            if is_apache:
                if s_conf.find('SSLCertificateFile') == -1:
                    return -1
                s_tmp = re.findall(r"SSLCertificateFile\s+(.+\.pem)",s_conf)
                if not s_tmp: return -1
                ssl_file = s_tmp[0]
            else:
                if s_conf.find('ssl_certificate') == -1:
                    return -1
                s_tmp = re.findall(r"ssl_certificate\s+(.+\.pem);",s_conf)
                if not s_tmp: return -1
                ssl_file = s_tmp[0]
            ssl_info = self.get_cert_end(ssl_file)
            if not ssl_info: return -1
            ssl_info['endtime'] = int(int(time.mktime(time.strptime(ssl_info['notAfter'], "%Y-%m-%d")) - time.time()) / 86400)
            return ssl_info
        except: return -1
        #return "{}:{}".format(ssl_info['issuer'],ssl_info['notAfter'])

    # 查询网站对应的PHP版本
    def get_php_version(self, siteName):
        try:

            if not self.web_server:
                self.web_server = public.get_webserver()

            detail = 'detail/' if self.web_server == 'openlitespeed' else ''
            sub = ''
            if '/' in siteName:
                parent_site_name = public.get_parent_site_name(siteName)
                if parent_site_name:
                    siteName = parent_site_name[0] + '/' + parent_site_name[1]
                sub = 'sub_dir/'

            conf_path = f"{self.setupPath}/panel/vhost/{self.web_server}/{detail}{sub}{siteName}.conf"
            conf = public.readFile(conf_path.replace('//', '/'))

            if self.web_server == 'nginx':
                rep = r"enable-php-(\w{2,5})[-\w]*\.conf"
            elif self.web_server == 'apache':
                rep = r"php-cgi-(\w{2,5})\.sock"
            else:
                rep = r"path\s*/usr/local/lsws/lsphp(\d+)/bin/lsphp"
            tmp = re.search(rep,conf).groups()
            if tmp[0] == '00':
                return 'Static'
            if tmp[0] == 'other':
                return 'Other'

            return tmp[0][0] + '.' + tmp[0][1]
        except:
            return 'Static'

    def map_to_list(self,map_obj):
        try:
            if type(map_obj) != list and type(map_obj) != str: map_obj = list(map_obj)
            return map_obj
        except: return []

    def get_database_size(self,databaseName):
        try:
            if not self.DB_MySQL:self.DB_MySQL = panelMysql.panelMysql()
            db_size = self.map_to_list(self.DB_MySQL.query("select sum(DATA_LENGTH)+sum(INDEX_LENGTH) from information_schema.tables  where table_schema='{}'".format(databaseName)))[0][0]
            if not db_size: return 0
            return int(db_size)
        except:
            return 0

    def get_site_quota(self,path):
        '''
            @name 获取网站目录配额信息
            @author hwliang<2022-02-15>
            @param path<string> 网站目录
            @return dict
        '''
        res = {
            "used": 0,
            "size": 0,
            "quota_push": {
                "size": 0,
                "used": 0,
            },
            "quota_storage": {
                "size": 0,
                "used": 0,
            }
        }
        try:
            from projectModelV2.quotaModel import main
            quota_info = main().get_quota_path(path)

            if isinstance(quota_info, dict):
                res.update(quota_info)
                res['size'] = int(quota_info['quota_push']['size']) + int(quota_info['quota_storage']['size'])
                return res
            return res
        except:
            # from traceback import format_exc
            # public.print_log(format_exc())
            return res
        #最新版本v2版本
        # try:
        #     from projectModelV2.quotaModel import main
        #     quota_info =  main().get_quota_path(path)
        #     if isinstance(quota_info,dict):
        #         return quota_info
        #     return res
        # except: return res

    def get_database_quota(self,db_name):
        '''
            @name 获取网站目录配额信息
            @author hwliang<2022-02-15>
            @param path<string> 网站目录
            @return dict
        '''
        res = {
            "used": 0,
            "size": 0,
            "quota_push": {
                "size": 0,
                "used": 0,
            },
            "quota_storage": {
                "size": 0,
                "used": 0,
            }
        }
        try:
            from projectModelV2.quotaModel import main
            quota_info = main().get_quota_mysql(db_name)

            if isinstance(quota_info, dict):
                res.update(quota_info)
                res['size'] = int(quota_info['quota_push']['size']) + int(quota_info['quota_storage']['size'])
                return res

            return res
        except:
            return res
        #最新版本v2版本
        # try:
        #     from projectModelV2.quotaModel import main
        #     quota_info = main().get_quota_mysql(db_name)
        #     if isinstance(quota_info,dict):
        #         return quota_info
        #     return res
        # except: return res

    # 获取php默认备份配置
    def get_php_backup_config(self):
        config_file = "/www/server/panel/data/php_backup_config.json"
        default = {'bak_type': "file", 'bak_local': "local", 'bak_remote': ""}
        try:
            if os.path.exists(config_file):
                conf = json.loads(public.readFile(config_file))
                default['bak_type'] = conf.get('bak_type', "file")
                default['bak_local'] = conf.get('bak_local', "local")
                default['bak_remote'] = conf.get('bak_remote', "")
        except Exception:
            pass
        return default

    def _safe_rows(self, rows):
        """
            @name 归一化 db.Sql 查询结果
            @desc db.Sql 出错时返回 "error: xxx" 字符串而非抛异常，
                  这里统一转成空列表并记录日志，避免下游对字符串做下标操作
        """
        if isinstance(rows, list):
            return rows
        if rows:
            public.print_log("GetSql select failed: {}".format(rows))
        return []

    def _ensure_sites_rname(self):
        """
            @name 确保 sites 表存在 rname 列
        """
        try:
            cols = public.M('sites').query("PRAGMA table_info(sites)", ())
            # 查询失败返回 error 字符串；表不存在返回空列表
            if not isinstance(cols, list) or not cols:
                return
            for c in cols:
                if isinstance(c, (list, tuple)) and len(c) > 1 and c[1] == 'rname':
                    return
        except Exception:
            return
        # execute 失败(如列已存在)仅返回 error 字符串，不会抛异常，幂等安全
        public.M('sites').execute("ALTER TABLE 'sites' ADD 'rname' text DEFAULT ''", ())

    '''
     * 取数据列表
     * @param String _GET['tab'] 数据库表名
     * @param Int _GET['count'] 每页的数据行数
     * @param Int _GET['p'] 分页号  要取第几页数据
     * @return Json  page.分页数 , count.总行数   data.取回的数据
    '''
    def getData(self, get):

        # 校验参数
        try:
            get.validate([
                Param('table').Require().String(),
                Param('search').String(),
                Param('limit').Integer(),
                Param('p').Integer(),
                Param('type').String(),
                Param('project_type'),
            ], [
                public.validate.trim_filter(),
            ])
        except Exception as ex:
            public.print_log("error info: {}".format(ex))
            return public.return_message(-1, 0, str(ex))

        # 网站列表用到 rname 字段 先确保表内已有 rname 列
        if get.table == 'sites':
            self._ensure_sites_rname()
        # 先检查tasks表内是否有 install_status、message字段
        if get.table == 'tasks':
            data = public.M('tasks').find()
            if not isinstance(data, dict):
                return public.return_message(0, 0, "No data available")
            if 'install_status' not in data.keys():
                public.M('tasks').execute("ALTER TABLE 'tasks' ADD 'install_status' INTEGER DEFAULT 1", ())
            if 'message' not in data.keys():
                public.M('tasks').execute("ALTER TABLE 'tasks' ADD 'message' TEXT DEFAULT ''", ())
        table = get.table
        data = self.GetSql(get)
        # get.list 场景 GetSql 直接返回列表
        if isinstance(data, list):
            return public.return_message(0, 0, data)
        SQL = public.M(table)
        user_Data = self.get_user_power()
        if user_Data != 'all' and table in ['sites', 'databases', 'ftps']:
            data['data'] = [i for i in data['data'] if str(i['id']) in user_Data.get(table, [])]
        try:
            # table = get.table
            # data = self.GetSql(get)
            # SQL = public.M(table)
            if table == 'backup':
                import os
                backup_path = public.M('config').where('id=?',(1,)).getField('backup_path')
                for i in range(len(data['data'])):
                    if data['data'][i]['size'] == 0:
                        if os.path.exists(data['data'][i]['filename']):
                            data['data'][i]['size'] = os.path.getsize(data['data'][i]['filename'])
                    else:
                        if not os.path.exists(data['data'][i]['filename']):
                            if (data['data'][i]['filename'].find('/www/') != -1 or data['data'][i]['filename'].find(backup_path) != -1) and data['data'][i]['filename'][0] == '/' and data['data'][i]['filename'].find('|') == -1:
                                data['data'][i]['size'] = 0
                                data['data'][i]['ps'] = '文件不存在'
                    if data['data'][i]['ps'] in ['','无']:
                        if data['data'][i]['name'][:3] == 'db_' or (data['data'][i]['name'][:4] == 'web_' and data['data'][i]['name'][-7:] == '.tar.gz'):
                            data['data'][i]['ps'] = '自动备份'
                        else:
                            data['data'][i]['ps'] = '手动备份'

                    if data['data'][i]['backup_type'] != 1:
                        data['data'][i]['backup_type'] = 0

                    #判断本地文件是否存在，以确定能否下载
                    bak_method = data['data'][i]['filename'].split('|')
                    if len(bak_method) == 3:
                        data['data'][i]['bak_method'] = bak_method[1]
                    else:
                        data['data'][i]['bak_method'] = 'local'

                    data['data'][i]['local']=data['data'][i]['filename'].split('|')[0]
                    data['data'][i]['localexist']=0 if os.path.isfile(data['data'][i]['local']) else 1

                bak_config = self.get_php_backup_config()
                data['bak_type'] = bak_config.get('bak_type')
                data['bak_local'] = bak_config.get('bak_local')
                data['bak_remote'] = bak_config.get('bak_remote')
            elif table == 'sites' or table == 'databases':
                type = '0'
                site_ids=[]
                if table == 'databases':
                    type = '1'

                for i in range(len(data['data'])):
                    #将data['data'][i]['id']添加到site_ids列表中
                    site_ids.append(data['data'][i]['id'])
                    if table == 'databases': data['data'][i]['conn_config'] = json.loads(data['data'][i]['conn_config'])
                    data['data'][i]['quota'] = self.get_database_quota(data['data'][i]['name'])
                try:
                    # 兼容wp备份时间，转换格式
                    if get.get('project_type','') == 'WP2':
                        backup_records = public.S('wordpress_backups').where_in('s_id', site_ids).group('s_id').field(
                            's_id', 'count(*) as cnt', 'max(bak_time) as last_backup_time').select()
                        backup_info_map = {}
                        for record in backup_records:
                            s_id = record['s_id']
                            last_backup_time = record['last_backup_time']
                            if isinstance(last_backup_time, (int, float)):
                                formatted_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last_backup_time))
                            else:
                                try:
                                    formatted_time = last_backup_time.strftime("%Y-%m-%d %H:%M:%S")
                                except Exception:
                                    formatted_time = ''
                            formatted_record = {
                                's_id': s_id,
                                'cnt': record['cnt'],
                                'last_backup_time': formatted_time
                            }

                            # 添加到映射表
                            backup_info_map[s_id] = formatted_record
                    else:
                        backup_info_map = {j['pid']: j for j in public.S('backup').where_in('pid', site_ids).where("type", type).group('pid').field('pid','count(*) as cnt','max(addtime) as last_backup_time').select()}
                except Exception as e:
                    backup_info_map = {}

                for i in range(len(data['data'])): data['data'][i]['backup_count'] = backup_info_map.get(data['data'][i]['id'], {}).get("cnt", 0)

                if table == 'sites':
                    if get.get('project_type','') == 'WP2':
                        # 检测类型表，是否正确
                        import one_key_wp_v2
                        ok, msg = one_key_wp_v2.checklist_fields()
                        if not ok and msg== "no such table: wordpress_onekey":
                            return public.return_message(0, 0, msg)
                        elif not ok:
                            return public.return_message(-1, 0, msg)

                    # 获取网站类型
                    if get.get('site_type', ''):
                        site_sql = public.M("wordpress_onekey").select()
                        site_type = public.M("wp_site_types").where('`id` = ?', (get.get('site_type', ''),)).find()
                        filtered_data = []

                    # 加载网站图标
                    import os
                    multi_webservice_status = public.get_multi_webservice_status()
                    webservice = public.get_webserver()
                    nginx_b64_path = public.image_to_base64(os.path.join(public.get_panel_path(), "BTPanel/static/img/soft_ico/ico-nginx.png"))
                    apache_b64_path = public.image_to_base64(os.path.join(public.get_panel_path(), "BTPanel/static/img/apache.png"))
                    ols_b64_path = public.image_to_base64(os.path.join(public.get_panel_path(), "BTPanel/static/img/soft_ico/ico-openlitespeed.png"))

                    # 按流量排序
                    re_data = None
                    if get.get('re_order'):
                        re_data =  self.get_site_request(public.to_dict_obj({'site_type':'PHP'}))
                        if re_data['status'] == 0:
                            re_data = re_data['message']

                    for i in range(len(data['data'])):
                        # 添加流量排序
                        if re_data:
                            if data["data"][i]['name'] in re_data:
                                data['data'][i]['re_total'] = re_data[data["data"][i]['name']]['total']['request']
                            else:
                                data['data'][i]['re_total'] = 0

                        data["data"][i]["last_backup_time"] = backup_info_map.get(data['data'][i]['id'], {}).get("last_backup_time", "")

                        data['data'][i]['domain'] = SQL.table('domain').where("pid=?",(data['data'][i]['id'],)).count()
                        # data['data'][i]['ssl'] = self.get_site_ssl_info(data['data'][i]['name'])

                        ssl_info = self.get_site_ssl_info(data['data'][i]['name'])
                        data['data'][i]['ssl'] = ssl_info
                        data['data'][i]['site_ssl'] = ssl_info['endtime'] if ssl_info != -1 else -1

                        data['data'][i]['php_version'] = self.get_php_version(data['data'][i]['name'])
                        data['data'][i]['attack'] = self.get_analysis(get,data['data'][i])
                        data['data'][i]['project_type'] = SQL.table('sites').where('id=?',(data['data'][i]['id'])).field('project_type').find()['project_type']
                        data['data'][i]['ps']=data['data'][i]['ps'].replace("For panel Lets Encrypt certificate","For panel Let's Encrypt certificate",1)
                        if data['data'][i]['project_type'] in ['WP', 'WP2']:
                            import one_key_wp
                            one_key_wp_obj = one_key_wp.one_key_wp()
                            data['data'][i]['cache_status'] = False
                            data['data'][i]['wp_version'] = '0.0.0'
                            try:
                                data['data'][i]['cache_status'] = one_key_wp_obj.get_cache_status(data['data'][i]['id'])
                                data['data'][i]['wp_version'] = one_key_wp_obj.get_wp_version(data['data'][i]['id'])
                            except:
                                pass
                            data['data'][i]['login_url'] = '/v2/wp/login/{}'.format(data['data'][i]['id'])


                            if data['data'][i]['project_type'] == 'WP2':
                                from wp_toolkit import wpbackup
                                data['data'][i]['backup_count'] = wpbackup(data['data'][i]['id']).backup_count()
                                wordpress_scan_path = "/www/server/panel/data/wordpress_wp_scan.json"
                                data['data'][i]['scan']={"last_time": 0,"vulnerabilities": 0,"status": True}
                                import os
                                if os.path.exists(wordpress_scan_path):
                                    try:
                                        wordpress_scan_info = json.loads(public.readFile(wordpress_scan_path))
                                        if data['data'][i]['path'] in wordpress_scan_info:
                                            data['data'][i]['scan'] = wordpress_scan_info[data['data'][i]['path']]
                                    except:
                                        pass

                        if not data['data'][i]['status'] in ['0','1',0,1]:
                            data['data'][i]['status'] = '1'
                        data['data'][i]['quota'] = self.get_site_quota(data['data'][i]['path'])
                        site1 = SQL.table('sites').where('id=?', (data['data'][i]['id'])).find()
                        if isinstance(site1, dict) and 'rname' in site1:
                            data['data'][i]['rname'] = \
                            SQL.table('sites').where('id=?', (data['data'][i]['id'])).field('rname').find()['rname']
                        if not data['data'][i].get('rname', ''):
                            data['data'][i]['rname'] = data['data'][i]['name']
                        data["net_flow_info"] = {}

                        # 网站图标
                        data['data'][i]['ico']=""
                        try:
                            import os
                            ico_b64_path = os.path.join(public.get_panel_path(), "data/site_favs", data['data'][i]['name'] + ".b64")

                            default = public.readFile(ico_b64_path) if os.path.exists(ico_b64_path) else ''

                            if multi_webservice_status:
                                if default:
                                    data['data'][i]['ico'] = default
                                elif 'apache' == data['data'][i]['service_type']:
                                    data['data'][i]['ico'] = apache_b64_path
                                elif 'nginx' == data['data'][i]['service_type'] or not data['data'][i]['service_type']:
                                    data['data'][i]['ico'] = nginx_b64_path
                                elif 'openlitespeed' == data['data'][i]['service_type']:
                                    data['data'][i]['ico'] = ols_b64_path
                                else:
                                    data['data'][i]['ico'] = default
                            else:
                                if default:
                                    data['data'][i]['ico'] = default
                                elif webservice == 'nginx':
                                    data['data'][i]['ico'] = nginx_b64_path
                                elif webservice == 'apache':
                                    data['data'][i]['ico'] = apache_b64_path
                                elif webservice == 'openlitespeed':
                                    data['data'][i]['ico'] = ols_b64_path
                                else:
                                    data['data'][i]['ico'] = default

                            # 判断是否启动类型筛选，启动后为数据添加类型
                            if get.get('site_type', ''):
                                for type_ in site_sql:
                                    if data['data'][i]['id'] == type_['s_id'] and site_type['name'] == type_[
                                        'site_type']:
                                        data['data'][i]['site_type'] = type_['site_type']
                                        filtered_data.append(data['data'][i])

                        except:
                            public.print_log(public.get_error_info())
                    # try:
                    #     net_flow_json_info = json.loads(public.readFile(net_flow_json_file))
                    #     data["net_flow_info"] = net_flow_json_info
                    # except Exception:
                    #     data["net_flow_info"] = {}

                    # 判断是否进行了类型筛选
                    if get.get('site_type', ''):
                        data['data'] = filtered_data

                    if get.get('re_order') and re_data:
                        if get.get('re_order') == 'desc':
                            data['data'] = sorted(data['data'], key=lambda x: x["re_total"], reverse=True)
                        else:
                            data['data']  = sorted(data['data'], key=lambda x: x["re_total"])

            elif table == 'firewall':
                for i in range(len(data['data'])):
                    if data['data'][i]['port'].find(':') != -1 or data['data'][i]['port'].find('.') != -1 or data['data'][i]['port'].find('-') != -1:
                        data['data'][i]['status'] = -1
                    else:
                        data['data'][i]['status'] = self.CheckPort(int(data['data'][i]['port']))

            elif table == 'ftps':
                 for i in range(len(data['data'])):
                     data['data'][i]['quota'] = self.get_site_quota(data['data'][i]['path'])

            try:
                for _find in data['data']:
                    _keys = _find.keys()
                    for _key in _keys:
                        _find[_key] = public.xsssec(_find[_key])
            except:
                pass

            #返回
            res = self.get_sort_data(data)
            return public.return_message(0, 0, res)
        except:
            res = public.get_error_info()
            # return public.get_error_info()
            return public.return_message(0, 0, res)
            
    def get_data_list(self, get):

            try:
                self.check_and_add_stop_column()
                if get.table == 'sites':
                    if not hasattr(get, 'order'):
                        if os.path.exists(self.siteorder_path):
                            order = public.readFile(self.siteorder_path)
                            if order.split(' ')[0] in self.__SORT_DATA:
                                get.order = order
                    else:
                        public.writeFile(self.siteorder_path, get.order)
                    if not hasattr(get, 'limit') or get.limit == '' or int(get.limit) == 0:
                        try:
                            if os.path.exists(self.limit_path):
                                get.limit = int(public.readFile(self.limit_path))
                            else:
                                get.limit = 20
                        except:
                            get.limit = 20
                    else:
                        public.writeFile(self.limit_path, get.limit)
                if not hasattr(get, 'order'):
                    get.order = 'addtime desc'
                get = self._get_args(get)
                try:
                    s_list = self.func_models(get, 'get_data_where')
                except:
                    s_list = []

                where_sql, params = self.get_where(get, s_list)
                data = self.get_page_data(get, where_sql, params)
                get.data_list = data['data']
                try:
                    data['data'] = self.func_models(get, 'get_data_list')
                except :
                    print(traceback.format_exc())
                if get.table == 'sites':
                    if isinstance(data, dict):
                        file_path = os.path.join(public.get_panel_path(), "data/sort_list.json")
                        if os.path.exists(file_path):
                            sort_list_raw = public.readFile(file_path)
                            sort_list = json.loads(sort_list_raw)
                            sort_list_int = [int(item) for item in sort_list["list"]]

                            for i in range(len(data['data'])):
                                if int(data['data'][i]['id']) in sort_list_int:
                                    data['data'][i]['sort'] = 1
                                else:
                                    data['data'][i]['sort'] = 0

                            top_list = sort_list["list"]
                            if top_list:
                                top_list = top_list[::-1]
                            top_data = [item for item in data["data"] if str(item['id']) in top_list]
                            data1 = [item for item in data["data"] if str(item['id']) not in top_list]
                            top_data.sort(key=lambda x: top_list.index(str(x['id'])))
                            data['data'] = top_data + data1
                public.set_search_history(get.table, get.search_key, get.search)  # 记录搜索历史
                # 字段排序
                data = self.get_sort_data(data)
                if 'type_id' in get:
                    type_id=int(get['type_id'])
                    if type_id:
                        filtered_data = []
                        target_type_id = type_id
                        # print(data['data'])
                        for item in data['data']:
                            if item.get('type_id') == target_type_id:
                                filtered_data.append(item)
                        data['data'] = filtered_data
                    if get.get("db_type",""):
                        if  type_id < 0:
                            filtered_data = []
                            target_type_id = type_id
                            for item in data['data']:
                                if item.get('type_id') == target_type_id:
                                    filtered_data.append(item)
                            data['data'] = filtered_data
                return data
            except:
                return traceback.format_exc()


    # 获取用户权限列表
    def get_user_power(self, get=None):
        user_Data = 'all'
        try:
            uid = session.get('uid')
            if uid != 1 and uid:
                plugin_path = '/www/server/panel/plugin/users'
                if os.path.exists(plugin_path):
                    user_authority = os.path.join(plugin_path, 'authority')
                    if os.path.exists(user_authority):
                        if os.path.exists(os.path.join(user_authority, str(uid))):
                            try:
                                data = json.loads(self._decrypt(public.ReadFile(os.path.join(user_authority, str(uid)))))
                                if data['role'] == 'administrator':
                                    user_Data = 'all'
                                else:
                                    user_Data = json.loads(self._decrypt(public.ReadFile(os.path.join(user_authority, str(uid) + '.data'))))
                            except:
                                user_Data = {}
                        else:
                            user_Data = {}
        except:
            pass
        return user_Data


    def get_sort_data(self,data):
        """
        @获取自定义排序数据
        @param data: 数据
        """
        if 'plist' in data:
            plist = data['plist']
            o_list = plist['order'].split(' ')

            reverse = False
            sort_key = o_list[0].strip()

            if o_list[1].strip()  == 'desc':
                reverse = True

            if sort_key in ['site_ssl']:
                for info in data['data']:
                    if type(info['ssl']) == int:
                        info[sort_key] = info['ssl']
                    else:
                        try:
                           info[sort_key] = info['ssl']['endtime']
                        except :
                           info[sort_key] = ''

            data['data'] = sorted(data['data'],key=lambda x:x[sort_key],reverse=reverse)
            data['data'] = data['data'][plist['shift']: plist['shift'] + plist['row']]
        return data

    '''
     * 取数据库行
     * @param String _GET['tab'] 数据库表名
     * @param Int _GET['id'] 索引ID
     * @return Json
    '''
    def getFind(self,get):
        tableName = get.table
        id = get.id
        field = self.GetField(get.table)
        SQL = public.M(tableName)
        where = "id=?"
        find = SQL.where(where,(id,)).field(field).find()
        try:
            _keys = find.keys()
            for _key in _keys:
                find[_key] = public.xsssec(find[_key])
        except:
            pass
        return find


    '''
     * 取字段值
     * @param String _GET['tab'] 数据库表名
     * @param String _GET['key'] 字段
     * @param String _GET['id'] 条件ID
     * @return String
    '''
    def getKey(self,get):

        # 校验参数
        try:
            get.validate([
                Param('table').Require().String(),
                Param('key').Require().String(),
                Param('id').Require().Integer(),
            ], [
                public.validate.trim_filter(),
            ])
        except Exception as ex:
            public.print_log("error info: {}".format(ex))
            return public.return_message(-1, 0, str(ex))

        tableName = get.table
        keyName = get.key
        id = get.id
        SQL = db.Sql().table(tableName)
        where = "id=?"
        result = SQL.where(where,(id,)).getField(keyName)
        if result is None:
            return public.return_message(-1, 0, None)
        res = result
        if isinstance(result, str):
            res = public.xsssec(result)

        return public.return_message(0, 0, res)


    '''
     * 获取数据与分页
     * @param string table 表
     * @param string where 查询条件
     * @param int limit 每页行数
     * @param mixed result 定义分页数据结构
     * @return array
    '''
    def GetSql(self,get,result = '1,2,3,4,5,8'):
        #判断前端是否传入参数
        order = 'id desc'
        if hasattr(get,'order'):
            # 验证参数格式
            if re.match(r"^[\w\s\-\.]+$",get.order):
                order = get.order

        search_key = 'get_list'
        limit = 20
        if hasattr(get,'limit'):
            limit = int(get.limit)
            if limit < 1: limit = 20

        if hasattr(get,'result'):
            # 验证参数格式
            if re.match(r"^[\d\,]+$",get.result):
                result = get.result

        SQL = db.Sql()
        data = {}
        #取查询条件
        where = ''
        search = ''
        param = ()
        if hasattr(get,'search'):
            search = get.search
            if sys.version_info[0] == 2: get.search = get.search.encode('utf-8')
            where,param = self.GetWhere(get.table,get.search)
            if get.table == 'backup':
                where += " and type='{}'".format(int(get.type))

            if get.table == 'sites' and get.search:
                conditions = ''
                if '_' in get.search:
                    cs = ''
                    for i in get.search:
                        if i == '_':
                            cs += '/_'
                        else:
                            cs += i
                    get.search = cs
                    conditions = " escape '/'"
                pid = SQL.table('domain').where("name LIKE ?{}".format(conditions),("%{}%".format(get.search),)).getField('pid')
                if pid:
                    if where:
                        where += " or id=" + str(pid)
                    else:
                        where += "id=" + str(pid)

        if get.table == 'sites':
            search_key = 'php'

            # 额外对 project_type 字段做处理
            if 'project_type' in get:
                extra_where = "`project_type` = '{}'".format(get.project_type)
                if where:
                    where = r"({}) AND {}".format(where, extra_where)
                else:
                    where = extra_where
            else:
                extra_where = "`project_type` IN ('PHP', 'WP')"
                if where:
                    where = r"({}) AND {}".format(where, extra_where)
                else:
                    where = extra_where

            if hasattr(get,'type'):
                if get.type != '-1':
                    where += " AND type_id={}".format(int(get.type))

        if get.table == 'databases':
            if hasattr(get,'db_type'):
                if where:
                    where += " AND db_type='{}'".format(int(get.db_type))
                else:
                    where = "db_type='{}'".format(int(get.db_type))
            if hasattr(get,'sid'):
                if where:
                    where += " AND sid='{}'".format(int(get.sid))
                else:
                    where = "sid='{}'".format(int(get.sid))

            if where:
                where += " and type='MySQL'"
            else:
                where = 'type = "MySQL"'

        field = self.GetField(get.table)
        #实例化数据库对象

        public.set_search_history(get.table,search_key,search)  #记录搜索历史

        #是否直接返回所有列表
        if hasattr(get,'list'):
            return self._safe_rows(SQL.table(get.table).where(where,param).field(field).order(order).select())

        #取总行数
        count = SQL.table(get.table).where(where,param).count()
        #get.uri = get
        #包含分页类
        import page
        #实例化分页类
        page = page.Page()

        info = {}
        info['count'] = count
        info['row']   = limit

        info['p'] = 1
        if hasattr(get,'p'):
            info['p']     = int(get['p'])
            if info['p'] <1: info['p'] = 1

        try:
            from flask import request
            info['uri']   = public.url_encode(request.full_path)
        except:
            info['uri'] = ''
        info['return_js'] = ''
        if hasattr(get,'tojs'):
            if re.match(r"^[\w\.\-]+$",get.tojs):
                info['return_js']   = get.tojs

        data['where'] = where

        #获取分页数据
        data['page'] = page.GetPage(info,result)
        #取出数据
        #data['data'] = SQL.table(get.table).where(where,param).order(order).field(field).limit(str(page.SHIFT)+','+str(page.ROW)).select()

        o_list = order.split(' ')
        if o_list[0] in self.__SORT_DATA:
            data['data'] = self._safe_rows(SQL.table(get.table).where(where,param).field(field).select())
            data['plist'] = {'shift':page.SHIFT,'row':page.ROW,'order':order}
        else:
            data['data'] = self._safe_rows(SQL.table(get.table).where(where,param).order(order).field(field).limit(str(page.SHIFT)+','+str(page.ROW)).select())      #取出数据

        data['search_history'] =  public.get_search_history(get.table,search_key)

        return data

    #获取条件
    def GetWhere(self,tableName,search):
        if not search: return "",()

        if type(search) == bytes: search = search.encode('utf-8').strip()
        try:
            search = re.search(r"[\w\x80-\xff\.\_\-]+",search).group()
        except:
            return '',()
        conditions = ''
        if '_' in search:
            cs = ''
            for i in search:
                if i == '_':
                    cs += '/_'
                else:
                    cs += i
            search = cs
            conditions = " escape '/'"
        wheres = {
            'sites': ("name LIKE ?{} OR rname LIKE ?{} OR ps LIKE ?{}".format(conditions, conditions, conditions), ('%' + search + '%', '%' + search + '%', '%' + search + '%')),
            'ftps': ("name LIKE ? OR ps LIKE ?{}".format(conditions), ('%' + search + '%', '%' + search + '%')),
            'databases': (
                "(name LIKE ? {} OR ps LIKE ?{})".format(conditions, conditions),
                ("%" + search + "%", "%" + search + "%")),
            'crontab': ("name LIKE ?{}".format(conditions), ('%' + (search) + '%')),
            'logs': ("username=? OR type LIKE ?{} OR log LIKE ?{}".format(conditions, conditions),
                     (search, '%' + search + '%', '%' + search + '%')),
            'backup'    :   ("pid=?",(search,)),
            'users'     :   ("id='?' OR username=?",(search,search)),
            'domain'    :   ("pid=? OR name=?",(search,search)),
            'tasks'     :   ("status=? OR type=?",(search,search)),
            }

        # wheres = {
        #     'sites'     :   ("name LIKE ? OR ps LIKE ?",('%'+search+'%','%'+search+'%')),
        #     'ftps'      :   ("name LIKE ? OR ps LIKE ?",('%'+search+'%','%'+search+'%')),
        #     'databases' :   ("(name LIKE ? OR ps LIKE ?)",("%"+search+"%","%"+search+"%")),
        #     'logs'      :   ("username=? OR type LIKE ? OR log LIKE ?",(search,'%'+search+'%','%'+search+'%')),
        #     'backup'    :   ("pid=?",(search,)),
        #     'users'     :   ("id='?' OR username=?",(search,search)),
        #     'domain'    :   ("pid=? OR name=?",(search,search)),
        #     'tasks'     :   ("status=? OR type=?",(search,search)),
        #     }

        try:
            return wheres[tableName]
        except:
            return '',()

    # 获取返回的字段
    def GetField(self,tableName):
        fields = {
            'sites'     :   "id,name,path,status,ps,addtime,edate,service_type",
            'ftps'      :   "id,pid,name,password,status,ps,addtime,path",
            'databases' :   "id,sid,pid,name,username,password,accept,ps,addtime,db_type,conn_config",
            'logs'      :   "id,uid,username,type,log,addtime",
            'backup'    :   "id,pid,name,filename,addtime,size,ps,backup_type",
            'users'     :   "id,username,phone,email,login_ip,login_time",
            'firewall'  :   "id,port,ps,addtime",
            'domain'    :   "id,pid,name,port,addtime",
            'tasks'     :   "id,name,type,status,addtime,start,end,install_status"
            }
        try:
            return fields[tableName]
        except:
            return ''

    def get_analysis(self,get,i):
        import log_analysis
        get.path = '/www/wwwlogs/{}.log'.format(i['name'])
        get.action = 'get_result'
        data = log_analysis.log_analysis().get_result(get)
        return int(data['php']) + int(data['san']) + int(data['sql']) + int(data['xss'])




    def get_date_range(self,
        start_date: str = None,
        end_date: str = None,
        date_format: str = "%Y-%m-%d"
    ) -> list[str]:
        """
        根据起止日期获取日期列表，支持指定日期格式
        
        参数:
            start_date: 开始日期字符串（格式与date_format一致，默认None表示end_date往前推29天）
            end_date: 结束日期字符串（格式与date_format一致，默认None表示今天）
            date_format: 日期字符串格式（默认"%Y-%m-%d"）
        
        返回:
            日期字符串列表（按从end_date到start_date的顺序排列，包含两端日期）
        
        异常:
            ValueError: 日期格式错误或start_date晚于end_date
        """
        # 处理默认结束日期（默认为今天）
        if end_date is None:
            end_date_obj = datetime.now().date()
        else:
            try:
                end_date_obj = datetime.strptime(end_date, date_format).date()
            except ValueError:
                raise ValueError(f"结束日期格式错误，应为{date_format}")
        
        # 处理默认开始日期（默认是结束日期往前推29天，共30天）
        if start_date is None:
            start_date_obj = end_date_obj - timedelta(days=29)
        else:
            try:
                start_date_obj = datetime.strptime(start_date, date_format).date()
            except ValueError:
                raise ValueError(f"开始日期格式错误，应为{date_format}")
        
        # 校验日期逻辑（开始日期不能晚于结束日期）
        if start_date_obj > end_date_obj:
            raise ValueError(f"开始日期({start_date})不能晚于结束日期({end_date})")
        
        # 生成日期列表（从start_date递增到end_date，自然从小到大）
        date_list = []
        current_date = start_date_obj  # 从开始日期开始
        while current_date <= end_date_obj:  # 循环到结束日期为止
            date_list.append(current_date.strftime(date_format))
            current_date += timedelta(days=1)  # 日期递增
        
        return date_list



    def get_site_data(self,
        base_dir: str,
        site_name: str,
        date_list: list[str]
    ) -> dict[str, any]:
        """
        获取单个站点的统计数据
        
        参数:
            base_dir: 基础数据目录
            site_name: 站点名称
            date_list: 日期列表（YYYY-MM-DD格式）
        
        返回:
            包含list和total的站点数据字典
        """
        site_dir = os.path.join(base_dir, site_name)
        daily_data = []
        total_requests = 0

        # 处理每个日期的数据
        for date_str in date_list:
            # 转换日期格式为YYYYMMDD（整数类型）
            date_int = int(date_str.replace("-", ""))
            file_path = os.path.join(site_dir, f"{date_str}.json")
            
            # 初始化当日请求数为0
            requests = 0
            
            # 尝试读取文件
            if os.path.exists(file_path) and os.path.isfile(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        # 确保requests字段存在且为数字
                        if isinstance(data.get("requests"), (int, float)):
                            requests = int(data["requests"])
                except (json.JSONDecodeError, Exception):
                    # 解析错误或其他异常时保持请求数为0
                    pass
            
            # 添加当日数据
            daily_data.append({
                "request": requests,
                "date": date_int
            })
            # 累计总请求数
            total_requests += requests

        return {
            "list": daily_data,
            "total": {
                "request": total_requests
            }
        }

    


    def get_multi_site_stats(self,
        base_dir: str = "/www/server/site_total/data/total",
        site_names: list[str] = None,
        start_date: str = None,
        end_date: str = None
    ) -> dict[str, any]:
        """
        获取多个站点的统计数据，返回指定格式的结果
        
        参数:
            base_dir: 基础数据目录
            site_names: 要查询的站点名称列表，默认包含示例站点
        
        返回:
            符合指定格式的统计数据字典
        """
        message = {}
        # 默认站点列表
        if site_names is None:
            return message
        
        # 获取日期列表
        date_list = self.get_date_range(start_date, end_date)
        
        # 收集所有站点数据
        
        for site in site_names:
            # 检查站点目录是否存在
            site_dir = os.path.join(base_dir, site)
            if os.path.exists(site_dir) and os.path.isdir(site_dir):
                message[site] = self.get_site_data(base_dir, site, date_list)
            else:
                # 站点不存在时返回空数据结构
                message[site] = {
                    "list": [{"request": 0, "date": int(date.replace("-", ""))} for date in date_list],
                    "total": {"request": 0}
                }
        
        # 构建最终返回格式
        return message

    def __check_auth(self):
        from plugin_auth_v2 import Plugin as Plugin
        plugin_obj = Plugin(False)
        plugin_list = plugin_obj.get_plugin_list()
        import PluginLoader
        self.__IS_PRO_MEMBER = PluginLoader.get_auth_state() > 0
        return int(plugin_list["pro"]) > time.time() or self.__IS_PRO_MEMBER

    # 获取网站监控报表数据
    def getSiteThirtyTotal(self, get=None):
        """
            2026/2/26 调整由前端传入site_type控制输出
        """
        DEFAULT_PROJECT_TYPES = ['PHP', 'WP', 'WP2', 'proxy', 'Node', 'Python', 'Go']
        TYPE_MAP = {
            'PHP': ['PHP'],
            'WordPress': ['WP', 'WP2'],
            'WP': ['WP'],
            'WP2': ['WP', 'WP2'],
            'Node.js': ['Node'],
            'Node': ['Node'],
            'Go': ['Go'],
            'Python': ['Python'],
            'Reverse Proxy': ['proxy'],
            'proxy': ['proxy'],
            'all': DEFAULT_PROJECT_TYPES,
        }

        project_type = DEFAULT_PROJECT_TYPES
        site_name = None
        if get is not None:
            st = get.get("site_type", None)
            if st in TYPE_MAP:
                project_type = TYPE_MAP[st]
            elif st in DEFAULT_PROJECT_TYPES:
                project_type = [st]
            site_name = (get.get('site_name') or get.get('name') or '').strip()

        #检测插件是否安装
        if not os.path.exists(os.path.join(public.get_panel_path(),"plugin/monitor/info.json")):
            query = public.S('sites').where_in('project_type', project_type)
            if site_name:
                query = query.where('name=?', (site_name,))
            site_names = [ i.get('name','') for i in query.field('name').select() if i.get('name','') !='' ]
            start_date= None if get==None else get.get('start_date',None)
            end_date= None if get==None else get.get('end_date',None)
            return {'status': 0, "timestamp": int(time.time()), "message": self.get_multi_site_stats(site_names=site_names,start_date=start_date,end_date=end_date)}
        cache_file = os.path.join(public.get_panel_path(), 'plugin/monitor/site_thirty_total.json')
        result ={}
        try:
            version=self.get_plugin_version(os.path.join(public.get_panel_path(),"plugin/monitor/info.json"))
            version_list=version.split(".")
            if len(version_list)<3:return {'status': 0, "timestamp": int(time.time()), "message": result}
            if int(version_list[0])<4:return {'status': 0, "timestamp": int(time.time()), "message": result}
            if int(version_list[0])==4 and int(version_list[1])<1:return {'status': 0, "timestamp": int(time.time()), "message": result}
            if int(version_list[0])==4 and int(version_list[1])<1 and int(version_list[2])<2:return {'status': 0, "timestamp": int(time.time()), "message": result}
            #取网站域名列表
            try:
                query = public.S('sites').where_in('project_type', project_type)
                if site_name:
                    query = query.where('name=?', (site_name,))
                domain_list = query.field('name').select()
            except Exception as ex:
                domain_list = []
            now_time = int(time.time())
            start_date = public.format_date(format="%Y-%m-%d", times=now_time - 86400 * 30)
            end_date = public.format_date(format="%Y-%m-%d", times=now_time)
            
            cache_info = {}
            
            if get!=None:
                content = public.readFile(cache_file)
                
                if content:
                    cache_info = json.loads(content)
            
            
            #取网站统计信息
            for domain in domain_list:
                result[domain["name"]]={"list":[],"total":{"request":0}}
                site_requests= {}
                if get==None:
                    # 等待500ms
                    time.sleep(0.1)
                    args=public.dict_obj()
                    args.start_date=start_date
                    args.end_date=end_date
                    args.part_type="date"
                    args.SiteName=domain["name"]
                    site_requests = public.run_plugin("monitor","get_site_total_list_custom",args)
                    try:
                        if "list" in site_requests:
                            result[domain["name"]]["total"]["request"]=site_requests["total"]["request"]
                            for site in site_requests["list"]:
                                # 等待100ms
                                time.sleep(0.03)
                                result[domain["name"]]["list"].append({"request":site["request"],"date":site["date"]})
                                
                            
                    except Exception as e:
                        # public.print_log('Error__________ {}'.format(str(e)))
                        pass
                    
                else:
                    try:
                        if cache_info and "list" in cache_info[domain["name"]]:
                            result[domain["name"]]=cache_info[domain["name"]]
                    except Exception as e:
                        # public.print_log('Error__________ {}'.format(str(e)))
                        result[domain["name"]]={}
        except Exception as e:
            # public.print_log(public.get_error_info())
            pass
        
        if get==None:
            public.writeFile(cache_file, json.dumps(result))

        return {'status': 0, "timestamp": int(time.time()), "message": result}

    # 简化版获取网站请求数用于排序
    def get_site_request(self,get=None):
        DEFAULT_PROJECT_TYPES = ['PHP', 'WP', 'WP2', 'proxy', 'Node', 'Python', 'Go']
        project_type = DEFAULT_PROJECT_TYPES
        if get is not None:
            st = get.get("site_type")
            if st:
                type_map = {
                    'WordPress': ['WP', 'WP2'],
                    'Reverse Proxy': ['proxy'],
                    'Node.js': ['Node'],
                    'all': DEFAULT_PROJECT_TYPES
                }
                if st in type_map:
                    project_type = type_map[st]
                elif st in DEFAULT_PROJECT_TYPES:
                    project_type = [st]

        #保留免费版
        if not os.path.exists(os.path.join(public.get_panel_path(),"plugin/monitor/info.json")):
            site_names = [ i.get('name','') for i in public.S('sites').where_in('project_type',project_type).field('name').select() if i.get('name','') !='' ]
            start_date= None if get==None else get.get('start_date',None)
            end_date= None if get==None else get.get('end_date',None)
            return {'status': 0, "timestamp": int(time.time()), "message": self.get_multi_site_stats(site_names=site_names,start_date=start_date,end_date=end_date)}

        # 直接读取监控报表数据缓存
        path = os.path.join(public.get_panel_path(), "plugin/monitor/site_thirty_total.json")
        try:
            re_data = {}
            if os.path.exists(path):
                re_data = json.loads(public.readFile(path))
            return {'status': 0, "timestamp": int(time.time()), "message": re_data}
        except:
            return {'status': -1, "timestamp": int(time.time()), "message": {}}

        
    # 获取waf报表数据
    def getSiteWafConfig(self, get=None):
        cache_file = os.path.join(public.get_panel_path(), "plugin/btwaf/site_waf_config_php.json")
        if get!=None:
            try:
                result=json.loads(public.readFile(cache_file))
                if "status" in result:
                    result={}
            except Exception as e:
                result={}
            return {'status': 0, "timestamp": int(time.time()), "message": result}

        result ={}
        try:
            version=self.get_plugin_version(os.path.join(public.get_panel_path(),"plugin/btwaf/info.json"))
            version_list=version.split(".")
            #9.6.8版本以上才支持waf报表
            if len(version_list)<3:return result
            if int(version_list[0])<9:return result
            if int(version_list[0])==9 and int(version_list[1])<6:return result
            if int(version_list[0])==9 and int(version_list[1])<6 and int(version_list[2])<8:return result
            get=public.dict_obj()
            get.p=1
            get.limit=10000
            get.search=""
            result = public.run_plugin("btwaf","get_site_config3",get)
            if "status" in result:
                result={}
            public.writeFile(cache_file, json.dumps(result))
        except Exception as e:
            public.print_log(public.get_error_info())
            pass
        return result
    

    def get_plugin_version(self,filename):
        if os.path.exists(filename):
            try:
                with open(filename, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data.get("versions")
            except: return "0.0.0"
        return "0.0.0"


    def find_stored_favicons(self):
        try:
            # 检查是否开关是否开启
            icon_path = '/www/server/panel/config/auto_favicon.conf'
            if os.path.exists(icon_path):
                return

            cur_time = int(time.time())
            last_find_stored_favicons_time = cache.get('last_find_stored_favicons_time')

            if last_find_stored_favicons_time and cur_time - last_find_stored_favicons_time < 3600 * 12:
                return

            import requests
            import base64
            site_favs_root = os.path.join(public.get_panel_path(), "data/site_favs")

            if not os.path.exists(site_favs_root):
                os.makedirs(site_favs_root, 0o755)

            sites = public.S('sites').field('id', 'name', 'path').select()

            reg_obj = re.compile(
                r'<link (?:rel="(?:shortcut|icon| )+" *|type="image/x-icon" *|href="([^"]+)" *)+[^>]*>')

            for site in sites:
                site_name = site['name']
                site_path = site['path']
                ico_path = os.path.join(site_path, "favicon.ico")
                stored_ico_path = os.path.join(site_favs_root, site_name + '.ico')

                if not os.path.exists(ico_path) and (not os.path.exists(stored_ico_path) or os.path.getmtime(stored_ico_path) < cur_time - 86400):
                    # 尝试请求favicon.ico
                    domains = public.S('domain').where('pid=?', (site['id'],)).field('name', 'port').select()
                    # 只在前2个域名中查找
                    if len(domains) > 2:
                        domains = domains[:2]

                    for domain in domains:
                        domain_name = domain['name']

                        port = domain['port'] if domain['port'] else 80
                        protocol = 'https' if port == 443 else 'http'
                        url = "{}://127.0.0.1{}/".format(protocol, ':{}'.format(port) if port not in [80, 443] else '')

                        # public.print_log('url: {} {}'.format(domain, url))

                        try:
                            # 首先尝试直接请求favicon.ico
                            ico_url = "{}/favicon.ico".format(url.strip('/'))

                            # public.print_log('ico_url: {}'.format(ico_url))

                            # 等待1s
                            time.sleep(1)

                            try:
                                ico_response = requests.get(ico_url, headers={
                                    'host': domain_name,
                                    'user-agent': 'aaPanel',
                                }, verify=False, timeout=15)

                                if ico_response.status_code == 200 and ico_response.headers.get('Content-Type','').lower() == 'image/x-icon':
                                    ico_content = ico_response.content
                                    with open(stored_ico_path, 'wb') as f:
                                        f.write(ico_content)
                                    # public.print_log('Successfully fetched favicon.ico from {}'.format(ico_url))
                                    break
                            except:
                                pass

                            # 等待500ms
                            time.sleep(1)

                            max_redirects = 2

                            for _ in range(max_redirects):
                                # 无法获取favicon.ico，尝试从首页中获取
                                response = requests.get(url, headers={
                                    'host': domain_name,
                                    'user-agent': 'aaPanel',
                                }, verify=False, timeout=15)

                                # 检查是否重定向
                                if response.status_code >= 300 and response.status_code < 400:
                                    new_url = response.headers.get('location')

                                    # 从new_url中提取域名和端口
                                    if new_url:
                                        # public.print_log('Redirected to: {}'.format(new_url))
                                        parsed_url = requests.utils.urlparse(new_url)
                                        domain_name = parsed_url.netloc.split(':')[0]
                                        continue

                                    # 等待500ms
                                    time.sleep(0.5)
                                    continue

                                break

                            if response.status_code == 200:
                                # 尝试从首页中获取favicon.ico
                                m = reg_obj.search(response.text)

                                # public.print_log('matched ico_url: {}'.format(m.group(1) if m else 'None'))

                                if m:
                                    ico_url = m.group(1)
                                    headers = {
                                        'user-agent': 'aaPanel',
                                    }
                                    if not ico_url.startswith('http'):
                                        headers['host'] = domain_name
                                        # 如果favicon.ico是相对路径，拼接完整URL
                                        if ico_url.startswith('//') and ico_url[2:].startswith(domain_name):
                                            ico_url = url + ico_url[2:].split('/', 2)[-1]
                                        else:
                                            ico_url = url + ico_url.lstrip('/')

                                    # 等待500ms
                                    time.sleep(0.5)

                                    try:
                                        ico_response = requests.get(ico_url, headers=headers, verify=False, timeout=15)
                                        if ico_response.status_code == 200:
                                            ico_content = ico_response.content
                                            # 校验图片格式
                                            is_valid = False
                                            # 检查是否为.ico
                                            if len(ico_content) >= 4 and ico_content[:4] == b'\x00\x00\x01\x00':
                                                is_valid = True
                                            # 检查是否为PNG
                                            elif len(ico_content) >= 8 and ico_content[:8] == b'\x89PNG\r\n\x1a\n':
                                                is_valid = True
                                            # 检查是否为JPG
                                            elif len(ico_content) >= 3 and ico_content[:3] == b'\xff\xd8\xff':
                                                is_valid = True
                                            # 检查是否为GIF
                                            elif len(ico_content) >= 6 and (
                                                    ico_content[:6] == b'GIF87a' or ico_content[:6] == b'GIF89a'):
                                                is_valid = True

                                            if is_valid:
                                                with open(stored_ico_path, 'wb') as f:
                                                    f.write(ico_content)
                                                break
                                    except requests.RequestException as e:
                                        public.print_log("Error fetching favicon from {}: {}".format(ico_url, str(e)),
                                                         _level='error')

                                    break  # 成功获取favicon.ico后跳出循环
                        except requests.RequestException as e:
                            public.print_log("Error fetching favicon for {}: {}".format(domain_name, str(e)),
                                             _level='error')

                if not os.path.exists(ico_path):
                    # 如果仍然没有favicon.ico，尝试从存储的favicon中读取
                    if os.path.exists(stored_ico_path):
                        ico_path = stored_ico_path

                if os.path.exists(ico_path):
                    try:
                        with open(ico_path, 'rb') as f:
                            ico_content = f.read()
                        base64_ico = "data:image/x-icon;base64," + base64.b64encode(ico_content).decode('utf-8')
                        public.writeFile(os.path.join(site_favs_root, site_name + '.b64'), base64_ico)
                    except Exception as e:
                        public.print_log("Error storing favicon for {}: {}".format(site_name, str(e)), _level='error')

            cache.set('last_find_stored_favicons_time', cur_time, timeout=3600 * 12)
        except Exception as e:
            public.print_log(str(e))

    # 获取wp类型
    def get_wp_classification(self, get=None):
        data = public.M("wp_site_types").select()
        return public.return_message(0, 0, data)

    # 获取站点备份数和最后备份时间
    @staticmethod
    def _get_backup_count(site_id):
        res = {"backup_count": 0, "last_backup_time": ""}
        try:
            if public.M('sqlite_master').where('type=? AND name=?', ('table', 'wordpress_backups')).count():
                backups = public.M('wordpress_backups').where('s_id=?', (site_id,)).field(
                    'COUNT(id) as count, MAX(bak_time) as last_time'
                ).find()
                if backups:
                    res = {
                        'backup_count': backups['count'],
                        'last_backup_time': public.format_date("%Y-%m-%d %H:%M:%S", backups['last_time'])
                    }
            return res
        except Exception as e:
            public.print_log("Error fetching backup count for site_id {}: {}".format(site_id, str(e)))
            return res

    # 获取wp网站列表（新）get_wp_site_list
    def get_wp_site_list(self, get=None):
        try:
            # 环境检测与参数初始化
            import one_key_wp_v2
            ok, msg = one_key_wp_v2.checklist_fields()

            # 未安装wp toolkit时
            if not ok and msg == "no such table: wordpress_onekey":
                return public.return_message(0, 0, {"data": [], "total": 0})
            elif not ok:
                return public.return_message(-1, 0, msg)

            # 校验参数
            try:
                p = int(get.get('p', 1))
                limit = int(get.get('limit', 100))
                search = get.get('search', '').strip()
                site_type = get.get('site_type', '').strip()
                order = get.get('order', 'addtime DESC')
                table = get.get('table', '')
                if p < 1: p = 1
                if limit < 1: limit = 100
            except:
                return public.return_message(-1, 0, "Parameter error")

            # 域名查询特殊路由
            if table == 'domain':
                data = self.GetSql(get)
                return public.return_message(0, 0, data)

            one_key_wp_obj = one_key_wp_v2.one_key_wp()

            # 构造基础查询
            query = public.S('sites').prefix('').where('project_type = ?', 'WP2').alias('s')

            # 处理搜索条件
            if search:
                self._ensure_sites_rname()
                query = query.where('s.name LIKE ? or s.rname LIKE ? or s.ps LIKE ?', (f'%{search}%', f'%{search}%', f'%{search}%'))

            # 获取网站类型过滤
            if site_type:
                query = query.join(
                    'wordpress_onekey wok',
                    's.id = wok.s_id',
                    'INNER'
                ).join(
                    'wp_site_types wst',
                    'wok.site_type = wst.name',
                    'INNER',
                ).where('wst.id = ?', site_type)

            # 检查备份表
            try:
                has_backup_table = public.S('wordpress_backups').exists()
            except:
                has_backup_table = False

            # 定义需要查询的字段（确保包含 parent_id 用于层级判断）
            fields = [
                's.id', 's.name', 's.path', 's.status', 's.addtime',
                's.ps', 'edate', 'project_type', 'service_type', 's.parent_id'
            ]

            if has_backup_table:
                query = query.left_join('wordpress_backups wb', 's.id = wb.s_id')
                query = query.field(*(fields + [
                    'COALESCE(COUNT(wb.id), 0) AS backup_count',
                    'MAX(wb.bak_time) AS last_backup_time'
                ])).group('s.id')
            else:
                query = query.field(*fields)

            # 基础排序
            order_list = order.split(' ')
            if order_list[0] not in ['site_ssl', 're_total']:
                query = query.order(order_list[0], order_list[1])

            # 环境状态与图标初始化
            multi_webservice_status = public.get_multi_webservice_status()
            webservice = public.get_webserver()
            panel_path = public.get_panel_path()

            nginx_ico = public.image_to_base64(os.path.join(panel_path, "BTPanel/static/img/soft_ico/ico-nginx.png"))
            apache_ico = public.image_to_base64(os.path.join(panel_path, "BTPanel/static/img/apache.png"))
            ols_ico = public.image_to_base64(
                os.path.join(panel_path, "BTPanel/static/img/soft_ico/ico-openlitespeed.png"))

            # 获取流量信息
            re_data = {}
            if get.get('re_order') or True:
                re_res = self.get_site_request(public.to_dict_obj({'site_type': 'WP2'}))
                if re_res.get('status') == 0:
                    re_data = re_res.get('message')

            # 执行数据库查询
            all_data = query.select()
            if not all_data:
                return public.return_message(0, 0, {"data": [], "total": 0})

            # 构建初始查找映射
            data_map = {}
            for item in all_data:
                data_map[item['id']] = item


            # 保存原始结果ID，用于区分"原始主站"与"补充主站"
            original_ids = set(data_map.keys())

            # search 非空时，若子站被搜出但主站不在结果中，补充主站
            missing_parent_ids = set()
            if search:
                for item in all_data:
                    pid = item.get('parent_id', 0)
                    if pid and pid != -1 and pid not in data_map:
                        missing_parent_ids.add(pid)

            if missing_parent_ids:
                try:
                    parent_rows = public.S('sites').prefix('').where_in(
                        'id', list(missing_parent_ids)
                    ).where('project_type = ?', 'WP2').select()
                    if parent_rows:
                        for p_item in parent_rows:
                            data_map[p_item['id']] = p_item
                        all_data.extend(parent_rows)
                except Exception as ex:
                    public.print_log('get_wp_site_list fetch missing parents error: {}'.format(ex))

            # 统计子站点数量逻辑
            for item in all_data:
                item['sub_site'] = 0

            # 遍历全量数据，内存一次过滤，避免多次sql查询
            for item in all_data:
                pid = item.get('parent_id', 0)
                if pid > 0 and pid in data_map:
                    data_map[pid]['sub_site'] += 1

            # 处理主站点数据并过滤
            result_list = []
            for item in all_data:
                pid = item.get('parent_id', 0)
                # search模式：命中子站时只返回其主站，命中主站也只返回主站
                if pid not in [0, -1]:
                    if search or pid in original_ids:
                        continue

                try:
                    # 流量统计
                    item['re_total'] = re_data.get(item['name'], {}).get('total', {}).get('request', 0)
                    # 备份时间格式化
                    item['last_backup_time'] = public.format_date("%Y-%m-%d %H:%M:%S", item.get('last_backup_time', ''))
                    # 维护模式检测
                    item['maintenance'] = os.path.exists(os.path.join(item['path'], '.maintenance'))
                    # PHP版本
                    item['php_version'] = self.get_php_version(item['name'])
                    # 登录入口
                    item['login_url'] = '/v2/wp/login/{}'.format(item['id'])

                    # WP版本
                    try:
                        item['wp_version'] = one_key_wp_obj.get_wp_version(item['id'])
                        item['cache_status'] = one_key_wp_obj.get_cache_status(item['id'])


                    except:
                        item['wp_version'] = '0.0.0'
                        item['cache_status'] = False

                    # SSL状态处理
                    ssl_info = self.get_site_ssl_info(item['name'])
                    item['ssl'] = ssl_info
                    item['site_ssl'] = ssl_info['endtime'] if (ssl_info and ssl_info != -1) else -1

                    # 图标处理
                    ico_path = os.path.join(panel_path, "data/site_favs", item['name'] + ".b64")
                    user_ico = public.readFile(ico_path) if os.path.exists(ico_path) else ''
                    if user_ico:
                        item['ico'] = user_ico
                    else:
                        st = item.get('service_type', '')
                        current_ws = st if multi_webservice_status else webservice
                        if current_ws == 'apache':
                            item['ico'] = apache_ico
                        elif current_ws == 'openlitespeed':
                            item['ico'] = ols_ico
                        else:
                            item['ico'] = nginx_ico

                    result_list.append(item)
                except Exception as ex:
                    public.print_log('get_wp_site_list enrich item error [id={}, name={}]: {}'.format(
                        item.get('id'), item.get('name'), ex))
                    item['site_ssl'] = item.get('site_ssl', -1)
                    item['ssl'] = item.get('ssl', -1)
                    item['wp_version'] = item.get('wp_version', '0.0.0')
                    item['cache_status'] = item.get('cache_status', False)
                    item['php_version'] = item.get('php_version', 'Static')
                    item['re_total'] = item.get('re_total', 0)
                    item['maintenance'] = item.get('maintenance', False)
                    item['ico'] = item.get('ico', '')
                    result_list.append(item)

            # 排序处理
            if order_list[0] == 'site_ssl':
                is_rev = order_list[1].lower() == 'desc'
                result_list = sorted(result_list, key=lambda x: x['site_ssl'], reverse=is_rev)
            elif get.get('re_order'):
                is_rev = get.get('re_order').lower() == 'desc'
                result_list = sorted(result_list, key=lambda x: x['re_total'], reverse=is_rev)

            # 8分页返回
            total = len(result_list)
            start = (p - 1) * limit
            end = p * limit
            paged_data = result_list[start:end]

            for d in paged_data:
                if d.get('sub_site') > 0:
                    d['id'] = f'group_{d['id']}'

            return public.return_message(0, 0, {'data': paged_data, 'total': total})

        except Exception as e:
            import traceback
            traceback.print_exc()
            return public.return_message(-1, 0, "Internal Server Error: " + str(e))

    # 子网站获取
    def get_wp_sub_site(self, get=None):
        """
        获取指定主站下的子站列表（在内存中进行排序和分页）
        @param get.site_id: 主站ID (s_id)
        @param get.limit: 每页数量 (默认10)
        @param get.p: 当前页码 (默认1)
        """
        try:
            import os
            try:
                parent_id = int(get.get('site_id'))
                limit = int(get.get('limit', 10))
                p = int(get.get('p', 1))
                search = get.get('search', '').strip()
                if p < 1: p = 1
            except:
                return False, "Parameter error"

            import one_key_wp_v2
            one_key_wp_obj = one_key_wp_v2.one_key_wp()

            query = public.S('sites').prefix('').where('parent_id = ? AND project_type = ?', (parent_id, 'WP2'))
            if search:
                self._ensure_sites_rname()
                query = query.where('(name LIKE ? OR rname LIKE ? OR ps LIKE ?)', (f'%{search}%', f'%{search}%', f'%{search}%'))
            data = query.select()

            if not data:
                return public.return_message(0, 0, {
                    'data': [],
                    'total': 0
                })

            data = sorted(data, key=lambda x: x.get('addtime', 0), reverse=True)

            # 执行分页切片
            total_count = len(data)
            start = (p - 1) * limit
            end = start + limit
            paged_data = data[start:end]

            # 流量
            re_data = {}
            try:
                re_res = self.get_site_request(public.to_dict_obj({'site_type': 'WP2'}))
                if re_res.get('status') == 0:
                    re_data = re_res.get('message')
            except:
                pass

            # 重写路径
            rewrite_path = None
            server_type = public.get_webserver()
            site_main = public.S('sites').where('id = ?', (parent_id,)).field('name,service_type').find()
            if public.get_multi_webservice_status():
                if site_main:
                    server_type = site_main['service_type'] if site_main['service_type'] else 'nginx'

            if server_type == 'nginx':
                rewrite_path = f"{public.get_vhost_path()}/nginx/sub_dir/rewrite/{site_main['name']}/"

            for item in paged_data:
                path_parts = item['name'].strip('/').split('/')
                item['display_name'] = '/'.join(path_parts[1:]) if len(path_parts) > 1 else item['name']
                # 流量统计
                item['re_total'] = re_data.get(item['name'], {}).get('total', {}).get('request', 0)
                item['maintenance'] = os.path.exists(os.path.join(item['path'], '.maintenance'))
                item['php_version'] = self.get_php_version(item['name'])
                item['login_url'] = '/v2/wp/login/{}'.format(item['id'])

                if rewrite_path:
                    item['rewrite_path'] = rewrite_path + item['display_name'].replace('/','_') + '.conf'
                else:
                    item['rewrite_path'] = f"{item['path']}/.htaccess"

                # WP版本
                try:
                    item['wp_version'] = one_key_wp_obj.get_wp_version(item['id'])
                    item['cache_status'] = one_key_wp_obj.get_cache_status(item['id'])
                except:
                    item['wp_version'] = '0.0.0'
                    item['cache_status'] = 0

                # 备份信息处理
                item.update(self._get_backup_count(item['id']))

            return True, {
                'data': paged_data,
                'total': total_count
            }

        except Exception as e:
            return False, e

    # 主站获取
    def get_wp_main_site(self, site_id):
        """
        根据 ID 获取单个 WordPress 站点的完整详情（保留原列表所有字段）
        """
        try:
            import one_key_wp_v2
            one_key_wp_obj = one_key_wp_v2.one_key_wp()
            panel_path = public.get_panel_path()

            # 查询站点基础信息 (对应原 fields 列表)
            item = public.M('sites').where('id=?', (site_id,)).field(
                'id,name,path,status,addtime,ps,edate,project_type,service_type,parent_id'
            ).find()

            if not item: return None

            # 备份信息字段 (backup_count, last_backup_time)
            item.update(self._get_backup_count(site_id))

            # 子站点统计 (sub_site)
            item['main_site'] = True

            # 流量统计字段 (re_total)
            item['re_total'] = 0
            try:
                re_res = self.get_site_request(public.to_dict_obj({'site_type': 'WP2'}))
                if re_res.get('status') == 0:
                    re_data = re_res.get('message', {})
                    item['re_total'] = re_data.get(item['name'], {}).get('total', {}).get('request', 0)
            except:
                pass

            # 维护模式与基础环境 (maintenance, php_version, login_url)
            item['maintenance'] = os.path.exists(os.path.join(item['path'], '.maintenance'))
            item['php_version'] = self.get_php_version(item['name'])
            item['login_url'] = '/v2/wp/login/{}'.format(item['id'])
            item['display_name']=  item['name']

            # WordPress 特有字段 (wp_version, cache_status)
            try:
                item['wp_version'] = one_key_wp_obj.get_wp_version(item['id'])
                item['cache_status'] = one_key_wp_obj.get_cache_status(item['id'])
            except:
                item['wp_version'] = '0.0.0'
                item['cache_status'] = False

            # SSL 状态字段 (ssl, site_ssl)
            ssl_info = self.get_site_ssl_info(item['name'])
            item['ssl'] = ssl_info
            item['site_ssl'] = ssl_info['endtime'] if (ssl_info and ssl_info != -1) else -1

            # 图标处理 (ico)
            ico_path = os.path.join(panel_path, "data/site_favs", item['name'] + ".b64")
            if os.path.exists(ico_path):
                item['ico'] = public.readFile(ico_path)
            else:
                # 如果没有自定义图标，根据服务类型匹配默认图标
                webservice = public.get_webserver()
                st = item.get('service_type', '')
                # 这里的逻辑参考原函数对多服务状态的判断
                current_ws = st if public.get_multi_webservice_status() else webservice

                ico_map = {
                    'apache': 'apache.png',
                    'openlitespeed': 'soft_ico/ico-openlitespeed.png',
                    'nginx': 'soft_ico/ico-nginx.png'
                }
                icon_file = ico_map.get(current_ws, 'soft_ico/ico-nginx.png')
                item['ico'] = public.image_to_base64(os.path.join(panel_path, "BTPanel/static/img", icon_file))

            return item

        except:
            return None

    # 获取子站列表
    def get_wp_sub_sites(self, get=None):
        """
        获取指定主站下的子站列表（在内存中进行排序和分页）
        @param get.site_id: 主站ID (s_id)
        @param get.limit: 每页数量 (默认10)
        @param get.p: 当前页码 (默认1)
        """
        try:
            import os
            try:
                parent_id = json.loads(get.get('site_id', []))
                limit = int(get.get('limit', 10))
                p = int(get.get('p', 1))
                search = get.get('search', '').strip()
                if p < 1: p = 1

                parent_id = [ int(site_id) for site_id in parent_id ]
            except:
                return public.return_message(-1, 0, "Parameter error")

            data = []
            for site_id in parent_id:
                ok, msg = self.get_wp_sub_site(public.to_dict_obj({'site_id':site_id,'limit':limit,'p':p,'search':search}))
                if not ok:
                    return public.return_message(-1, 0, "Failed to obtain sub-sites: " + str(msg))
                # 添加主站, 只有p=1时插入主站标识
                if p < 2:
                    main = self.get_wp_main_site(site_id)
                    if not main:
                        return public.return_message(-1, 0, "Could not obtain the main station.")
                    if main['parent_id'] != -1:
                        data.append(main)
                data.extend(msg['data'])
            return public.return_message(0, 0, data)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return public.return_message(-1, 0, "Failed to obtain sub-sites: " + str(e))

    # 获取所有真实站点列表
    def get_wp_real_sites(self, get=None):
        """获取所有真实站点列表(返回所有site_id的完整信息, 包括组, 如果有组按组返回)"""
        try:
            get.validate([
                Param('site_id').String().Require(),
            ], [
                public.validate.trim_filter(),
            ])
            get.site_id = json.loads(get.get('site_id', []))
            if not get.site_id:
                return public.success_v2([])
        except Exception as ex:
            public.print_log('error info: {}'.format(ex))
            return public.return_message(-1, 0, str(ex))
        try:
            fields = 'id,name,parent_id'
            parent_ids = set()
            direct_ids = [] # 保序
            direct_ids_set = set()
            for sid in get.site_id:
                if isinstance(sid, str) and sid.startswith('group_'):
                    try:
                        pid = int(sid.split('_', 1)[1])
                        parent_ids.add(pid)
                        if pid not in direct_ids_set:
                            direct_ids.append(pid)
                            direct_ids_set.add(pid)
                    except ValueError:
                        continue
                else:
                    try:
                        sid_int = int(sid)
                        if sid_int not in direct_ids_set:
                            direct_ids.append(sid_int)
                            direct_ids_set.add(sid_int)
                    except (ValueError, TypeError):
                        continue
            # 天然去重map
            result_map = {}

            def _query_by_ids(key_field: str, ids: list):
                """根据字段批量查询站点, 构造到map中"""
                if not ids:
                    return
                rows = public.M('sites').where(
                    '{} IN ({})'.format(key_field, ','.join(['?'] * len(ids))), ids
                ).field(fields).select()
                for item in rows or []:
                    result_map[item['id']] = item

            _query_by_ids('parent_id', list(parent_ids))
            _query_by_ids('id', list(direct_ids))

            # 每组父站排第一，后跟其子站点
            res = []
            for did in direct_ids:
                if did in result_map:
                    res.append(result_map.pop(did))
                # 提取该子站点
                children = [
                    item for item in result_map.values() if item.get('parent_id') == did
                ]
                res.extend(children)
                for c in children:
                    result_map.pop(c['id'])
            # 其余追加
            res.extend(result_map.values())
            return public.success_v2(res)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return public.fail_v2(f"Failed to obtain real sites: {str(e)}")

    # 获取aacloud数据，一次性返回
    def get_aacloud_data(self,get):
        webname = public.GetConfigValue("title")
        version = ''
        conf_path = os.path.join(public.get_panel_path(), 'class/common.py')
        try:
            data = public.readFile(conf_path)

            match = re.search(r"g\.version\s*=\s*['\"](.*?)['\"]", data)
            if match:
                version = match.group(1)
        except:
            pass

        return {'webname' : webname,'version': version}

# ================================================ 网站汇总 统一展示页=====================================================
    # 汇总获取所有类型网站/项目列表
    def get_all_project_list(self, get=None):
        """
            @name 汇总获取所有类型网站/项目列表
            @desc PHP / WordPress / Node.js / Go / Python / 反向代理 统一列表
            @param get { search, type, status, p, limit }
            @return {"status":0, "message":{"data":[...], "total":N, "statistics":{...}}}
        """
        try:
            p = int(get.get('p', 1))
            limit = int(get.get('limit', 10))
        except Exception:
            p, limit = 1, 10
        if p < 1: p = 1
        if limit < 1: limit = 10

        search = get.get('search', '').strip()
        type_filter = get.get('type', '').strip()        # all | PHP | WordPress | Node.js | Go | Python | Reverse Proxy

        # 展示类型 -> project_type 映射
        type_map = {
            'PHP': ['PHP'],
            'WordPress': ['WP', 'WP2'],
            'Node.js': ['Node'],
            'Go': ['Go'],
            'Python': ['Python'],
            'Reverse Proxy': ['proxy'],
        }

        where = "project_type IN ('PHP','WP','WP2','Node','Go','Python','proxy')"
        args = []
        if type_filter and type_filter != 'all':
            pts = type_map.get(type_filter)
            if not pts:
                return public.return_message(-1, 0, "Unknown type: {}".format(type_filter))
            where = "project_type IN ({})".format(','.join(['?'] * len(pts)))
            args.extend(pts)
        if search:
            self._ensure_sites_rname()
            like = "%{}%".format(search)
            where += " AND (name LIKE ? OR rname LIKE ? OR ps LIKE ?)"
            args.extend([like, like, like])

        # stopped 仅统计 sites.status=0 的站点，不包含"进程未运行"的 Node/Go/Python
        statistics = self._get_base_statistics()

        # 先分页再补充配置和运行信息，避免翻页时探测全部项目。
        count = public.M('sites').where(where, tuple(args)).count()
        page_data = public.M('sites').where(where, tuple(args)).order('addtime desc').limit(
            limit, (p - 1) * limit).select()
        if isinstance(page_data, str):
            return public.return_message(-1, 0, page_data)
        if not page_data:
            return public.return_message(0, 0, {'data': [], 'total': count, 'statistics': statistics})

        # 批量备份数：WordPress 的备份记录在 wordpress_backups 表(s_id)，其余类型在 backup 表(pid, type=0)
        wp_ids = [i['id'] for i in page_data if i.get('project_type') in ('WP', 'WP2')]
        site_ids = [i['id'] for i in page_data if i.get('project_type') not in ('WP', 'WP2')]
        backup_map = {}
        if site_ids:
            try:
                for j in public.S('backup').where_in('pid', site_ids).where('type=?', ('0',)).group('pid').field(
                        'pid,count(*) as cnt,max(addtime) as last_backup_time').select():
                    backup_map[j['pid']] = j
            except Exception:
                pass
        if wp_ids:
            try:
                for j in public.S('wordpress_backups').where_in('s_id', wp_ids).group('s_id').field(
                        's_id,count(*) as cnt,max(bak_time) as last_backup_time').select():
                    backup_map[j['s_id']] = j
            except Exception:
                # 旧环境没有 wordpress_backups 表时按 0 处理
                pass

        # 只初始化当前页需要的运行时模型。
        node_model = go_model = python_model = None
        if any(i.get('project_type') == 'Node' for i in page_data):
            try:
                from projectModelV2 import nodejsModel
                node_model = nodejsModel.main()
            except Exception:
                node_model = None
        if any(i.get('project_type') == 'Go' for i in page_data):
            try:
                from projectModelV2 import goModel
                go_model = goModel.main()
            except Exception:
                go_model = None
        if any(i.get('project_type') == 'Python' for i in page_data):
            try:
                from projectModelV2 import pythonModel
                python_model = pythonModel.main()
            except Exception:
                python_model = None

        # WAF 状态与拦截映射 {name: {'blocks': N, 'status': bool}}
        waf_map = self._get_site_waf_map()

        # 当日请求数映射 {name: request}，带缓存
        req_map = self._get_site_request_map()

        wp_fields = self._get_wp_project_fields(page_data)
        wp_cache_ctx = {}   # 同一请求内共享 WP 缓存状态判断所需的上下文，只在页内有 WP 行时才会用到
        python_env_cache = {}
        result = []
        for row in page_data:
            item = self._normalize_project_row(row, backup_map.get(row['id'], {}))
            if item['project_type'] in ('PHP', 'WP', 'WP2', 'proxy'):
                waf_info = waf_map.get(row.get('name', ''), {'blocks': 0, 'status': False})
                item['waf'] = waf_info
                item['blocks'] = waf_info.get('blocks', 0)
            item['requests'] = req_map.get(row.get('name', ''))
            # 版本补充：Go 手动创建的项目无 go_version 需检测；WP 补 wp_version
            if item['project_type'] == 'Go' and go_model and not item['version']:
                item['version'] = self._get_go_version(go_model, row)
            elif item['project_type'] in ('WP', 'WP2'):
                item.update(wp_fields.get(row['id'], {}))
                item['php_version'] = item['version']
                item['cache_status'] = self._get_wp_cache_status(item, wp_cache_ctx)
                if item.get('parent_id') != -1:
                    item['wp_version'] = self._get_wp_version(row)
            if item['project_type'] == 'Python':
                item.update(self._get_python_project_fields(python_model, item, python_env_cache))
            model = {'Node': node_model, 'Go': go_model, 'Python': python_model}.get(item['project_type'])
            if model:
                item.update(self._get_runtime_load(model, item['project_type'], row))
                if item.get('run') is False:
                    item['state'] = 'stopped'
                elif item.get('run') is True:
                    item['state'] = 'running'
                if item['project_type'] == 'Python' and item['run'] is not None:
                    item['project_config']['status'] = int(item['run'])
            result.append(item)

        return public.return_message(0, 0, {
            'data': result,
            'total': count,
            'statistics': statistics,
        })

    # 将 sites 行归一化为统一展示结构
    def _normalize_project_row(self, row, backup_info):
        pt = row.get('project_type', '')
        type_display = {
            'PHP': 'PHP',
            'WP': 'WordPress',
            'WP2': 'WordPress',
            'Node': 'Node.js',
            'Go': 'Go',
            'Python': 'Python',
            'proxy': 'Reverse Proxy',
        }.get(pt, pt or 'PHP')

        status = row.get('status', 1)
        # sites.status 是文本列（'0'/'1'），不能直接和整数 0 比较
        if str(status).strip() == '0':
            state = 'stopped'
        elif pt == 'proxy':
            state = 'enabled'
        else:
            state = 'running'

        # 域名：PHP/WP/反代 的 name 即主域名；运行时项目域名单独绑定，此处留空
        domain = row.get('name', '') if pt in ('PHP', 'WP', 'WP2', 'proxy') else ''

        # 端口/版本/反代目标：从 project_config 解析，PHP 取 php_version
        port, version, target = '', '', ''
        try:
            cfg = row.get('project_config') or {}
            if isinstance(cfg, str):
                cfg = json.loads(cfg)
            cfg = dict(cfg) if isinstance(cfg, dict) else {}
        except (ValueError, TypeError):
            cfg = {}
        port = cfg.get('port') or ''
        version = (cfg.get('nodejs_version') or cfg.get('go_version')
                   or cfg.get('python_version') or cfg.get('runtime_version')
                   or cfg.get('version') or '')
        if pt == 'proxy':
            proxy_info = cfg.get('proxy_info')
            if isinstance(proxy_info, list) and proxy_info and isinstance(proxy_info[0], dict):
                target = proxy_info[0].get('proxy_pass', '') or ''

        if pt in ('PHP', 'WP', 'WP2'):
            try:
                version = self.get_php_version(row.get('name', ''))
            except Exception:
                version = ''

        # SSL 剩余天数：PHP/WP/反代 证书名与站点名一致；运行时项目此处不解析
        ssl = -1
        if pt in ('PHP', 'WP', 'WP2', 'proxy'):
            try:
                info = self.get_site_ssl_info(row.get('name', ''))
                ssl = info.get('endtime') if isinstance(info, dict) else -1
            except Exception:
                ssl = -1

        item = {
            'id': row.get('id'),
            'name': row.get('name', ''),
            'type': type_display,
            'project_type': pt,
            'state': state,
            'status': status,
            'domain': domain,
            'path': row.get('path', ''),
            'port': port,
            'version': version,
            'wp_version': '',
            'target': target,
            'pid': '',
            'cpu': None,
            'ram': None,
            'ssl': ssl,
            'waf': {'blocks': 0, 'status': False},
            'requests': None,
            # 'blocks': 0,
            'backups': backup_info.get('cnt', 0),
            'expiry': row.get('edate', ''),
            'note': row.get('ps', ''),
            'addtime': row.get('addtime', ''),
            'ps': row.get('ps', ''),
            'edate': row.get('edate', ''),
            'type_id': row.get('type_id', 0),
            'service_type': row.get('service_type', ''),
        }
        if pt in ('Node', 'Go', 'Python'):
            item['project_config'] = cfg
        return item

    def _get_python_project_fields(self, model, item, env_cache):
        """补充 Python 弹窗配置；不调用会写环境映射/激活脚本的完整详情方法。"""
        cfg = item['project_config']
        for key in ('start_sh', 'stop_sh', 'check_sh'):
            cfg.pop(key, None)
        cfg.setdefault('pjname', item['name'])
        cfg.setdefault('path', item['path'])
        cfg.setdefault('stype', 'python')
        cfg.setdefault('env_file', '')
        cfg.setdefault('env_list', [])
        cfg.setdefault('processes', 4)
        cfg.setdefault('threads', 2)
        cfg['is_http'] = bool(cfg.get('is_http', True))
        cfg.setdefault('status', item['status'])
        cfg['prep_status'] = 'failure'
        fields = {'pyenv_data': {}, 'shell_active': '', 'config_file': None,
                  'pids': [], 'listen': [], 'run': None, 'mem': None}
        if cfg['stype'] != 'python':
            filename = 'uwsgi.ini' if cfg['stype'] == 'uwsgi' else 'gunicorn_conf.py'
            fields['config_file'] = '{}/{}'.format(cfg['path'], filename)
        if model is None:
            return fields
        try:
            cfg['prep_status'] = model.prep_status(cfg)
        except Exception:
            pass
        python_path = cfg.get('python_bin') or cfg.get('vpath')
        if not python_path:
            return fields
        # 同一环境在本页只解析一次；manager 自身只读一次环境报告，不扫描环境。
        if python_path not in env_cache:
            try:
                env_cache[python_path] = model.environment_manager.get_env_py_path(python_path)
            except Exception:
                env_cache[python_path] = None
        pyenv = env_cache[python_path]
        if pyenv is None:
            return fields
        fields['pyenv_data'] = pyenv.to_dict()
        env_data = fields['pyenv_data']
        bin_path = env_data.get('bin_path')
        if not bin_path:
            return fields
        # 只拼接激活命令：不调用 get_active_shell（它会改写项目到环境的映射文件、写 conda 激活脚本）
        env_file = '{}/{}.env'.format(model._env_path, item['name'])
        if env_data.get('type') == 'conda':
            activate = pyenv.activate_shell() or ''
            fields['shell_active'] = '{}\nsource {}\n'.format(activate, shlex.quote(env_file))
        else:
            # 直接指定环境目录，脚本不再依赖映射文件
            env_home = os.path.dirname(os.path.dirname(bin_path))
            fields['shell_active'] = 'export _BT_PROJECT_ENV={} && source {} {} && source {}'.format(
                shlex.quote(env_home),
                shlex.quote('{}/script/btpyprojectenv.sh'.format(public.get_panel_path())),
                shlex.quote(item['name']), shlex.quote(env_file))
        return fields

    # 全局统计（只查库，不探测进程）；stopped 仅含 sites.status=0 的行
    def _get_base_statistics(self):
        statistics = {'total': 0, 'php_wordpress': 0, 'runtime': 0, 'reverse_proxy': 0, 'stopped': 0}
        try:
            stats_rows = public.S('sites').where(
                "project_type IN ('PHP','WP','WP2','Node','Go','Python','proxy')"
            ).field('project_type,status,count(*) as cnt').group('project_type,status').select()
            if isinstance(stats_rows, list):
                for r in stats_rows:
                    pt = r.get('project_type', '')
                    cnt = int(r.get('cnt') or 0)
                    statistics['total'] += cnt
                    if int(r.get('status') or 0) == 0:
                        statistics['stopped'] += cnt
                    if pt in ('PHP', 'WP', 'WP2'):
                        statistics['php_wordpress'] += cnt
                    elif pt in ('Node', 'Go', 'Python'):
                        statistics['runtime'] += cnt
                    elif pt == 'proxy':
                        statistics['reverse_proxy'] += cnt
        except Exception:
            pass
        return statistics

    # 按需统计（含运行时项目的真实停止数）
    def get_project_statistics(self, get=None):
        """
            @name 获取网站/项目统计数（含 Node/Go/Python 进程已停止的数量）
            @desc 与 get_all_project_list 返回的 statistics 同名字段同含义，区别是 stopped 额外包含
                  进程未运行的运行时项目。需要逐个探测运行时项目进程，所以单独做成按需接口，
                  列表接口不调用它；探测结果复用 15 秒缓存
            @return {"status":0, "message":{total, php_wordpress, runtime, reverse_proxy,
                     stopped, stopped_disabled, stopped_runtime, running_runtime, unknown_runtime}}
        """
        statistics = self._get_base_statistics()
        statistics['stopped_disabled'] = statistics['stopped']     # 被停用（sites.status=0）的站点
        statistics['stopped_runtime'] = 0                          # 进程未运行的 Node/Go/Python
        statistics['running_runtime'] = 0                          # 进程在运行的 Node/Go/Python
        statistics['unknown_runtime'] = 0                          # 探测失败，无法判断（不计入 stopped）

        rows = public.S('sites').where_in('project_type', ('Node', 'Go', 'Python')).where(
            'status!=?', (0,)).select()
        if isinstance(rows, str):
            return public.return_message(-1, 0, rows)
        models = {}
        loaders = {'Node': 'nodejsModel', 'Go': 'goModel', 'Python': 'pythonModel'}
        for row in rows or []:
            pt = row.get('project_type', '')
            if pt not in models:
                try:
                    # 等价于 from projectModelV2 import xxxModel
                    pkg = __import__('projectModelV2', fromlist=[loaders[pt]])
                    models[pt] = getattr(pkg, loaders[pt]).main()
                except Exception:
                    models[pt] = None
            run = None
            if models[pt] is not None:
                try:
                    load = self._get_runtime_load(models[pt], pt, row)
                    run = load.get('run') if isinstance(load, dict) else None
                except Exception:
                    run = None
            if run is True:
                statistics['running_runtime'] += 1
            elif run is False:
                statistics['stopped_runtime'] += 1
            else:
                statistics['unknown_runtime'] += 1
        statistics['stopped'] = statistics['stopped_disabled'] + statistics['stopped_runtime']
        return public.return_message(0, 0, statistics)

    def _get_wp_project_fields(self, rows):
        """批量补充 WP 主子站元数据，父站不要求位于当前页。"""
        wp_rows = [row for row in rows if row.get('project_type') in ('WP', 'WP2')]
        if not wp_rows:
            return {}
        parent_ids = {int(row.get('parent_id') or 0) for row in wp_rows}
        parent_ids = [pid for pid in parent_ids if pid > 0]
        parents = {}
        if parent_ids:
            parent_rows = public.S('sites').where_in('id', parent_ids).field('id,name,service_type').select()
            if isinstance(parent_rows, list):
                parents = {row['id']: row for row in parent_rows}
        counts = public.S('sites').where_in('parent_id', [row['id'] for row in wp_rows]).field(
            'parent_id,count(*) as cnt').group('parent_id').select()
        counts = {row['parent_id']: row['cnt'] for row in counts} if isinstance(counts, list) else {}
        multi_service = public.get_multi_webservice_status()
        webserver = public.get_webserver()
        vhost_path = public.get_vhost_path()
        result = {}
        for row in wp_rows:
            parent_id = int(row.get('parent_id') or 0)
            is_child = parent_id > 0
            parent = parents.get(parent_id, {})
            name, path = row.get('name', ''), row.get('path', '')
            parts = name.strip('/').split('/')
            display_name = '/'.join(parts[1:]) if is_child and len(parts) > 1 else name
            service_type = (parent if is_child else row).get('service_type') or 'nginx'
            if not multi_service:
                service_type = webserver
            rewrite_path = ''
            if is_child:
                if service_type == 'nginx' and parent.get('name'):
                    rewrite_path = '{}/nginx/sub_dir/rewrite/{}/{}.conf'.format(
                        vhost_path, parent['name'], display_name.replace('/', '_'))
                elif service_type != 'nginx' and path:
                    rewrite_path = '{}/.htaccess'.format(path)
            result[row['id']] = {
                'parent_id': parent_id, 'is_child': is_child, 'main_site': parent_id == 0,
                'parent_name': parent.get('name', ''), 'sub_site': int(counts.get(row['id'], 0)),
                'display_name': display_name, 'service_type': service_type,
                'maintenance': bool(path and os.path.exists(os.path.join(path, '.maintenance'))),
                'login_url': '/v2/wp/login/{}'.format(row['id']) if parent_id != -1 else '',
                'rewrite_path': rewrite_path,
            }
        return result

    # WP 站点缓存开关状态
    def _get_wp_cache_status(self, item, ctx):
        try:
            if item.get('parent_id') == -1:      # 空壳主站，没有安装 WP
                return False
            if 'multi' not in ctx:
                ctx['multi'] = bool(public.get_multi_webservice_status())
                ctx['vhost'] = public.get_vhost_path()
            service = item.get('service_type') or 'nginx'   # 已是实际生效的 Web 服务
            name = item.get('name', '')

            if service == 'openlitespeed':
                return self._get_wp_ols_cache_status(item, ctx)

            if service == 'apache':
                # apache 下缓存由 nginx 前置配置实现；多服务模式的子站取主站名
                site_name = item.get('parent_name') if (ctx['multi'] and item.get('is_child')) else name
                content = public.readFile('{}/nginx/{}.conf'.format(ctx['vhost'], site_name)) or ''
                return ('proxy_cache_path /www/server/fastcgi_cache/{}'.format(site_name) in content
                        and 'NGINX-CACHE-START' in content)

            # nginx：站点配置里是否 include 了 enable-php-<版本>-wpfastcgi.conf
            php_v = str(item.get('version') or '').replace('.', '')
            if not php_v:
                return False
            names = public.get_parent_site_name(name)
            if names:
                conf_path = '{}/nginx/sub_dir/{}/{}.conf'.format(ctx['vhost'], names[0], names[1])
            else:
                conf_path = '{}/nginx/{}.conf'.format(ctx['vhost'], name)
            content = public.readFile(conf_path) or ''
            return 'include enable-php-{}-wpfastcgi.conf;'.format(php_v) in str(content)
        except Exception:
            return False

    # OLS 的缓存开关在 WP 自己的数据库里，需连库；结果缓存 30 秒，
    def _get_wp_ols_cache_status(self, item, ctx):
        cache_key = 'site_wp_cache_status_{}'.format(item.get('id'))
        try:
            cached = cache.get(cache_key) if cache else None
            if isinstance(cached, dict) and 'v' in cached:
                return cached['v']
        except Exception:
            pass
        if ctx.get('ols_down'):
            return False

        value = False
        conn = None
        try:
            from wp_toolkit import wpmgr
            conn, prefix = wpmgr(item['id'])._get_db_connection()
            with conn.cursor() as cursor:
                cursor.execute("SELECT option_value FROM {}options WHERE option_name = 'litespeed.conf.cache'".format(
                    prefix))
                res = cursor.fetchone()
            value = bool(res) and res['option_value'] in ('1', 1)
        except Exception:
            ctx['ols_down'] = True
            value = False
        finally:
            try:
                if conn:
                    conn.close()
            except Exception:
                pass
        try:
            if cache:
                cache.set(cache_key, {'v': value}, 30)
        except Exception:
            pass
        return value

    # 运行时项目 cpu/内存（Node/Go/Python），带短缓存避免切页重复探测
    def _get_runtime_load(self, model, project_type, row):
        """
            @name 获取运行时项目 cpu/内存（Node/Go/Python），带短缓存避免切页重复探测
            @param model<object> projectModelV2 对应 model 实例
            @param project_type<string> Node / Go / Python
            @param row<dict> sites 行
            @return dict cpu 为百分比，ram 为 MB，探测失败均为 None；
                    Python 额外返回 run/pids/listen/mem(bytes)，同一次进程采样，探测失败 run 为 None
        """
        name = row.get('name', '')
        cache_key = 'site_load_{}_{}'.format(project_type, name)
        try:
            cached = cache.get(cache_key) if cache else None
            if cached:
                return cached
        except Exception:
            cached = None

        cpu = ram = None
        extra = {}
        try:
            if project_type == 'Python':
                extra = {'run': None, 'pids': [], 'listen': [], 'mem': None}
                pids = model.get_project_run_state(name) or []
                if pids:
                    mem_bytes, cpu = model.get_mem_and_cpu(pids)
                    cpu = round(float(cpu or 0), 2)
                    ram = round(float(mem_bytes or 0) / 1024.0 / 1024.0, 2)
                    extra = {'run': True, 'pids': pids, 'listen': model._list_listen(pids),
                             'mem': int(mem_bytes or 0)}
                else:
                    extra = {'run': False, 'pids': [], 'listen': [], 'mem': 0}
            else:
                extra = {'run': None, 'pids': [], 'listen': [], 'mem': None}
                stat = model.get_project_stat(dict(row))
                if isinstance(stat, dict):
                    run = stat.get('run')
                    listen = stat.get('listen') or []
                    load_info = stat.get('load_info')
                    pids = []
                    total_cpu = 0.0
                    total_mem = 0
                    if isinstance(load_info, dict) and load_info:
                        for pid_str, info in load_info.items():
                            if str(pid_str).isdigit():
                                pids.append(int(pid_str))
                            if isinstance(info, dict):
                                total_cpu += float(info.get('cpu_percent') or 0)
                                total_mem += int(info.get('memory_used') or 0)
                        cpu = round(total_cpu, 2)
                        ram = round(total_mem / 1024.0 / 1024.0, 2)
                        mem = int(total_mem)
                    else:
                        mem = 0 if run is False else None
                    extra = {'run': run, 'pids': pids, 'listen': listen, 'mem': mem}
        except Exception:
            cpu = ram = None
            extra = {'run': None, 'pids': [], 'listen': [], 'mem': None}

        result = dict(extra, cpu=cpu, ram=ram)
        try:
            if cache:
                cache.set(cache_key, result, 15)
        except Exception:
            pass
        return result

    # Go 项目版本（project_config 无 go_version 时检测二进制，带缓存）
    def _get_go_version(self, model, row):
        name = row.get('name', '')
        cache_key = 'site_go_version_{}'.format(name)
        try:
            cached = cache.get(cache_key) if cache else None
            if cached:
                return cached
        except Exception:
            cached = None

        version = ''
        try:
            cfg = row.get('project_config')
            if isinstance(cfg, str):
                cfg = json.loads(cfg)
            exe = cfg.get('project_exe', '') if isinstance(cfg, dict) else ''
            if exe:
                status, version = model._detect_go_binary(exe)
                if status != 'go':
                    version = ''
        except Exception:
            version = ''

        try:
            if cache:
                cache.set(cache_key, version, 300)
        except Exception:
            pass
        return version

    # WP 站点 wp 版本（只读 wp-includes/version.php）
    def _get_wp_version(self, row):
        site_id = row.get('id')
        cache_key = 'site_wp_version_{}'.format(site_id)
        try:
            cached = cache.get(cache_key) if cache else None
            if cached:
                return cached
        except Exception:
            cached = None

        version = ''
        try:
            content = public.readFile('{}/wp-includes/version.php'.format(row.get('path', '')))
            if isinstance(content, str):
                m = re.search(r"\$wp_version\s*=\s*['\"]([^'\"]+)['\"]", content)
                version = m.group(1) if m else ''
        except Exception:
            version = ''

        try:
            if cache:
                cache.set(cache_key, version, 300)
        except Exception:
            pass
        return version

    # 站点请求数映射 {name: request}
    def _get_site_request_map(self):
        cache_key = 'site_request_map_all'
        try:
            cached = cache.get(cache_key) if cache else None
            if cached:
                return cached
        except Exception:
            cached = None

        req_map = {}
        monitor_path = os.path.join(public.get_panel_path(), 'plugin/monitor/info.json')
        if not os.path.exists(monitor_path):
            # 免费版：按需读各站点流量统计目录
            try:
                names = [i.get('name', '') for i in public.S('sites')
                         .where_in('project_type', ('PHP', 'WP', 'WP2', 'Node', 'Go', 'Python', 'proxy'))
                         .field('name').select() if i.get('name', '')]
                stats = self.get_multi_site_stats(site_names=names)
                if isinstance(stats, dict):
                    for name, v in stats.items():
                        total = v.get('total') if isinstance(v, dict) else None
                        if isinstance(total, dict):
                            try:
                                req_map[name] = int(total.get('request') or 0)
                            except Exception:
                                req_map[name] = 0
            except Exception:
                req_map = {}
        else:
            # 监控版：读监控报表缓存
            try:
                path = os.path.join(public.get_panel_path(), 'plugin/monitor/site_thirty_total.json')
                re_data = json.loads(public.readFile(path))
                if isinstance(re_data, dict):
                    for name, v in re_data.items():
                        total = v.get('total') if isinstance(v, dict) else None
                        if isinstance(total, dict):
                            try:
                                req_map[name] = int(total.get('request') or 0)
                            except Exception:
                                req_map[name] = 0
            except Exception:
                req_map = {}

        try:
            if cache:
                cache.set(cache_key, req_map, 60)
        except Exception:
            pass
        return req_map

    # 站点 WAF 开关与拦截总数映射 {name: {'blocks': N, 'status': bool}}
    def _get_site_waf_map(self):
        cache_key = 'site_waf_map_all'
        try:
            cached = cache.get(cache_key) if cache else None
            if cached:
                return cached
        except Exception:
            cached = None

        waf_map = {}
        # 1. 读 btwaf 开关 (总开关 + site.json)
        site_json_path = '/www/server/btwaf/site.json'
        config_json_path = '/www/server/btwaf/config.json'
        global_open = True
        site_status = {}
        try:
            if os.path.exists(config_json_path):
                cfg = json.loads(public.readFile(config_json_path))
                if isinstance(cfg, dict) and 'open' in cfg:
                    global_open = bool(cfg['open'])
            if os.path.exists(site_json_path) and global_open:
                raw_sites = json.loads(public.readFile(site_json_path))
                if isinstance(raw_sites, dict):
                    for name, v in raw_sites.items():
                        site_status[name] = bool(v.get('open')) if isinstance(v, dict) else False
        except Exception:
            site_status = {}

        # 2. 读拦截数 (从 site_waf_config_php.json)
        site_blocks = {}
        try:
            report_file = os.path.join(public.get_panel_path(), "plugin/btwaf/site_waf_config_php.json")
            if not os.path.exists(report_file):
                report_file = "/www/server/btwaf/site_waf_config_php.json"
            if os.path.exists(report_file):
                report_data = json.loads(public.readFile(report_file))
                rows = report_data.get("data", []) if isinstance(report_data, dict) else []
                if isinstance(rows, list):
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        sname = row.get("siteName") or row.get("name")
                        if not sname:
                            continue
                        total_cnt = 0
                        totals = row.get("total")
                        if isinstance(totals, list):
                            for t in totals:
                                if isinstance(t, dict):
                                    try:
                                        total_cnt += int(t.get("value") or 0)
                                    except Exception:
                                        pass
                        elif isinstance(totals, (int, float)):
                            total_cnt = int(totals)
                        elif row.get("defense_count"):
                            try:
                                total_cnt = int(row.get("defense_count") or 0)
                            except Exception:
                                pass
                        site_blocks[sname] = total_cnt
        except Exception:
            pass

        # 3. 组合
        for name in set(site_status.keys()) | set(site_blocks.keys()):
            waf_map[name] = {
                'blocks': site_blocks.get(name, 0),
                'status': site_status.get(name, False)
            }

        try:
            if cache:
                cache.set(cache_key, waf_map, 60)
        except Exception:
            pass
        return waf_map


    def _batch_msg(self, result, default):
        msg = result.get('message') if isinstance(result, dict) else None
        return self._batch_text(msg) or default

    def _batch_text(self, value, depth=0):
        if value is None or depth > 3:
            return ''
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, dict):
            for key in ('result', 'msg', 'message', 'error', 'data'):
                if key in value:
                    text = self._batch_text(value[key], depth + 1)
                    if text:
                        return text
            for v in value.values():
                text = self._batch_text(v, depth + 1)
                if text:
                    return text
            return ''
        if isinstance(value, (list, tuple)):
            return '; '.join(t for t in (self._batch_text(v, depth + 1) for v in value) if t)
        if isinstance(value, bool):
            return ''
        return str(value)

    # 解析批量操作的 ids 参数：支持 '1,2,3' / '[1,2,3]' / [1,2,3]
    def _parse_project_ids(self, get):
        ids = get.get('ids', '')
        if isinstance(ids, list):
            raw = ids
        elif isinstance(ids, str):
            s = ids.strip()
            if not s:
                return []
            if s.startswith('['):
                try:
                    raw = json.loads(s)
                except Exception:
                    raw = [x for x in s.strip('[]').split(',') if x.strip()]
            else:
                raw = [x.strip() for x in s.split(',') if x.strip()]
        else:
            raw = [ids]
        result = []
        for x in raw:
            try:
                result.append(int(x))
            except (ValueError, TypeError):
                continue
        return result

    # 批量启停网站/项目（反代不参与启停）
    def batch_set_project_status(self, get=None):
        """
            @name 批量启停网站/项目
            @param get { ids, op } ids 为站点 id 列表；op: start | stop | restart
            @return {success:[...], error:[...], skipped:[...]}
        """
        ids = self._parse_project_ids(get)
        if not ids:
            return public.return_message(-1, 0, 'No ids provided')
        action = get.get('op', '').strip()
        if action not in ('start', 'stop', 'restart'):
            return public.return_message(-1, 0, 'Unknown action: {}'.format(action))

        rows = public.M('sites').where('id IN ({})'.format(','.join(['?'] * len(ids))), tuple(ids)).field(
            'id,name,project_type').select()
        if isinstance(rows, str) or not rows:
            return public.return_message(-1, 0, 'No valid sites')

        success, error, skipped = [], [], []
        site_obj = node_model = go_model = python_model = None

        for row in rows:
            pt = row.get('project_type', '')
            name = row.get('name', '')
            sid = row.get('id')
            try:
                if pt in ('PHP', 'WP', 'WP2'):
                    if site_obj is None:
                        from panel_site_v2 import panelSite
                        site_obj = panelSite()
                    g = public.dict_obj()
                    g.id = sid
                    g.name = name
                    if action == 'start':
                        r = site_obj.SiteStart(g, multiple=1)
                    elif action == 'stop':
                        r = site_obj.SiteStop(g, multiple=1)
                    else:
                        r = site_obj.SiteStop(g, multiple=1)
                        if not isinstance(r, dict) or r.get('status') == -1:
                            raise Exception(r.get('message') if isinstance(r, dict) else 'stop failed')
                        r = site_obj.SiteStart(g, multiple=1)
                elif pt == 'Node':
                    if node_model is None:
                        from projectModelV2 import nodejsModel
                        node_model = nodejsModel.main()
                    g = public.dict_obj()
                    g.project_name = name
                    r = getattr(node_model, '{}_project'.format(action))(g)
                elif pt == 'Go':
                    if go_model is None:
                        from projectModelV2 import goModel
                        go_model = goModel.main()
                    g = public.dict_obj()
                    g.project_name = name
                    r = getattr(go_model, '{}_project'.format(action))(g)
                elif pt == 'Python':
                    if python_model is None:
                        from projectModelV2 import pythonModel
                        python_model = pythonModel.main()
                    g = public.dict_obj()
                    g.project_name = name
                    r = getattr(python_model, '{}_project'.format(action))(g)
                elif pt == 'proxy':
                    skipped.append({'id': sid, 'name': name, 'msg': 'Reverse proxy does not support start/stop'})
                    continue
                else:
                    skipped.append({'id': sid, 'name': name, 'msg': 'Unsupported project type'})
                    continue

                if isinstance(r, dict) and r.get('status') == -1:
                    error.append({'id': sid, 'name': name, 'msg': self._batch_msg(r, 'Operation failed')})
                else:
                    success.append({'id': sid, 'name': name, 'msg': self._batch_msg(r, 'Success')})
            except Exception as e:
                error.append({'id': sid, 'name': name, 'msg': str(e)})

        # 站点启停后统一重载 web 服务
        if any(r.get('project_type') in ('PHP', 'WP', 'WP2') for r in rows) and action in ('start', 'stop'):
            try:
                public.serviceReload()
            except Exception:
                pass

        return public.return_message(0, 0, {'success': success, 'error': error, 'skipped': skipped})

    # 批量备份网站/项目（PHP/WP 走站点异步备份，Node 走 nodejs_backup；Go/Python/反代暂不支持）
    def batch_backup_project(self, get=None):
        """
            @name 批量备份网站/项目
            @param get { ids, backup_type } ids 站点 id 列表；backup_type 备份类型(可选整数，原样透传给各类型原备份接口)
            @return {"result": "<一句话汇总>"}  至少提交成功一组时 status=0，否则 status=-1
        """
        ids = self._parse_project_ids(get)
        if not ids:
            return public.return_message(-1, 0, {'result': 'No ids provided'})

        # backup_type 可选：不传则保持各类型原默认行为；传了必须是非负整数
        backup_type = get.get('backup_type', None)
        if backup_type is None or str(backup_type).strip() == '':
            backup_type = None
        else:
            try:
                backup_type = int(str(backup_type).strip())
                if backup_type < 0:
                    raise ValueError
            except (ValueError, TypeError):
                return public.return_message(-1, 0, {'result': 'Invalid backup_type: {}'.format(backup_type)})

        rows = public.M('sites').where('id IN ({})'.format(','.join(['?'] * len(ids))), tuple(ids)).field(
            'id,name,project_type').select()
        if isinstance(rows, str) or not rows:
            return public.return_message(-1, 0, {'result': 'No valid sites'})

        php_ids = [r['id'] for r in rows if r.get('project_type') == 'PHP']
        wp_ids = [r['id'] for r in rows if r.get('project_type') in ('WP', 'WP2')]
        node_ids = [r['id'] for r in rows if r.get('project_type') == 'Node']
        skipped_names = [r['name'] for r in rows if r.get('project_type') in ('Go', 'Python', 'proxy')]

        success, error = [], []   # 内部汇总用：success=(类型, 数量)；error=(类型, 原因)
        if php_ids or wp_ids:
            try:
                from panel_site_v2 import panelSite
                site_obj = panelSite()
                for label, site_type, group_ids in (('PHP', 'php', php_ids), ('WordPress', 'wp', wp_ids)):
                    if not group_ids:
                        continue
                    g = public.dict_obj()
                    g.id = group_ids
                    g.site_type = site_type
                    if backup_type is not None:
                        # php_wp_backup 的文档写 backup_type、代码读 bak_type，两个都带上
                        g.backup_type = backup_type
                        g.bak_type = backup_type
                    r = site_obj.php_wp_backup(g)
                    if isinstance(r, dict) and r.get('status') == -1:
                        error.append((label, self._batch_msg(r, 'Backup failed')))
                    else:
                        success.append((label, len(group_ids)))
            except Exception as e:
                error.append(('PHP/WP', str(e)))

        if node_ids:
            try:
                from mod.project.nodejs.comMod import main as nodejsComMod
                g = public.dict_obj()
                g.id = node_ids
                g.backup_type = 0 if backup_type is None else backup_type
                r = nodejsComMod().nodejs_backup(g)
                if isinstance(r, dict) and r.get('status') == -1:
                    error.append(('Node.js', self._batch_msg(r, 'Backup failed')))
                else:
                    success.append(('Node.js', len(node_ids)))
            except Exception as e:
                error.append(('Node.js', str(e)))


        parts = []
        if success:
            total = sum(n for _, n in success)
            parts.append('Backup task submitted for {} site(s) ({}).'.format(
                total, ', '.join('{} {}'.format(label, n) for label, n in success)))
        if error:
            parts.append('Failed: {}.'.format('; '.join('{} - {}'.format(label, msg) for label, msg in error)))
        if skipped_names:
            shown = ', '.join(skipped_names[:5]) + (' ...' if len(skipped_names) > 5 else '')
            parts.append('Skipped {} site(s) that do not support backup: {}.'.format(len(skipped_names), shown))
        if not parts:
            parts.append('No backup-capable sites selected.')
        return public.return_message(0 if success else -1, 0, {'result': ' '.join(parts)})

    # 批量删除网站/项目（当前仅反代支持；其余类型请走各自原接口）
    def batch_delete_project(self, get=None):
        """
            @name 批量删除网站/项目（所有类型均支持）
            @param get { ids, remove_path } ids 站点 id 列表；remove_path 是否删除站点目录 0/1
            @return {success:[...], error:[...], skipped:[...]}
        """
        ids = self._parse_project_ids(get)
        if not ids:
            return public.return_message(-1, 0, 'No ids provided')
        remove_path = int(get.get('remove_path', 0) or 0)

        rows = public.M('sites').where('id IN ({})'.format(','.join(['?'] * len(ids))), tuple(ids)).field(
            'id,name,project_type').select()
        if isinstance(rows, str) or not rows:
            return public.return_message(-1, 0, 'No valid sites')

        success, error, skipped = [], [], []
        site_obj = node_model = go_model = python_model = proxy_obj = None

        for row in rows:
            pt = row.get('project_type', '')
            name = row.get('name', '')
            sid = row.get('id')
            try:
                if pt in ('PHP', 'WP', 'WP2'):
                    if site_obj is None:
                        from panel_site_v2 import panelSite
                        site_obj = panelSite()
                    g = public.dict_obj()
                    g.id = sid
                    g.webname = name
                    g.ftp = '0'
                    g.database = '0'
                    g.path = '1' if remove_path else '0'
                    g.port = '0'
                    r = site_obj.DeleteSite(g, multiple=1)
                elif pt == 'Node':
                    if node_model is None:
                        from projectModelV2 import nodejsModel
                        node_model = nodejsModel.main()
                    g = public.dict_obj()
                    g.project_name = name
                    r = node_model.remove_project(g)
                elif pt == 'Go':
                    if go_model is None:
                        from projectModelV2 import goModel
                        go_model = goModel.main()
                    g = public.dict_obj()
                    g.project_name = name
                    r = go_model.remove_project(g)
                elif pt == 'Python':
                    if python_model is None:
                        from projectModelV2 import pythonModel
                        python_model = pythonModel.main()
                    g = public.dict_obj()
                    g.project_name = name
                    r = python_model.remove_project(g)
                elif pt == 'proxy':
                    if proxy_obj is None:
                        from mod.project.proxy.comMod import main as proxyComMod
                        proxy_obj = proxyComMod()
                    g = public.dict_obj()
                    g.id = sid
                    g.site_name = name
                    g.remove_path = remove_path
                    g.reload = 0
                    r = proxy_obj.delete(g)
                else:
                    skipped.append({'id': sid, 'name': name, 'msg': 'Unsupported project type'})
                    continue

                if isinstance(r, dict) and r.get('status') == -1:
                    error.append({'id': sid, 'name': name, 'msg': self._batch_msg(r, 'Operation failed')})
                else:
                    success.append({'id': sid, 'name': name, 'msg': self._batch_msg(r, 'Success')})
            except Exception as e:
                error.append({'id': sid, 'name': name, 'msg': str(e)})

        try:
            public.serviceReload()
        except Exception:
            pass
        return public.return_message(0, 0, {'success': success, 'error': error, 'skipped': skipped})
