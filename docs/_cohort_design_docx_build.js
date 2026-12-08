// Builds PracticeLab_Cohort_Programme_Design.docx from COHORT_PROGRAMME_DESIGN.md.
//
// The Markdown is the source; this only renders it. Edit the .md and rebuild —
// never the .docx, which the next build would silently overwrite.
//
// Dated when it is built, not when someone remembered to change the string.
const BUILT = new Date().toLocaleDateString('en-GB',
  { day: 'numeric', month: 'long', year: 'numeric' });

const fs = require('fs');
const path = require('path');
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType,
  Table, TableRow, TableCell, WidthType, ShadingType, BorderStyle,
  LevelFormat, Footer, PageNumber,
} = require('docx');

const SRC = path.join(__dirname, 'COHORT_PROGRAMME_DESIGN.md');
const OUT = path.join(__dirname, 'PracticeLab_Cohort_Programme_Design.docx');

const NAVY = '1F3864', ACCENT = '2E75B6', GREY = '595959';
const HDR_BG = 'DCE6F1', REC_BG = 'E2EFDA';
const W = 9360;

// ── inline: **bold**, *italic*, `code` ─────────────────────────────────────
function runs(text, base = {}) {
  const out = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g;
  let last = 0, m;
  const push = (t, o) => t && out.push(new TextRun({
    text: t, size: o.code ? 18 : (base.size ?? 21), bold: o.b || base.bold,
    italics: o.i || base.italics, font: o.code ? 'Consolas' : undefined,
    color: o.code ? '7B1FA2' : base.color,
  }));
  while ((m = re.exec(text))) {
    push(text.slice(last, m.index), {});
    const tok = m[0];
    if (tok.startsWith('**')) push(tok.slice(2, -2), { b: true });
    else if (tok.startsWith('`')) push(tok.slice(1, -1), { code: true });
    else push(tok.slice(1, -1), { i: true });
    last = m.index + tok.length;
  }
  push(text.slice(last), {});
  return out;
}

const para = (text, o = {}) => new Paragraph({
  spacing: { after: 130, line: 285 }, children: runs(text, o),
});

const heading = (text, level) => {
  const cfg = {
    1: [HeadingLevel.HEADING_1, 30, NAVY, 400, 170],
    2: [HeadingLevel.HEADING_2, 24, ACCENT, 280, 120],
  }[level];
  return new Paragraph({
    heading: cfg[0], keepNext: true, spacing: { before: cfg[3], after: cfg[4] },
    children: [new TextRun({ text, bold: true, size: cfg[1], color: cfg[2] })],
  });
};

