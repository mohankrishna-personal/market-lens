/**
 * A tiny PDF writer with no dependencies: one JPEG picture on one page that is exactly the picture's size.
 * Used to hand a share card to the share sheet as a PDF. Pure functions: bytes in, bytes out.
 */

export interface JpegInfo {
  width: number;
  height: number;
  /** 1 = greyscale, 3 = colour (what a canvas produces), 4 = CMYK. */
  components: number;
}

/** Read the pixel size from a JPEG's frame header (SOF marker). Throws when the bytes are not a JPEG. */
export function jpegInfo(bytes: Uint8Array): JpegInfo {
  if (bytes.length < 4 || bytes[0] !== 0xff || bytes[1] !== 0xd8) throw new Error("The picture is not a JPEG image.");
  let i = 2;
  while (i + 3 < bytes.length) {
    if (bytes[i] !== 0xff) {
      i++;
      continue;
    }
    const marker = bytes[i + 1];
    if (marker === 0xff) {
      i++;
      continue;
    }
    // markers without a length: restart markers, start and end of image, TEM
    if ((marker >= 0xd0 && marker <= 0xd9) || marker === 0x01) {
      i += 2;
      continue;
    }
    const length = (bytes[i + 2] << 8) | bytes[i + 3];
    const isFrame = marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc;
    if (isFrame) {
      if (i + 9 >= bytes.length) break;
      return { height: (bytes[i + 5] << 8) | bytes[i + 6], width: (bytes[i + 7] << 8) | bytes[i + 8], components: bytes[i + 9] };
    }
    if (length < 2) break;
    i += 2 + length;
  }
  throw new Error("The JPEG image has no size information.");
}

/** A PDF text string as UTF-16BE hex, so any title (₹, accents) is safe. */
function hexString(text: string): string {
  let out = "FEFF";
  for (let i = 0; i < text.length; i++) out += text.charCodeAt(i).toString(16).padStart(4, "0").toUpperCase();
  return `<${out}>`;
}

function pdfDate(d: Date): string {
  const p = (n: number, w = 2) => String(n).padStart(w, "0");
  return `D:${p(d.getUTCFullYear(), 4)}${p(d.getUTCMonth() + 1)}${p(d.getUTCDate())}${p(d.getUTCHours())}${p(d.getUTCMinutes())}${p(d.getUTCSeconds())}Z`;
}

const num = (v: number) => String(Number(v.toFixed(2)));

function ascii(text: string): Uint8Array {
  const out = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) out[i] = text.charCodeAt(i) & 0xff;
  return out;
}

export interface PdfOptions {
  /** Page size in PDF points (1/72 inch). The picture fills the page. */
  widthPt: number;
  heightPt: number;
  title?: string;
  created?: Date;
}

/** One page, one picture. The result is a complete PDF file. */
export function pdfFromJpeg(jpeg: Uint8Array, opts: PdfOptions): Uint8Array {
  const info = jpegInfo(jpeg);
  if (!(opts.widthPt > 0) || !(opts.heightPt > 0)) throw new Error("The PDF page needs a size.");
  const space = info.components === 1 ? "/DeviceGray" : info.components === 4 ? "/DeviceCMYK" : "/DeviceRGB";
  const content = `q\n${num(opts.widthPt)} 0 0 ${num(opts.heightPt)} 0 0 cm\n/Im0 Do\nQ\n`;
  const meta = [
    opts.title ? `/Title ${hexString(opts.title)}` : "",
    "/Producer (Market Lens)", "/Creator (Market Lens)", `/CreationDate (${pdfDate(opts.created ?? new Date())})`,
  ].filter(Boolean).join(" ");

  const chunks: Uint8Array[] = [];
  const offsets: number[] = [];
  let length = 0;
  const push = (part: Uint8Array | string) => {
    const bytes = typeof part === "string" ? ascii(part) : part;
    chunks.push(bytes);
    length += bytes.length;
  };
  const object = (id: number, body: (Uint8Array | string)[]) => {
    offsets[id] = length;
    push(`${id} 0 obj\n`);
    body.forEach(push);
    push("\nendobj\n");
  };

  push("%PDF-1.4\n");
  push(new Uint8Array([0x25, 0xe2, 0xe3, 0xcf, 0xd3, 0x0a]));      // a comment of high bytes: "this file is binary"
  object(1, ["<< /Type /Catalog /Pages 2 0 R >>"]);
  object(2, ["<< /Type /Pages /Kids [3 0 R] /Count 1 >>"]);
  object(3, [`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${num(opts.widthPt)} ${num(opts.heightPt)}] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>`]);
  object(4, [
    `<< /Type /XObject /Subtype /Image /Width ${info.width} /Height ${info.height} /ColorSpace ${space} /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpeg.length} >>\nstream\n`,
    jpeg, "\nendstream",
  ]);
  object(5, [`<< /Length ${content.length} >>\nstream\n${content}endstream`]);
  object(6, [`<< ${meta} >>`]);

  const xref = length;
  push(`xref\n0 7\n0000000000 65535 f \n`);
  for (let id = 1; id <= 6; id++) push(`${String(offsets[id]).padStart(10, "0")} 00000 n \n`);
  push(`trailer\n<< /Size 7 /Root 1 0 R /Info 6 0 R >>\nstartxref\n${xref}\n%%EOF\n`);

  const out = new Uint8Array(length);
  let at = 0;
  for (const chunk of chunks) {
    out.set(chunk, at);
    at += chunk.length;
  }
  return out;
}

/** "data:image/jpeg;base64,…" -> bytes. */
export function dataUrlBytes(dataUrl: string): Uint8Array {
  const comma = dataUrl.indexOf(",");
  if (!dataUrl.startsWith("data:") || comma < 0) throw new Error("The picture could not be read.");
  const bin = atob(dataUrl.slice(comma + 1));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
