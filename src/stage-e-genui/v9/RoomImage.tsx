import { useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import {
  checkImageSize, imageHint, imageType, maskBetween, paint, pngPixels,
  type Mask, type Point, type Size,
} from "./roomImageOps";
import "./styles/roomImage.css";

type Picture = { source: ImageBitmap; ctx: CanvasRenderingContext2D };
type Stroke = { id: number; start: Point; scroll?: Point };
type Pen = PointerEvent<HTMLDivElement>;

function release(picture: Picture | null) {
  if (!picture) return;
  picture.source.close();
  picture.ctx.canvas.width = 0;
  picture.ctx.canvas.height = 0;
}

async function decode(file: File) {
  if (!file.size || file.size > 12 * 1024 * 1024) throw new Error("文件为空或过大。" + imageHint);
  const type = imageType(await file.arrayBuffer());
  if (typeof createImageBitmap !== "function") throw new Error("当前浏览器不支持本机图片处理，请换用新版浏览器。");
  const source = await createImageBitmap(file.slice(0, file.size, type), {imageOrientation:"from-image"});
  try {
    checkImageSize(source);
    const canvas = document.createElement("canvas");
    canvas.width = source.width;
    canvas.height = source.height;
    canvas.setAttribute("aria-label", "涂黑画布");
    const ctx = canvas.getContext("2d", {alpha:false});
    if (!ctx) throw new Error("图片无法显示，请缩小后重选。");
    paint(ctx, source, []);
    return { source, ctx };
  } catch (error) {
    source.close();
    throw error;
  }
}

export function RoomImage({ back }: { back: () => void }) {
  const frame = useRef<HTMLDivElement>(null);
  const raster = useRef<HTMLDivElement>(null);
  const picture = useRef<Picture | null>(null);
  const drag = useRef<Stroke | null>(null);
  const live = useRef(false);
  const cleanup = useRef<() => void>(() => {});
  const center = useRef({x: .5, y: .5});
  const [size, setSize] = useState<Size>();
  const [bounds, setBounds] = useState({width:1, height:1});
  const [masks, setMasks] = useState<Mask[]>([]);
  const [draft, setDraft] = useState<Mask>();
  const [zoom, setZoom] = useState(1);
  const [moving, pan] = useState(false);
  const [busy, wait] = useState("");
  const [drawing, draw] = useState(false);
  const [notice, tell] = useState("");
  const disabled = !!busy || drawing;

  useLayoutEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      cleanup.current();
      release(picture.current);
      picture.current = null;
    };
  }, []);

  useLayoutEffect(() => {
    const box = frame.current;
    if (!box || !size || !picture.current) return;
    raster.current?.replaceChildren(picture.current.ctx.canvas);
    const resize = () => setBounds({width:box.clientWidth, height:box.clientHeight});
    const observer = new ResizeObserver(resize);
    resize();
    observer.observe(box);
    return () => observer.disconnect();
  }, [size]);

  const scale = size ? Math.min(bounds.width / size.width, bounds.height / size.height) * zoom : 1;
  useLayoutEffect(() => {
    const box = frame.current;
    if (!box || !size) return;
    box.scrollLeft = center.current.x * size.width * scale - box.clientWidth / 2;
    box.scrollTop = center.current.y * size.height * scale - box.clientHeight / 2;
  }, [scale, size]);

  async function load(file: File) {
    wait("正在本机打开图片…");
    tell("");
    try {
      const next = await decode(file);
      if (!live.current) { release(next); return; }
      release(picture.current);
      picture.current = next;
      setSize({width:next.source.width, height:next.source.height});
      center.current = {x:.5, y:.5};
      setMasks([]);
      setZoom(1);
      pan(false);
    } catch (error) {
      const reason = error instanceof Error && /[一-龥]/.test(error.message) ? error.message : "图片无法读取，请检查格式后重选。";
      if (live.current) tell(reason + (picture.current ? "仍保留上张图片和遮盖。" : ""));
    } finally { if (live.current) wait(""); }
  }

  function changeZoom(value: number) {
    const box = frame.current!;
    center.current = {
      x: (box.scrollLeft + box.clientWidth / 2) / box.scrollWidth,
      y: (box.scrollTop + box.clientHeight / 2) / box.scrollHeight,
    };
    setZoom(value);
    if (value === 1) pan(false);
  }

  function update(next: Mask[]) {
    const current = picture.current;
    if (!current) return;
    try {
      paint(current.ctx, current.source, next);
      if (current.ctx.isContextLost?.()) throw new Error();
      setMasks(next);
      tell("");
    } catch { tell("未能更新图片，请重选或缩小图片后重试。"); }
  }

  function point(event: Pen) {
    const rect = event.currentTarget.getBoundingClientRect();
    return {x:(event.clientX - rect.left) * size!.width / rect.width,
      y:(event.clientY - rect.top) * size!.height / rect.height};
  }

  function start(event: Pen) {
    if (disabled || drag.current || !event.isPrimary || event.button !== 0) return;
    if (!moving && masks.length >= 200) { tell("最多涂黑 200 处。请先撤销或下载。"); return; }
    const box = frame.current!;
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = moving ? { id:event.pointerId, start:{x:event.clientX,y:event.clientY},
      scroll:{x:box.scrollLeft, y:box.scrollTop} } : { id:event.pointerId, start:point(event) };
    draw(true);
    tell("");
  }

  function move(event: Pen) {
    const action = drag.current;
    if (!action || action.id !== event.pointerId) return;
    if (action.scroll) {
      frame.current!.scrollLeft = action.scroll.x + action.start.x - event.clientX;
      frame.current!.scrollTop = action.scroll.y + action.start.y - event.clientY;
    } else setDraft(maskBetween(action.start, point(event), size!));
  }

  function finish(event: Pen, cancel: boolean) {
    const action = drag.current;
    if (!action || action.id !== event.pointerId) return;
    drag.current = null;
    draw(false);
    setDraft(undefined);
    if (action.scroll) return;
    if (cancel) { tell("拖动中断，这一处没有涂黑。"); return; }
    const mask = maskBetween(action.start, point(event), size!);
    if (mask) update([...masks, mask]);
    else tell("请斜向拖动，框住要涂黑的区域。");
  }

  async function save() {
    const current = picture.current;
    if (!current || disabled || !masks.length) return;
    wait("正在生成涂黑副本…");
    tell("");
    try {
      const { ctx, source } = current;
      paint(ctx, source, masks);
      if (ctx.isContextLost?.()) throw new Error();
      const rasterized = await new Promise<Blob>((resolve, reject) =>
        ctx.canvas.toBlob(blob => blob ? resolve(blob) : reject(), "image/png"));
      if (!live.current) return;
      const file = await pngPixels(rasterized);
      if (!live.current) return;
      cleanup.current();
      const url = URL.createObjectURL(file);
      const timer = window.setTimeout(() => URL.revokeObjectURL(url), 30000);
      cleanup.current = () => { window.clearTimeout(timer); URL.revokeObjectURL(url); };
      const link = document.createElement("a");
      link.href = url;
      link.download = "绽-涂黑副本.png";
      link.click();
      tell("已请求下载涂黑副本，请在本机下载记录中核对。");
    } catch {
      if (live.current) tell("未能导出图片。请检查下载设置，或缩小原图后重试。");
    } finally { if (live.current) wait(""); }
  }

  const picker = <label className="ri-picker org-upload">{size ? "换图" : "选择图片"}
    <input type="file" disabled={disabled} accept="image/png,image/jpeg" aria-label={size ? "更换图片" : "选择图片"}
      onChange={e => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (file) void load(file);
      }}/>
  </label>;

  return <section className="room-image" aria-label="截图涂黑">
    {!size ? <div className="ri-start">
      <h2 onDoubleClick={back}>截图涂黑</h2>
      <p>在截图或照片上框住敏感信息。<br/>只在本机处理，不上传、不发送。</p>
      {picker}
      <p>{imageHint}</p>
    </div> : <>
      <h2 onDoubleClick={back}>截图涂黑</h2>
      <div className="ri-tools">
        <button type="button" aria-label="缩小" disabled={disabled || zoom <= 1} onClick={() => changeZoom(zoom / 2)}>−</button>
        <button type="button" aria-label="适应窗口" disabled={disabled || zoom === 1} onClick={() => changeZoom(1)}>{zoom}×</button>
        <button type="button" aria-label="放大" disabled={disabled || zoom >= 16} onClick={() => changeZoom(zoom * 2)}>＋</button>
        <button type="button" disabled={disabled || zoom === 1} aria-pressed={moving} onClick={() => pan(!moving)}>
          {moving ? "继续涂黑" : "移动图片"}
        </button>
        {picker}
      </div>
      <div className="ri-frame" ref={frame} onTouchStart={e => e.stopPropagation()} onTouchEnd={e => e.stopPropagation()}>
        <div className={"ri-paper" + (moving ? " ri-pan" : "")}
          style={{width:size.width * scale, height:size.height * scale}}
          onPointerDown={start} onPointerMove={move} onPointerUp={e => finish(e, false)}
          onPointerCancel={e => finish(e, true)} onLostPointerCapture={e => finish(e, true)}
          onContextMenu={e => e.preventDefault()}>
          <div ref={raster} className="ri-raster"/>
          {draft && <span style={{left:draft.x * scale, top:draft.y * scale, width:draft.width * scale, height:draft.height * scale}}/>}
        </div>
      </div>
      <p>{moving ? "拖动图片定位，再点「继续涂黑」。" : "斜向拖动框住敏感处，下载前请逐一检查。"}
        <br/>只下载去除附加信息的 PNG，原图不变，未上传、未发送。</p>
    </>}
    {(notice || busy) && <p role="status">{busy || notice}</p>}
    <div className="ri-tools ri-bottom">
      <button type="button" onClick={back}>返回</button>
      {size && <>
        <button type="button" aria-label="撤销涂黑" disabled={disabled || !masks.length}
          onClick={() => update(masks.slice(0,-1))}>撤销{masks.length > 0 ? `（${masks.length}）` : ""}</button>
        <button type="button" className="ri-download" disabled={disabled || !masks.length}
          onClick={() => void save()}>下载 PNG</button>
      </>}
    </div>
  </section>;
}
