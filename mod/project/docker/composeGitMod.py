# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# ------------------------------
# docker compose - 从 git 部署（HTTP 入口）
# 路由：/v2/mod/docker/composeGit/<action>
# ------------------------------
import json
import os
import shutil
import sys
import time

if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")
if "/www/server/panel/class_v2" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class_v2")

import public
from btdockerModelV2 import dk_public as dp
from mod.project.docker.compose_git.base import (
    DEFAULT_IGNORE_PATHS, DEFAULT_DEPLOY_TIMEOUT, DEPLOY_TIMEOUT_MIN,
    DEPLOY_TIMEOUT_MAX, DEFAULT_CONCURRENCY_POLICY, CONCURRENCY_POLICIES,
)
from mod.project.docker.compose_git.deploy_manage import ComposeGitDeploy


def _to_request_data(get):
    """把面板的 dict_obj / dict 统一转成普通 dict。"""
    if isinstance(get, dict):
        return dict(get)
    if hasattr(get, "get_items"):
        return dict(get.get_items())
    return dict(get.__dict__)


def _read_project_id(get):
    """从请求里取 project_id，兼容 Compose 列表返回的字段名 id。"""
    if not hasattr(get, "get"):
        return None
    raw = get.get("project_id", None)
    if raw in (None, ""):
        raw = get.get("id", None)
    if isinstance(raw, str):
        raw = raw.strip()
    return raw


