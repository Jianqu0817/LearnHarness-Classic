import { Check } from 'lucide-react'
import './stage-palette.css'

const palettes = [
  ['classic', '雾蓝'],
  ['jade', '松石'],
  ['amber', '琥珀'],
  ['iris', '鸢尾'],
  ['rose', '蔷薇'],
] as const

export type StagePalette = typeof palettes[number][0]

export function StagePaletteChoices({ value, onChange, busy }: {
  value: StagePalette; onChange: (id: StagePalette) => void; busy?: boolean
}) {
  return <div className="stage-palettes" role="group" aria-label="课堂配色" aria-busy={busy}>
    {palettes.map(([id, name]) => <button type="button" key={id} data-palette={id}
      aria-pressed={id === value} aria-label={name} title={name} aria-disabled={busy}
      onClick={() => { if (!busy && id !== value) onChange(id) }}>
      <i aria-hidden="true">{id === value && <Check/>}</i><span>{name}</span>
    </button>)}
  </div>
}
