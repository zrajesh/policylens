// A one-page PDF with the given text, built by hand so e2e tests can upload a real file. Synthetic data only.
export function syntheticPdf(text: string): Buffer {
  return pdfWith(`BT /F1 12 Tf 72 720 Td (${text}) Tj ET`)
}

// PDF string literal escaping.
const escape = (line: string) => line.replace(/\\/g, '\\\\').replace(/\(/g, '\\(').replace(/\)/g, '\\)')

// One page with one line of text per entry, top to bottom.
export function syntheticPdfLines(lines: string[]): Buffer {
  return pdfWith(`BT /F1 9 Tf 14 TL 40 760 Td ${lines.map((line) => `(${escape(line)}) Tj T* `).join('')}ET`)
}

function pdfWith(content: string): Buffer {
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
  ]
  let out = '%PDF-1.4\n'
  const offsets: number[] = []
  objects.forEach((body, index) => {
    offsets.push(out.length)
    out += `${index + 1} 0 obj\n${body}\nendobj\n`
  })
  const xref = out.length
  const entries = offsets.map((offset) => `${String(offset).padStart(10, '0')} 00000 n \n`).join('')
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${entries}`
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`
  return Buffer.from(out, 'latin1')
}
