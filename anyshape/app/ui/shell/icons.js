// 16 px line icons, drawn in currentColor.
const P = {
  select: 'M4 2.5v10l2.6-2.4 1.8 4 1.6-.7-1.8-4h3.5z',
  'sketch-rect': 'M2.5 4.5h11v7h-11z',
  'sketch-circle': 'M8 2.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11z',
  'sketch-poly': 'M8 2l6 4.4-2.3 7.1H4.3L2 6.4z',
  measure: 'M1.8 11.2l9.4-9.4 3 3-9.4 9.4zM4.5 8.5l1.4 1.4M6.5 6.5l1.4 1.4M8.5 4.5l1.4 1.4',
  note: 'M2.5 2.5h11v8h-6l-3 3v-3h-2z',
  mate: 'M2.5 6.5h6v6h-6zM8.5 6.5V3.5h5v6h-5M5.5 9.5h6',
  fit: 'M2 5.5V2h3.5M10.5 2H14v3.5M14 10.5V14h-3.5M5.5 14H2v-3.5',
  section: 'M2.5 2.5h11v11h-11zM2.5 13.5l11-11',
  explode: 'M2 2h4v4H2zM10 10h4v4h-4zM6 6l4 4',
  undo: 'M5.5 3L2.5 6l3 3M2.5 6h7a3.5 3.5 0 0 1 0 7H6',
  redo: 'M10.5 3l3 3-3 3M13.5 6h-7a3.5 3.5 0 0 0 0 7H10',
  eye: 'M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8s-2.4 4.5-6.5 4.5S1.5 8 1.5 8zM8 6a2 2 0 1 0 0 4a2 2 0 1 0 0-4z',
  'eye-off': 'M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8s-2.4 4.5-6.5 4.5S1.5 8 1.5 8zM2.5 13.5l11-11',
  caret: 'M6 4l4 4-4 4',
  reset: 'M3 8a5 5 0 1 0 1.5-3.5M3 2.5v3h3',
  trash: 'M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.7 9h5.6l.7-9',
  up: 'M8 3.5v9M4.5 7L8 3.5 11.5 7',
  down: 'M8 12.5v-9M4.5 9L8 12.5 11.5 9',
  hole: 'M8 2.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11zM8 6a2 2 0 1 0 0 4a2 2 0 1 0 0-4z',
  // parts by hand
  copy: 'M5.5 5.5h8v8h-8zM10.5 5.5v-3h-8v8h3',
  import: 'M8 2v7.5M5 6.8l3 3 3-3M2.5 10v3.5h11V10',
  paste: 'M3 3.5h10v10.5H3zM6 2h4v3H6zM5.5 8h5M5.5 11h5',
  duplicate: 'M5.5 5.5h8v8h-8zM10.5 5.5v-3h-8v8h3M9.5 7.5v4M7.5 9.5h4',
  group: 'M4 4h5v5H4zM7 7h5v5H7zM1.5 3.5v-2h2M12.5 1.5h2v2M14.5 12.5v2h-2M3.5 14.5h-2v-2',
  ungroup: 'M2 2h5v5H2zM9 9h5v5H9zM10 3h3v3M6 13H3v-3',
  align: 'M2.5 1.5v13M5 3.5h8v3H5zM5 9.5h5v3H5z',
  mirror: 'M8 1.5v13M6 4L1.5 12H6zM10 4l4.5 8H10z',
  drop: 'M5 2h6v5H5zM8 7v5M6 10.2l2 2 2-2M2 14.5h12',
  lock: 'M3.5 7.5h9v6.5h-9zM5.5 7.5V5a2.5 2.5 0 0 1 5 0v2.5',
  unlock: 'M3.5 7.5h9v6.5h-9zM5.5 7.5V4.5a2.5 2.5 0 0 1 4.8-1',
  solid: 'M2.5 5L8 2.5 13.5 5v6L8 13.5 2.5 11zM2.5 11L13.5 5M2.5 8L10 3.4M4.8 12L13.5 8M8 13.5l5.5-2.5',
  // the view's own buttons
  home: 'M2 8l6-5.5L14 8M4 6.5v7h8v-7M6.8 13.5v-4h2.4v4',
  nearer: 'M8 3v10M3 8h10',
  farther: 'M3 8h10',
  persp: 'M5 4h6l3 9H2zM8 4v9M3.6 8.5h8.8',
  flat: 'M3 3h10v10H3zM8 3v10M3 8h10',
  close: 'M4 4l8 8M12 4l-8 8',
  box: 'M2.5 5L8 2.5 13.5 5v6L8 13.5 2.5 11zM2.5 5L8 7.5 13.5 5M8 7.5v6',
  cylinder: 'M3 4c0-1.1 2.2-1.8 5-1.8s5 .7 5 1.8v8c0 1.1-2.2 1.8-5 1.8S3 13.1 3 12zM3 4c0 1.1 2.2 1.8 5 1.8S13 5.1 13 4',
  sphere: 'M8 2.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11zM2.5 8c0 1.4 2.5 2.4 5.5 2.4s5.5-1 5.5-2.4',
  cone: 'M8 2L3 12c0 1 2.2 1.7 5 1.7s5-.7 5-1.7zM3 12c0-1 2.2-1.7 5-1.7s5 .7 5 1.7',
  wedge: 'M2.5 12.5h11L2.5 4.5zM2.5 12.5l2-1.5h9M2.5 4.5l2-1v7.5',
  prism: 'M4.5 3h7L14 8l-2.5 5h-7L2 8z',
  torus: 'M8 4C4.4 4 1.5 5.8 1.5 8s2.9 4 6.5 4 6.5-1.8 6.5-4S11.6 4 8 4zM5.5 8c0-.7 1.1-1.2 2.5-1.2s2.5.5 2.5 1.2-1.1 1.2-2.5 1.2S5.5 8.7 5.5 8z',
  text: 'M3 3.5h10M8 3.5v9.5M6 13h4',
};

export function icon(name, size = 16) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 16 16');
  svg.setAttribute('width', size);
  svg.setAttribute('height', size);
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('class', 'icon');
  const p = document.createElementNS(ns, 'path');
  p.setAttribute('d', P[name] || '');
  svg.append(p);
  return svg;
}
