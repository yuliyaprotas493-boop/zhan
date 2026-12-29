import { checkImageSize, imageType, maskBetween, paint, pngPixels } from "./roomImageOps.ts";

function check(ok: boolean, why: string) {
  if (!ok) throw new Error(why);
}
async function rejects(action: () => unknown, why: string) {
  try { await action(); } catch { return; }
  throw new Error(why);
}

const size = {width:9, height:6};
const a = maskBetween({x:6.4,y:5.9}, {x:2.5,y:1.99}, size)!;
const b = maskBetween({x:8,y:0}, {x:15,y:1}, size)!;
check(a.x === 2 && a.y === 1 && a.width === 5 && a.height === 5, "反向框选，边缘向外取整");
check(b.width === 1 && b.height === 1, "限制到图片范围");
check(!maskBetween({x:3.7, y:4}, {x:3.7, y:4}, size), "点按不能算作涂黑");
check(!maskBetween({x:3, y:8}, {x:7, y:9}, size), "越界不生成遮盖");

const pixels = new Array<string>(size.width * size.height);
const mock = {
  fillStyle: "",
  drawImage() { pixels.fill("source"); },
  fillRect(x: number, y: number, w: number, h: number) {
    for (let i = y; i < y + h; i++) for (let j = x; j < x + w; j++) pixels[i * size.width + j] = this.fillStyle;
  },
};
const draw = (includeLast: boolean) => paint(mock as unknown as CanvasRenderingContext2D,
  size as ImageBitmap, includeLast ? [a,b] : [a]);
draw(true);
check(pixels.filter(x => x === "#000000").length === 26 && pixels[8] === "#000000", "不透明遮盖");
draw(false);
check(pixels.filter(x => x === "#000000").length === 25 && pixels[8] === "source", "撤销只影响最后一块");

checkImageSize({width:4032,height:3024});
await rejects(() => checkImageSize({width:8193,height:1}), "边长上限");
await rejects(() => checkImageSize({width:4000,height:4000}), "像素上限");
const jpeg = Uint8Array.of(255,216,255,225,0,4,1,2,255,194,0,8,8,0,3,0,4,0);
check(imageType(jpeg.buffer) === "image/jpeg", "渐进式 JPEG 头");
await rejects(() => imageType(jpeg.slice(0,-1).buffer), "截断 JPEG 头");
await rejects(() => imageType(new ArrayBuffer(0)), "空文件");

// Synthetic headers test chunk selection only. Browser encoding and PNG checksums are separate.
const signature = Uint8Array.of(137,80,78,71,13,10,26,10);
function chunk(tag: string, content: Uint8Array<ArrayBuffer> = new Uint8Array()) {
  return new Blob([Uint8Array.of(0,0,0,content.length), tag, content, new Uint8Array(4)]);
}
const header = chunk("IHDR", Uint8Array.of(0,0,0,9,0,0,0,6,8,2,0,0,0));
const data = chunk("IDAT", Uint8Array.of(1,2,3,4));
const end = chunk("IEND");
const encoded = new Blob([signature,header,chunk("tEXt"),chunk("eXIf"),data,chunk("pHYs"),end]);
check(imageType(await encoded.arrayBuffer()) === "image/png", "PNG 头");
const stripped = await pngPixels(encoded);
const wanted = new Blob([signature,header,data,end]);
check(stripped.type === "image/png" && stripped.size === wanted.size &&
  await stripped.text() === await wanted.text(), "仅保留必要像素块");
await rejects(async () => imageType(await new Blob([signature,header,chunk("acTL"),data,end]).arrayBuffer()), "动画 PNG");
await rejects(() => pngPixels(new Blob([signature,header,data])), "缺结束块禁止下载");
console.log("通过：框选边界、反向拖动、遮盖与撤销、尺寸、格式头和附加信息剔除。");
