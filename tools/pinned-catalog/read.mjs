import assert from 'node:assert/strict'
import { icebergQuery, icebergRead, restCatalogConnect, restCatalogListTables, restCatalogLoadTable } from 'icebird'

const [url, version] = process.argv.slice(2)
const catalog = await restCatalogConnect({ url })
const namespace = 'main'
const load = table => restCatalogLoadTable(catalog, { namespace, table })
if (version === 'missing') {
  await assert.rejects(load('filtered'), /404|not found/i)
} else {
  const expected = { ordinary: [Number(version)], blank: [], filtered: version === '1' ? [1, 3] : [1] }
  const tables = await restCatalogListTables(catalog, { namespace })
  assert.deepEqual(tables.map(t => t.name).sort(), Object.keys(expected).sort())
  for (const [table, values] of Object.entries(expected)) {
    const { metadata } = await load(table)
    const schema = metadata.schemas.find(s => s['schema-id'] === metadata['current-schema-id'])
    assert.deepEqual(schema.fields.map(f => [f.name, f.type]), [['n', 'int']])
    const result = await icebergQuery({ catalog, query: `SELECT n FROM "main.${table}"` })
    const actual = []
    for await (const row of result.rows()) actual.push(await row.cells[row.columns[0]]())
    assert.deepEqual(actual.sort(), values, table)
    try {
      const rows = await icebergRead({ tableUrl: metadata.location, metadata })
      assert.deepEqual(rows.map(r => r.n).sort(), values, table)
    } catch (error) {
      if (table !== 'blank' || error.message !== 'No data manifest files found for current snapshot') throw error
      console.warn('Known limitation: icebergRead rejected the empty table. SQL returned zero rows.')
    }
  }
}
console.log('Icebird OK', version)
