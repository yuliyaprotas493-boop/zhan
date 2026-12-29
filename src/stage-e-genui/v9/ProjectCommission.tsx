import { checkedTextPlan } from "../personalIntake";
import {
  localTextProject, type Commission, type CommissionOffer, type CommissionProject, type CommissionSource,
  type EngineeringOffer, type NewProject,
} from "../projectShelf";

export type Choices = Awaited<ReturnType<Commission["list"]>>;

export function CommissionChoices({source, choices, select, canCreateText}: {
  source: CommissionSource; choices: Choices; canCreateText?: boolean; select: (row: CommissionProject) => void;
}) {
  const {items, blocked} = choices;
  return <>
    <article className="card">
      <h3 className="card-title">要交办的原话</h3>
      <p><bdi>{source.text}</bdi></p>
      {!!items.length && <p className="card-desc">点工程名称核对{source.target === "engineering" ? "授权范围" : "改动"}和剩余额度。确认前不会开单。</p>}
    </article>
    {blocked > 0 && <p role="alert">有些工程暂时无法核对，请先查看交办记录，避免重复交办。</p>}
    {items.map((row, index) => <button type="button" key={row.id} className="card project-choice"
      aria-label={row.title} aria-describedby={"choice-" + index} disabled={row.assigned || row.remaining === 0}
      onClick={() => select(row)}>
      <bdi className="card-title">{row.title}</bdi>
      <span className="card-desc" id={"choice-" + index}>{row.assigned ? "这条想法已交办，可返回原话核对原单。"
        : row.remaining === 0 ? "工单额度已用完。" : row.sources + " 份文件，剩余 " + row.remaining + " 张工单"}</span>
    </button>)}
    {source.target === "engineering" ? <article className="card">
      <h3 className="card-title">{items.length ? "也可以新建受托工程" : "还没有可选的受托工程"}</h3>
      <p>请准备允许修改的源码副本，以及工程作者和独审员各自的公开身份 public.json。只交办这句原话。</p>
    </article> : canCreateText ? <article className="card">
      <h3 className="card-title">{items.length ? "也可以另选文件" : "从文件开始"}</h3>
      <p>选择允许修改的文本副本，先核对每份文件要改几处。授权后才新建工程并交办。</p>
    </article> : !items.length && <article className="card">
      <h3 className="card-title">暂无可选的本机文字工程</h3>
      <p>返回原话，点「工程项目」里的「新建工程」，选择「本机文字修订」。添加允许修改的文件副本，核对并授权后再交办。</p>
    </article>}
  </>;
}

export async function commissionPreview(client: Commission, source: CommissionSource, row: CommissionProject) {
  const item = await client.preview(source, row);
  if (item.creating !== undefined || item.target !== undefined ||
      item.topicId !== source.topicId || item.revision !== source.revision || item.text !== source.text ||
      item.id !== row.id || item.title !== row.title || item.remaining !== row.remaining || item.remaining < 1 ||
      item.orders !== row.orders || item.files.length !== row.sources || !localTextProject(item)) throw new Error();
  return item;
}

export function firstTextOffer(source: CommissionSource, item: CommissionOffer, input: NewProject) {
  if (source.target !== undefined || item.target !== undefined || item.creating !== true || item.basedOn ||
      item.topicId !== source.topicId || item.revision !== source.revision || item.text !== source.text ||
      input.localText !== true || item.title !== input.title || item.orders !== input.orders ||
      item.remaining !== input.orders || item.remaining < 1 || !localTextProject(item) ||
      item.engineer.instance === item.reviewer.instance || item.engineer.public_key === item.reviewer.public_key ||
      item.files.length !== input.sources.length) throw new Error();
  // The client binds the file digests and both program keys to this exact offer.
  const paths = input.sources.map((file, index) => {
    const entry = file.webkitRelativePath;
    const path = entry ? entry.slice(entry.indexOf("/") + 1) : file.name;
    if (item.files[index].path !== path || item.files[index].size !== file.size) throw new Error();
    return path;
  });
  checkedTextPlan(item.textPlan, paths, Math.min(4, paths.length), source.text);
  return item;
}

export function engineeringOffer(source: CommissionSource, item: EngineeringOffer, project: CommissionProject | NewProject) {
  if (source.target !== "engineering" || item.target !== "engineering" || item.basedOn || "textPlan" in item ||
      item.topicId !== source.topicId || item.revision !== source.revision || item.text !== source.text ||
      item.title !== project.title || item.orders !== project.orders || item.remaining < 1 || localTextProject(item))
    throw new Error();
  if ("id" in project) {
    if (item.creating !== false || item.id !== project.id || item.remaining !== project.remaining ||
        item.files.length !== project.sources || project.assigned) throw new Error();
  } else if (item.creating !== true || project.localText || item.remaining !== project.orders ||
      item.files.length !== project.sources.length) throw new Error();
  return item;
}

export function CommissionPlan({item}: {item: CommissionOffer | EngineeringOffer}) {
  return <article className="card">
    <h3 className="card-title">只交办这句原话</h3>
    <p><bdi>{item.text}</bdi></p>
    <p className="card-desc">讨论记录、提醒和其他想法都留在个人空间。</p>
    {"textPlan" in item && <TextPlan item={item} />}
  </article>;
}

function TextPlan({item}: {item: CommissionOffer}) {
  const {before, after, matches} = item.textPlan;
  const counts = Object.entries(matches);
  return <>
    <h3 className="card-title">拟修改 {counts.length} 份副本，共 {counts.reduce((n,[,v]) => n + v, 0)} 处</h3>
    <p>把“<bdi>{before}</bdi>”改成“<bdi>{after}</bdi>”</p>
    <ul>{counts.map(([path, count]) => <li key={path}>
      <bdi dir="ltr">{path}</bdi><small>{count} 处</small>
    </li>)}</ul>
    {item.creating && item.files.length > counts.length &&
      <p className="card-desc">其余 {item.files.length - counts.length} 份没有匹配，保留原样。</p>}
  </>;
}
