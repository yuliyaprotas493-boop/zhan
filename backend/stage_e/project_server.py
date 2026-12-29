"""An opt-in loopback V9 inventory workspace using goal_web's owner and SSE routes."""
import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from orca import stage_e_mount
from .browser_launch import launch_browser, PATH as LAUNCH_PATH
from .local_project import open_project, _publish
from .project_intent import COSTS, OBJECTIVE
from .server import QuietServer, STATIC, make_handler


def _development_issue():
    """Probe the same application checkout as handoff.independent_verify, before serving."""
    from .continuity import verify
    from .planner import REPO

    # Git status normally refreshes the index. Suppress optional writes just
    # for this startup probe, before any worker threads have been created.
    previous = os.environ.get("GIT_OPTIONAL_LOCKS")
    os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        result = verify.check_boundaries(REPO, before=verify._git_status_paths(REPO),
                                         allowed_write_roots=[])
    except (OSError, ValueError, subprocess.SubprocessError):
        result = {}
    finally:
        if previous is None:
            del os.environ["GIT_OPTIONAL_LOCKS"]
        else:
            os.environ["GIT_OPTIONAL_LOCKS"] = previous
    if result.get("status") == "pass":
        return None
    if result.get("branch") in verify.PROTECTED_BRANCHES:
        return "绽所在的 Git 分支受保护。"
    if result.get("changed_during_run"):
        return "检查期间绽的 Git 工作区发生了变化。"
    return "无法读取绽的 Git 版本或工作区状态。"


