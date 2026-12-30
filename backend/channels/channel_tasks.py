#!/usr/bin/env python3
"""Channel task-tree + "needs me" attention queue backend (P0).

Mechanism borrowed in spirit from channel-agent products (a channel has a
lead, a leading @mention routes work, tasks delegate into a tree, and a
human attention queue collects what only a human can settle).  All code
here is written from scratch for this project; no third-party source is
copied.

Model
-----
Channel   : id, name, lead, instructions, members, revision.
            `lead` owns anything not explicitly routed; `instructions`
            is the channel's standing brief handed to whoever works it.
Routing   : a message whose first token is ``@member`` goes to that
            member; anything else (including an @mention later in the
            text) goes to the channel lead.  An unknown leading
            @mention is an error, never a silent reroute to the lead.
Task      : id, root, parent, channel_id, owner, state, instruction,
            error, result, revision, timestamps.  `root` is the id of
            the tree's root task (== id for a root), `parent` is None
            for a root.  `revision` bumps on every mutation and can be
            used as an optimistic-concurrency token.
States    : queued -> running -> waiting / paused / failed / completed
            / cancelled, with the full table in TRANSITIONS below.
            completed and cancelled are terminal.
Delegate  : delegating a subtask puts the parent into `waiting`.  When
            the last active child finishes cleanly the parent returns
            to `queued`; if a child failed the parent stays `waiting`
            (blocked) and a `failed` attention item is raised.
Branch ops: resume / reassign / cancel act on the whole subtree.
            - cancel: every non-terminal node in the branch is
              cancelled; its open attention items are closed as
              `cancelled` (an explicit human act, not an ignore).
            - resume: paused/failed nodes go back to `queued`,
              waiting nodes with no active children go to `queued`,
              waiting nodes with active children stay waiting,
              terminal nodes are untouched.  Resume is refused while
              an approval/question item is open anywhere in the
              branch -- those may not be bypassed.
            - reassign: every non-terminal node changes owner;
              running nodes return to `queued` for the new owner,
              waiting nodes with active children stay waiting.
Attention : the "needs me" queue.  Five types: failed, question,
            approval, takeover, reply.
            - `needs_count` counts open items EXCLUDING reply; replies
              are reported separately as `reply_count`.
            - approval and question items cannot be dismissed/ignored;
              they must be decided / answered.
            - partial approval is forbidden: an approval covering
              several parts is approved for all of them or rejected
              for all of them; naming a subset raises and leaves the
              item open.
            - a task entering `failed` raises a `failed` item
              automatically (one open item per task).

Persistence: one JSON document, atomically written with cross-process
compare-and-swap. Old snapshots cannot overwrite new claims or decisions.
A corrupt store raises and is never overwritten implicitly. Conflicts require
re-evaluation, not unconditional command replay.

Pure standard library.  CLI at the bottom; `export` writes
console-attention.json for the console front end.

状态迁移/可派发判定核四件（_transition 合法性/_check_revision/
_require_unblocked_ancestry/dispatch_blocker）为 Rust 单判定
console-core channel-task-check（加速Rust6；GLM 周额度耗尽明标降级
不调用）：本模块只提取事实（任务字段、祖先链节点、decision/unsettled
扫描结果含首错捕获、保类型编码 enc），判定唯一来源 Rust
（backend/core-rust/src/channel_task.rs）；IO/落盘/分支操作/route/
attention 排序留 Python。二进制缺失/超时/畸形 fail-closed：
transition/revision 抛 ChannelTaskError unavailable 且不落变更、
ancestry 抛 BlockedError unavailable、dispatch_blocker 返回
"check_unavailable" 阻塞串，不回落造绿；子进程最小 env（仅 PATH，
密钥类键不继承），stdin/事实不传 secret。回滚
CHANNEL_TASK_RUST_CHECK=0 纯 Python 原判定降级非等价明标
（_*_python 仅供回滚与矩阵 oracle），只许限时应急。
route/attention 判定核（_check_member_name/route/_require_member/
attention_queue 排序/attention_counts/_open_attention_for/
add_attention 与 dismiss/answer/decide/takeover 守卫）为 Rust
单判定 console-core route-attention-check（加速Rust7；GLM 周额度
耗尽明标降级不调用）：薄壳只提取事实（字段 enc/text/repr、条目
字段、items 转换与 task/channel 查找首错捕获），判定唯一来源
Rust（backend/core-rust/src/route_attention.rs）；IO/落盘/关闭
条目/reassign/分支操作留 Python。二进制缺失/超时/畸形
fail-closed 抛 ChannelTaskError unavailable 不落变更、不造绿
队列/计数；回滚 ROUTE_ATTENTION_RUST_CHECK=0 纯 Python 降级
非等价明标，只许限时应急。
唤醒去重判定核（_raise_failed_attention 去重 skip/raise、
_wake_task_after_attention 选路 noop/touch_blocked/queue/touch）
为 Rust 单判定 route-attention-check 新 kind raise_failed/
wake_after_attention（加速Rust8；GLM 周额度 0% 明标降级不调用）：
薄壳只提取事实（task/item 字段、attention 条目、task 查找与
truthiness 首错捕获、children parent/state 事实，Rust 按原短路
顺序抛），新建条目/迁移/touch/落盘留 Python；结构护栏逐 kind
校验枚举形状并与必抛形状类别一致（noop 仅 task 不存在；wake
task 非 dict/缺 id/attention 容器错、两 kind attention 条目非
dict/缺 task_id 等判定必抛形状下任何 ok 值造绿拒绝；类别只
覆盖必抛形状、非全部语义错误，缺 type/state 等短路相关形状
仍属二进制信任边界），二进制故障 fail-closed 不新建/不迁移/
不 touch；回滚同 ROUTE_ATTENTION_RUST_CHECK=0 纯 Python 降级
非等价明标（_*_python 为回滚与矩阵 oracle）。
分支操作判定核（cancel/resume/reassign 内 attention 检查与选关，
含根终态/BFS/resume approval-question 拒/reassign goal 守卫与
成员判定/逐节点 transition 合法性/cancel 父唤醒选路）为 Rust
单判定 route-attention-check 新 kind branch_cancel/branch_resume/
branch_reassign 全量 plan（加速Rust9；GLM 周额度 0% 明标降级
不调用）：薄壳只提取事实（任务 id/parent/state、goal 是否非空
不传合同正文、条目字段（branch 判定不用的 items 选项文本与
created_at 置 absent 不传）、同对象 identity、容器/channel/父
查找首错捕获，正文不传 stdin），Rust 按原短路顺序模拟状态
演化一次返回 plan，Python 校验形状/必抛类别后按原顺序 apply
transition/close/touch/owner/save。判定异常零变更不落盘（原
边变更边检查的部分变更语义明标改变），apply 期执行异常部分
变更与原顺序一致；分支环/重复 id 使原 BFS 无限循环或爆炸时
判定上限拒绝 StoreCorruptError。判定故障 fail-closed 不落盘
不造绿；回滚同 ROUTE_ATTENTION_RUST_CHECK=0 纯 Python 降级
非等价明标（cancel_python/resume_python/reassign_python 为
回滚与矩阵 oracle）。刑部有条件通过 2 条已返工待复核：护栏
必抛类别补终态根（三 op）与 reassign 非成员（廉价必抛、证
不误伤），plan newOwner 须回声等于请求 owner 的 strip 值；
goal/blocked 等需分支重演的语义错误仍属二进制信任边界明标
保留；stdin 口径修正为 items/created_at 不传（矩阵 capture
marker 守）。
父唤醒判定核（complete/fail/finalize_text 路径
_after_child_terminal 是否唤醒父/唤醒哪个父）为 Rust 单判定
route-attention-check 新 kind after_child_terminal 全量 plan
（加速Rust10；GLM 周额度 0% 明标降级不调用）：薄壳只提取事实
（child parent、父查找/truthiness 首错捕获、任务 parent/state、
attention 条目 task_id/state/type（title/body/items/
created_at/id 不传 stdin）），Rust 按原短路顺序模拟 active/
siblings/failed/decision 判定一次返回 plan {wakeParent:
下标|null}，Python 校验形状/必抛与不唤醒类别/wake 下标回声
等于父查找下标后 apply transition（仍经 channel-task-check
二次守卫）。判定故障 fail-closed 不唤醒不落盘（调用方此前
变更不 save，同语义异常口径）；回滚同
ROUTE_ATTENTION_RUST_CHECK=0 纯 Python 降级非等价明标
（_after_child_terminal_python 为回滚与矩阵 oracle）。护栏
类别只覆盖必抛/必不唤醒形状（child 非 dict/缺 parent、
truthiness/查找错、父非 dict/缺 state、父 waiting 时任务容器
错/条目非 dict/缺 parent/同父条目缺 state 或 state 不可哈希
→ category=error 任何 ok plan 拒绝；parent_id 为假/父不存在/
父非 waiting → category=noop 只许 wakeParent=null；wake 下标
须回声等于父查找下标防假 plan 唤醒错父）；active/failed/
decision 等需全扫重演的语义错误（假唤醒/假不唤醒）仍属二进
制信任边界明标保留。待刑部独立审。
批量判定通道（加速Rust11；GLM 周额度 0% 明标降级零调用）：
console-core batch-check 一次 spawn 处理多条 channel-task/
route-attention 判定（可混批、等长同序、逐条 ok/error/
malformed 三态），判定源与单条子命令共用 Rust check_case，
单条路径保留作回滚/oracle。逐条结构畸形只拒绝该条不污染
他条（收敛 unavailable 与单条 exit 2 等价方向），信封/形状
篡改整批 fail-closed 不部分采信；结果按序处理首错抛出与
逐条单判定等价（全部 case 先建后 spawn 的序差明标见批量
段）。真实面 export_console 与 CLI attention-list 的
counts+queue 合批一次 spawn。回滚 BATCH_RUST_CHECK=0 逐条
单 spawn 性能降级（判定等价矩阵守，与 *_RUST_CHECK=0 纯
Python 非等价回滚区分明标；逐字一致仅限 check_case 层畸形，
case 非 dict 两路 spawn 前同文案拒绝，NaN/孤代理等信封/编码
层仅异常类型一致明标见批量段）；子进程 env 仅 PATH、stdin
不传 secret。待刑部复核。
"""

