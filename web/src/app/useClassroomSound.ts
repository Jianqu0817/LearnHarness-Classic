import {useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore} from 'react'
import {stageSpeechText} from '../components/classroom/GalgameDialogBox'
import type {DashboardSettings} from '../dashboard/SettingsDialog'
import {audioEngine} from '../multimodal/audioEngine'
import {classroomSfx} from '../multimodal/classroomSfx'
import {createSpeechInput, windowsVoiceTyping} from '../multimodal/speechInput'
import {useClassroomStore} from './classroomStore'

export function useDictation(context: string | null, append: (text: string) => void, warn: (text: string) => void) {
  const [listening, setListening] = useState(false)
  const [supported, setSupported] = useState(false)
  const ref = useRef<ReturnType<typeof createSpeechInput> | null>(null)
  const appendText = useRef(append)
  appendText.current = append
  useEffect(() => {
    if (!context || windowsVoiceTyping) {setListening(false); setSupported(false); return}
    let active = true
    const input = createSpeechInput({
      onTranscript: text => {if (active && text.trim()) appendText.current(text.trim())},
      onListening: value => {if (active) setListening(value)},
      onError: message => {if (active) warn(message)},
    })
    ref.current = input
    setSupported(input.supported)
    return () => {active = false; input.abort(); ref.current = null; setListening(false)}
  }, [context, warn])
  return supported ? {listening, onToggle: () => {
    if (listening) ref.current?.stop()
    else {audioEngine.stop(); ref.current?.start()}
  }} : undefined
}

export function useClassroomSound(settings: DashboardSettings, roomKey: string, personaId: string, inRoom: boolean, paused: boolean) {
  const [armed, setArmed] = useState(false)
  const [quiet, setQuiet] = useState(false)
  const [unlockError, setUnlockError] = useState('')
  const state = useSyncExternalStore(audioEngine.subscribe, audioEngine.getState)
  const layout = useClassroomStore(s => s.layout)
  const beat = useClassroomStore(s => s.beats[s.at])
  const next = useClassroomStore(s => s.beats[s.at+1])
  const spokenBeat = useMemo(() => {
    if (!beat) return null
    const text = stageSpeechText(beat.text, beat.role)
    return text === beat.text ? beat : {...beat, text}
  }, [beat])
  const nextSpokenBeat = useMemo(() => {
    if (!next) return null
    const text = stageSpeechText(next.text, next.role)
    return text === next.text ? next : {...next, text}
  }, [next])
  const directive = useClassroomStore(s => s.stage.directive)
  const skip = useClassroomStore(s => s.skip)
  const speaking = armed && !quiet && inRoom && !paused && layout === 'stage' && !skip &&
    settings.tts_enabled && !settings.speech_muted && settings.speech_volume > 0
  const unlock = useCallback(() => {
    setQuiet(false)
    setUnlockError('')
    void classroomSfx.unlock().then(()=>setArmed(true)).catch(()=>setUnlockError('声音未能启动，请再点一次朗读。'))
  }, [])
  useEffect(() => {
    audioEngine.setEnabled(settings.tts_enabled)
    audioEngine.setVolume(settings.speech_volume)
    audioEngine.setMuted(settings.speech_muted)
  }, [settings.tts_enabled, settings.speech_volume, settings.speech_muted])
  useEffect(() => {
    classroomSfx.setEnabled(armed && inRoom && !paused && settings.sfx_enabled)
    classroomSfx.setWhiteNoise(armed && inRoom && !paused && settings.white_noise)
    return () => {classroomSfx.stop()}
  }, [armed, inRoom, paused, settings.sfx_enabled, settings.white_noise, roomKey])
  useEffect(() => () => audioEngine.stopClassroom(), [roomKey, personaId])
  useEffect(() => {if (!speaking) audioEngine.stopClassroom()}, [speaking])
  useEffect(() => {
    if (!speaking || state.error) return
    const room = useClassroomStore.getState()
    if (room.beats[room.at] !== beat) return
    const emotion = directive.pointer ? 'point_board' : directive.emotion
    const nextCue = next?.cues.findLast(cue=>cue.type === 'stage_directive')?.payload
    const nextEmotion = nextCue ? (nextCue.pointer ? 'point_board' : nextCue.emotion) : emotion
    audioEngine.playBeat(spokenBeat, nextSpokenBeat, personaId, emotion, nextEmotion)
  }, [speaking, state.error, beat, next, spokenBeat, nextSpokenBeat, personaId, directive, roomKey])
  useEffect(() => {
    if (!(armed && inRoom && !paused && settings.sfx_enabled)) return
    return useClassroomStore.subscribe((s, prev) => {
      if (s.layout !== prev.layout || s.lastSeq < prev.lastSeq || s.skip) return
      const now = s[s.layout], old = prev[s.layout]
      if (now.board.activePageId !== old.board.activePageId) classroomSfx.play('page')
      else if (now.board.pages !== old.board.pages && now.board.pages.some(p=>p.blocks.length)) classroomSfx.play('whiteboard_patch')
      if (now.evidence && now.evidence !== old.evidence) classroomSfx.play('evidence_logged')
    })
  }, [armed, inRoom, paused, settings.sfx_enabled])
  const error = unlockError || (speaking ? state.error : '')
  const narrating = speaking && !error
  const voicedBeat = narrating && spokenBeat?.role === 'assistant' && !!spokenBeat.text.trim()
  return {unlock, armed, reset:()=>audioEngine.retry(), pause:()=>setQuiet(true), narrating, error,
    waiting:voicedBeat && (state.beat !== spokenBeat || state.status !== 'idle'),
    read:voicedBeat && state.beat === spokenBeat && state.completed}
}