function table(header, rows) {
  // Width by content: longest cell per column, bounded, scaled to the page.
  const n = header.length;
  // A column is never narrower than its longest single word, so "CR-019" and
  // "D1" do not break mid-token.
  const longest = i => Math.max(...[header, ...rows].map(r => (r[i] || '').length));
  const word = i => Math.max(...[header, ...rows].flatMap(r =>
    (r[i] || '').replace(/[*`]/g, '').split(/\s+/).map(w => w.length)));
  const len = Array.from({ length: n }, (_, i) =>
    Math.max(word(i) + 3, Math.min(60, longest(i))));
  // Proportional widths, then a floor in DXA per column (≈115 per character
  // of its longest word) taken from the widest column so the total still fits.
  const total = len.reduce((a, b) => a + b, 0);
  const widths = len.map(l => Math.round(W * l / total));
  for (let i = 0; i < n; i++) {
    const floor = header[i] === 'Your answer' ? 1900 : (word(i) + 2) * 115;
    if (widths[i] < floor) {
      const widest = widths.indexOf(Math.max(...widths));
      widths[widest] -= floor - widths[i];
      widths[i] = floor;
    }
  }
  const cell = (t, i, hdr) => new TableCell({
    width: { size: widths[i], type: WidthType.DXA },
    shading: hdr ? { type: ShadingType.CLEAR, fill: HDR_BG }
      : (t.includes('★') ? { type: ShadingType.CLEAR, fill: REC_BG } : undefined),
    margins: { top: 80, bottom: 80, left: 120, right: 120 },
    children: [new Paragraph({ children: runs(t, { size: 19, bold: hdr }) })],
  });
  const line = { style: BorderStyle.SINGLE, size: 2, color: 'BFBFBF' };
  return new Table({
    width: { size: W, type: WidthType.DXA }, columnWidths: widths,
    borders: { top: line, bottom: line, left: line, right: line,
      insideHorizontal: { ...line, color: 'D9D9D9' }, insideVertical: { ...line, color: 'D9D9D9' } },
    rows: [
      new TableRow({ tableHeader: true, children: header.map((h, i) => cell(h, i, true)) }),
      ...rows.map(r => new TableRow({ cantSplit: true, children: header.map((_, i) => cell(r[i] || '', i, false)) })),
    ],
  });
}

// ── markdown blocks ───────────────────────────────────────────────────────
const lines = fs.readFileSync(SRC, 'utf8').split('\n');
const body = [];
let title = 'Cohort & Programme — Design';
let listInstance = 0, inOrdered = false;
const splitRow = l => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());

for (let i = 0; i < lines.length; i++) {
  const l = lines[i];
  if (!l.trim() || l.trim() === '---') { inOrdered = false; continue; }
  if (l.startsWith('# ')) { title = l.slice(2).trim(); continue; }
  if (l.startsWith('## ')) { body.push(heading(l.slice(3).trim(), 1)); continue; }
  if (l.startsWith('### ')) { body.push(heading(l.slice(4).trim(), 2)); continue; }
  if (l.trim().startsWith('|')) {
    const header = splitRow(l);
    const rows = [];
    i += 2; // skip the |---| separator
    while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(splitRow(lines[i++]));
    i--;
    body.push(table(header, rows));
    body.push(new Paragraph({ spacing: { after: 120 }, children: [] }));
    continue;
  }
  const bullet = l.match(/^(\s*)- (.*)$/);
  if (bullet) {
    body.push(new Paragraph({
      numbering: { reference: 'b', level: bullet[1].length >= 2 ? 1 : 0 },
      spacing: { after: 80, line: 285 }, children: runs(bullet[2]),
    }));
    continue;
  }
  const num = l.match(/^\d+\. (.*)$/);
  if (num) {
    if (!inOrdered) { listInstance++; inOrdered = true; }
    body.push(new Paragraph({
      numbering: { reference: 's', level: 0, instance: listInstance },
      spacing: { after: 80, line: 285 }, children: runs(num[1]),
    }));
    continue;
  }
  inOrdered = false;
  // A lead-in sentence stays on the page of the table or list it introduces.
  const next = (lines[i + 1] ?? '').trim() || (lines[i + 2] ?? '').trim();
  const leadIn = next.startsWith('|') || next.startsWith('- ');
  body.push(new Paragraph({ keepNext: leadIn, spacing: { after: 130, line: 285 }, children: runs(l.trim()) }));
}

const doc = new Document({
  creator: 'PracticeLab', title,
  numbering: { config: [
    { reference: 'b', levels: [
      { level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT,
        style: { paragraph: { indent: { left: 380, hanging: 230 } } } },
      { level: 1, format: LevelFormat.BULLET, text: '◦', alignment: AlignmentType.LEFT,
        style: { paragraph: { indent: { left: 740, hanging: 230 } } } },
    ] },
    { reference: 's', levels: [
      { level: 0, format: LevelFormat.DECIMAL, text: '%1.', alignment: AlignmentType.LEFT,
        style: { paragraph: { indent: { left: 380, hanging: 250 } } } },
    ] },
  ] },
  styles: { default: { document: { run: { font: 'Calibri', size: 21 } } } },
  sections: [{
    properties: { page: { margin: { top: 1080, bottom: 1080, left: 1080, right: 1080 } } },
    footers: { default: new Footer({ children: [new Paragraph({
      alignment: AlignmentType.CENTER,
      children: [new TextRun({ text: `PracticeLab · Cohort & Programme design · ${BUILT} · Page `, size: 16, color: GREY }),
        new TextRun({ children: [PageNumber.CURRENT], size: 16, color: GREY })],
    })] }) },
    children: [
      new Paragraph({ spacing: { after: 80 },
        children: [new TextRun({ text: title, bold: true, size: 40, color: NAVY })] }),
      new Paragraph({ spacing: { after: 300 },
        children: [new TextRun({ text: `Built ${BUILT}`, size: 19, color: GREY, italics: true })] }),
      ...body,
    ],
  }],
});

Packer.toBuffer(doc).then(buf => {
  fs.writeFileSync(OUT, buf);
  console.log('written', path.basename(OUT), buf.length, 'bytes');
});