# ----------------------------------------------------------------------
# 编译型蜂群第三刀拆分 shim：实现已按原样切片拆入同目录
# channel_tasks_*.py（每文件 ≤400 行），本文件只做兼容入口：
# 原 import 路径（channel_tasks / channels.channel_tasks）、公开 API、
# 私有名字与 CLI 入口（python3 channel_tasks.py ...）全部不变。
# LAST_RUST_ERROR 不在此绑定快照，经模块 __getattr__ 动态转发
# channel_tasks_judge 的现值（与拆分前同为活值）。
# ----------------------------------------------------------------------
from __future__ import annotations

import argparse
import hashlib
import math
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import json
import os
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from channel_tasks_base import (  # noqa: E402,F401
    ACTIVE_STATES, ATTENTION_PRIORITY, ATTENTION_TYPES, EXPORT_SCHEMA,
    MOBILE_EVENT_FIELDS, MOBILE_EVENT_KINDS, MOBILE_EVENT_LIMIT_PER_GOAL,
    MOBILE_EVENT_PAGE_LIMIT, SCHEMA_VERSION, TASK_STATES, TERMINAL_STATES,
    TRANSITIONS, UNDISMISSABLE_TYPES, BlockedError, ChannelTaskError,
    InvalidTransitionError, JsonSnapshot, NotFoundError,
    PartialApprovalError, RevisionConflictError, SnapshotConflict,
    SnapshotCorrupt, StoreCorruptError, ValidationError, goal_contract,
    text_organization, _MEMBER_RE, _MENTION_RE, _check_member_name_python,
    _now,
)
from channel_tasks_rust import (  # noqa: E402,F401
    _ERROR_TYPES, _RUST_TIMEOUT_SEC, _UNDECODABLE, _RustUnavailable,
    _Undecodable, _ancestry_case, _ancestry_facts, _capture,
    _console_core_bin, _decision_fact, _decode, _dispatch_case, _encode,
    _field, _int_repr, _revision_case, _rust_disabled, _transition_case,
    _unsettled_fact, _value_field,
)
from channel_tasks_judge import (  # noqa: E402,F401
    _BATCH_CHECKS, _BATCH_MAX_CASES, _batch_check, _batch_disabled,
    _judge_batch, _judge_or_unavailable, _judge_route_attention,
    _load_batch_check, _process_batch_result, _raise_semantic,
    _run_batch_rust, _run_channel_task_rust, _rust_subprocess_env,
    _validate_batch_entries, _validate_batch_result,
)
from channel_tasks_route_cases import (  # noqa: E402,F401
    _add_attention_case, _attention_values, _check_member_name,
    _child_fact, _decide_case, _entries_must_throw, _field_r, _item_fact,
    _items_case, _items_fact, _raise_failed_case, _require_member_case,
    _route_attention_disabled, _route_case, _task_values, _value_field_r,
    _wake_case,
)
from channel_tasks_branch_cases import _after_child_case, _branch_case, _branch_task_fact  # noqa: E402,F401
from channel_tasks_validators import (  # noqa: E402,F401
    _validate_add_value, _validate_after_child_plan, _validate_answer_value,
    _validate_branch_plan, _validate_counts, _validate_indices,
    _validate_member_value, _validate_ok_value, _validate_raise_failed_value,
    _validate_route_value, _validate_wake_value,
)
from channel_tasks_store import ChannelTasks  # noqa: E402,F401

