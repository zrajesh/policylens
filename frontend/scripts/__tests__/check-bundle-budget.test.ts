import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { randomBytes } from 'node:crypto'
import { describe, expect, it } from 'vitest'
import { checkBudget, checkLazyChunk } from '../check-bundle-budget.mjs'

function fakeDist(files: Record<string, string | Buffer>, manifest: object): string {
  const dir = mkdtempSync(join(tmpdir(), 'budget-'))
  mkdirSync(join(dir, '.vite'), { recursive: true })
  mkdirSync(join(dir, 'assets'), { recursive: true })
  for (const [name, body] of Object.entries(files)) writeFileSync(join(dir, name), body)
  writeFileSync(join(dir, '.vite', 'manifest.json'), JSON.stringify(manifest))
  return dir
}

describe('checkBudget', () => {
  it('passes when the initial route JS is under the limit', () => {
    const dist = fakeDist(
      { 'assets/index.js': 'console.log("hi")'.repeat(100), 'assets/vendor.js': 'x'.repeat(1000) },
      {
        'index.html': { file: 'assets/index.js', isEntry: true, imports: ['_vendor'] },
        _vendor: { file: 'assets/vendor.js' },
      },
    )
    const result = checkBudget(dist, 170 * 1024)
    expect(result.ok).toBe(true)
    expect(result.files).toEqual(['assets/index.js', 'assets/vendor.js'])
    expect(result.gzipBytes).toBeGreaterThan(0)
  })

  it('fails when the initial route JS is over the limit', () => {
    const dist = fakeDist(
      { 'assets/index.js': randomBytes(4096).toString('base64') },
      { 'index.html': { file: 'assets/index.js', isEntry: true } },
    )
    expect(checkBudget(dist, 1024).ok).toBe(false)
  })

  it('does not count lazily loaded chunks', () => {
    const dist = fakeDist(
      { 'assets/index.js': 'a', 'assets/lazy.js': randomBytes(8192).toString('base64') },
      {
        'index.html': { file: 'assets/index.js', isEntry: true, dynamicImports: ['src/lazy.ts'] },
        'src/lazy.ts': { file: 'assets/lazy.js', isDynamicEntry: true },
      },
    )
    const result = checkBudget(dist, 1024)
    expect(result.ok).toBe(true)
    expect(result.files).toEqual(['assets/index.js'])
  })
})

describe('checkLazyChunk', () => {
  const manifest = {
    'index.html': { file: 'assets/index.js', isEntry: true, imports: ['_shared'] },
    _shared: { file: 'assets/shared.js' },
    'src/features/viewer/DocumentViewer.tsx': { file: 'assets/DocumentViewer.js', isDynamicEntry: true, imports: ['_shared', '_pdf'] },
    _pdf: { file: 'assets/pdf.js' },
  }

  it('counts the viewer chunk and what only it imports, not what the initial route already loads', () => {
    const dist = fakeDist(
      { 'assets/index.js': 'a', 'assets/shared.js': randomBytes(4000), 'assets/DocumentViewer.js': 'v'.repeat(500), 'assets/pdf.js': 'p'.repeat(500) },
      manifest,
    )
    const result = checkLazyChunk(dist)
    expect(result.found).toBe(true)
    expect(result.files).toEqual(['assets/DocumentViewer.js', 'assets/pdf.js'])
    expect(result.ok).toBe(true)
  })

  it('fails when the viewer chunk is over budget or missing', () => {
    const dist = fakeDist(
      { 'assets/index.js': 'a', 'assets/shared.js': 's', 'assets/DocumentViewer.js': randomBytes(4000), 'assets/pdf.js': 'p' },
      manifest,
    )
    expect(checkLazyChunk(dist, 'src/features/viewer/DocumentViewer.tsx', 1000).ok).toBe(false)
    const missing = checkLazyChunk(dist, 'src/nope.tsx')
    expect(missing).toMatchObject({ ok: false, found: false })
  })
})
