import { useMemo, useRef, type ElementRef } from 'react'
import { useFrame } from '@react-three/fiber'
import { Float, MeshDistortMaterial } from '@react-three/drei'
import { Color, type Mesh, type MeshBasicMaterial, type PointLight } from 'three'
import type { AvatarState } from '../hooks/useVoiceEvents'

// Abstract, faceless "energy core" avatar — deliberate choice over a
// humanoid face: no rigged/blend-shaped model is buildable in this
// environment, and a procedural face risks the uncanny-valley problem
// the design explicitly avoids. lip-sync (a later slice) becomes
// audio-reactive distort/speed on this same material — no face rig
// ever needed.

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

interface AvatarCoreProps {
  state: AvatarState
}

export function AvatarCore({ state }: AvatarCoreProps) {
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
