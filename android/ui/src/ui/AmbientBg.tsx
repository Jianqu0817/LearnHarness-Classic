import type {Step} from '../engine/index.ts'

// The light is a smooth radial falloff, not a full-screen blur of the lesson.
export function AmbientBg({mood}: {mood?: Step['mood']}) {
  return <div className="ambient" aria-hidden="true" data-mood={mood}>
    <div className="mist mist-north"/>
    <div className="mist mist-south"/>
    {mood && <div className="mist mist-stage"/>}
  </div>
}