class main(ComposeGitDeploy):

    def __init__(self):
        ComposeGitDeploy.__init__(self)

    # ------------------------------------------------------------ 参数
    @staticmethod
    def _data(get):
        return _to_request_data(get)

    @staticmethod
    def _raw_project_id(get):
        return _read_project_id(get)

    @staticmethod
    def _project_id(get, required=True):
        """
            读取并校验 project_id（即 stacks.id，必须是正整数）。
            - 兼容 Compose 列表返回的字段名 id（列表里项目主键就叫 id）
            - 传了非法值时报「类型错误」而不是「未传」，避免排查被误导
        """
        raw = _read_project_id(get)
        if raw is None or raw == "":
            if required:
                raise ValueError(
                    "project_id is required "
                    "(send it as POST form/JSON field or query parameter)")
            return 0
        try:
            project_id = int(raw)
        except (TypeError, ValueError):
            raise ValueError(
                "project_id must be an integer (the id of the Compose project): {}".format(raw))
        if project_id <= 0:
            raise ValueError("project_id must be a positive integer")
        return project_id

    # ------------------------------------------------------------ 项目定位
    @staticmethod
    def _request_path(get):
        data = _to_request_data(get)
        path = str(data.get("path") or data.get("compose_file") or "").strip()
        return path

    def _compose_name_for_path(self, path):
        """按 compose 文件路径查 docker-compose 的项目名（即容器前缀）。"""
        try:
            returncode, output = self.run_compose(
                ["ls", "-a", "--format", "json"], timeout=60)
            if returncode == 0:
                items = self.json_loads(str(output).strip(), [])
                if isinstance(items, list):
                    for item in items:
                        if str(item.get("ConfigFiles") or "") == path:
                            return str(item.get("Name") or "")
        except Exception:
            pass
        return ""

    def resolve_project(self, get, create_missing=False, allow_unregistered=False):
        """
            定位 Compose 项目，返回 (project_id, stacks 行)。

            project_id 与 path 二选一即可：
            - 传 project_id  : 直接按 stacks.id 查
            - 传 path        : 按 compose 文件路径查 stacks 行。
                               应用商店装的 Compose 项目（如 billionmail）在 stacks
                               里没有行，列表里的 id 就是 null，只能靠 path 定位：
                               - create_missing=True（绑定场景）补一条记录，
                                 让后续按 id 的操作有稳定锚点；
                               - allow_unregistered=True（只读场景）返回 id=0 的伪行，
                                 调用方据此返回「未关联」。
        """
        raw = self._raw_project_id(get)
        if raw not in (None, ""):
            project_id = self._project_id(get)
            project = self.project(project_id)
            if not project:
                raise ValueError("The Compose project does not exist")
            return project_id, project

        path = self._request_path(get)
        if not path:
            raise ValueError(
                "project_id or path is required "
                "(pass stacks.id, or the compose file path from the Compose list)")
        if not os.path.isabs(path):
            raise ValueError("path must be the absolute compose file path")
        if not os.path.isfile(path):
            raise ValueError("The compose file does not exist: {}".format(path))

        row = dp.sql("stacks").where("path=?", (path,)).find()
        if isinstance(row, dict):
            return int(row.get("id") or 0), row

        name = self._compose_name_for_path(path) or (
            os.path.basename(os.path.dirname(path)))
        if allow_unregistered:
            return 0, {"id": 0, "path": path, "name": name, "remark": ""}
        if not create_missing:
            raise ValueError(
                "This Compose project has no panel record yet; "
                "pass path to bind_repository to link it first")

        # 应用商店等来源的项目没有 stacks 行：补一条，name 取实际 compose 项目名，
        # 这样既能让现有列表按 name==Name 精确匹配，也能让 -p 命中同一组容器。
        stacks_id = dp.sql("stacks").insert({
            "name": public.xsssec(name),
            "status": "1",
            "path": path,
            "template_id": None,
            "time": int(time.time()),
            "remark": "",
        })
        if not isinstance(stacks_id, int):
            raise ValueError("Failed to register the Compose project")
        return stacks_id, self.project(stacks_id)

    def _binding_payload(self, get_data, binding=None):
        """从请求合并出绑定字段（含 token 密文与鉴权类型）。"""
        config = self.build_config(get_data, binding)
        token_cipher, auth_type = self.store_token(config)
        if binding and not token_cipher and auth_type == "token":
            # 编辑时 token 留空表示沿用旧密文
            token_cipher = str(binding.get("token_cipher") or "")
        payload = {
            "repo": config.get("repo", ""),
            "branch": config.get("branch", ""),
            "auth_type": auth_type,
            "key_path": config.get("key_path", ""),
            "username": config.get("username", ""),
            "token_cipher": token_cipher,
        }
        payload.update(self._setting_payload(get_data))
        payload["compose_source"] = payload.get("compose_source") or "git"
        payload["env_source"] = payload.get("env_source") or "git"
        return payload

    def _setting_payload(self, get_data):
        """
            只涉及部署行为、不涉及仓库与鉴权的配置项。
            单独拆出来，供 save_git_conf 在「只改开关」时也能落库——
            之前这些字段跟着仓库字段一起走，只传 auto_deploy 会被整段跳过。
        """
        payload = {}
        for field in ("compose_source", "env_source"):
            value = str(get_data.get(field) or "").strip() if field in get_data else ""
            if value:
                payload[field] = value
        if "compose_path" in get_data:
            # 允许传空来清空自定义路径（回退到自动探测）
            payload["compose_path"] = str(get_data.get("compose_path") or "").strip()
        if "env_path" in get_data:
            payload["env_path"] = str(get_data.get("env_path") or "").strip()
        if "panel_compose_content" in get_data:
            payload["panel_compose_content"] = str(get_data.get("panel_compose_content") or "")
        if "panel_env_content" in get_data:
            payload["panel_env_content"] = str(get_data.get("panel_env_content") or "")
        if "auto_deploy" in get_data:
            payload["auto_deploy"] = 1 if str(get_data.get("auto_deploy")) in (
                "1", "true", "True", "yes", "on") else 0
        if "number_copies" in get_data:
            payload["number_copies"] = self._number_copies(get_data.get("number_copies"))
        if "ignore_paths" in get_data:
            payload["ignore_paths"] = json.dumps(self._ignore_paths(get_data.get("ignore_paths")))
        if "deploy_timeout" in get_data:
            payload["deploy_timeout"] = self._deploy_timeout(get_data.get("deploy_timeout"))
        if "concurrency_policy" in get_data:
            payload["concurrency_policy"] = self._concurrency_policy(
                get_data.get("concurrency_policy"))
        return payload

    @staticmethod
    def _deploy_timeout(value, fallback=DEFAULT_DEPLOY_TIMEOUT):
        """部署超时（分钟），越界/非法回落到默认 15 分钟。"""
        try:
            minutes = int(value)
        except (TypeError, ValueError):
            return fallback
        if minutes < DEPLOY_TIMEOUT_MIN or minutes > DEPLOY_TIMEOUT_MAX:
            return fallback
        return minutes

    @staticmethod
    def _concurrency_policy(value, fallback=DEFAULT_CONCURRENCY_POLICY):
        policy = str(value or "").strip().lower()
        return policy if policy in CONCURRENCY_POLICIES else fallback

    @staticmethod
    def _number_copies(value, fallback=5):
        try:
            count = int(value)
        except Exception:
            return fallback
        count = max(1, min(20, count))
        try:
            import PluginLoader
            if PluginLoader.get_auth_state() < 1 and count != 5:
                return 5
        except Exception:
            pass
        return count

    @staticmethod
    def _ignore_paths(value):
        if value is None or value == "":
            return list(DEFAULT_IGNORE_PATHS)
        if isinstance(value, (list, tuple)):
            items = [str(item).strip() for item in value]
        else:
            text = str(value).strip()
            parsed = None
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                except Exception:
                    parsed = None
            if isinstance(parsed, list):
                items = [str(item).strip() for item in parsed]
            else:
                items = [item.strip() for item in text.split(",")]
        return [item for item in items if item]

    # ------------------------------------------------------------ 仓库 / 分支
    def get_remote_branches(self, get):
        try:
            data = self._data(get)
            project_id = 0
            try:
                project_id = int(data.get("project_id") or 0)
            except Exception:
                project_id = 0
            binding = self.get_binding(project_id) if project_id else None
            config = self.build_config(data, binding)
            default_branch, branches = self.remote_branches(config)
            return public.return_message(0, 0, {
                "auth_type": config.get("auth_type", "public"),
                "default_branch": default_branch,
                "branches": branches,
            })
        except Exception as exc:
            return public.return_message(-1, 0, "Connection to GIT failed: {}".format(exc))

    # ------------------------------------------------------------ 创建项目
    def purge_orphan_binding(self, project_key):
        """
            清掉指向已不存在 stacks 行的绑定。
            旧版本删除项目时没清 dk_compose_git，留下孤儿绑定；
            若不清掉，同名重建会被「already linked」永久挡住。
            返回被清理的 binding（或 None）。
        """
        try:
            binding = self.get_binding_by_project_key(project_key)
            if not binding:
                return None
            project_id = int(binding.get("project_id") or 0)
            row = dp.sql("stacks").where("id=?", (project_id,)).find() if project_id else None
            if isinstance(row, dict):
                # 项目还在，属于真正在用的绑定，不能动
                return None
            self.purge_binding(binding)
            public.print_log(
                "compose git purged orphan binding: project_key={} project_id={}".format(
                    project_key, project_id))
            return binding
        except Exception:
            public.print_log("compose git purge orphan binding failed: {}".format(
                public.get_error_info()))
            return None

    def create_from_git(self, get):
        """
            从 Git 创建 Compose 项目。

            这里**只做轻量校验**（仓库可达 + 分支存在），不在 web 请求里 clone：
            大仓库完整 clone 动辄几分钟，会把请求拖到网关超时，前端表现为
            「转很久、返回空，刷新一下项目才出来」。

            克隆、compose 配置校验、首次部署全部交给后台 worker —— 这些步骤
            本来就在部署流水线里。因此本接口会：
              - 立刻把项目写进 stacks 并建立绑定（列表中马上可见）
              - 返回 deploy_id，前端照常轮询 get_deploy_status 即可
              - 仓库里没有 compose 文件、compose 写错等错误，在部署记录里以
                stage=config 失败呈现；用户改配置后重新部署即可
        """
        data = self._data(get)
        project_name = str(data.get("project_name") or "").strip()
        remark = str(data.get("remark") or "").strip()
        project_id = 0
        created_stacks = False
        created_binding = False
        try:
            if not project_name:
                raise ValueError("project_name is required")
            config = self.build_config(data)
            branch = str(config.get("branch") or data.get("branch") or "").strip()
            default_branch, branches = self.remote_branches(config)
            if not branch:
                branch = default_branch
            if not branch:
                raise ValueError("Git branch is required")
            if branches and branch not in branches:
                raise ValueError("The selected remote branch does not exist")
            config["branch"] = branch

            project_key = self.project_key(project_name)
            if dp.sql("stacks").where("name=?", (public.xsssec(project_name),)).count():
                raise ValueError("The project name already exists!")
            # 绑定可能指向已被删除的 stacks 行（旧版本删除项目时没清绑定），
            # 这种孤儿绑定不能挡住同名重建：先收走再继续。
            self.purge_orphan_binding(project_key)
            if self.get_binding_by_project_key(project_key):
                raise ValueError("This Compose project is already linked to a Git repository")

            self.ensure_tables()

            stacks_id = dp.sql("stacks").insert({
                "name": public.xsssec(project_name),
                "status": "1",
                "path": "",
                "template_id": None,
                "time": int(time.time()),
                "remark": public.xsssec(remark),
            })
            if not isinstance(stacks_id, int):
                raise ValueError("Failed to register the Compose project")
            created_stacks = True
            project_id = stacks_id

            payload = self._binding_payload(data)
            payload.update({
                "project_key": project_key,
                "branch": branch,
                "repo": config.get("repo", ""),
                "auth_type": payload.get("auth_type", "public"),
            })
            self.upsert_binding(project_id, payload)
            created_binding = True

            auto_deploy = str(data.get("auto_deploy") or "0") in (
                "1", "true", "True", "yes", "on")
            if auto_deploy:
                access_key = self.ensure_hook(project_key)
                if not access_key:
                    # 自动部署是创建时明确要求的配置，建不了 hook 就不要留下
                    # 一个「开关关掉但用户以为开了」的项目。
                    raise ValueError("Failed to register the webhook: {}".format(
                        self.hook_error or "the webhook plugin is not available"))
                update = {"auto_deploy": 1, "hook_access_key": access_key}
            else:
                # 未开启自动部署时不创建 hook，避免误触发
                self.remove_hook(project_key)
                update = {"auto_deploy": 0, "hook_access_key": ""}
            self.upsert_binding(project_id, update)

            queued = self.enqueue(project_id, "manual", "git_latest", branch)
            queued.update({
                "project_id": project_id,
                "project_key": project_key,
                "branch": branch,
                # 克隆与检出都在 worker 里，此刻还没有 commit；
                # 部署完成后从部署记录的 commit_hash 取
                "commit_hash": "",
                "commit_hash_short": "",
                "message": "Compose project created and deployment queued",
            })
            public.set_module_logs("docker", "compose_git_create", 1)
            return public.return_message(0, 0, queued)
        except Exception as exc:
            # 只回滚「项目登记阶段」的失败。部署失败不影响项目本身：
            # 项目已入库，用户可以改配置后重新部署。
            if created_binding and project_id:
                self.delete_binding(project_id)
                self.delete_deploy_records(project_id)
            if created_stacks and project_id:
                try:
                    dp.sql("stacks").delete(id=project_id)
                except Exception:
                    pass
            return public.return_message(-1, 0, str(exc))

    # ------------------------------------------------------------ 绑定 / 配置
    def bind_repository(self, get):
        data = self._data(get)
        try:
            # project_id 与 path 二选一；应用商店装的 Compose 项目没有 stacks 行，
            # 传 path 时补一条记录，让后续按 id 的操作有稳定锚点。
            project_id, project = self.resolve_project(get, create_missing=True)
            if self.get_binding(project_id):
                raise ValueError(
                    "This Compose project is already linked to a Git repository")
            config = self.build_config(data)
            branch = str(config.get("branch") or "").strip()
            default_branch, branches = self.remote_branches(config)
            if not branch:
                branch = default_branch
            if branches and branch and branch not in branches:
                raise ValueError("The selected remote branch does not exist")
            config["branch"] = branch

            project_key = self._existing_project_key(project)
            self.ensure_workspace(project_key)
            payload = self._binding_payload(data)
            payload.update({
                "project_key": project_key,
                "branch": branch,
                "repo": config.get("repo", ""),
            })
            self.upsert_binding(project_id, payload)
            access_key = self.ensure_hook(project_key) if payload.get("auto_deploy") else ""
            if payload.get("auto_deploy") and not access_key:
                # 绑定与布置 hook 是同一次请求，失败时整条绑定要撤回，
                # 否则用户得到一个「已关联但没有 webhook」的半成品状态。
                self.delete_binding(project_id)
                raise ValueError("Failed to register the webhook: {}".format(
                    self.hook_error or "the webhook plugin is not available"))
            if not access_key:
                self.remove_hook(project_key)
            self.upsert_binding(project_id, {
                "auto_deploy": 1 if access_key else 0,
                "hook_access_key": access_key,
            })
            public.set_module_logs("docker", "compose_git_bind", 1)
            return public.return_message(0, 0, {
                "project_id": project_id,
                "project_key": project_key,
                "branch": branch,
                "message": "Repository linked successfully. No deployment was triggered",
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def _existing_project_key(self, project):
        """
            已有本地项目沿用其实际 compose 项目名（docker-compose ls 的 Name），
            取不到时回退到 md5(xsssec(name))，与现有创建流程一致。
        """
        name = str(project.get("name") or "")
        path = str(project.get("path") or "")
        fallback = public.md5(public.xsssec(name))
        if path:
            returncode, output = self.run_compose(["ls", "-a", "--format", "json"], timeout=60)
            if returncode == 0:
                data = self.json_loads(str(output).strip(), [])
                if isinstance(data, list):
                    for item in data:
                        if str(item.get("ConfigFiles") or "") == path:
                            # 本地项目的 compose 项目名即其容器前缀，绑定后必须沿用
                            return str(item.get("Name") or fallback)
        if name and public.md5(name) == name:
            return name
        return fallback

    def get_git_conf(self, get):
        try:
            project_id, project = self.resolve_project(get, allow_unregistered=True)
            binding = self.get_binding(project_id) if project_id else None
            if not binding:
                # 未关联（含应用商店安装、stacks 里还没有行的项目）一律返回空对象，
                # 保持「message 为空 = 未关联」这一前端契约。
                return public.return_message(0, 0, {})
            auth_type = str(binding.get("auth_type") or "public")
            key_path = str(binding.get("key_path") or "") if auth_type == "ssh_key" else ""
            ssh_key = ""
            if key_path:
                ssh_key = str(public.readFile(key_path + ".pub") or "").strip()
            access_key = str(binding.get("hook_access_key") or "")
            if not access_key and int(binding.get("auto_deploy", 0) or 0) == 1:
                access_key = self.ensure_hook(str(binding.get("project_key") or ""))
            active = self.get_deploy(int(binding.get("active_deploy_id") or 0)) \
                if binding.get("active_deploy_id") else None
            return public.return_message(0, 0, {
                "project_id": project_id,
                "project_key": binding.get("project_key", ""),
                "repo": binding.get("repo", ""),
                "branch": binding.get("branch", ""),
                "auth_type": auth_type,
                "username": binding.get("username", "") if auth_type == "token" else "",
                "token_configured": bool(binding.get("token_cipher"))
                if auth_type == "token" else False,
                "key_path": key_path,
                "ssh_key": ssh_key,
                "compose_path": binding.get("compose_path") or "",
                "compose_source": binding.get("compose_source", "git"),
                "panel_compose_content": binding.get("panel_compose_content", ""),
                "env_source": binding.get("env_source", "git"),
                "env_path": binding.get("env_path") or "",
                "panel_env_content": binding.get("panel_env_content", ""),
                "ignore_paths": self.binding_ignore_paths(binding),
                "auto_deploy": int(binding.get("auto_deploy", 0) or 0),
                "number_copies": int(binding.get("number_copies", 5) or 5),
                "deploy_timeout": self._deploy_timeout(binding.get("deploy_timeout")),
                "concurrency_policy": self._concurrency_policy(
                    binding.get("concurrency_policy")),
                "webhook_enabled": bool(access_key) and int(
                    binding.get("auto_deploy", 0) or 0) == 1,
                "webhook_url": self.webhook_url(
                    str(binding.get("project_key") or ""), access_key)
                if int(binding.get("auto_deploy", 0) or 0) == 1 else "",
                "active_deploy": self.record_view(active),
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def save_git_conf(self, get):
        data = self._data(get)
        try:
            project_id, _ = self.resolve_project(get)
            binding = self.get_binding(project_id)
            if not binding:
                raise ValueError("This Compose project is not linked to a Git repository")
            project = self.project(project_id)
            if not project:
                raise ValueError("The Compose project does not exist")

            config_fields = ("repo", "repo_url", "auth_type", "branch",
                             "key_path", "username", "token")
            payload = self._setting_payload(data)
            repo_changed = False
            old_branch = str(binding.get("branch") or "")
            if any(field in data for field in config_fields):
                payload.update(self._binding_payload(data, binding))
                config = self.build_config(data, binding)
                default_branch, branches = self.remote_branches(config)
                branch = payload.get("branch") or config.get("branch") or default_branch
                if branches and branch and branch not in branches:
                    raise ValueError("The selected remote branch does not exist")
                payload["branch"] = branch
                # 仓库地址或分支变了，旧缓存必然过期：不清会继续读旧仓库/旧分支，
                # 部署时也可能检出与配置不符的内容。
                repo_changed = (
                    self.normalize_repo(payload.get("repo")) !=
                    self.normalize_repo(binding.get("repo")) or
                    str(payload.get("branch") or "") != old_branch)
            if "compose_path" in data and str(data.get("compose_path") or "").strip():
                # 只校验是仓库内相对路径（禁 .. 与绝对路径），具体文件存在性在部署时校验
                relative = str(data.get("compose_path")).strip().replace("\\", "/").lstrip("/")
                if not relative or ".." in relative.split("/"):
                    raise ValueError(
                        "The compose file path must be a relative path inside the repository")
            if "env_path" in data and str(data.get("env_path") or "").strip():
                # 与 compose_path 同样的相对路径约束
                relative = str(data.get("env_path")).strip().replace("\\", "/").lstrip("/")
                if not relative or ".." in relative.split("/"):
                    raise ValueError(
                        "The env file path must be a relative path inside the repository")
            if payload:
                self.upsert_binding(project_id, payload)

            merged = self.get_binding(project_id) or binding
            project_key = str(merged.get("project_key") or "")
            if repo_changed and project_key:
                # 只清缓存，不动工作区：工作区里是已部署的代码，
                # 下一次部署才会替换它
                self.reset_project_cache(project_key)
            want_auto = int(merged.get("auto_deploy", 0) or 0) == 1
            access_key = self.ensure_hook(project_key) if want_auto else ""
            if want_auto and not access_key:
                # 插件不可用或写文件失败时 ensure_hook 返回空。这里必须显式失败：
                # 否则接口回「保存成功」、开关却被悄悄改回 0，用户完全无从得知。
                self.upsert_binding(project_id, {"auto_deploy": 0, "hook_access_key": ""})
                raise ValueError("Failed to register the webhook: {}".format(
                    self.hook_error or "the webhook plugin is not available"))
            if not access_key:
                # 未开启自动部署：清掉 hook，避免留下能触发构建的旧地址
                self.remove_hook(project_key)
            self.upsert_binding(project_id, {
                "hook_access_key": access_key,
                "auto_deploy": 1 if access_key else 0,
            })
            public.set_module_logs("docker", "compose_git_save_conf", 1)
            return public.return_message(0, 0, {
                "result": "Saved successfully.",
                "webhook_url": self.webhook_url(project_key, access_key) if access_key else "",
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def unbind_git(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            binding = self.get_binding(project_id)
            if not binding:
                return public.return_message(0, 0, {"result": "This project has no Git repository"})
            project_key = str(binding.get("project_key") or "")
            self.remove_hook(project_key)
            self.delete_binding(project_id)
            self.delete_deploy_records(project_id)
            keep_workspace = str(self._data(get).get("keep_workspace") or "1") in ("1", "true", "True")
            if not keep_workspace:
                shutil.rmtree(self.workspace_dir(project_key), ignore_errors=True)
            dp.write_log("Compose project [{}] unlinked from Git".format(
                self.project(project_id).get("name", "") if self.project(project_id) else project_id))
            return public.return_message(0, 0, {
                "result": "The Git repository link was removed. The project and containers were kept",
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    # ------------------------------------------------------------ 提交
    def get_remote_commits(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            project, binding = self.require_binding(project_id)
            data = self._data(get)
            branch = str(data.get("branch") or binding.get("branch") or "").strip()
            if not branch:
                raise ValueError("Git branch is required")
            page = max(1, int(data.get("p") or 1))
            limit = min(100, max(1, int(data.get("limit") or 20)))
            project_key = str(binding.get("project_key") or "")
            # refresh 默认 0：翻页、重复打开列表都读本地快照（30 秒节流）。
            # 显式传 refresh=1 才强制刷新，用于「刷新」按钮。
            raw_refresh = data.get("refresh")
            if raw_refresh is None or str(raw_refresh).strip() == "":
                refresh = self.should_auto_refresh(project_key, branch, page=page)
            else:
                refresh = str(raw_refresh).lower() in ("1", "true", "yes")
            if refresh:
                # 先记节流时间：即便 fetch 失败，30 秒内也不再重复拉起，
                # 避免远端不可达时每次翻页都撞一次超时
                self.mark_refreshed(project_key, branch)
            config = self.build_config({}, binding)
            config["branch"] = branch
            commits, total, _ = self.commits(
                project_key, config, branch,
                page=page, limit=limit, refresh=refresh, interactive=True)
            active = self.get_deploy(int(binding.get("active_deploy_id") or 0)) \
                if binding.get("active_deploy_id") else None
            active_hash = str((active or {}).get("commit_hash") or "")
            for item in commits:
                item["is_deployed"] = bool(active_hash) and item["commit_hash"] == active_hash
            return public.return_message(0, 0, {
                "branch": branch,
                "current_branch": str(binding.get("branch") or ""),
                "current_commit": active_hash,
                # true 表示本次触发了 fetch
                "refreshed": bool(refresh),
                "data": commits,
                "page": {"p": page, "limit": limit, "total": total},
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_commit_detail(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            project, binding = self.require_binding(project_id)
            data = self._data(get)
            branch = str(data.get("branch") or binding.get("branch") or "").strip()
            commit_hash = str(data.get("commit_hash") or "").strip()
            if not branch or not commit_hash:
                raise ValueError("branch and commit_hash are required")
            config = self.build_config({}, binding)
            config["branch"] = branch
            info = self.commit_detail(
                str(binding.get("project_key") or ""), config, branch, commit_hash,
                interactive=True)
            return public.return_message(0, 0, info)
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    # ------------------------------------------------------------ 仓库文件浏览
    def _browse_context(self, get, default_branch="main"):
        """
            文件浏览的公共上下文：(project_key, config, branch)。

            支持两种调用形态：
            - 已建项目：传 project_id（或 path），鉴权沿用绑定记录
            - 尚未建项目：传 repo + auth_type + branch，用仓库地址派生缓存键，
              这样「先选 compose 文件、后创建项目」的流程也能用同一套缓存
            """
        data = self._data(get)
        project_id = 0
        try:
            project_id = int(data.get("project_id") or data.get("id") or 0)
        except Exception:
            project_id = 0
        binding = self.get_binding(project_id) if project_id else None
        config = self.build_config(data, binding)
        branch = str(data.get("branch") or "").strip()
        if not branch:
            branch = str((binding or {}).get("branch") or "").strip() or default_branch
        config["branch"] = branch
        project_key = str((binding or {}).get("project_key") or "")
        return self.repository_cache_key(project_key, config), config, branch

    def get_remote_candidates(self, get):
        """
            列出仓库里可选的 Compose 文件与 env 文件，供「来源 = 从 Git 选择」的下拉使用。

            只回路径列表，不回内容；配合 `get_remote_tree(path=<选中文件>)` 取内容预览。
            与 get_remote_tree 共用同一份目录缓存，先展开目录再取候选不会重复拉 git。
        """
        try:
            data = self._data(get)
            default_branch = str(data.get("default_branch") or "main").strip() or "main"
            cache_key, config, branch = self._browse_context(get, default_branch)
            avail = self.find_repository_files(
                cache_key, config, branch, suffixes=(".yaml", ".yml", ".env"),
                interactive=True)
            compose_files = [
                item for item in avail
                if not item["path"].rsplit("/", 1)[-1].startswith(".env")
            ]
            env_files = [
                item for item in avail
                if item["path"].rsplit("/", 1)[-1].startswith(".env")
            ]
            return public.return_message(0, 0, {
                "branch": branch,
                "compose_files": compose_files,
                "env_files": env_files,
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_remote_tree(self, get):
        """
            仓库浏览：一次返回「目录列表 +（可选）文件内容」，供前端合并展示。

            - 不传 path          -> 只回仓库根目录列表
            - path 是目录        -> 回该目录的子项
            - path 是文件        -> 回它所在目录的列表 + 这个文件的内容
            - include_content=0  -> 只回列表，不读内容（预览关闭时省一次读盘）

            目录列表带 60s 缓存（`refresh=1` 强制刷新），文件内容不缓存。
        """
        try:
            data = self._data(get)
            default_branch = str(data.get("default_branch") or "main").strip() or "main"
            cache_key, config, branch = self._browse_context(get, default_branch)
            path = str(data.get("path") or data.get("file") or data.get("dir") or "").strip()
            include_content = str(
                data.get("include_content", "1")).lower() in ("1", "true", "yes")
            refresh = str(data.get("refresh", "0")).lower() in ("1", "true", "yes")
            view = self.browse_repository(
                cache_key, config, branch, path=path,
                include_content=include_content, refresh=refresh,
                interactive=True)
            # commit 字段用于前端确认「目录与内容来自同一个快照」
            return public.return_message(0, 0, view)
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    # ------------------------------------------------------------ 部署
    def deploy_git(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            project, binding = self.require_binding(project_id)
            data = self._data(get)
            branch = str(data.get("branch") or binding.get("branch") or "").strip()
            if not branch:
                raise ValueError("Git branch is required")
            commit_hash = str(data.get("commit_hash") or "").strip()
            operation_type = "git_commit" if commit_hash else "git_latest"
            queued = self.enqueue(
                project_id, "manual", operation_type, branch, commit_hash=commit_hash)
            queued["branch"] = branch
            queued["commit_hash"] = commit_hash
            queued["operation_type"] = operation_type
            queued["message"] = "Deployment queued"
            public.set_module_logs("docker", "compose_git_deploy", 1)
            return public.return_message(0, 0, queued)
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def rollback(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            data = self._data(get)
            deploy_id = int(data.get("deploy_id") or 0)
            if not deploy_id:
                raise ValueError("deploy_id is required")
            queued = ComposeGitDeploy.rollback_to(self, project_id, deploy_id)
            queued["message"] = "Rollback queued"
            public.set_module_logs("docker", "compose_git_rollback", 1)
            return public.return_message(0, 0, queued)
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_deploy_records(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            data = self._data(get)
            page = max(1, int(data.get("p") or 1))
            limit = min(100, max(1, int(data.get("limit") or 20)))
            branch = str(data.get("branch") or "").strip()
            # 注意：status 允许传数字 0（失败），不能用 `or ""` 兜底，否则 0 会被当成「全部」
            raw_status = data.get("status", "")
            status = "" if raw_status is None else str(raw_status).strip()
            rows = self.list_deploys(project_id, limit=1000, offset=0)
            if branch:
                rows = [row for row in rows if str(row.get("branch") or "") == branch]
            if status != "":
                rows = [row for row in rows if str(row.get("status")) == status]
            total = len(rows)
            offset = (page - 1) * limit
            page_rows = rows[offset:offset + limit]
            return public.return_message(0, 0, {
                "records": [self.record_view(row) for row in page_rows],
                "page": {"p": page, "limit": limit, "total": total},
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_deploy_log(self, get):
        try:
            data = self._data(get)
            deploy_id = int(data.get("deploy_id") or 0)
            if not deploy_id:
                raise ValueError("deploy_id is required")
            record = self.get_deploy(deploy_id)
            if not record:
                raise ValueError("The deployment record does not exist")
            project_id = int(data.get("project_id") or record.get("project_id") or 0)
            binding = self.get_binding(project_id)
            text, log_size, log_truncated = self.read_log(
                str(record.get("log_path") or ""))
            if binding:
                config = self.build_config({}, binding)
                text = self.redact(text, config)
            return public.return_message(0, 0, {
                "deploy_id": deploy_id,
                "status": int(record.get("status", 0) or 0),
                "stage": record.get("stage", ""),
                "logs": text,
                "log_size": log_size,
                "logs_truncated": log_truncated,
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_deploy_status(self, get):
        try:
            data = self._data(get)
            deploy_id = int(data.get("deploy_id") or 0)
            if not deploy_id:
                raise ValueError("deploy_id is required")
            record = self.get_deploy(deploy_id)
            if not record:
                raise ValueError("The deployment record does not exist")
            # 轮询入口回收卡死的 queued：worker
            if int(record.get("status", 0) or 0) == 2 and str(
                    record.get("stage") or "") == "queued":
                project_id_for_reclaim = int(record.get("project_id") or 0)
                binding_for_reclaim = self.get_binding(project_id_for_reclaim)
                try:
                    self.reclaim_stale_queued(
                        project_id_for_reclaim, binding_for_reclaim)
                except Exception:
                    public.print_log(
                        "compose git reclaim on status failed: {}".format(
                            public.get_error_info()))
                record = self.get_deploy(deploy_id) or record
            project_id = int(record.get("project_id") or 0)
            binding = self.get_binding(project_id)
            text, log_size, log_truncated = self.read_log(
                str(record.get("log_path") or ""))
            if binding:
                text = self.redact(text, self.build_config({}, binding))
            view = self.record_view(record)
            view["logs"] = text
            view["log_size"] = log_size
            view["logs_truncated"] = log_truncated
            return public.return_message(0, 0, view)
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    # ------------------------------------------------------------ Webhook
    def get_webhook_conf(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            project, binding = self.require_binding(project_id)
            project_key = str(binding.get("project_key") or "")
            access_key = str(binding.get("hook_access_key") or "")
            if int(binding.get("auto_deploy", 0) or 0) == 1 and not access_key:
                access_key = self.ensure_hook(project_key)
                self.upsert_binding(project_id, {"hook_access_key": access_key})
                plugin_error = self.hook_error
            else:
                plugin_error = ""
            return public.return_message(0, 0, {
                "plugin_installed": self.plugin_available(),
                "auto_deploy": int(binding.get("auto_deploy", 0) or 0),
                "webhook_url": self.webhook_url(project_key, access_key) if access_key else "",
                "access_key_masked": self._mask(access_key),
                # 开启自动部署但拿不到 key 时把原因带出来，前端可直接展示
                "error": plugin_error,
                "note": "Configure this URL as the repository webhook. "
                        "Any push triggers a rebuild and redeploy of the configured branch; "
                        "branch filtering and signature verification are not applied.",
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    @staticmethod
    def _mask(access_key):
        access_key = str(access_key or "")
        if len(access_key) <= 8:
            return access_key
        return "{}••••••{}".format(access_key[:4], access_key[-4:])

    def refresh_webhook(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            project, binding = self.require_binding(project_id)
            project_key = str(binding.get("project_key") or "")
            self.remove_hook(project_key)
            self.upsert_binding(project_id, {"hook_access_key": ""})
            if int(binding.get("auto_deploy", 0) or 0) != 1:
                raise ValueError("Automatic deployment is disabled for this project")
            access_key = self.ensure_hook(project_key)
            if not access_key:
                raise ValueError("Failed to register the webhook: {}".format(
                    self.hook_error or "the webhook plugin is not available"))
            self.upsert_binding(project_id, {"hook_access_key": access_key})
            return public.return_message(0, 0, {
                "webhook_url": self.webhook_url(project_key, access_key),
                "result": "Webhook URL refreshed",
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_webhook_log(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            project, binding = self.require_binding(project_id)
            return public.return_message(0, 0, {
                "logs": self.hook_log(str(binding.get("hook_access_key") or "")),
            })
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def clear_webhook_log(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            project, binding = self.require_binding(project_id)
            self.clear_hook_log(str(binding.get("hook_access_key") or ""))
            return public.return_message(0, 0, {"result": "Log cleared"})
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    # ------------------------------------------------------------ 项目运行
    def set_status(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            action = str(self._data(get).get("status") or "").strip()
            if action not in ("start", "stop", "restart", "down"):
                raise ValueError(
                    "status must be one of start/stop/restart/down")
            result = ComposeGitDeploy.set_status(self, project_id, action)
            return public.return_message(0, 0, result)
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_project_ps(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            return public.return_message(0, 0, self.project_ps(project_id))
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))

    def get_project_logs(self, get):
        try:
            project_id, _ = self.resolve_project(get)
            tail = self._data(get).get("tail") or 200
            text = self.project_logs(project_id, tail=tail)
            return public.return_message(0, 0, text)
        except Exception as exc:
            return public.return_message(-1, 0, str(exc))
