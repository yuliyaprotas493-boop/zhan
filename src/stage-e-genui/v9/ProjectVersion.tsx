import { useRef, useState } from "react";
import { matchesDevelopment, type DevelopmentScope } from "../development";
import type { ProjectShelf, VersionRef } from "../projectShelf";
import type { WorkbenchView } from "../workbenchFacts";

export function VersionSourceLine({ client }: { client?: ProjectShelf }) {
  if (client?.mode !== "project" || !client.basedOn) return null;
  return <p className="card-desc" style={{overflowWrap:"anywhere"}}>
    续修自「<bdi>{client.basedOn.title}</bdi>」的签收版。原单　<bdi dir="ltr">{client.basedOn.goal}</bdi>
  </p>;
}

export function acceptedVersion(client?: ProjectShelf, scope?: DevelopmentScope,
  view?: WorkbenchView | null): VersionRef | undefined {
  const state = view?.projectDelivery;
  const trial = view?.deliverable?.change?.trial;
  const capsule = view?.capsuleIntegrity;
  if (client?.mode !== "project" || !client.localText || !client.version ||
      !scope?.commissioned || !scope.localText || !view || view.paused ||
      !state?.verified || state.accepted !== true || state.pending || state.ownerReturn ||
      !matchesDevelopment(scope, view) || !/^g-[a-f0-9]{10}$/.test(view.id) ||
      !trial || !/^[a-f0-9]{64}$/.test(trial) || !capsule || !/^[a-f0-9]{64}$/.test(capsule)) return;
  return {goal:view.id, trial, capsuleSha256:capsule};
}

export function sameVersion(ref: VersionRef, current?: VersionRef) {
  return current?.goal === ref.goal && current.trial === ref.trial && current.capsuleSha256 === ref.capsuleSha256;
}

function suggestedName(original: string) {
  const append = (suffix: string) => [...original].slice(0, 40 - suffix.length).join("").trimEnd() + suffix;
  const first = append(" · 续修");
  return first === original ? append(" · 续修 2") : first;
}

export function VersionName({source, name, error, cancel, preview}: {
  source: string; name?: string; error?: string; cancel: () => void; preview: (name: string) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState(error);
  return <form className="project-form" autoComplete="off" noValidate onSubmit={event => {
    event.preventDefault();
    const title = input.current?.value.trim();
    if (!title || [...title].length > 40) {
      setNotice("请填写 1 至 40 个字的续修工程名称。");
      input.current?.focus();
      return;
    }
    preview(title);
  }}>
    <article className="card">
      <h3 className="card-title">从「<bdi>{source}</bdi>」的签收版开始</h3>
      <p>用本次签收的完整副本新开一个本机文字修订工程。原工程和剩余额度保留。</p>
      <label>续修工程名称
        <input ref={input} required type="text" defaultValue={name ?? suggestedName(source)}
          onChange={() => setNotice(undefined)} />
      </label>
      <p className="card-desc">新工程单独授权 1 张工单。开设不会交办，打开后再写新的修订要求。</p>
    </article>
    {notice && <p role="alert">{notice}</p>}
    {notice && error && <p className="card-desc">已开过的续修版，可在个人空间的「工程项目」里查看。</p>}
    <div className="wish-actions">
      <button type="button" className="btn-ghost" onClick={cancel}>取消</button>
      <button type="submit" className="btn-primary">核对续修范围</button>
    </div>
  </form>;
}
