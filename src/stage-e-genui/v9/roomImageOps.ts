export type Size = { width: number; height: number };
export type Point = { x: number; y: number };
export type Mask = Point & Size;
export const imageHint = "支持静态 PNG 和 JPEG，最多 12 MB、1300 万像素，单边不超过 8192 像素。";

export function checkImageSize({ width, height }: Size) {
  if (!width || !height || width > 8192 || height > 8192 || width * height > 13_000_000)
    throw new Error("图片尺寸超出范围，请先缩小。" + imageHint);
}

function png(v: DataView) {
  return v.byteLength >= 33 && v.getUint32(0) === 0x89504e47 && v.getUint32(4) === 0x0d0a1a0a &&
    v.getUint32(8) === 13 && v.getUint32(12) === 0x49484452;
}

// Check the encoded dimensions before allocating a decoded bitmap.
export function imageType(bytes: ArrayBuffer) {
  const v = new DataView(bytes);
  if (png(v)) {
    checkImageSize({width: v.getUint32(16), height: v.getUint32(20)});
    for (let at = 33; at + 12 <= v.byteLength; at += v.getUint32(at) + 12) {
      const type = v.getUint32(at + 4);
      if (type === 0x6163544c) throw new Error("请选择静态图片。"); // acTL
      if (type === 0x49444154) return "image/png"; // IDAT
    }
  } else if (v.byteLength >= 4 && v.getUint16(0) === 0xffd8) {
    let at = 2;
    while (at + 4 <= v.byteLength && v.getUint8(at) === 0xff) {
      while (at < v.byteLength && v.getUint8(at) === 0xff) at++;
      if (at + 3 > v.byteLength) break;
      const marker = v.getUint8(at++);
      const length = v.getUint16(at);
      if (length < 2 || at + length > v.byteLength || marker === 0xda || marker === 0xd9) break;
      if ([0xc0, 0xc1, 0xc2].includes(marker) && length >= 8) {
        checkImageSize({width: v.getUint16(at + 5), height: v.getUint16(at + 3)});
        return "image/jpeg";
      }
      at += length;
    }
  }
  throw new Error("图片格式无法识别。" + imageHint);
}

// Round outwards so a partially covered pixel cannot preserve the underlying text.
export function maskBetween(a: Point, b: Point, bounds: Size): Mask | undefined {
  const x = Math.max(0, Math.floor(Math.min(a.x, b.x)));
  const y = Math.max(0, Math.floor(Math.min(a.y, b.y)));
  const width = Math.min(bounds.width, Math.ceil(Math.max(a.x, b.x))) - x;
  const height = Math.min(bounds.height, Math.ceil(Math.max(a.y, b.y))) - y;
  if (width > 0 && height > 0 && a.x !== b.x && a.y !== b.y) return {x, y, width, height};
}

export function paint(ctx: CanvasRenderingContext2D, source: ImageBitmap, masks: Mask[]) {
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, source.width, source.height);
  ctx.drawImage(source, 0, 0);
  ctx.fillStyle = "#000000";
  for (const m of masks) ctx.fillRect(m.x, m.y, m.width, m.height);
}

// The input must be the browser's freshly encoded, opaque canvas, never the original file.
// Keep only critical chunks (including their original checksums), dropping ancillary metadata.
export async function pngPixels(encoded: Blob) {
  const v = new DataView(await encoded.arrayBuffer());
  const chunks = [encoded.slice(0, 8)];
  if (png(v)) {
    let data = false;
    for (let at = 8; at + 12 <= v.byteLength;) {
      const end = at + 12 + v.getUint32(at);
      if (end > v.byteLength) break;
      const type = v.getUint32(at + 4);
      if (type === 0x49444154) data = true; // IDAT
      if (!(v.getUint8(at + 4) & 32)) chunks.push(encoded.slice(at, end));
      if (type === 0x49454e44 && data) return new Blob(chunks, {type:"image/png"}); // IEND
      at = end;
    }
  }
  throw new Error("未能生成完整图片。");
}
