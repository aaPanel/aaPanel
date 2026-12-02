# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# Author: wzz <wzz@bt.cn>
# -------------------------------------------------------------------
# ------------------------------
# docker模型
# ------------------------------
import json
import os
import sys
import time

if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")

os.chdir("/www/server/panel")
import public

from mod.project.docker.app.appManageMod import AppManage
# from mod.project.docker.runtime.runtimeManage import RuntimeManage
# from mod.project.docker.sites.sitesManage import SitesManage
from mod.project.docker.app.sub_app.ollamaMod import OllamaMod
from mod.project.docker.apphub.apphubManage import AppHub
from btdockerModelV2 import dk_public as dp


class main(AppManage, OllamaMod):

    def __init__(self):
        super(main, self).__init__()
        OllamaMod.__init__(self)

    # 2024/6/26 下午5:49 获取所有已部署的项目列表
    def get_project_list(self, get):
        '''
            @name 获取所有已部署的项目列表
            @author wzz <2024/6/26 下午5:49>
            @param "data":{"参数名":""} <数据类型> 参数描述
            @return dict{"status":True/False,"msg":"提示信息"}
        '''
        try:
            if self.def_name is None: self.set_def_name(get.def_name)
            if hasattr(get, '_ws') and hasattr(get._ws, 'btws_get_project_list'):
                return

            while True:
                compose_list = self.ls(get)
                if len(compose_list) == 0:
                    if hasattr(get, '_ws'):
                        get._ws.send(json.dumps(self.wsResult(
                            True,
                            data=[],
                        )))


                stacks_info = dp.sql("stacks").select()
                # 每轮循环只查一次绑定表：既能给列表项标注 git_linked，
                # 也避免在前面的循环里再查两次（这个接口每 2 秒跑一轮）。
                git_rows = self._git_bindings()
                git_ids = self._git_linked_ids(git_rows)

                compose_project = []

                for j in compose_list:
                    t_status = j["Status"].split(",")
                    container_count = 0
                    for ts in t_status:
                        container_count += int(ts.split("(")[1].split(")")[0])

                    j_name = j['Name']
                    if "bt_compose_" in j_name:
                        config_path = "{}/config/name_map.json".format(public.get_panel_path())
                        name_map = json.loads(public.readFile(config_path))
                        if j_name in name_map:
                            j_name = name_map[j_name]
                        else:
                            j_name = j_name.replace("bt_compose_", "")

                    raw_path = j['ConfigFiles']
                    tmp = {
                        "id": None,
                        "name": j_name,
                        "status": "1",
                        "path": raw_path,
                        "template_id": None,
                        "time": None,
                        "remark": "",
                        "run_status": j['Status'].split("(")[0].lower(),
                        "container_count": container_count,
                        "git_linked": False,
                    }
                    for i in stacks_info:
                        if public.md5(i['name']) in j['Name']:

                            tmp["name"] = i['name']
                            tmp["run_status"] = j['Status'].split("(")[0].lower()
                            tmp["template_id"] = i['template_id']
                            tmp["time"] = i['time']
                            tmp["remark"] = i["remark"]
                            tmp["id"] = i['id']
                            # 同一个 project name 用过多个 -f 时 ConfigFiles 是逗号拼接，
                            # 优先返回面板登记过的 stacks.path，前端拿到的才是单个文件
                            tmp["path"] = self._resolve_path_value(raw_path, i.get('path'))
                            break

                        if i['name'] == j['Name']:
                            tmp["run_status"] = j['Status'].split("(")[0].lower()
                            tmp["template_id"] = i['template_id']
                            tmp["time"] = i['time']
                            tmp["remark"] = i["remark"]
                            tmp["id"] = i['id']
                            tmp["path"] = self._resolve_path_value(raw_path, i.get('path'))
                            break

                    if tmp["time"] is None:
                        if os.path.exists(tmp["path"]):
                            get.path = tmp["path"]
                            compose_ps = self.ps(get)
                            if len(compose_ps) > 0 and "CreatedAt" in compose_ps[0]:
                                tmp["time"] = dp.convert_timezone_str_to_timestamp(compose_ps[0]['CreatedAt'])

                    # 已关联 Git 的项目：不带 -p 常推导出另一个 project name，
                    # 上面的 name 匹配可能落空，这里按「容器前缀」再兜底一次。
                    if not tmp["git_linked"] and tmp["id"] is None:
                        owner_id = self._git_project_by_container_prefix(
                            j['Name'], git_ids, git_rows)
                        if owner_id:
                            tmp["id"] = owner_id
                    if tmp["id"] in git_ids:
                        tmp["git_linked"] = True

                    compose_project.append(tmp)

                compose_project = self._normalize_git_run_status(
                    compose_project, git_ids)
                compose_project = self._append_git_pending_projects(
                    compose_project, stacks_info, git_rows)

                if hasattr(get, '_ws'):
                    setattr(get._ws, 'btws_get_project_list', True)
                    get._ws.send(json.dumps(self.wsResult(
                        True,
                        data=sorted(compose_project, key=lambda x: x["time"] if x["time"] is not None else float('-inf'), reverse=True),
                    )))

                time.sleep(2)
        except Exception as e:
            return public.return_message(-1, 0, str(e))

    # 2026/11/23 列表项增加 git_linked 标记。前端需要区分「真的没关联仓库」
    # 和「关联了但列表里查不到」两种状态，前者显示「关联 Git」入口，后者显示 Git 徽标。
    def _git_bindings(self):
        """一次取出全部绑定行，供列表循环复用；表未建时返回空列表。"""
        try:
            rows = dp.sql("dk_compose_git").select()
        except Exception:
            return []
        return [row for row in (rows or []) if isinstance(row, dict)]

    @staticmethod
    def _git_linked_ids(git_rows=None):
        """从绑定行里取 project_id 集合。"""
        ids = set()
        for row in git_rows or []:
            try:
                ids.add(int(row.get("project_id") or 0))
            except (TypeError, ValueError):
                continue
        ids.discard(0)
        return ids

    def _git_project_by_container_prefix(self, compose_name, git_ids, git_rows=None):
        """
            Git 项目的容器名是 `<project_key>-<service>-1`，而 project_key 就是
            md5(xsssec(项目名))；`docker-compose ls` 的 Name 可能因 -f 不同而变成
            别的名字，这里按前缀反查项目。
        """
        if not compose_name or not git_ids:
            return None
        name = str(compose_name)
        for row in git_rows or []:
            try:
                project_id = int(row.get("project_id") or 0)
            except (TypeError, ValueError):
                continue
            if project_id not in git_ids:
                continue
            key = str(row.get("project_key") or "")
            if key and (name == key or name.startswith(key + "-")
                        or name.startswith(key + "_")):
                return project_id
        return None

    # 2026/11/20 前端列表的状态徽标只认 running / exited，其余一律显示 Abnormal。
    # `docker-compose ls` 对 Git 项目可能返回 created / restarting / paused 等
    # （例如 depends_on 依赖还没健康、容器建好但未启动），这类中间态并不是异常，
    # 这里归一到 exited（Stopped），并把原始值放到 run_status_raw 便于排查。
    # 只处理已绑定 Git 的项目，本地 Compose 项目的行为完全不变。
    GIT_RUN_STATUS_ALIASES = ("created", "restarting", "starting", "paused", "removing")

    def _normalize_git_run_status(self, compose_project, git_ids=None):
        try:
            if not any(item.get("run_status") in self.GIT_RUN_STATUS_ALIASES
                       for item in compose_project):
                return compose_project
            if git_ids is None:
                git_ids = self._git_linked_ids(self._git_bindings())
            for item in compose_project:
                raw = str(item.get("run_status") or "")
                if raw not in self.GIT_RUN_STATUS_ALIASES:
                    continue
                if item.get("id") not in git_ids:
                    continue
                item["run_status_raw"] = raw
                item["run_status"] = "exited"
                item["git_linked"] = True
        except Exception:
            public.print_log(
                "compose git normalize run status failed: {}".format(
                    public.get_error_info()))
        return compose_project

    # 2026/11/20 Git 部署的项目在首次部署成功前还没有容器，
    # `docker-compose ls` 里查不到它，上面按 ls 遍历的逻辑会把它漏掉。
    # 这里把「已绑定 Git 但还没出现在列表里」的项目补上，避免用户创建完看不到项目。
    def _append_git_pending_projects(self, compose_project, stacks_info, git_rows=None):
        try:
            listed_names = {str(item.get("name") or "") for item in compose_project}
            listed_ids = {item.get("id") for item in compose_project if item.get("id")}
            if git_rows is None:
                git_rows = self._git_bindings()
            if not git_rows:
                return compose_project
            by_id = {row.get("id"): row for row in stacks_info or []}
            for git_row in git_rows:
                project_id = git_row.get("project_id")
                if project_id in listed_ids:
                    continue
                stack = by_id.get(project_id)
                if not stack:
                    continue
                name = str(stack.get("name") or "")
                if name in listed_names:
                    continue
                compose_project.append({
                    "id": project_id,
                    "name": name,
                    "status": "1",
                    "path": str(stack.get("path") or ""),
                    "template_id": None,
                    "time": stack.get("time"),
                    "remark": stack.get("remark") or "",
                    "run_status": "exited",
                    "container_count": 0,
                    # 前端可据此显示「Git · 部署中/未部署」标记
                    "git_linked": True,
                })
                listed_names.add(name)
                listed_ids.add(project_id)
        except Exception:
            public.print_log(
                "compose git append pending projects failed: {}".format(
                    public.get_error_info()))
        return compose_project

    # 2026/11/20 Git 项目首次部署前 stacks.path 为空，现有启停按钮会传空 path，
    # 触发 check_file 的「[] file does not exist」。这里按项目名反推工作区里的 compose 文件。
    def _git_compose_path(self, get):
        name = str(get.get("name", "") or get.get("project_name", "") or "").strip()
        if not name:
            return ""
        try:
            # 列表返回的 name 是 stacks 里已转义的值；手工调用时可能是原始名，
            # 两种都试一遍，避免 & < > 被重复转义后查不到。
            stack = dp.sql("stacks").where("name=?", (name,)).find()
            if not isinstance(stack, dict) and name != public.xsssec(name):
                stack = dp.sql("stacks").where(
                    "name=?", (public.xsssec(name),)).find()
            if not isinstance(stack, dict):
                return ""
            stored = str(stack.get("path") or "").strip()
            if stored:
                return stored
            from mod.project.docker.compose_git.base import ComposeGitBase
            base = ComposeGitBase()
            binding = base.get_binding(int(stack.get("id") or 0))
            if not binding:
                return ""
            repo = base.repo_dir(str(binding.get("project_key") or ""))
            relative = str(binding.get("compose_path") or "").strip()
            candidates = [os.path.join(repo, relative)] if relative else [
                os.path.join(repo, item) for item in
                ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")]
            for candidate in candidates:
                if os.path.isfile(candidate):
                    return candidate
        except Exception:
            public.print_log(public.get_error_info())
        return ""

    # 2026/11/23 `docker-compose ls` 的 ConfigFiles 在同一个 project name 用过多个
    # -f 时是逗号拼接（例如 Git 项目绑定后，旧的目录 compose 与工作区 compose
    # 被同一个 project name 复用），直接拿去做 os.path.exists 必然失败。
    # 这里优先取面板登记过的 stacks.path，其次取第一个真实存在的文件。
    def _resolve_path_value(self, raw, preferred=""):
        text = str(raw or "").strip()
        if not text:
            return ""
        parts = [item.strip() for item in text.split(",") if item.strip()]
        preferred = str(preferred or "").strip()
        if len(parts) == 1:
            # 单文件时保持原值；只有它已不存在而面板登记过另一份时才切换
            if os.path.isfile(parts[0]):
                return text
            if preferred and preferred != parts[0] and os.path.isfile(preferred):
                return preferred
            return text
        if preferred and preferred in parts:
            return preferred
        for item in parts:
            if os.path.isfile(item):
                return item
        # 都不存在时保留第一段，交给原有逻辑给出可读报错
        return parts[0]

    def _normalize_path(self, get):
        """把 get.path 归一成单个可用的 compose 文件路径，返回是否非空。"""
        raw = str(get.get("path", "") or "").strip()
        preferred = ""
        try:
            name = str(get.get("name", "") or get.get("project_name", "") or "").strip()
            if name:
                stack = dp.sql("stacks").where("name=?", (name,)).find()
                if not isinstance(stack, dict) and name != public.xsssec(name):
                    stack = dp.sql("stacks").where(
                        "name=?", (public.xsssec(name),)).find()
                if isinstance(stack, dict):
                    preferred = str(stack.get("path") or "").strip()
        except Exception:
            preferred = ""
        resolved = self._resolve_path_value(raw, preferred)
        if resolved and resolved != raw:
            get.path = resolved
        return bool(resolved)

    def _prefill_git_path(self, get):
        """path 为空时尝试用 Git 绑定推导 compose 文件；仍为空则提示先部署。"""
        if self._normalize_path(get):
            return True
        resolved = self._git_compose_path(get)
        if resolved:
            get.path = resolved
            return True
        name = str(get.get("name", "") or get.get("project_name", "") or "").strip()
        if hasattr(get, "_ws"):
            message = public.lang(
                "This Git project has not been deployed yet, so there are no containers to control. "
                "Please deploy it first") if name else public.lang(
                "The path parameter cannot be empty")
            get._ws.send(json.dumps(self.wsResult(False, message, data=-1, code=2)))
        return False

    # 这几个入口在 composeMod 里直接读 get.path，本类只做 path 归一，
    # 其它行为全部交回原有实现。
    # ps 会被 get_project_list 每 2 秒对每个项目调用一次，这里只按「第一个存在的文件」
    # 归一，不再额外查库，避免给列表轮询加开销。
    def ps(self, get):
        raw = str(get.get("path", "") or "").strip()
        resolved = self._resolve_path_value(raw)
        if resolved and resolved != raw:
            get.path = resolved
        return super(main, self).ps(get)

    def get_config(self, get):
        self._normalize_path(get)
        return super(main, self).get_config(get)

    def get_logs(self, get):
        self._normalize_path(get)
        return super(main, self).get_logs(get)

    # Git 项目首次部署前 stacks.path 为空，现有启停走 check_file 会报
    # 「[] file does not exist」。这几个入口先补全 path，再交给原有实现。
    def start(self, get):
        if not self._prefill_git_path(get):
            return
        return super(main, self).start(get)

    def stop(self, get):
        if not self._prefill_git_path(get):
            return
        return super(main, self).stop(get)

    def restart(self, get):
        if not self._prefill_git_path(get):
            return
        return super(main, self).restart(get)

    def down(self, get):
        if not self._prefill_git_path(get):
            return
        return super(main, self).down(get)

    # 2026/2/26 下午8:55 获取指定compose.yml的docker-compose ps  增加异常处理和类型检查，防止WebSocket推送过程中出现错误导致循环崩溃
    def get_project_ps(self, get):
        '''
            @name 获取指定 compose.yml 的 docker-compose ps 实时状态（WebSocket 推送）
            @author wzz <2026/2/26>
            @param get.path: compose 项目路径
            @return dict {"status": True/False, "msg": "..."}
        '''
        try:
            if self.def_name is None:
                self.set_def_name(get.def_name)

            # ConfigFiles 可能是逗号拼接的多文件路径，先归一成实际存在的那个
            if hasattr(get, 'path') and get.path:
                self._normalize_path(get)

            # 确保 path 存在
            if not hasattr(get, 'path') or not get.path:
                return public.return_message(-1, 0, "Missing 'path' parameter")

            ws_flag_attr = f'btws_get_project_ps_{get.path}'

            # 防止重复订阅
            if hasattr(get, '_ws') and hasattr(get._ws, ws_flag_attr):
                result = self.wsResult(True, data=[])
                try:
                    get._ws.send(json.dumps(result))
                except:
                    pass
                return result

            from btdockerModelV2.dockerSock import container
            sk_container = container.dockerContainer()

            while True:
                try:
                    compose_list = self.ps(get)
                    # 强制确保是 list
                    if not isinstance(compose_list, list):
                        compose_list = []

                    # 发送空结果并退出（无容器）
                    if len(compose_list) == 0:
                        if hasattr(get, '_ws'):
                            try:
                                get._ws.send(json.dumps(self.wsResult(True, data=[])))
                            except:
                                pass
                        break

                    # 处理每个容器
                    for l in compose_list:
                        if not isinstance(l, dict):
                            continue

                        # 补全 Image
                        if "Image" not in l:
                            l["Image"] = ""
                            if l.get("ID"):
                                try:
                                    inspect = sk_container.get_container_inspect(l["ID"])
                                    l["Image"] = inspect.get("Config", {}).get("Image", "")
                                except:
                                    pass  # 忽略 inspect 失败

                        # 补全 Ports 字符串
                        if "Ports" not in l:
                            l["Ports"] = ""
                            publishers = l.get("Publishers")
                            if publishers and isinstance(publishers, list):
                                for p in publishers:
                                    if not isinstance(p, dict):
                                        continue
                                    url = p.get("URL", "")
                                    target = p.get("TargetPort", "")
                                    proto = p.get("Protocol", "")
                                    pub_port = p.get("PublishedPort", "")
                                    if url == "":
                                        l["Ports"] += f"{target}/{proto},"
                                    else:
                                        l["Ports"] += f"{url}:{pub_port}->{target}/{proto},"

                        # 构造结构化 ports（兼容 containerModel.struct_container_ports）
                        ports_data = {}
                        publishers = l.get("Publishers")
                        if publishers and isinstance(publishers, list):
                            for port in publishers:
                                if not isinstance(port, dict):
                                    continue
                                key = f"{port.get('TargetPort', '')}/{port.get('Protocol', '')}"
                                host_ip = port.get("URL", "")
                                host_port = str(port.get("PublishedPort", ""))
                                entry = {"HostIp": host_ip, "HostPort": host_port}
                                if key not in ports_data:
                                    ports_data[key] = [entry] if host_ip else None
                                elif ports_data[key] is not None:
                                    ports_data[key].append(entry)
                        l["ports"] = ports_data

                    # 推送数据
                    if hasattr(get, '_ws'):
                        setattr(get._ws, ws_flag_attr, True)
                        try:
                            get._ws.send(json.dumps(self.wsResult(True, data=compose_list)))
                        except:
                            # WebSocket 已断开，退出循环
                            break

                    time.sleep(2)

                except Exception:
                    # 内部循环异常，安全退出
                    break

            return self.wsResult(True, data=[])

        except Exception as e:
            return public.return_message(-1, 0, str(e))

    # 2024/11/11 14:34 获取所有正在运行的容器信息和已安装的应用信息
    def get_some_info(self, get):
        '''
            @name 获取所有正在运行的容器信息和已安装的应用信息
        '''
        get.type = get.get("type", "container")
        if not get.type in ("container", "app"):
            return public.return_message(-1, 0, public.lang("Only container and app types are supported"))

        if get.type == "container":
            from btdockerModelV2.dockerSock import container
            sk_container = container.dockerContainer()
            sk_container_list = sk_container.get_container()

            data = []
            for container in sk_container_list:
                if not "running" in container["State"]: continue

                port_list = []
                for p in container["Ports"]:
                    if not "PublicPort" in p: continue
                    if not p["PublicPort"] in port_list:
                        port_list.append(p["PublicPort"])

                data.append({
                    "id": container["Id"],
                    "name": container["Names"][0].replace("/", ""),
                    "status": container["State"],
                    "image": container["Image"],
                    "created_time": container["Created"],
                    "ports": port_list,
                })

            return public.return_message(0, 0, data)
        else:
            get.row = 10000
            installed_apps = self.get_installed_apps(get)['message']
            not_allow_category = ("Database", "System")
            if installed_apps and installed_apps.get('data', []):
                for app in installed_apps["data"]:
                    if not "running" in app["status"]:
                        installed_apps["data"].remove(app)
                    if app["apptype"] in not_allow_category:
                        installed_apps["data"].remove(app) if app in installed_apps["data"] else None

            # return public.returnResult(status=installed_apps["status"], data=installed_apps["data"])
            return public.return_message(0, 0, installed_apps)

    def generate_apphub(self, get):
        '''
            @name 解析外部应用列表
            @author csj <2025/7/9>
            @return dict{"status":True/False,"msg":"提示信息"}
        '''
        return AppHub().generate_apphub(get)

    def create_app(self,get):
        '''
            @name 创建应用
            @author csj <2025/7/9>
            @return dict{"status":True/False,"msg":"提示信息"}
        '''
        if get.get("appid","0") == "-1": # 从apphub创建应用
            self.templates_path = os.path.join(AppHub.hub_home_path, "templates")
            self.apps_json_file = os.path.join(AppHub.hub_home_path, "apps.json")

            version = get.get("version","latest")
            app_name = get.get("app_name","")

            if not os.path.exists(self.templates_path):
                os.makedirs(self.templates_path)

            #/www/dk_project/dk_app/apphub/apphub/templates/app_name/version
            app_version_path = os.path.join(AppHub.hub_home_path, app_name, version)
            if not os.path.exists(app_version_path):
                return public.return_message(-1, 0, public.lang("Version {} for applying {} does not exist", (version, app_name)))

            # /www/dk_project/dk_app/apphub/apphub/templates/app_name
            app_template_path = os.path.join(self.templates_path, app_name)

            public.ExecShell("\cp -r {} {}".format(app_version_path,app_template_path))

        return super().create_app(get)

    def get_apphub_config(self, get):
        '''
            @name 获取apphub配置
            @author csj <2025/7/9>
            @return dict{"status":True/False,"data":{}}
        '''
        return public.return_message(0, 0, AppHub.get_config())

    def set_apphub_git(self,get):
        '''
            @name 设置外部应用的git地址
            @author csj <2025/7/9>
            @param get: git_url, git_branch, user, password
        '''
        if not hasattr(get, 'git_url') or not get.git_url:
            return public.return_message(-1, 0, public.lang("GIT ADDRESS IS NOT SET"))
        if not hasattr(get, 'git_branch') or not get.git_branch:
            return public.return_message(-1, 0, public.lang("The branch name is not set"))

        return AppHub().set_apphub_git(get)

    def import_git_apphub(self,get):
        '''
            @name 从git导入外部应用
            @author csj <2025/7/9>
        '''
        return AppHub().import_git_apphub(get)

    def install_apphub(self,get):
        '''
            @name 安装apphub所需环境
            @author csj <2025/7/9>
        '''
        return AppHub().install_apphub(get)

    def import_zip_apphub(self,get):
        '''
            @name 从zip包导入外部应用
            @author csj <2025/7/9>
            @param get: sfile: zip文件路径
        '''
        if not hasattr(get, 'sfile') or not get.sfile:
            return public.return_message(-1, 0, public.lang("The zip file path is not set"))

        return AppHub().import_zip_apphub(get)

    def parser_zip_apphub(self,get):
        '''
            @name 解析zip包
            @author csj <2025/7/9>
            @param get: sfile: zip文件路径
            @return dict{"status":True/False,"data":[]}
        '''
        if not hasattr(get, 'sfile') or not get.sfile:
            return public.return_message(-1, 0, public.lang("Please select the file path"))

        app_list = []
        files = get.sfile.split(',')
        for sfile in files:
            get.sfile = sfile

            apps = AppHub().parser_zip_apphub(get)
            app_list.extend(apps)
        public.print_log(app_list)
        return public.return_message(0, 0, app_list)



if __name__ == '__main__':
    pass