def main(*, trial=None, personal=None, desktop=None, discussion_engine=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--organization", type=Path, help="private shared member directory")
    parser.add_argument("--manage-seats", action="store_true",
                        help="grant this new workspace owner read-only seat appointments in the organization")
    parser.add_argument("--deliberations", action="store_true",
                        help="allow private, non-executing owner discussions in this new workspace")
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--develop", type=Path, metavar="LOCAL_ENGINE",
                        help="appoint seven standing seats and authorize local model proposals on the selected source copy")
    sources.add_argument("--engineer", type=Path, metavar="PUBLIC_IDENTITY",
                         help="appoint a separate signing engineer for this local maintenance project")
    parser.add_argument("--order-limit", type=int, help="cap the number of authorized engineering orders")
    parser.add_argument("--proposal-calls", type=int,
                        help="total CPU inference calls allowed for this development workspace (1 to 64)")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--reviewer", required=True, type=Path)
    parser.add_argument("--duplicates", action="store_true",
                        help="also authorize one read-only duplicate report for this new workspace")
    parser.add_argument("--handover-check", action="store_true",
                        help="let one background handover replace both single orders, requires --duplicates")
    parser.add_argument("--compare-costs", action="store_true",
                        help="authorize only one total-cost comparison on a new, separate quote workspace")
    parser.add_argument("--objective")
    parser.add_argument("--rehearsal", action="store_true")
    parser.add_argument("--trial-no-signer", action="store_true",
                        help="tell the user this rehearsal uses a public fixture without a signer")
    launch = parser.add_mutually_exclusive_group()
    launch.add_argument("--link", action="store_true", help="show one-use rehearsal link in a private terminal")
    launch.add_argument("--open-browser", action="store_true",
                        help="open the local rehearsal in this user's browser with a single-use session code")
    parser.add_argument("--confirm-plan", action="store_true", help="ask before starting a paraphrased order")
    parser.add_argument("--port", type=int, default=8797)
    args = parser.parse_args()
    developing = bool(args.develop or args.engineer)
    if (args.proposal_calls is not None and not args.develop
            or args.order_limit is not None and not args.engineer):
        parser.error("use the budget for the selected project type")
    if args.proposal_calls is None:
        args.proposal_calls = 12
    if developing:
        from .development import OBJECTIVE as DEVELOPMENT
        from . import work_order
        if (args.duplicates or args.compare_costs or args.handover_check or args.objective
                or args.trial_no_signer or args.confirm_plan or not 1 <= args.proposal_calls <= 64):
            parser.error("development must use a separate source snapshot and a bounded grant")
        args.manage_seats = True
        if args.engineer and (args.rehearsal or not args.organization or args.order_limit is None or not 1<=args.order_limit<=64):
            parser.error("engineering orders require an organization and a limit from 1 to 64")
        args.objective = work_order.OBJECTIVE if args.engineer else DEVELOPMENT
    if args.compare_costs and (args.duplicates or args.handover_check or args.objective not in (None, COSTS)):
        parser.error("--compare-costs requires a separate comparison workspace")
    if args.objective is None:
        args.objective = COSTS if args.compare_costs else OBJECTIVE
    if args.handover_check and not args.duplicates:
        parser.error("--handover-check requires --duplicates")
    if args.trial_no_signer and not args.rehearsal:
        parser.error("--trial-no-signer requires --rehearsal")
    if (args.open_browser or args.link) and not (args.rehearsal or args.engineer):
        parser.error("browser launch requires a sealed rehearsal or a maintenance project")
    if args.link and not sys.stdout.isatty():
        parser.error("--link requires an interactive terminal")
    os.environ.update(STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="")
    root = args.workspace.resolve()
    if trial is not None:
        from .continuity.trial import ProjectSeal, TrialSeal
        from .planner import REPO
        valid_mode = ((args.rehearsal and type(trial) is TrialSeal and not args.engineer)
                      or (not args.rehearsal and args.engineer and type(trial) is ProjectSeal))
        if (not valid_mode or trial.root != REPO
                or any(p.resolve().is_relative_to(REPO) or REPO.is_relative_to(p.resolve())
                       for p in (root, args.organization, args.project) if p)
                or not trial.intact()):
            parser.error("invalid packaged trial")
    prior = (root / "order.json").exists()
    if prior and (args.manage_seats or args.deliberations or (root / ".owner").exists() or (root / "local-config.json").exists()):
        if not (root / "authority.json").is_file() or not (root / ".owner").is_file():
            raise ValueError("missing authority or owner identity, restore the original private workspace")
    if developing and trial is None:
        issue = _development_issue()
        if issue:
            message = issue + "当前无法通过交付边界核验。请从同版本可核验的 Git 工作区启动绽。"
            if not prior:
                parser.exit(2, "未启动研发，未调用模型。" + message + "\n")
            print("启动警告　" + message + "若后续检查通过，已授权任务可能自动继续。"
                  "恢复后请打开原任务重新核验，无需重新交办。", file=sys.stderr)
    trust = json.loads(args.reviewer.read_text())
    from verification.review_mandate import QUESTION_FAMILY, declared_objective
    assigned = declared_objective(trust)
    if assigned and (not args.rehearsal or developing or not (args.compare_costs or args.handover_check)):
        parser.error("限定复算身份仅用于指定类型的单次本机演练。")
    development = None
    if developing:
        from .development import Development, configuration
        if args.engineer:
            from verification.review_sources import read, parse
            development = work_order.configuration(parse(read(args.engineer,4096)),trust,args.order_limit)
        else:
            development = configuration(args.develop,trust,args.proposal_calls)
    host = open_project(root, args.project, args.objective, duplicates=args.duplicates,
                        handover_check=args.handover_check, organization=args.organization,
                        compare_costs=args.compare_costs, development=development)
    try:
        if assigned and assigned not in host.approved_options:
            parser.error("本机演练与独审员预定目标不同。")
        host.mandated_objective = assigned
        host.review_questions = trust.get("family") == QUESTION_FAMILY
        authority = dict(reviewer=trust, rehearsal=args.rehearsal)
        if args.manage_seats:
            authority["manageSeats"] = host.scope.copy()
        if args.deliberations:
            authority["deliberations"] = host.scope.copy()
        if development:
            authority["development"] = dict(scope=host.scope.copy(),policy=development)
        _publish(root / "authority.json", authority)
        from .office import bind_office, bind_discussions
        bind_office(host, authority)
        bind_discussions(host, authority, create=not prior)
        host.trusted_reviewer = trust
        if development:
            Development(host,authority,args.develop,create=not prior)
        host.confirm_plan = args.confirm_plan
        host.rehearsal = args.rehearsal
        if trial is not None:
            host.workbench.trial = trial
        host.trial_no_signer = args.trial_no_signer
        host.approved_objective = None if development else args.objective
        if personal is not None:
            from .personal_intake import attach
            attach(host,personal)
        if (discussion_engine and desktop and trial and development and personal and not desktop.collecting
                and hasattr(host,"deliberations") and not host.rehearsal):
            # Only the verified local engine path travels. No transcript, budget
            # grant or model invocation can follow the desktop into a new project.
            host.chat_config = dict(root=discussion_engine,limit=0)
        serve_workspace(host, root, args.port, open_browser=args.open_browser, link=args.link,desktop=desktop)
    finally:
        host.close()


