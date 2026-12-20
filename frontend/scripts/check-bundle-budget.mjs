#!/usr/bin/env node
// Fails the build when the JS needed for the initial app route is over budget (gzip).
// Counts the entry chunk and everything it imports statically; lazy chunks are excluded.
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'

export const APP_ROUTE_BUDGET_BYTES = 170 * 1024

/**
 * @param {string} distDir
 * @param {number} limitBytes
 * @returns {{ ok: boolean, gzipBytes: number, limitBytes: number, files: string[] }}
 */
export function checkBudget(distDir, limitBytes = APP_ROUTE_BUDGET_BYTES) {
  /** @type {Record<string, { file: string, isEntry?: boolean, imports?: string[] }>} */
  const manifest = JSON.parse(readFileSync(join(distDir, '.vite', 'manifest.json'), 'utf8'))
  const entries = Object.keys(manifest).filter((key) => manifest[key]?.isEntry)
  /** @type {string[]} */
  const files = []
  const seen = new Set()
  const visit = (/** @type {string} */ key) => {
    if (seen.has(key)) return
    seen.add(key)
    const chunk = manifest[key]
    if (!chunk) return
    if (chunk.file.endsWith('.js')) files.push(chunk.file)
    for (const dep of chunk.imports ?? []) visit(dep)
  }
  entries.forEach(visit)
  const gzipBytes = files.reduce((sum, file) => sum + gzipSync(readFileSync(join(distDir, file))).length, 0)
  return { ok: gzipBytes <= limitBytes, gzipBytes, limitBytes, files }
}

/** @param {number} n */
const kb = (n) => `${(n / 1024).toFixed(1)} KB`

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const distDir = process.argv[2] ?? 'dist'
  const { ok, gzipBytes, limitBytes, files } = checkBudget(distDir)
  process.stdout.write(`Initial app route JS: ${kb(gzipBytes)} gzip of ${kb(limitBytes)} budget (${files.length} files)\n`)
  if (!ok) {
    process.stderr.write('Bundle budget exceeded. Raising it is a reviewed decision (docs/decisions).\n')
    process.exit(1)
  }
}
