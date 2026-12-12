import {copyFile, cp, mkdir, readFile} from 'node:fs/promises'
import {fileURLToPath} from 'node:url'
import {dirname, join, resolve} from 'node:path'

const ui = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const assets = resolve(ui, '../../web/public/assets')
const output = join(ui, 'build/public')
const source = join(assets, 'personas/zhipu_xiaoz/langcore')
const rig = JSON.parse(await readFile(join(source, 'rig.json'), 'utf8'))
const paths = ['rig.json', 'pack.json', 'neutral.png', 'characters/nemuri/avatar.png', ...rig.parts.map(p => p.src)]
for (const relative of paths) {
  const file = join(output, 'xiaoz', relative)
  await mkdir(dirname(file), {recursive: true})
  await copyFile(join(source, relative), file)
}
await cp(join(assets, 'langcore-notices'), join(output, 'notices'), {recursive: true})
