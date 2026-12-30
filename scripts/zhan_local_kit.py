"""Build the owner's offline Linux trial from a pinned Git tree and trusted local release outputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parents[1]
TEMPLATE = "docs/batch3/round12-kit"
BINARIES = ("core-rust/target/release/console-core", "genkernel-rust/target/release/genkernel",
            "runtime-rust/target/release/gen-runtime")
SEATS = """bingbu-1 bingbu-2 gongbu-1 gongbu-2 hubu libu-li libu-li2 menxia muse
           shangshu taizi xingbu zhongshu-1 zhongshu-2""".split()
# Keep the set small and auditable. No directory walk, config, fixtures, channel clients or user data.
MODULES = {
    "": "batch2_protocol batch_check",
    "collector": "core_decisions organization",
    "genorg": "__init__ org_base org_handoff org_lifecycle org_proposal org_scheduling organization",
    "members": """__init__ common constitution control database facts identity learning office
                  port projection receipts store studio""",
    "miniswe_adapter": "__init__ budget_ledger budget_ledger_ops resource_vector",
    "orca": """freshness_core batch2_b_port budget_bridge decision_record durable_files genai_span_db spend_account spend_history
               spend_limits spend_stages stage_e_mount""",
    "org_memory": "__init__ port",
    "performance": "__init__ port",
    "stage_e": """__init__ authority auto_flow batch2_dispatch batch2_host batch2_local batch3_core browser_launch
                  change_archive change_download change_review change_set collection_refresh control costs decision_costs deliberation_advice deliberations
                  development development_intake development_queue development_view dialogue dialogue_store dialogue_inference dialogue_templates dialogue_activity dialogue_totals dialogue_math dialogue_device dialogue_skills dialogue_roles dialogue_marks dialogue_board
                  event_stream execution handoff interaction_map ledger member_preferences member_routines room_transfers
                  legacy_source channel_desk funding_view room_context source_watch seat_documents room_handoffs auto_handoffs room_jobs orca_evidence member_audit
                  orca_replay member_lessons channel_lines dialogue_incidents
                  local_author local_project local_review member_activity offline_assets offline_inference
                  proposal_call proposal_trace source_map guided_author condition_author collection_author intent_route ts_preflight
                  model_bridge model_config model_prompt model_select office orchestrator org_bridge planner
                  project_acceptance project_host project_intent project_jobs project_learning project_queue project_routes
                  project_server project_sources project_verification reconcile request_identity review_supplement roster routes
                  server session_reuse station_plan views work_semantics""",
    "stage_e/continuity": "__init__ canonical capsule chain_archive measured resume trial verify",
    "stage_g": "__init__ artifacts dispatch",
    "verification": "__init__ core port review_costs review_packet review_sources",
}
# Local text orders need only the pinned, isolated Orca runner and its proof readers.
ORDER_MODULES = {
    "backend/channels": """channel_tasks channel_tasks_attention channel_tasks_attention_export channel_tasks_base
                     channel_tasks_baseline channel_tasks_branch channel_tasks_branch_cases channel_tasks_goal
                     channel_tasks_judge channel_tasks_lifecycle channel_tasks_offsets channel_tasks_ops
                     channel_tasks_projection channel_tasks_route_cases channel_tasks_rust channel_tasks_store
                     channel_tasks_store_mixin channel_tasks_validators goal_contract goal_origin""",
    "backend/collector": """quota_evidence""",
    "backend/crewvela": """crewvela_adapter""",
    "backend/orca": """accepted_cost acp_client acp_pipes acp_util acp_conversation_store acp_images acp_reuse ag_ui artifact_policy bot_continuity
                     capacity_slots decision_rooms decision_tradeoff delegated_goal delegated_repair
                     delivery_evidence dispatch_fence dispatch_receipts dispatch_routes elastic_host elastic_schedule
                     goal_engineering goal_planner goal_queue goal_response goal_review goal_runner goal_wakeup
                     intent_constraints intent_entry issue_event mobile_goal mobile_images model_resources organization_graph
                     organization_leases organization_policy organization_upgrade owner_session plan_proof
                     pool_capacity receipt_recovery repair_evidence resource_config result_scope review_execution
                     review_families review_receipt seat_files snapshot_reader snapshot_writer spend_intent
                     step_history step_proof task_snapshot task_state_machine task_text worker_memory""",
    "backend/stage_e": """orca_local_bridge orca_local_goal orca_lanes orca_lanes_checks orca_lanes_facts orca_lanes_store owner_goals owner_methods quota_access owner_learning
                     acp_local_session acp_local_provider acp_local_evidence acp_qwen crewvela_local crewvela_codex crewvela_pair crewvela_service feishu_desk issue_desk""",
    "scripts": """learning_loop seat_bindings seat_payload export_orca_evidence zhan_goal_worker zhan_acp_local zhan_crewvela_local zhan_crewvela_pair""",
}
REVIEWER = "docs/batch3/round6/evidence/review/reviewer6.json"
DIST = "dist-stage-e-genui"
TS_COMPILER = "node_modules/typescript/lib/typescript.js"
TS_HASHES = {
    TS_COMPILER: "3ae902c92cc44dace175c0e69e13a4b0899f6983c6121d76b9ab8dd5795e7675",
    "licenses/typescript-5.9.3/LICENSE.txt": "a7d00bfd54525bc694b6e32f64c7ebcf5e6b7ae3657be5cc12767bce74654a47",
    "licenses/typescript-5.9.3/ThirdPartyNoticeText.txt": "1af3c68039c57e539422da82a4faada506ce6d0ea6f90e0b699d02dbcdb7a90c",
}
SECRET = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[a-zA-Z0-9]{30,}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args])


def regular(root, name):
    path = root / name
    require(path.resolve(strict=True) == path and path.is_file(), f"需要普通文件 {name}")
    return path.read_bytes()


def engine_setup(blobs, read, assets):
    """Only ship a helper that understands the sealed package layout."""
    prefix = "docs/batch3/round22-engine/"
    script = prefix + "prepare.py"
    if script not in blobs:
        return {}
    data = read(script)
    if b'KIT_FOLDER = "engine-setup"' not in data:  # Old source revisions need a checkout.
        return {}
    result = {"engine-setup/prepare.py": data, "engine-setup/README.md": read(prefix + "README.md")}
    for name, expected in (
        ("QWEN-LICENSE", "05cab46843576551502bfdf712f84e93e6e9590d9997306ed4f6635ef82811d9"),
        ("QWEN-CODER-LICENSE", "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e"),
    ):
        terms = read(prefix + name)
        require(sha256(terms).hexdigest() == expected and expected.encode() in assets,
                f"模型许可与固定版本不匹配 {name}")
        result["engine-setup/" + name] = terms
    return result


def sources(root, revision):
    tree = git(root, "ls-tree", "-r", revision).decode().splitlines()
    blobs = {line.split("\t", 1)[1] for line in tree if line.startswith(("100644 blob ", "100755 blob "))}

    def read(name):
        require(name in blobs, f"缺少受版本管理的文件 {name}")
        return git(root, "show", revision + ":" + name)

    files = {}
    for folder, names in MODULES.items():
        for name in names.split():
            path = str(Path("backend") / folder / (name + ".py"))
            files[path] = read(path)
    # The original author has no line-editing branch. Newer engines must ship both helpers.
    if b"line_author" in files["backend/stage_e/local_author.py"] or "backend/stage_e/line_author.py" in blobs:
        for name in ("backend/stage_e/line_author.py", "backend/stage_e/edit_context.py"):
            files[name] = read(name)
    learning = "backend/stage_e/development_learning.py"
    if learning in blobs or any(b"development_learning" in data for data in files.values()):
        files[learning] = read(learning)
    if "scripts/zhan_change_proof.py" in blobs:
        for name in ("scripts/zhan_change_proof.py","backend/stage_e/change_proof.py"):
            files[name] = read(name)
    if "scripts/zhan_review_order.py" in blobs:
        for name in ("scripts/zhan_review_order.py","backend/verification/review_mandate.py",
                     "backend/verification/review_live.py"):
            files[name] = read(name)
    if "backend/stage_e/work_order.py" in blobs:
        for module in ("work_order","revision_edits"):
            name = "backend/stage_e/"+module+".py"
            files[name] = read(name)
    if "backend/stage_e/text_scope.py" in blobs:
        for name in ("backend/stage_e/text_scope.py","backend/verification/text_audit.py"):
            files[name] = read(name)
    if "backend/stage_e/bound_author.py" in blobs:
        files["backend/stage_e/bound_author.py"] = read("backend/stage_e/bound_author.py")
    if "backend/stage_e/owner_return.py" in blobs:
        files["backend/stage_e/owner_return.py"] = read("backend/stage_e/owner_return.py")
    if "backend/stage_e/reuse_grant.py" in blobs:
        for module in ("reuse_grant","reuse_history","development_recall","experience_verdict"):
            name = "backend/stage_e/"+module+".py"
            files[name] = read(name)
    if "backend/stage_e/reuse_step.py" in blobs:
        files["backend/stage_e/reuse_step.py"] = read("backend/stage_e/reuse_step.py")
    if "backend/stage_e/form_map.py" in blobs:
        for name in ("backend/stage_e/form_map.py", "backend/stage_e/form_map.cjs"):
            files[name] = read(name)
    if b"import button_author" in files["backend/stage_e/local_author.py"]:
        files["backend/stage_e/button_author.py"] = read("backend/stage_e/button_author.py")
    if b"import edit_transition" in files["backend/stage_e/local_author.py"]:
        for name in ("edit_transition.py","edit_transition.cjs","entry_author.py"):
            path = "backend/stage_e/" + name
            files[path] = read(path)
    if b"import list_author" in files["backend/stage_e/guided_author.py"]:
        for name in ("list_structure.py","list_structure.cjs","list_author.py"):
            path = "backend/stage_e/" + name
            files[path] = read(path)
    if b"import action_map" in files["backend/stage_e/local_author.py"]:
        for name in ("action_map.py","action_map.cjs","action_focus.py","action_author.py"):
            path = "backend/stage_e/" + name
            files[path] = read(path)
    if b"admission_refusal" in files["backend/stage_e/batch2_local.py"]:
        path = "backend/stage_e/admission_refusal.py"
        files[path] = read(path)
    if b"import discard_map" in files["backend/stage_e/local_author.py"]:
        for name in ("discard_map.py","discard_map.cjs","discard_author.py"):
            path = "backend/stage_e/" + name
            files[path] = read(path)
    if b"discussion_reply" in files["backend/stage_e/deliberations.py"]:
        path = "backend/stage_e/discussion_reply.py"
        files[path] = read(path)
    if b"quote_sheet" in files["backend/stage_e/deliberations.py"]:
        path = "backend/stage_e/quote_sheet.py"
        files[path] = read(path)
    if b"surface_author" in files["backend/stage_e/guided_author.py"]:
        for name in ("surface_author.py", "surface_map.py", "scope_guard.py", "scope_guard.cjs"):
            path = "backend/stage_e/" + name
            files[path] = read(path)
        if b"import scene_match" in files["backend/stage_e/surface_author.py"]:
            path = "backend/stage_e/scene_match.py"
            files[path] = read(path)
    if b"import interface_actions" in files["backend/stage_e/local_author.py"]:
        for name in ("interface_actions.py", "back_link.py", "back_link.cjs", "choice_state.py",
                     "choice_state.cjs", "group_summary.py", "group_summary.cjs"):
            path = "backend/stage_e/" + name
            files[path] = read(path)
    if "backend/stage_e/discussion_order.py" in blobs:
        path = "backend/stage_e/discussion_order.py"
        files[path] = read(path)
    if "backend/stage_e/edit_spans.py" in blobs:
        for name in ("edit_spans.py","edit_spans.cjs"):
            path = "backend/stage_e/"+name
            files[path] = read(path)
    for name in ("ui_textarea.cjs", "ui_appearance.cjs", "ui_empty.cjs"):
        path = "backend/stage_e/" + name
        if path in blobs:
            files[path] = read(path)
    if "backend/stage_e/ui_program.py" in blobs:
        for name in ("ui_program.py","ui_regions.cjs","ui_focus.cjs"):
            path = "backend/stage_e/"+name
            files[path] = read(path)
    if b"import ui_bindings" in files.get("backend/stage_e/interface_actions.py", b""):
        for name in ("ui_bindings.py","row_binding.cjs","shortcut_binding.cjs","disclosure_binding.cjs"):
            path = "backend/stage_e/"+name
            files[path] = read(path)
        if b"--direct-bindings" in files["backend/stage_e/ui_bindings.py"]:
            for name in ("copy_binding.cjs","roving_binding.cjs"):
                path = "backend/stage_e/"+name
                files[path] = read(path)
    require(b"from orca.goal_web import" not in files["backend/stage_e/project_server.py"],
            "需要仅导入项目挂载模块的项目服务版本")
    files["docs/batch2/ports.json"] = read("docs/batch2/ports.json")
    if "backend/stage_e/dialogue_skills.py" in files:
        # Include the public index only. Do not install or run third party skills.
        files["skills/INDEX.md"] = read("skills/INDEX.md")
    files["backend/stage_e/ts_preflight.cjs"] = read("backend/stage_e/ts_preflight.cjs")
    if b"ui_context.cjs" in files["backend/stage_e/ts_preflight.cjs"]:
        for name in ("ui_context.py", "ui_context.cjs"):
            path = "backend/stage_e/" + name
            files[path] = read(path)
    require(TS_HASHES[TS_COMPILER].encode() in files["backend/stage_e/ts_preflight.cjs"],
            "预检工具与固定编译器不匹配")
    files["reviewer6.json"] = read(REVIEWER)
    require(sha256(files["reviewer6.json"]).hexdigest() ==
            "ee37704ae34872ee50c86c2b8715c0714c11b03892a7319173c7b43ef69c9a7a", "演练公开身份变化")
    for seat in SEATS:
        name = f"bots/{seat}/BOT.md"
        title, _, role = read(name).decode().splitlines()[:3]
        require(title.startswith("# ") and role.startswith("- 职责："), "名册模板格式变化")
        files[name] = f"{title}\n\n{role}\n".encode()
    files.update(engine_setup(blobs, read, files["backend/stage_e/offline_assets.py"]))
    return files, read


def web(root, read):
    index = "stage-e-genui.html"
    assets = {index: regular(root, f"{DIST}/{index}")}
    html = assets[index].decode()
    tags = re.findall(r'    <(?:script type="module" crossorigin src|link rel="stylesheet" crossorigin href)'
                      r'="\./(assets/stage-e-genui-[A-Za-z0-9_-]{8}\.(?:css|js))">(?:</script>)?\n', html)
    require(len(tags) == 2 and {Path(x).suffix for x in tags} == {".js", ".css"}, "需重新核对 Vite 产物")
    clean = html.replace(f'    <script type="module" crossorigin src="./{tags[0]}"></script>\n', "")
    clean = clean.replace(f'    <link rel="stylesheet" crossorigin href="./{tags[1]}">\n', "")
    require(clean == read(index).decode().replace(
        '    <script type="module" src="/src/stage-e-genui/standalone.tsx"></script>\n', ""), "入口与源码不一致")
    for name in tags:
        data = regular(root, f"{DIST}/{name}")
        require(data and b"sourceMappingURL" not in data and b"\x00" not in data, "静态资源异常")
        assets[name] = data
    return {f"{DIST}/{name}": data for name, data in assets.items()}


def notices(root, read):
    lock = json.loads(read("package-lock.json"))["packages"]
    notices = {}
    for name in ("LICENSE", "NOTICE"):
        notices["licenses/ds-bot-" + name + ".txt"] = read("src/dsbot/" + name)
    for module in ("react", "react-dom", "scheduler", "vite", "rolldown"):
        prefix = f"node_modules/{module}"
        package = json.loads(regular(root, prefix + "/package.json"))
        entry = lock[prefix]
        require(package["name"] == entry.get("name", module) and package["version"] == entry["version"]
                and package["license"] == entry["license"] == "MIT", f"需重新核对依赖 {module}")
        license_file = "/LICENSE.md" if module == "vite" else "/LICENSE"
        terms = regular(root, prefix + license_file).split(b"# Licenses of bundled dependencies")[0]
        require(b"MIT License" in terms and b"Permission is hereby granted" in terms, "许可缺失")
        notices[f'licenses/{package["name"]}-{package["version"]}.txt'] = terms
    # The checker loads this exact JS payload with builtins only. No package
    # scripts, other dependencies, Node executable or developer cache are shipped.
    prefix = "node_modules/typescript"
    package = json.loads(regular(root, prefix + "/package.json"))
    require(package["name"] == "typescript" and package["version"] == lock[prefix]["version"] == "5.9.3"
            and package["license"] == lock[prefix]["license"] == "Apache-2.0", "需重新核对 TypeScript 版本和许可")
    for dest, expected in TS_HASHES.items():
        data = regular(root, dest if dest == TS_COMPILER else prefix + "/" + Path(dest).name)
        require(sha256(data).hexdigest() == expected, f"TypeScript 原件与固定摘要不符 {dest}")
        notices[dest] = data
    rust = Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()) / "share/doc/rust"
    notices["licenses/rust-library.html"] = regular(rust, "COPYRIGHT-library.html")
    notices["licenses/rust-MIT.txt"] = regular(rust, "licenses/MIT.txt")
    return notices


def build(root, output, *, project=False):
    root = Path(root).resolve(strict=True)
    require(Path(git(root, "rev-parse", "--show-toplevel").decode().strip()) == root, "请指定仓库根目录")
    revision = git(root, "rev-parse", "HEAD").decode().strip()
    files, read = sources(root, revision)
    files.update(web(root, read))
    files.update(notices(root, read))
    binaries=BINARIES
    if project and "backend/stage_e/text_scope.py" in files:
        binaries+=("text-editor-rust/target/release/zhan-text-edit",)
        for module in ("text_programs","text_service","text_worker","text_editor"):
            path="backend/stage_e/"+module+".py"
            files[path]=read(path)
        if b"--installed-continued-project" in read("scripts/zhan_project.py"):
            for module in ("project_continuation","continued_projects","continued_worker","project_follow_up",
                           "project_versions","project_commission","project_git","project_worktrees","learning_check","approval_inbox","snapshot_selection"):
                path="backend/stage_e/"+module+".py"
                files[path]=read(path)
    for name in binaries:
        path = "backend/" + name
        data = regular(root, path)
        require(data.startswith(b"\x7fELF\x02\x01") and data[18:20] == b"\x3e\x00", f"需要 x86_64 ELF {name}")
        files[path] = data
    if project:
        files.pop("reviewer6.json")
        for folder, names in ORDER_MODULES.items():
            for name in names.split():
                path=f"{folder}/{name}.py"
                files[path]=read(path)
        for name in ("orca-artifact-policy","orca-artifact-word-ranges"):
            path=f"shared/{name}.json"
            files[path]=read(path)
        # Keep the pinned, opt-in asset preparation tool. The model itself,
        # network credentials and any local conversations stay outside the kit.
        files["start.py"]=read("scripts/zhan_project.py")
        files["tools/zhan_quota_snapshot.py"]=read("scripts/zhan_quota_snapshot.py")
        files["tools/zhan_cost_receipt.py"]=read("scripts/zhan_cost_receipt.py")
        files["tools/zhan_crew_setup.py"]=read("scripts/zhan_crew_setup.py")
        files["README-crew.md"]=read("docs/batch3/maintenance/README-crew.md")
        files["tools/zhan_freshness_probe.py"]=read("scripts/zhan_freshness_probe.py")
        for name in ("zhan_intake_export","local_issue_intake","pull_issue_intake"):
            files[f"tools/{name}.py"]=read(f"scripts/{name}.py")
        for name in ("worker.mjs","local_queue.mjs","wrangler.example.toml","README.md","local.md"):
            path="integrations/github-issues/"+name
            files[path]=read(path)
        files["backend/hud/quota.py"]=read("backend/hud/quota.py")
        files["tools/zhan_feishu_reminder.py"]=read("scripts/zhan_feishu_reminder.py")
        files["tools/zhan_feishu_binding.py"]=read("scripts/zhan_feishu_binding.py")
        files["tools/hook_receiver.py"]=read("backend/collector/hook_receiver.py")
        files["tools/console-approval-plugin.mjs"]=read("backend/collector/console-approval-plugin.js")
        files["README.md"]=read("docs/batch3/maintenance/README-project.md")
        for path in ("stage_e/engineering","stage_e/work_site","stage_e/engineering_memory","stage_e/member_handoff",
                     "stage_e/personal_space","stage_e/personal_intake","stage_e/project_shelf","stage_e/workspace_switch",
                     "verification/project_review","verification/review_trial","verification/review_meter",
                     "stage_e/work_inbox","verification/review_inbox",
                     "verification/review_addendum","verification/review_addendum_session",
                     "verification/review_delivery","verification/review_links","verification/delivery_packet",
                     "verification/engineering_judgement","verification/review_context"):
            name="backend/"+path+".py"
            files[name]=read(name)
    else:
        for name in ("start.py", "README.md"):
            files[name] = git(HERE, "show", f"HEAD:{TEMPLATE}/{name}")
    for name, raw in files.items():
        if name == "backend/" + BINARIES[0]:
            # Literal detector fixture compiled from core-rust/src/selftest{,2}.rs.
            raw = raw.replace(b"sk" + b"-abcdefghijklmnop1234", b"")
        require(not SECRET.search(raw), f"疑似密钥，停止打包 {name}")
    manifest = dict(revision=revision, binaries=["backend/" + name for name in binaries],
                    sha256={p: sha256(raw).hexdigest() for p, raw in files.items()})
    files["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    with ZipFile(output, "x") as archive:
        for path in sorted(files):
            info = ZipInfo(("zhan-project/" if project else "zhan-local/") + path)
            info.create_system = 3
            executable = path in manifest["binaries"] or (project and path == "start.py")
            info.external_attr = (0o100700 if executable else 0o100600) << 16
            archive.writestr(info, files[path], compress_type=ZIP_DEFLATED, compresslevel=9)
    return sha256(Path(output).read_bytes()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--project",action="store_true",help="生成独立的本机工程项目包")
    args = parser.parse_args()
    print(build(args.root, args.output,project=args.project), args.output)