__all__ = [
    "ACTIVE_STATES", "ATTENTION_PRIORITY", "ATTENTION_TYPES", "BlockedError",
    "ChannelTaskError", "ChannelTasks", "EXPORT_SCHEMA", "InvalidTransitionError",
    "JsonSnapshot", "LAST_RUST_ERROR", "MOBILE_EVENT_FIELDS", "MOBILE_EVENT_KINDS",
    "MOBILE_EVENT_LIMIT_PER_GOAL", "MOBILE_EVENT_PAGE_LIMIT", "NotFoundError",
    "PartialApprovalError", "Path", "RevisionConflictError", "SCHEMA_VERSION",
    "SnapshotConflict", "SnapshotCorrupt", "StoreCorruptError", "TASK_STATES",
    "TERMINAL_STATES", "TRANSITIONS", "UNDISMISSABLE_TYPES", "ValidationError",
    "annotations", "argparse", "build_parser", "datetime", "deepcopy",
    "goal_contract", "hashlib", "json", "main", "math", "os", "re",
    "subprocess", "sys", "tempfile", "text_organization", "threading",
    "time", "timezone", "uuid",
]


def __getattr__(name):
    if name in ("_print","build_parser","main"):
        import channel_tasks_cli
        return getattr(channel_tasks_cli,name)
    if name == "LAST_RUST_ERROR":
        return sys.modules["channel_tasks_judge"].LAST_RUST_ERROR
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | {"LAST_RUST_ERROR"})


# 拆分后猴补丁兼容：矩阵测试对本模块赋 _batch_check/subprocess，
# 须同步到实际执行模块（judge/rust），否则补丁打空。
import types as _types


class _SyncModule(_types.ModuleType):
    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        if name == "_batch_check":
            sys.modules["channel_tasks_judge"]._batch_check = value
        elif name == "subprocess":
            for _m in ("channel_tasks_judge", "channel_tasks_rust"):
                if _m in sys.modules:
                    sys.modules[_m].subprocess = value


sys.modules[__name__].__class__ = _SyncModule


if __name__ == "__main__":
    from channel_tasks_cli import main
    raise SystemExit(main())
