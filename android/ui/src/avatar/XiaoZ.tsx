import { useEffect, useRef, useState } from 'react'
import type { Step } from '../engine/types.ts'
import {
  LANGCORE_PHYSICS, LANGCORE_VIEW, LangCoreClassroomDriver, loadLangCoreAvatar, teachingExpression,
} from '../../../../web/src/theme/langcoreAvatar.ts'
import { Live2DPhysicsEngine } from '../../../../web/src/theme/langcore-upstream/engine/physics.ts'
import { Live2DWebGLRenderer } from '../../../../web/src/theme/langcore-upstream/engine/webglRenderer.ts'
import './xiaoz.css'

interface Props {
  mood?: Step['mood']
  mode: 'full' | 'saver' | 'static'
  speaking?: boolean
  paused?: boolean
  onDegrade?: (reason: string, slow?: boolean) => void
}

const directory = new URL('./xiaoz/', location.href).href
const model = { rig: 'rig.json', pack: 'pack.json' }
const portrait = new URL('neutral.png', directory).href

// The neutral plate and rig share a 1728 × 2304 canvas. Frame the same upper
// body in both; compensate for the ear tips travelling around the neck pivot.
const crop = 780
const portraitSize = { width: `${1728 / crop * 100}%`, height: `${2304 / crop * 100}%` }

// During page transitions, only the first visible avatar uploads the textures.
const waiting = new Set<() => void>()

export function XiaoZ({ mood = 'neutral', mode, speaking = false, paused, onDegrade }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const [selected, setSelected] = useState(false)
  const [failed, setFailed] = useState(false)
  const enabled = mode !== 'static' && !paused && !failed
  useEffect(() => { setFailed(false) }, [mode])

  useEffect(() => {
    if (!enabled) return
    let inView = false
    const select = () => setSelected(true)
    const release = () => {
      if (!waiting.delete(select)) return
      setSelected(false)
      waiting.values().next().value?.()
    }
    const sync = () => {
      if (document.hidden || !inView) return release()
      waiting.add(select)
      if (waiting.size === 1) select()
    }
    const observer = new IntersectionObserver(([entry]) => {
      inView = entry.isIntersecting && entry.intersectionRatio >= 0.01
      sync()
    }, { threshold: 0.01 })
    observer.observe(host.current!)
    document.addEventListener('visibilitychange', sync)
    return () => {
      observer.disconnect()
      document.removeEventListener('visibilitychange', sync)
      release()
    }
  }, [enabled])

  const degrade = (reason: string, slow?: boolean) => {
    setFailed(true)
    onDegrade?.(reason, slow)
  }
  return (
    <div className="xiaoz" data-motion={mode} ref={host} role="img" aria-label="小Z">
      {enabled && selected &&
        <LivePortrait key={mode} mode={mode} mood={mood} speaking={speaking} onDegrade={degrade} />}
      <img src={portrait} alt="" style={portraitSize} draggable={false} />
    </div>
  )
}

function LivePortrait({ mode, mood, speaking, onDegrade }: Required<Omit<Props, 'paused'>>) {
  const view = useRef<HTMLCanvasElement>(null)
  const cue = useRef({ mood, speaking, onDegrade })
  useEffect(() => { cue.current = { mood, speaking, onDegrade } }, [mood, speaking, onDegrade])

  useEffect(() => {
    const canvas = view.current!
    const controller = new AbortController()
    const { signal } = controller
    const driver = new LangCoreClassroomDriver()
    const physics = new Live2DPhysicsEngine()
    const period = 1000 / (mode === 'saver' ? 12 : 30)
    let renderer: Live2DWebGLRenderer | undefined
    let frame = 0
    let previous = 0
    let slowFrames = 0

    function fail(reason: string, slow = false) {
      if (signal.aborted) return
      controller.abort()
      cue.current.onDegrade(reason, slow)
    }

    function draw(now: number) {
      if (signal.aborted || !renderer) return
      const elapsed = previous ? now - previous : period
      if (elapsed < period - 1) {
        frame = requestAnimationFrame(draw)
        return
      }
      // A single slow layout or upload is not a reason to disable animation.
      slowFrames = elapsed > Math.max(105, period * 2) ? slowFrames + 1 : Math.max(0, slowFrames - 1)
      if (slowFrames >= 10) return fail('动态形象渲染较慢', true)
      previous = now
      const width = canvas.clientWidth
      const height = canvas.clientHeight
      if (width && height) {
        const { mood, speaking } = cue.current
        const pointing = mood === 'point_board'
        const input = {
          expression: teachingExpression(mood, 'neutral'), pointing, speaking, mouth: 0,
          x: pointing ? -0.24 : 0, y: pointing ? 0.15 : 0,
        }
        // Physics clamps each step to 50 ms. Keep speech and blink timing at
        // real speed even when power saving draws only twelve frames per second.
        const seconds = Math.min(elapsed / 1000, 0.1)
        const dt = seconds > 0.05 ? seconds / 2 : seconds
        const advance = () => physics.update(dt, driver.step(dt, input, false), LANGCORE_PHYSICS, true)
        try {
          if (seconds > 0.05) advance()
          const pose = advance()
          // At a 95px viewport the lips span just a few pixels.
          pose.ParamMouthOpenY = Math.max(0, pose.ParamMouthOpenY - 0.07) * 2
          const scale = Math.min(width, height) / crop
          const follow = 4 * pose.ParamAngleZ + 9 * pose.ParamBodyAngleZ
          renderer.render(pose, {
            ...LANGCORE_VIEW, zoom: scale / Math.min(width / 1728, height / 2304),
            panX: -2 * follow * scale / width, panY: 1 - 2304 * scale / height,
          })
          if (!canvas.dataset.ready) canvas.dataset.ready = 'true'
        } catch {
          return fail('动态形象渲染中断')
        }
      }
      frame = requestAnimationFrame(draw)
    }

    canvas.addEventListener('webglcontextlost', () => fail('图形渲染中断'), { signal })
    canvas.addEventListener('webglcontextcreationerror', () => fail('设备无法启用 WebGL 2'), { signal })
    async function start() {
      const { rig, render } = await loadLangCoreAvatar(directory, model, signal)
      if (signal.aborted) return
      renderer = new Live2DWebGLRenderer(canvas)
      await renderer.loadRig(rig, render)
      if (!signal.aborted) frame = requestAnimationFrame(draw)
    }
    void start().catch(() => fail('动态形象加载失败'))
    return () => {
      controller.abort()
      cancelAnimationFrame(frame)
      renderer?.dispose()
      if (renderer) canvas.getContext('webgl2')?.getExtension('WEBGL_lose_context')?.loseContext()
    }
  }, [mode])

  return <canvas ref={view} aria-hidden="true" />
}
