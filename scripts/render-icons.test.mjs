import assert from "node:assert/strict";
import { test } from "node:test";
import { inflateSync } from "node:zlib";
import { encodeBitmap, encodeIco, encodePng } from "./render-icons.mjs";

// Helpers

function pixels(size) {
  return Buffer.from(Array.from({ length: size * size * 4 }, (_, index) => index % 251));
}

function chunks(png) {
  const result = [];
  for (let offset = 8; offset < png.length; ) {
    const length = png.readUInt32BE(offset);
    result.push({ type: png.toString("latin1", offset + 4, offset + 8), data: png.subarray(offset + 8, offset + 8 + length) });
    offset += 12 + length;
  }
  return result;
}

// PNG

test("encodePng writes signature, header and the pixel rows", () => {
  const rgba = pixels(3);
  const png = encodePng(3, rgba);
  assert.deepEqual([...png.subarray(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

  const [header, data, end] = chunks(png);
  assert.deepEqual([header.type, data.type, end.type], ["IHDR", "IDAT", "IEND"]);
  assert.equal(header.data.readUInt32BE(0), 3);
  assert.equal(header.data.readUInt32BE(4), 3);
  assert.deepEqual([...header.data.subarray(8)], [8, 6, 0, 0, 0]);

  const rows = inflateSync(data.data);
  for (let y = 0; y < 3; y++) {
    assert.equal(rows[y * 13], 0);
    assert.deepEqual(rows.subarray(y * 13 + 1, (y + 1) * 13), rgba.subarray(y * 12, (y + 1) * 12));
  }
});

// ICO

test("encodeBitmap stores BGRA rows bottom-up with a mask", () => {
  const rgba = pixels(2);
  const bitmap = encodeBitmap(2, rgba);
  assert.equal(bitmap.length, 40 + 2 * 2 * 4 + 4 * 2);
  assert.equal(bitmap.readInt32LE(4), 2);
  assert.equal(bitmap.readInt32LE(8), 4);
  assert.equal(bitmap.readUInt16LE(14), 32);

  const bottomLeft = 2 * 2 * 4 - 8;
  assert.deepEqual([...bitmap.subarray(40, 44)], [rgba[bottomLeft + 2], rgba[bottomLeft + 1], rgba[bottomLeft], rgba[bottomLeft + 3]]);
});

test("encodeIco lists every image with its size and offset", () => {
  const small = { size: 16, data: Buffer.alloc(10, 1) };
  const large = { size: 256, data: Buffer.alloc(20, 2) };
  const ico = encodeIco([small, large]);
  assert.equal(ico.readUInt16LE(2), 1);
  assert.equal(ico.readUInt16LE(4), 2);

  assert.deepEqual([ico[6], ico[7]], [16, 16]);
  assert.deepEqual([ico[22], ico[23]], [0, 0]);
  assert.equal(ico.readUInt32LE(6 + 8), 10);
  assert.equal(ico.readUInt32LE(6 + 12), 38);
  assert.equal(ico.readUInt32LE(22 + 12), 48);
  assert.equal(ico.length, 68);
});
