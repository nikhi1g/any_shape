// ASM1, the mesh format of docs/design.md section 7. Little-endian; typed views over one buffer, no copies.

const MAGIC = 'ASM1';

/**
 * Parse ASM1 bytes (ArrayBuffer or Uint8Array).
 * Returns {header, positions, normals, index, triFace, segments, segEdge}.
 */
export function parseASM1(input) {
  let buf = input;
  if (ArrayBuffer.isView(buf)) {
    // A view at an odd offset cannot back Float32Array views: copy it once to a fresh buffer.
    buf = buf.byteOffset % 4 === 0 && buf.byteLength === buf.buffer.byteLength
      ? buf.buffer : buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  }
  if (!(buf instanceof ArrayBuffer)) throw new TypeError('ASM1: expected an ArrayBuffer');
  const u8 = new Uint8Array(buf);
  if (u8.length < 8 || String.fromCharCode(u8[0], u8[1], u8[2], u8[3]) !== MAGIC) {
    throw new Error('ASM1: not an ASM1 mesh');
  }
  const H = new DataView(buf).getUint32(4, true);
  if (H % 4 !== 0 || 8 + H > u8.length) throw new Error(`ASM1: bad header length ${H}`);
  const header = JSON.parse(new TextDecoder().decode(u8.subarray(8, 8 + H)));
  const nv = header.v | 0, nt = header.t | 0, ns = header.s | 0;
  const need = 8 + H + 4 * (nv * 6 + nt * 4 + ns * 7);
  if (u8.length < need) throw new Error(`ASM1: ${u8.length} bytes, the header needs ${need}`);
  let o = 8 + H;
  const take = (Type, n) => { const a = new Type(buf, o, n); o += n * 4; return a; };
  const out = {
    header,
    positions: take(Float32Array, nv * 3),
    normals: take(Float32Array, nv * 3),
    index: take(Uint32Array, nt * 3),
    triFace: take(Uint32Array, nt),
    segments: take(Float32Array, ns * 6),
    segEdge: take(Uint32Array, ns),
  };
  // a triangle naming a vertex past the end would draw garbage on the GPU: refuse the mesh instead
  for (let i = 0; i < out.index.length; i++) if (out.index[i] >= nv) throw new Error(`ASM1: triangle ${(i / 3) | 0} names vertex ${out.index[i]} of ${nv}`);
  return out;
}

/** Group element ids (tri_face or seg_edge) into CSR form: ids of group g are order[start[g]..start[g+1]]. */
export function groupBy(ids, n) {
  let max = n | 0;
  for (let i = 0; i < ids.length; i++) if (ids[i] >= max) max = ids[i] + 1;
  const start = new Uint32Array(max + 1);
  for (let i = 0; i < ids.length; i++) start[ids[i] + 1]++;
  for (let g = 0; g < max; g++) start[g + 1] += start[g];
  const fill = start.slice(0, max);
  const order = new Uint32Array(ids.length);
  for (let i = 0; i < ids.length; i++) order[fill[ids[i]]++] = i;
  return { start, order, count: max };
}