def serve_workspace(host, root, port, *, open_browser=False, link=False,desktop=None):
    """Single local entry for authorized operations and discussion-only spaces."""
    cfg = root / "local-config.json"
    _publish(cfg, dict(version=1, dataDir=str(root), goals=[], db=str(root / "local.db")))
    key = root / ".owner"
    if not key.exists():
        _publish(key, secrets.token_urlsafe(32))
    token = json.loads(key.read_text())
    if not isinstance(token, str) or len(token) < 32:
        raise ValueError("Invalid owner key")
    class Handler(make_handler(host.workbench, token, None)):
        def reply(self, code, data, mime):
            self._send(code, data, mime)

        def do_GET(self):
            if desktop:
                return self.server.desktop_turn.request(self,self._get)
            return self._get()

        def _get(self):
            if urlsplit(self.path).path.startswith("/api/stage-e/"):
                if not stage_e_mount.handle_get(self):
                    self.send_error(404)
            else:
                self._static(urlsplit(self.path).path)

        def do_POST(self):
            if desktop:
                return self.server.desktop_turn.request(self,self._post)
            return self._post()

        def _post(self):
            if self.path == LAUNCH_PATH and hasattr(self.server, "local_launch"):
                cookie = None
                length = self.headers.get("Content-Length", "")
                if (self.headers.get_content_type() == "application/json"
                        and len(length) <= 3 and length.isascii() and length.isdigit() and int(length) <= 256):
                    cookie = self.server.local_launch.redeem(self.headers, self._body())
                if not cookie:
                    return self._send(403, dict(error="本机连接已失效，请重新连接。"))
                return stage_e_mount._reply(self, 200, dict(session="issued"), cookie=cookie)
            if not (urlsplit(self.path).path.startswith("/api/stage-e/")
                    and stage_e_mount.handle_post(self)):
                self.send_error(404)

    if not (STATIC / "stage-e-genui.html").is_file():
        raise RuntimeError("build vite.stage-e-genui.config.ts first")
    with QuietServer(("127.0.0.1", port), Handler) as server:
        server.stage_e_static_built = True
        server.auth = ("Bearer " + token).encode()
        server.config = cfg
        server.stage_e_project_host = host
        stage_e_mount.workbench(server)
        if desktop:
            desktop.mark_started()
        if getattr(host, "personal_space", False) is True or (desktop and desktop.collecting):
            # A direct receipt handoff opens this project for intake only.
            # No foreground queue may advance it before the grant is checked.
            from contextlib import nullcontext
            activity = nullcontext()
        else:
            from .auto_flow import running
            activity = running(host, server.stage_e_hub.publish)
        from .dialogue import opened
        with opened(host), activity:
            if host.rehearsal or not (link or open_browser or desktop):
                print(f"http://127.0.0.1:{server.server_port}/stage-e-genui.html  owner JSON {key}", flush=True)
            else:
                print("本机服务已就绪。使用期间请保持此窗口打开，按 Ctrl+C 停止。", flush=True)
            with (desktop.active(server,host,open_browser,link) if desktop else
                  launch_browser(server, host, open_browser, link=link)) as serve:
                if serve is not False:
                    server.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止本机服务。")
    except ValueError:
        sys.exit("未能启动。请检查工作区、审查员和材料格式。成本比较需预算.json 和 2 至 32 份报价。")
