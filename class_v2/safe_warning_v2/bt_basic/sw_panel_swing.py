#!/usr/bin/python
# coding: utf-8
# -------------------------------------------------------------------
# aapanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aapanel(http://www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# Author: lkq <lkq@aapanel.com>
# -------------------------------------------------------------------
# Time: 2022-08-10
# -------------------------------------------------------------------
# Panel Security Alarm
# -------------------------------------------------------------------

import public, os, json
_title = 'Panel login alarm'
_version = 1.0  # 版本
_ps = "Panel login alarm"  # 描述
_level = 2  # 风险级别： 1.提示(低)  2.警告(中)  3.危险(高)
_date = '2022-8-10'  # 最后更新时间
_ignore = os.path.exists("data/warning/ignore/sw_panel_swing.pl")
_tips = [
    "Enable it in [Settings] - [Security]"
]
_help = ''
_remind = 'This solution can strengthen the panel protection and reduce the risk of the panel being attacked. '


def _push_login_alarm_enabled():
    panel_path = public.get_panel_path()
    try:
        with open(os.path.join(panel_path, 'data/mod_push_data/task.json'), 'r', encoding='utf-8') as fp:
            tasks = json.load(fp)
        if isinstance(tasks, list):
            for task in tasks:
                if isinstance(task, dict) and task.get('keyword') in ('panel_login', 'panel_safe_push') \
                        and task.get('status') and task.get('sender'):
                    return True
    except Exception:
        pass
    return False


def check_run():
    '''
        @name 面板登录告警是否开启
        @time 2022-08-12
        @author lkq@aapanel.com
    '''
    panel_path = public.get_panel_path()
    tip_files = ['panel_login_send.pl','login_send_type.pl','login_send_mail.pl','login_send_dingding.pl']
    for fname in tip_files:
        filename = os.path.join(panel_path, 'data', fname)
        if os.path.exists(filename):
            return True, 'Risk-free'
    if _push_login_alarm_enabled():
        return True, 'Risk-free'
    return False, 'Please enable it in [Settings] - [Security]'



