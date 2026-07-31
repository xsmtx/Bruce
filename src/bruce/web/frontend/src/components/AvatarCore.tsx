import { useMemo, useRef, type ElementRef } from 'react'
import { useFrame } from '@react-three/fiber'
import { Float, MeshDistortMaterial } from '@react-three/drei'
import { Color, type Mesh, type MeshBasicMaterial, type PointLight } from 'three'
import type { AvatarState } from '../hooks/useVoiceEvents'

// Abstract, faceless "energy core" avatar — deliberate choice over a
// humanoid face: no rigged/blend-shaped model is buildable in this
// environment, and a procedural face risks the uncanny-valley problem
// the design explicitly avoids. Lip-sync is audio-reactive distort/glow
// on this same material, driven by real TTS playback loudness (`ttsLevel`,
// from the voice.tts_level WS event) while speaking — no face rig needed.

// Colors are reused from the voice pill's existing per-state palette
// (index.css's .voice-pill.<state> .voice-pill-dot rules), not invented
// here, so the same state means the same color everywhere in the UI.
const STATE_STYLE: Record<AvatarState, { color: string; distort: number; distortSpeed: number; ringSpeed: number }> = {
  idle: { color: '#5bffb0', distort: 0.25, distortSpeed: 1.2, ringSpeed: 1 },
  listening: { color: '#5b8cff', distort: 0.35, distortSpeed: 1.8, ringSpeed: 1.4 },
  thinking: { color: '#ffb75b', distort: 0.45, distortSpeed: 2.6, ringSpeed: 2 },
  speaking: { color: '#b75bff', distort: 0.5, distortSpeed: 3.2, ringSpeed: 2.5 },
  error: { color: '#ff5b6e', distort: 0.15, distortSpeed: 0.6, ringSpeed: 0.3 },
}

// How much real TTS loudness (0-1) can push distort/glow above the
// speaking state's static baseline -- tuned so silence-within-speaking
// (a mid-sentence pause) settles back near the baseline rather than
// looking frozen, and a loud syllable produces a visible pulse.
const TTS_DISTORT_BOOST = 0.4
const TTS_EMISSIVE_BOOST = 0.8
const BASE_EMISSIVE_INTENSITY = 0.6

interface AvatarCoreProps {
  state: AvatarState
  ttsLevel: number
}

export function AvatarCore({ state, ttsLevel }: AvatarCoreProps) {
  const ringA = useRef<Mesh>(null)
  const ringB = useRef<Mesh>(null)
  const ringAMaterial = useRef<MeshBasicMaterial>(null)
  const ringBMaterial = useRef<MeshBasicMaterial>(null)
  const light = useRef<PointLight>(null)
  const coreMaterial = useRef<ElementRef<typeof MeshDistortMaterial>>(null)
  const currentColor = useMemo(() => new Color(STATE_STYLE.idle.color), [])

  useFrame((_, delta) => {
    const style = STATE_STYLE[state]
    if (ringA.current) ringA.current.rotation.x += delta * style.ringSpeed * 0.4
    if (ringB.current) ringB.current.rotation.y += delta * style.ringSpeed * 0.6

    // Lerp toward the target color instead of snapping -- an instant hex
    // swap on a state change reads as a flat pop; this settles smoothly.
    currentColor.lerp(new Color(style.color), 1 - Math.pow(0.001, delta))
    coreMaterial.current?.color.copy(currentColor)
    coreMaterial.current?.emissive.copy(currentColor)
    ringAMaterial.current?.color.copy(currentColor)
    ringBMaterial.current?.color.copy(currentColor)
    light.current?.color.copy(currentColor)

    // Audio-reactive lip-sync: while actually speaking, push distort/glow
    // above the state's static baseline proportional to real TTS loudness.
    // Every other state is untouched -- ttsLevel is 0 there anyway.
    if (coreMaterial.current) {
      const boost = state === 'speaking' ? ttsLevel : 0
      coreMaterial.current.distort = style.distort + boost * TTS_DISTORT_BOOST
      coreMaterial.current.emissiveIntensity = BASE_EMISSIVE_INTENSITY + boost * TTS_EMISSIVE_BOOST
    }
  })

  return (
    <group>
      <pointLight ref={light} position={[0, 0, 0]} intensity={25} color={STATE_STYLE.idle.color} distance={4} />

      <Float speed={1.4} rotationIntensity={0.6} floatIntensity={0.8}>
        <mesh>
          <icosahedronGeometry args={[1.1, 4]} />
          <MeshDistortMaterial
            ref={coreMaterial}
            color={STATE_STYLE.idle.color}
            emissive={STATE_STYLE.idle.color}
            emissiveIntensity={0.6}
            roughness={0.2}
            metalness={0.1}
            distort={STATE_STYLE[state].distort}
            speed={STATE_STYLE[state].distortSpeed}
          />
        </mesh>
      </Float>

      <mesh ref={ringA} rotation={[Math.PI / 2.2, 0, 0]}>
        <torusGeometry args={[1.7, 0.015, 16, 100]} />
        <meshBasicMaterial ref={ringAMaterial} color={STATE_STYLE.idle.color} transparent opacity={0.35} />
      </mesh>
      <mesh ref={ringB} rotation={[0, 0, Math.PI / 3]}>
        <torusGeometry args={[1.95, 0.01, 16, 100]} />
        <meshBasicMaterial ref={ringBMaterial} color={STATE_STYLE.idle.color} transparent opacity={0.25} />
      </mesh>
    </group>
  )
}
