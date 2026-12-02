# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# ------------------------------
# docker compose - 从 git 部署（git 能力层，复用网站 Git 管理器实现）
# ------------------------------
import json
import os
import shutil
import sys
import time
import uuid

if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")

import public
from mod.project.docker.compose_git.base import ComposeGitBase

# 直接复用网站 Git 管理器的鉴权 / 执行 / 提交信息能力，避免重复实现
from git_tools_v2 import (  # noqa: F401
    _normalize,
    _environment,
    _run,
    _remote_refs,
    _clone,
    _resolve,
    _commit_info,
    _redact,
    _transport,
)


class ComposeGitOps(ComposeGitBase):

    # ------------------------------------------------------------ 鉴权配置
    def build_config(self, data, binding=None):
        """
            归一化前端传入的仓库/鉴权参数。binding 为已保存的绑定记录时，
            未传的字段（尤其 Token 密文）从记录中补齐。
        """
        stored = {}
        if binding:
            stored = {
                "repo": binding.get("repo", ""),
                "branch": binding.get("branch", ""),
                "auth_type": binding.get("auth_type", ""),
                "key_path": binding.get("key_path", ""),
                "username": binding.get("username", ""),
                "oauth_access_token": binding.get("token_cipher", ""),
            }
            # 数据库存的是 API 值（public/ssh_key/token/github），
            # _normalize 里的 _auth_api 已能识别这些值。
        payload = dict(data or {})
        if not payload.get("repo") and not payload.get("repo_url"):
            payload.pop("repo", None)
        return _normalize(payload, stored)

    def store_token(self, config):
        """
            仅 token 鉴权需要落密文；github 账号方式由 github_oauth 表统一管理。
        """
        if config.get("_github_auth"):
            return "", "github"
        if config.get("auth_type") != "token":
            return "", config.get("auth_type", "")
        from git_auth import encrypt_git_token
        return encrypt_git_token(config.get("token", "")), "token"

    # ------------------------------------------------------------ 分支 / 提交
    def remote_branches(self, config):
        default_branch, branches = _remote_refs(config)
        return default_branch, branches

    def mirror_repository(self, project_key, config, branch, refresh=True,
                          interactive=False, with_oid=False):
        """
            提交列表/详情/浏览用的裸仓库缓存：{CACHE_ROOT}/<project_key>/<md5(branch)>.git

            interactive=True 时**绝不阻塞**：
              1. 缓存就绪且不需要刷新 -> 不加锁直接返回（浏览是只读的，
                 git 对象不可变，并发 fetch 不会破坏读取）；
              2. 缓存没有 -> 抢锁成功就拉起后台进程 clone，立刻抛
                 「正在准备，请稍后重试」，抢不到锁也同样返回该提示。

            这条路径是修「浏览器点开文件树、面板整个卡死」的关键：
            clone 大仓库最长 600 秒，放在 web 请求线程里会把整个面板拖住。

            with_oid=True 时返回 (mirror, oid)：快路径本来就要 rev-parse 校验 ref，
            顺手把 OID 带出来，调用方不用再跑一次同样的命令。
        """
        import fcntl
        mirror = self.cache_dir(project_key, branch)
        branch_ref = "refs/heads/{}".format(branch)

        # 快速路径：只读且缓存已就绪，完全不加锁。
        # 但仓库地址变了必须重建，否则会一直返回旧仓库的内容。
        if not refresh:
            oid = self._mirror_ref_oid(mirror, config, branch_ref)
            if oid and self._origin_matches(mirror, config):
                return (mirror, oid) if with_oid else mirror

        os.makedirs(os.path.dirname(mirror), mode=0o700, exist_ok=True)
        lock_file = self.lock_path("aapanel_compose_git_cache_{}.lock".format(
            public.md5("{}_{}".format(project_key, branch))))

        if interactive:
            return self._mirror_interactive(
                mirror, branch_ref, config, branch, project_key, lock_file,
                with_oid=with_oid)

        handle = open(lock_file, "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            self._sync_mirror(mirror, branch_ref, config, branch, refresh)
        finally:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()
        if with_oid:
            return mirror, self._mirror_ref_oid(mirror, config, branch_ref)
        return mirror

    # 原子切换的临时目录超过这个时间仍未消失，视为崩溃残留
    SWAP_LEFTOVER_TTL = 10 * 60

    def mirror_swapping(self, mirror):
        """
            是否正在原子替换镜像（`<mirror>.new_*` / `<mirror>.old_*` 存在）。

            只认「新鲜」的临时目录：重建过程中的空档确实要返回「准备中」而不是
            文件不存在；但进程崩溃留下的残留目录不能让接口永远停在准备中，
            所以超时后一律当作残留，交给重建流程清理。
        """
        parent = os.path.dirname(mirror)
        prefix = os.path.basename(mirror) + "."
        fresh_after = time.time() - self.SWAP_LEFTOVER_TTL
        try:
            for name in os.listdir(parent):
                if not name.startswith(prefix) or not (
                        ".new_" in name or ".old_" in name):
                    continue
                try:
                    if os.path.getmtime(os.path.join(parent, name)) >= fresh_after:
                        return True
                except OSError:
                    continue
        except OSError:
            return False
        return False

    def _mirror_interactive(self, mirror, branch_ref, config, branch,
                            project_key, lock_file, with_oid=False):
        """
            交互式路径：只尝试一次非阻塞抢锁，抢到就让后台去 clone，
            本次请求立刻返回「准备中」，避免把 web 线程挂住。
        """
        import fcntl
        handle = open(lock_file, "a+")
        acquired = False
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except (IOError, OSError):
            acquired = False
        finally:
            try:
                if acquired:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()

        if acquired:
            # 没有别人在准备，拉起后台任务（出锁之后再 spawn，
            # 后台进程自己会重新抢锁，这里不持锁是为了不让它等自己）
            self.start_cache_task(project_key, config, branch)

        # 既要有可用的 ref，也要确认来源仓库没变：
        # 只判断 ref 时，改了仓库地址仍会把旧仓库内容返回给前端
        oid = self._mirror_ref_oid(mirror, config, branch_ref)
        if oid and self._origin_matches(mirror, config):
            # 后台刚好完成，或本地已有可用 ref，直接用
            return (mirror, oid) if with_oid else mirror
        raise ValueError(
            "Preparing the repository cache, please retry in a few seconds")

    def _sync_mirror(self, mirror, branch_ref, config, branch, refresh):
        """
            在持有缓存锁的前提下完成 clone / fetch / 校验。

            两点关键约束：
            1. 仓库地址变了就不能复用旧 mirror（旧 origin 会一直返回旧仓库内容）；
            2. 失败时**不删除**仍然可用的旧副本——网络抖动不该让浏览变成 404。
               重建走「同级临时目录完成后原子切换」，读线程不会读到半成品。
        """
        if os.path.isdir(os.path.join(mirror, "objects")):
            if not self._origin_matches(mirror, config):
                self._rebuild_mirror(mirror, config, branch)
                return
            if refresh:
                try:
                    _run(
                        ["fetch", "--filter=blob:none", "origin",
                         "{}:{}".format(branch_ref, branch_ref), "--prune"],
                        config, cwd=mirror, timeout=300,
                    )
                except Exception:
                    # 保留旧副本：fetch 失败时继续用上一次成功的快照
                    public.print_log(
                        "compose git mirror fetch failed, keep previous snapshot: {}".format(
                            self.normalize_repo(config.get("repo"))))
            if self._mirror_has_ref(mirror, config, branch_ref):
                return
        self._rebuild_mirror(mirror, config, branch)

    def _origin_matches(self, mirror, config):
        """mirror 记录的来源地址是否等于当前配置；读不到时按不匹配处理（重建最安全）。"""
        desired = self.normalize_repo((config or {}).get("repo"))
        if not desired:
            return False
        recorded = ""
        try:
            recorded = str(
                public.readFile(self.mirror_meta_path(mirror)) or "").strip()
        except Exception:
            recorded = ""
        if recorded:
            return self.normalize_repo(recorded) == desired
        # 老缓存没有标记文件，退回问 git；匹配就顺手补上标记，
        # 免得每次只读浏览都多跑一次 git 子进程
        try:
            _, stdout, _ = _run(
                ["config", "--get", "remote.origin.url"], config, cwd=mirror,
                check=False,
            )
            actual = self.normalize_repo(stdout)
        except Exception:
            return False
        if actual != desired:
            return False
        try:
            public.writeFile(self.mirror_meta_path(mirror), desired)
        except Exception:
            pass
        return True

    def _rebuild_mirror(self, mirror, config, branch):
        """
            新副本 clone 到同级临时目录，校验通过后再原子替换，最后回收旧目录。
            替换顺序是「旧目录改名 → 新目录改名就位」，中间的空档由读路径识别为
            「缓存准备中」而不是「文件不存在」。
        """
        parent = os.path.dirname(mirror)
        os.makedirs(parent, mode=0o700, exist_ok=True)
        self._cleanup_swap_leftovers(mirror)
        temp = "{}.new_{}".format(mirror, uuid.uuid4().hex[:8])
        backup = ""
        self.remove_tree(temp)
        try:
            self._clone_mirror(temp, config, branch)
            branch_ref = "refs/heads/{}".format(branch)
            if not self._mirror_has_ref(temp, config, branch_ref):
                raise ValueError(
                    "The branch does not exist in the repository: {}".format(branch))
            try:
                public.writeFile(
                    self.mirror_meta_path(temp), self.normalize_repo(config.get("repo")))
            except Exception:
                pass
            if os.path.isdir(mirror):
                backup = "{}.old_{}".format(mirror, uuid.uuid4().hex[:8])
                os.rename(mirror, backup)
            try:
                os.rename(temp, mirror)
            except Exception:
                if backup and not os.path.isdir(mirror):
                    os.rename(backup, mirror)
                raise
            self.remove_tree(backup)
        finally:
            self.remove_tree(temp)

    def _cleanup_swap_leftovers(self, mirror):
        """清掉上次崩溃留下的 .new_/.old_ 目录（只清超过 TTL 的）。"""
        parent = os.path.dirname(mirror)
        prefix = os.path.basename(mirror) + "."
        fresh_after = time.time() - self.SWAP_LEFTOVER_TTL
        try:
            for name in os.listdir(parent):
                if not name.startswith(prefix) or not (
                        ".new_" in name or ".old_" in name):
                    continue
                path = os.path.join(parent, name)
                try:
                    if os.path.getmtime(path) >= fresh_after:
                        continue
                except OSError:
                    continue
                self.remove_tree(path)
        except OSError:
            pass

    # ------------------------------------------------------------ 缓存任务去重
    CACHE_JOB_STALE = 15 * 60

    def cache_job_key(self, project_key, branch):
        return public.md5("{}|{}".format(project_key, branch))

    def _cache_job_files(self, project_key, branch):
        job_dir = os.path.join(self.task_root, "cache_jobs")
        key = self.cache_job_key(project_key, branch)
        return job_dir, os.path.join(job_dir, "{}.json".format(key)), \
            os.path.join(job_dir, "{}.running".format(key))

    def _claim_cache_job(self, project_key, branch):
        """
            原子占位：同 project_key + branch 只允许一个后台缓存任务。
            返回 (job_file, token)；已有新鲜任务在跑时返回 ("", "")。
            用 O_CREAT|O_EXCL 而不是先查后建，避免并发请求同时判定「没有任务」。
            token 写进占位文件，释放时比对，防止「超时被接管的旧任务」
            把新任务刚建的占位删掉。
        """
        job_dir, job_file, marker = self._cache_job_files(project_key, branch)
        token = uuid.uuid4().hex
        try:
            os.makedirs(job_dir, mode=0o700, exist_ok=True)
            try:
                fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except OSError:
                # 已有占位：过期的（进程崩溃/被杀）允许接管
                if not self._cache_job_is_stale(marker):
                    return "", ""
                try:
                    os.remove(marker)
                except OSError:
                    return "", ""
                try:
                    fd = os.open(
                        marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except OSError:
                    return "", ""
            with os.fdopen(fd, "w") as handle:
                handle.write("{}:{}".format(int(time.time()), token))
            return job_file, token
        except Exception:
            public.print_log("compose git cache job claim failed: {}".format(
                public.get_error_info()))
            return "", ""

    def _cache_job_is_stale(self, marker):
        try:
            raw = str(public.readFile(marker) or "").strip()
        except Exception:
            return True
        started_raw = raw.split(":", 1)[0]
        try:
            started = int(started_raw)
        except (TypeError, ValueError):
            return True
        if not started:
            return True
        return time.time() - started > self.CACHE_JOB_STALE

    def _release_cache_job(self, project_key, branch, token=""):
        """释放占位；给了 token 时只释放自己的那份。"""
        _, _, marker = self._cache_job_files(project_key, branch)
        try:
            if token:
                raw = str(public.readFile(marker) or "").strip()
                if raw.split(":", 1)[-1] != token:
                    return
            os.remove(marker)
        except OSError:
            pass

    def start_cache_task(self, project_key, config, branch):
        """
            拉起后台进程准备仓库缓存。鉴权信息通过 0600 的临时任务文件传递，
            不出现在命令行 / ps 输出里。

            同一 project_key + branch 只允许一个任务：占位失败说明已有任务在跑
            （或刚崩溃尚未超时），直接跳过，避免快速刷新时堆起多个 clone/fetch。
        """
        job_file, token = self._claim_cache_job(project_key, branch)
        if not job_file:
            return False
        try:
            payload = {
                "project_key": project_key,
                "branch": branch,
                "job_token": token,
                "config": {
                    "repo": config.get("repo", ""),
                    "auth_type": config.get("auth_type", ""),
                    "key_path": config.get("key_path", ""),
                    "username": config.get("username", ""),
                    "token": config.get("token", ""),
                    "branch": branch,
                },
            }
            public.writeFile(job_file, json.dumps(payload))
            os.chmod(job_file, 0o600)
            python_bin = "/www/server/panel/pyenv/bin/python"
            if not os.path.exists(python_bin):
                python_bin = "python3"
            script = "{}/script/docker_compose_git_cache_task.py".format(
                public.get_panel_path())
            public.ExecShell(
                "nohup {} {} --job {} > /dev/null 2>&1 &".format(
                    python_bin, script, job_file))
            return True
        except Exception:
            self._release_cache_job(project_key, branch, token)
            public.print_log("compose git start cache task failed: {}".format(
                public.get_error_info()))
            return False

    def _clone_mirror(self, mirror, config, branch):
        try:
            _run(
                ["clone", "--bare", "--single-branch", "--branch", branch,
                 "--filter=blob:none", config["repo"], mirror],
                config, timeout=600,
            )
        except Exception:
            shutil.rmtree(mirror, ignore_errors=True)
            raise

    def prime_mirror_from_repo(self, project_key, config, branch, repo_path):
        """
            用部署工作区里已有的仓库预热浏览镜像。

            部署时本来就在工作区里检出了一份**完整**仓库（含全部 blob），
            而浏览用的镜像是 `--filter=blob:none` 的，每读一个没碰过的文件
            都要向远端补拉一次 blob。这里把工作区直接 `clone --bare --local`
            成镜像：--local 走硬链接，几乎不复制数据（实测 30 KB 仓库约 0.2 秒），
            之后浏览读文件全部命中本地。

            注意 origin 必须改回真实远端：--local 会把 origin 记成工作区路径，
            而工作区每次部署都会被替换掉。

            只在部署 worker（后台进程）里调用；失败只记日志，绝不影响部署结果。
            返回是否预热成功。
        """
        repo_path = str(repo_path or "").strip()
        if not repo_path or not os.path.isdir(os.path.join(repo_path, ".git")):
            # 工作区没有 .git（例如被人工清理过）：不做任何事
            return False
        mirror = self.cache_dir(project_key, branch)
        parent = os.path.dirname(mirror)
        os.makedirs(parent, mode=0o700, exist_ok=True)
        self._cleanup_swap_leftovers(mirror)
        temp = "{}.new_{}".format(mirror, uuid.uuid4().hex[:8])
        backup = ""
        self.remove_tree(temp)
        try:
            _run(["clone", "--bare", "--local", repo_path, temp],
                 config, timeout=300)
            branch_ref = "refs/heads/{}".format(branch)
            if not self._mirror_has_ref(temp, config, branch_ref):
                raise ValueError(
                    "The branch does not exist in the primed mirror: {}".format(branch))
            # --local 会把 origin 记成工作区的本地路径。工作区每次部署都会被替换，
            # 留着的话下一次 fetch 会去一个已不存在的目录拉取。改回真实远端。
            repo_url = str(config.get("repo") or "").strip()
            if repo_url:
                _run(["remote", "set-url", "origin", repo_url],
                     config, cwd=temp, timeout=30)
            try:
                public.writeFile(
                    self.mirror_meta_path(temp), self.normalize_repo(repo_url))
            except Exception:
                pass
            if os.path.isdir(mirror):
                backup = "{}.old_{}".format(mirror, uuid.uuid4().hex[:8])
                os.rename(mirror, backup)
            try:
                os.rename(temp, mirror)
            except Exception:
                if backup and not os.path.isdir(mirror):
                    os.rename(backup, mirror)
                raise
            self._remove_tree_retry(backup)
            return True
        except Exception:
            public.print_log(
                "compose git prime mirror failed (deployment unaffected): {}".format(
                    public.get_error_info()))
            return False
        finally:
            self._remove_tree_retry(temp)

    @staticmethod
    def _remove_tree_retry(path, attempts=3):
        """
            删除目录，失败重试几次。

            git 对象文件是只读的。Linux 上看目录权限就能删掉，Windows 上
            只读属性会挡住 rmtree；这里在失败时去掉只读位再试。
            删不掉也不影响正确性：残留目录会被 _cleanup_swap_leftovers
            按 TTL 回收，这里只是尽量不让它留到那时。
        """
        if not path:
            return
        import stat as _stat

        def _on_error(func, target, exc_info):
            try:
                os.chmod(target, _stat.S_IWRITE | _stat.S_IREAD | _stat.S_IEXEC)
                func(target)
            except Exception:
                pass

        for _ in range(max(1, attempts)):
            if not os.path.exists(path):
                return
            shutil.rmtree(path, onerror=_on_error)
            if not os.path.exists(path):
                return
            time.sleep(0.05)

    def _mirror_ref_oid(self, mirror, config, branch_ref):
        """镜像里该 ref 指向的提交 OID；ref 缺失/镜像不存在时返回空串。"""
        try:
            returncode, stdout, _ = _run(
                ["rev-parse", "--verify", "--quiet", "{}^{{commit}}".format(branch_ref)],
                config, cwd=mirror, check=False,
            )
        except Exception:
            return ""
        if returncode != 0:
            return ""
        return str(stdout).strip()

    def _mirror_has_ref(self, mirror, config, branch_ref):
        return bool(self._mirror_ref_oid(mirror, config, branch_ref))

    def commits(self, project_key, config, branch, page=1, limit=20, refresh=True,
                interactive=False):
        from datetime import datetime
        mirror = self.mirror_repository(
            project_key, config, branch, refresh, interactive=interactive)
        remote_ref = "refs/heads/{}".format(branch)
        _, count_stdout, _ = _run(
            ["rev-list", "--count", remote_ref], config, cwd=mirror)
        total = int(str(count_stdout).strip() or 0)
        fmt = "%H%x1f%h%x1f%an%x1f%ae%x1f%ct%x1f%s%x1e"
        _, log_stdout, _ = _run(
            ["log", remote_ref,
             "--skip={}".format((int(page) - 1) * int(limit)),
             "--max-count={}".format(int(limit)),
             "--format={}".format(fmt)],
            config, cwd=mirror,
        )
        data = []
        for record in str(log_stdout).split("\x1e"):
            parts = record.strip().split("\x1f", 5)
            if len(parts) != 6:
                continue
            data.append({
                "commit_hash": parts[0],
                "commit_hash_short": parts[1],
                "author_name": parts[2],
                "author_email": parts[3],
                "committed_time": datetime.fromtimestamp(
                    int(parts[4])).strftime("%Y-%m-%d %H:%M:%S"),
                "message": parts[5].strip(),
            })
        return data, total, mirror

    def commit_detail(self, project_key, config, branch, commit_hash,
                      max_patch=200 * 1024, interactive=False):
        from datetime import datetime
        mirror = self.mirror_repository(
            project_key, config, branch, refresh=False, interactive=interactive)
        remote_ref = "refs/heads/{}".format(branch)
        returncode, stdout, _ = _run(
            ["rev-parse", "{}^{{commit}}".format(commit_hash)],
            config, cwd=mirror, check=False,
        )
        full = str(stdout).strip()
        if returncode != 0 or not full:
            raise ValueError(
                "The commit does not exist in the repository: {}".format(commit_hash))
        returncode, _, _ = _run(
            ["merge-base", "--is-ancestor", full, remote_ref],
            config, cwd=mirror, check=False,
        )
        if returncode != 0:
            raise ValueError(
                "The selected commit does not belong to origin/{}".format(branch))
        fmt = "%H%x1f%h%x1f%an%x1f%ae%x1f%ct%x1f%s"
        _, show_out, _ = _run(
            ["show", "-s", "--format={}".format(fmt), full], config, cwd=mirror)
        parts = str(show_out).strip().split("\x1f", 5)
        if len(parts) != 6:
            raise ValueError("Failed to read Git commit information")
        info = {
            "branch": branch,
            "commit_hash": parts[0],
            "commit_hash_short": parts[1],
            "author_name": parts[2],
            "author_email": parts[3],
            "committed_time": datetime.fromtimestamp(
                int(parts[4])).strftime("%Y-%m-%d %H:%M:%S"),
            "message": parts[5].strip(),
        }
        # 文件清单用 diff-tree --raw：只读 tree 对象，不触发 blob 拉取。
        parent = self._first_parent(mirror, config, full)
        if parent:
            returncode, raw_tree, _ = _run(
                ["-c", "core.quotepath=false", "diff-tree",
                 "--no-commit-id", "--raw", "--no-renames", "-r", "-z",
                 parent, full],
                config, cwd=mirror, check=False,
            )
        else:
            # 根提交没有父，用 --root 把首个提交的内容也列出来
            returncode, raw_tree, _ = _run(
                ["-c", "core.quotepath=false", "diff-tree", "--root",
                 "--no-commit-id", "--raw", "--no-renames", "-r", "-z", full],
                config, cwd=mirror, check=False,
            )
        if returncode != 0:
            # 不把「命令失败」当成「0 个文件改动」返回给前端
            raise ValueError(
                "Failed to read the commit file list: {}".format(
                    str(raw_tree).strip()[-1000:] or "exit {}".format(returncode)))
        entries = self._parse_raw_tree(raw_tree)
        status_names = {
            "A": "added", "M": "modified", "D": "deleted",
            "R": "renamed", "C": "copied", "T": "type_changed",
        }
        files = []
        additions = deletions = diff_used = 0
        diff_limit = max(0, int(max_patch or 0))
        # 只有前 N 个文件取 patch：每个 patch 都是一次 git 子进程，
        # 且 blobless mirror 上还会补拉该文件的 blob，必须有硬上限。
        patch_files_left = self.PATCH_FILE_LIMIT if diff_limit else 0
        stats_complete = True
        truncated = not diff_limit
        for entry in entries:
            path = entry["path"]
            status = status_names.get(entry["status"], "modified")
            binary = False
            add_value = del_value = 0
            patch = ""
            stats_available = False
            if diff_used < diff_limit and patch_files_left > 0:
                patch_files_left -= 1
                try:
                    if parent:
                        patch_rc, raw_patch, _ = _run(
                            ["-c", "core.quotepath=false", "diff", "--no-color",
                             "--no-ext-diff", "--no-renames", parent, full,
                             "--", path],
                            config, cwd=mirror, check=False,
                            timeout=self.PATCH_TIMEOUT,
                        )
                    else:
                        patch_rc, raw_patch, _ = _run(
                            ["-c", "core.quotepath=false", "show", "--no-color",
                             "--format=", "--no-ext-diff", full, "--", path],
                            config, cwd=mirror, check=False,
                            timeout=self.PATCH_TIMEOUT,
                        )
                except Exception:
                    # 单个文件超时/失败不影响其它文件，只把它标为统计不可用
                    patch_rc, raw_patch = -1, ""
                raw_patch = str(raw_patch)
                if patch_rc != 0:
                    # 取不到 patch（超时、对象缺失等）：不猜行数，
                    # 明确标记该项统计不可用，避免把 0/0 当成真实结果
                    stats_available = False
                    stats_complete = False
                    truncated = True
                else:
                    binary = self._patch_is_binary(raw_patch)
                    stats_available = True
                    if binary:
                        # 二进制文件不算行数，patch 也不返回（前端无法渲染）
                        pass
                    else:
                        add_value, del_value = self._count_patch_lines(raw_patch)
                        additions += add_value
                        deletions += del_value
                        allowed = min(self.PATCH_FILE_BYTES, diff_limit - diff_used)
                        patch = raw_patch[:allowed]
                        if len(patch) < len(raw_patch):
                            truncated = True
                        diff_used += len(patch)
            else:
                # 超出预算或文件数上限：只回状态，不回行数
                stats_available = False
                stats_complete = False
                truncated = True
            files.append({
                "path": path,
                "status": status,
                "binary": binary,
                "additions": add_value,
                "deletions": del_value,
                "stats_available": stats_available,
                "patch": patch,
            })
        info["stats"] = {
            "files_changed": len(files),
            "additions": additions,
            "deletions": deletions,
            # false 表示部分文件未取 patch，行数统计不完整
            "stats_complete": stats_complete,
        }
        info["files"] = files
        info["diff_truncated"] = bool(truncated)
        return info

    # 提交列表的自动刷新节流窗口（秒）：同一项目+分支内最多每 30 秒 fetch 一次
    REFRESH_THROTTLE = 30

    def refresh_stamp_path(self, project_key, branch):
        """
            记录上次触发 fetch 的时间，用于节流。
            放在项目缓存目录内，随项目一起回收（reset_project_cache 会整目录删除）。
        """
        key = str(project_key or "").strip()
        if not key:
            return ""
        return os.path.join(
            self.cache_root, key,
            ".last_fetch_{}".format(public.md5(str(branch or ""))))

    def refreshed_recently(self, project_key, branch, interval=None):
        window = self.REFRESH_THROTTLE if interval is None else int(interval)
        path = self.refresh_stamp_path(project_key, branch)
        if not path:
            return False
        try:
            if os.path.isfile(path):
                return (time.time() - os.path.getmtime(path)) < max(0, window)
        except OSError:
            pass
        return False

    def mark_refreshed(self, project_key, branch):
        path = self.refresh_stamp_path(project_key, branch)
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            public.writeFile(path, str(int(time.time())))
        except Exception:
            pass

    def should_auto_refresh(self, project_key, branch, page=1, interval=None):
        """
            自动刷新策略：只首页、且距离上次 fetch 超过节流窗口时才拉。
            翻页与连续打开列表都走本地快照，不会每次都去远端。
        """
        if int(page or 1) != 1:
            return False
        return not self.refreshed_recently(project_key, branch, interval)

    # 单次详情最多为多少个文件取 patch（每个文件一次 git 子进程）
    PATCH_FILE_LIMIT = 20
    # 单个文件 patch 的最大字节数
    PATCH_FILE_BYTES = 64 * 1024
    # 单个文件取 patch 的超时（含 blobless mirror 的按需补拉）
    PATCH_TIMEOUT = 60

    def _first_parent(self, mirror, config, full):
        """
            取提交的第一父提交；根提交返回空串。
            显式拿到父提交后，文件清单与 patch 都按 `<parent> <commit>` 这一对
            tree 计算，合并提交才不会出现「列表有文件、patch 为空」。
        """
        returncode, stdout, _ = _run(
            ["rev-parse", "--verify", "--quiet", "{}^1".format(full)],
            config, cwd=mirror, check=False,
        )
        parent = str(stdout).strip()
        return parent if returncode == 0 and parent else ""

    @staticmethod
    def _parse_raw_tree(output):
        """
            解析 `diff-tree --raw -z`：每条记录是
            `:<oldmode> <newmode> <oldsha> <newsha> <status>` NUL `<path>` NUL
            用 -z 避免文件名里的空格/引号被转义；不读 blob，开销与文件数同阶。
        """
        entries = []
        tokens = str(output or "").split("\0")
        index = 0
        while index + 1 < len(tokens):
            meta = tokens[index]
            if not meta.startswith(":"):
                index += 1
                continue
            path = tokens[index + 1]
            parts = meta[1:].split()
            index += 2
            if len(parts) < 5 or not path:
                continue
            entries.append({
                "path": path,
                "status": parts[4][:1],
                "old_mode": parts[0],
                "new_mode": parts[1],
            })
        return entries

    @staticmethod
    def _patch_is_binary(patch):
        """
            判断 diff 是否为二进制。

            不能只看文本里有没有 `Binary files ... differ`：普通文本文件的
            内容行也可能正好是这句话（会以前缀 `+` / `-` 出现在 hunk 里）。
            真正可靠的口径是「有二进制标记且完全没有 hunk」——文本差异一定有
            `@@` 头；纯 mode 变更既没有 `@@` 也没有二进制标记，不会被误判。
        """
        text = str(patch or "")
        if "@@" in text:
            return False
        if text.startswith("Binary files ") or text.startswith("GIT binary patch"):
            return True
        return "\nBinary files " in text or "\nGIT binary patch" in text

    @staticmethod
    def _count_patch_lines(patch):
        """从 unified diff 统计增删行数（排除 +++/--- 文件头）。"""
        additions = deletions = 0
        for line in str(patch or "").splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                additions += 1
            elif line.startswith("-") and not line.startswith("---"):
                deletions += 1
        return additions, deletions

    # ------------------------------------------------------------ 克隆与校验
    def clone_branch(self, config, branch, parent_dir):
        """克隆指定分支到 parent_dir/repository 并检出目标提交。"""
        target = _clone(config, branch, parent_dir)
        return target

    # ------------------------------------------------------------ 仓库文件浏览
    # 目录列表按「仓库+分支+目录」缓存，避免前端展开/切换时反复拉取
    TREE_CACHE_TTL = 60

    def repository_cache_key(self, project_key, config):
        """
            浏览文件用的缓存键。项目还没创建时没有 project_key，
            这里按仓库地址派生，让「先选文件、后建项目」的流程也能用同一套缓存。
        """
        key = str(project_key or "").strip()
        if key:
            return key
        repo = str((config or {}).get("repo") or "").strip()
        if not repo:
            raise ValueError("Git repository is required")
        return "repo_{}".format(public.md5(repo))

    @staticmethod
    def _tree_ref(branch):
        return "refs/heads/{}".format(branch)

    @staticmethod
    def _parse_ls_tree(output):
        """
            解析 `git ls-tree -z`：目录里每条记录是
            `<mode> SP <type> SP <object> TAB <path> NUL`
            用 -z 避免文件名里的空格/引号被转义。

            注意：直接查询单个对象（`ls-tree <ref>:<file>`）时输出**没有 TAB 和路径**，
            只有 `100644 blob <oid>`。这类记录 name 为空，由调用方判断语义。
        """
        entries = []
        for record in str(output or "").split("\0"):
            if not record.strip():
                continue
            meta, sep, name = record.partition("\t")
            parts = meta.split()
            if len(parts) < 3:
                continue
            mode, obj_type, obj_id = parts[0], parts[1], parts[2]
            entries.append({
                "name": name if sep else "",
                "type": "dir" if obj_type == "tree" else (
                    "file" if obj_type == "blob" else obj_type),
                "mode": mode,
                "object": obj_id,
            })
        return entries

    def _tree_cache_path(self, cache_key, branch, path, recursive, oid=""):
        """
            目录缓存按「缓存键 + 分支 + 提交 OID + 目录」分文件。

            必须带 OID：只按分支命名时，远端推送后缓存仍会命中上一次的内容，
            而且不是 60 秒后自愈，而是一直读到 mirror ref 下一次 refresh 为止。
            OID 为空（解析失败）时退化成不缓存，避免把旧内容当成新快照。
        """
        if not oid:
            return ""
        name = public.md5("{}|{}|{}|{}|{}".format(
            cache_key, branch, oid, path, int(bool(recursive))))
        return os.path.join(
            self.tree_cache_project_dir(cache_key), "{}.json".format(name))

    def _read_tree_cache(self, cache_file):
        if not cache_file:
            return None
        try:
            if not os.path.isfile(cache_file):
                return None
            if time.time() - os.path.getmtime(cache_file) > self.TREE_CACHE_TTL:
                return None
            data = self.json_loads(public.readFile(cache_file) or "", None)
        except Exception:
            return None
        return data if isinstance(data, list) else None

    def _write_tree_cache(self, cache_file, entries):
        if not cache_file:
            return
        try:
            os.makedirs(os.path.dirname(cache_file), mode=0o755, exist_ok=True)
            public.writeFile(cache_file, json.dumps(entries))
        except Exception:
            pass

    def branch_snapshot(self, project_key, config, branch, interactive=False):
        """
            解析分支当前指向的提交 OID，作为「同一页面内所有读取」的统一快照。

            列表、文件探测、文件内容都用同一个 OID，才不会出现
            「目录来自新提交、文件内容来自旧提交」这种半新半旧的结果。
        """
        cache_key = self.repository_cache_key(project_key, config)
        mirror, oid = self.mirror_repository(
            cache_key, config, branch, refresh=False, interactive=interactive,
            with_oid=True)
        if oid:
            return cache_key, mirror, oid
        if self.mirror_swapping(mirror):
            raise ValueError(
                "Preparing the repository cache, please retry in a few seconds")
        raise ValueError(
            "The branch cache is not ready: {}".format(branch))

    def browse_repository(self, project_key, config, branch, path="",
                          include_content=True, refresh=False,
                          max_bytes=512 * 1024, interactive=False):
        """
            一次返回「目录列表 +（可选）单个文件内容」，供前端合并展示。

            path 为空        -> 只返回仓库根目录列表
            path 是目录      -> 返回该目录的子项，current 标记这是一个目录
            path 是文件      -> 返回其所在目录的列表 + 该文件内容

            整个请求固定在同一个提交快照（OID）上：目录缓存、文件探测、文件内容
            都用这个 OID，不会出现「列表已经是新提交、内容还是旧提交」。
            目录列表带 60s 缓存（refresh=1 可强制刷新），文件内容每次实时读取。
            interactive=True（web 请求）：缓存未就绪时立刻返回「准备中」，
            不会阻塞 web 线程等 clone 完成。
        """
        root = str(path or "").strip().strip("/")
        if ".." in root.split("/"):
            raise ValueError("The path must be a relative path inside the repository")
        if refresh:
            # 强制刷新时先更新 mirror，再取快照；后续 ls_tree 不再重复 fetch
            self.mirror_repository(
                self.repository_cache_key(project_key, config), config, branch,
                refresh=True, interactive=interactive)
        cache_key, mirror, oid = self.branch_snapshot(
            project_key, config, branch, interactive=interactive)

        # 先把 path 当成文件探测一次：命中就直接返回「父目录列表 + 内容」
        file_info = None
        directory = root
        entry = None
        if root:
            entry = self._lookup_entry(
                cache_key, config, branch, root, interactive=interactive, oid=oid,
                mirror=mirror)
            if entry is not None:
                if entry["type"] == "file":
                    # 把刚刚探测到的 blob 条目传下去，避免 read_repository_file
                    # 再跑一次同样的 ls-tree
                    file_info = self.read_repository_file(
                        cache_key, config, branch, root, max_bytes=max_bytes,
                        interactive=interactive, oid=oid, mirror=mirror,
                        entry=entry)
                    directory = root.rsplit("/", 1)[0] if "/" in root else ""
                elif entry["type"] != "dir":
                    raise ValueError(
                        "The selected path is not a file or directory: {}".format(root))

        cache_file = self._tree_cache_path(cache_key, branch, directory, False, oid)
        entries = None if refresh else self._read_tree_cache(cache_file)
        if entries is None:
            # mirror 已在上面的 refresh 分支更新过，这里固定 refresh=False，
            # 避免同一次请求触发第二次 fetch
            entries = self.ls_tree(
                cache_key, config, branch, path=directory,
                recursive=False, refresh=False, interactive=interactive, oid=oid,
                mirror=mirror)
            self._write_tree_cache(cache_file, entries)

        result = {
            "branch": branch,
            "commit": oid,
            "path": directory,
            "entries": entries,
            "current": {
                "path": root,
                "type": "file" if file_info is not None else (
                    "dir" if directory == root else "file"),
            },
            "content": None,
        }
        if include_content and file_info is not None:
            result["content"] = file_info
        return result

    def _lookup_entry(self, cache_key, config, branch, path, interactive=False,
                      oid="", mirror=""):
        """
            探测仓库内某个路径的类型。用 `ls-tree <ref> -- <path>`：
            写成 `<ref>:<path>` 时 git 只输出 `mode type oid`，没有 TAB 和路径。

            mirror 由调用方传入时直接复用（同一请求已经在用的镜像路径），
            省掉一次 mirror_repository() 里的 ref 校验。
        """
        if not mirror:
            mirror = self.mirror_repository(
                cache_key, config, branch, refresh=False, interactive=interactive)
        ref = oid or self._tree_ref(branch)
        returncode, stdout, _ = _run(
            ["ls-tree", "-z", ref, "--", path],
            config, cwd=mirror, check=False)
        if returncode != 0:
            return None
        for item in self._parse_ls_tree(stdout):
            name = item.get("name") or ""
            if not name:
                continue
            # 目录匹配时 git 会列出目录内文件；只有同名条目才算命中
            if name == path:
                return item
            if name.startswith(path.rstrip("/") + "/"):
                return {"name": path, "type": "dir", "mode": "", "object": ""}
        return None

    def find_repository_files(self, project_key, config, branch,
                              suffixes=(".yaml", ".yml", ".env"), max_entries=2000,
                              interactive=False):
        """
            递归列出仓库内符合后缀的文件，供前端「从 Git 选择」下拉使用。
            只读 tree（`ls-tree -r`），不取文件内容，大仓库也很快。
            目录列表按提交 OID 缓存，展开目录后立刻选文件不会重复拉。
            interactive=True（web 请求）时不会阻塞等待 clone。
        """
        cache_key, mirror, oid = self.branch_snapshot(
            project_key, config, branch, interactive=interactive)
        cache_file = self._tree_cache_path(cache_key, branch, "", True, oid)
        entries = self._read_tree_cache(cache_file)
        if entries is None:
            entries = self.ls_tree(
                cache_key, config, branch, path="", recursive=True, refresh=False,
                interactive=interactive, oid=oid, mirror=mirror)
            self._write_tree_cache(cache_file, entries)
        wanted = tuple(str(s).lower() for s in suffixes)
        # 只有当调用方要 .env 时，才把 .env / .env.example 这类无后缀前缀的文件算进来
        accept_env_names = ".env" in wanted
        files = []
        for item in entries:
            if item.get("type") != "file":
                continue
            name = str(item.get("name") or "")
            path = str(item.get("path") or "")
            lower = name.lower()
            matched = lower.endswith(wanted)
            if not matched and accept_env_names:
                # .env / .env.example / .env.prod 都算命中；.envrc 不算
                matched = lower == ".env" or lower.startswith(".env.")
            if matched:
                files.append({"path": path, "name": name})
            if len(files) >= max_entries:
                break
        return files

    def ls_tree(self, project_key, config, branch, path="", recursive=False,
                refresh=False, interactive=False, oid="", mirror=""):
        """
            列出分支内某一目录的内容。path 为空表示仓库根目录。
            只读 tree 对象，不取 blob，因此在大仓库上也是常量级开销。
            oid 非空时读取该提交快照，保证与同一请求内的其它读取一致。
            mirror 由调用方传入时直接复用，省掉一次 ref 校验。
            interactive=True（web 请求）时不会阻塞等待 clone，缓存没准备好直接报错。
        """
        relative = str(path or "").strip().strip("/")
        if ".." in relative.split("/"):
            raise ValueError("The path must be a relative path inside the repository")
        if not mirror:
            mirror = self.mirror_repository(
                self.repository_cache_key(project_key, config), config, branch,
                refresh=refresh, interactive=interactive)
        ref = oid or self._tree_ref(branch)
        target = ref if not relative else "{}:{}".format(ref, relative)
        args = ["ls-tree", "-z"]
        if recursive:
            args.append("-r")
        args.append(target)
        returncode, stdout, stderr = _run(args, config, cwd=mirror, check=False)
        if returncode != 0:
            error = str(stderr).strip() or str(stdout).strip()
            if "Not a valid object name" in error or "does not exist" in error:
                raise ValueError(
                    "The path does not exist in the repository: {}".format(relative))
            raise ValueError(error[-1000:] or "Failed to read the repository tree")
        entries = self._parse_ls_tree(stdout)
        for item in entries:
            item["path"] = "{}/{}".format(relative, item["name"]) if relative else item["name"]
        entries.sort(key=lambda item: (item["type"] != "dir", item["name"].lower()))
        return entries

    def read_repository_file(self, project_key, config, branch, path,
                             max_bytes=512 * 1024, interactive=False, oid="",
                             mirror="", entry=None):
        """
            读取分支内单个文件内容。二进制/超限文件不返回内容，只回元数据，
            避免前端拿到无法渲染的数据。
            oid 非空时读该提交快照，与同一请求内的目录列表来自同一个 commit。
            mirror / entry 由调用方传入时直接复用：browse_repository 已经探测过
            该文件，这里不必再跑一次 ls-tree 和 ref 校验。
            interactive=True（web 请求）时不会阻塞等待 clone。
        """
        relative = str(path or "").strip().lstrip("/")
        if not relative or ".." in relative.split("/"):
            raise ValueError("The file path must be a relative path inside the repository")
        if not mirror:
            mirror = self.mirror_repository(
                self.repository_cache_key(project_key, config), config, branch,
                refresh=False, interactive=interactive)
        ref = oid or self._tree_ref(branch)
        if entry is None:
            # 先定位 blob，拿到大小后再决定要不要取内容。
            # 必须用 `<ref> -- <path>` 形式：写成 `<ref>:<path>` 时 git 只输出
            # `mode type oid`，不带 TAB 与路径，解析后会被当成「文件不存在」。
            returncode, stdout, stderr = _run(
                ["ls-tree", "-z", ref, "--", relative],
                config, cwd=mirror, check=False)
            if returncode != 0:
                raise ValueError(
                    "The file does not exist in the repository: {}".format(relative))
            entries = self._parse_ls_tree(stdout)
            # 只取路径完全一致的那条（-- 形式对目录会列出该目录下的内容）
            entry = next(
                (item for item in entries if (item.get("name") or "") == relative), None)
            if entry is None:
                if any((item.get("name") or "").startswith(relative.rstrip("/") + "/")
                       for item in entries):
                    raise ValueError(
                        "The selected path is not a file: {}".format(relative))
                raise ValueError(
                    "The file does not exist in the repository: {}".format(relative))
        if entry["type"] != "file":
            raise ValueError("The selected path is not a file: {}".format(relative))
        size = 0
        returncode, size_out, _ = _run(
            ["cat-file", "-s", entry["object"]], config, cwd=mirror, check=False)
        if returncode == 0:
            try:
                size = int(str(size_out).strip() or 0)
            except ValueError:
                size = 0
        if size > max_bytes:
            return {
                "path": relative, "size": size, "binary": False,
                "truncated": True, "content": "",
                "message": "The file is larger than {} bytes and was not loaded".format(
                    max_bytes),
            }
        try:
            returncode, content, stderr = _run(
                ["show", "{}:{}".format(ref, relative)], config, cwd=mirror, check=False)
        except UnicodeDecodeError:
            return {"path": relative, "size": size, "binary": True,
                    "truncated": False, "content": ""}
        if returncode != 0:
            raise ValueError(
                str(stderr).strip()[-1000:] or "Failed to read the file")
        binary = "\0" in content
        return {
            "path": relative,
            "size": size,
            "binary": binary,
            "truncated": False,
            "content": "" if binary else content,
        }

    def resolve_and_checkout(self, repo_path, config, branch, commit_hash=""):
        full = _resolve(repo_path, config, branch, commit_hash)
        _run(["checkout", "--detach", full], config, cwd=repo_path)
        _run(["reset", "--hard", full], config, cwd=repo_path)
        return full, _commit_info(repo_path, config, full)

    @staticmethod
    def detect_compose_file(repo_path):
        for name in ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml"):
            candidate = os.path.join(repo_path, name)
            if os.path.isfile(candidate):
                return name
        return ""

    def redact(self, text, config):
        return _redact(text, config or {})

    @staticmethod
    def json_loads(text, default=None):
        try:
            return json.loads(text)
        except Exception:
            return default
