#!/www/server/panel/pyenv/bin/python
# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# docker compose - 从 git 部署：后台准备仓库缓存（避免 clone 阻塞 web 请求）
#
# 由 ComposeGitOps.start_cache_task 拉起。任务参数写在一个 0600 的 JSON 文件里，
# 鉴权 token / ssh key 不会出现在命令行或 ps 输出中。
# -------------------------------------------------------------------
import json
import os
import sys

if "/www/server/panel" not in sys.path:
    sys.path.insert(0, "/www/server/panel")
if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")
if "/www/server/panel/class_v2" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class_v2")

import public


def _parse_args(argv):
    values = {}
    for index, arg in enumerate(argv):
        if arg.startswith("--") and "=" in arg:
            key, value = arg.split("=", 1)
            values[key[2:]] = value
        elif arg.startswith("--") and index + 1 < len(argv):
            values[arg[2:]] = argv[index + 1]
    return values


def prepare_cache(job_file):
    """按任务文件里的仓库与鉴权信息，把裸仓库缓存准备好。"""
    raw = public.readFile(job_file)
    if not raw:
        return
    payload = json.loads(raw)
    project_key = str(payload.get("project_key") or "")
    branch = str(payload.get("branch") or "")
    config = payload.get("config") or {}
    if not project_key or not branch:
        return
    from mod.project.docker.compose_git.git_ops import ComposeGitOps
    worker = ComposeGitOps()
    # refresh=True：缓存可能已存在但落后，这里统一做一次 fetch
    worker.mirror_repository(project_key, config, branch, refresh=True)
    # 做一次过期回收
    worker.cleanup_stale_cache()


def main():
    args = _parse_args(sys.argv)
    job_file = args.get("job", "")
    if not job_file:
        return
    project_key = branch = token = ""
    try:
        raw = public.readFile(job_file) or ""
        if raw:
            payload = json.loads(raw)
            project_key = str(payload.get("project_key") or "")
            branch = str(payload.get("branch") or "")
            token = str(payload.get("job_token") or "")
        prepare_cache(job_file)
    finally:
        try:
            os.remove(job_file)
        except OSError:
            pass
        # 释放 pending 占位：不释放的话后续刷新会一直认为「已有任务在跑」，
        # 直到 CACHE_JOB_STALE 超时才允许重新拉起。带上 token 只释放自己那份，
        # 避免超时被接管的旧任务删掉新任务的占位。
        if project_key and branch:
            try:
                from mod.project.docker.compose_git.git_ops import ComposeGitOps
                ComposeGitOps()._release_cache_job(project_key, branch, token)
            except Exception:
                public.print_log(public.get_error_info())


if __name__ == '__main__':
    try:
        main()
    except Exception:
        public.print_log(public.get_error_info())
