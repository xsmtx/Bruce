import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { AvatarCore } from './AvatarCore'
import type { AvatarState } from '../hooks/useVoiceEvents'

// Camera work and bloom/particle post-processing are still a later Phase 6
// slice — this is the avatar core, its idle motion, its state-driven
// color/energy, and now audio-reactive lip-sync (distort/glow driven by
// real TTS playback loudness while speaking).
interface SceneProps {
  state: AvatarState
  ttsLevel: number
}

export function Scene({ state, ttsLevel }: SceneProps) {
  return (
    <Canvas camera={{ position: [0, 0, 4] }}>
      <ambientLight intensity={0.6} />
      <AvatarCore state={state} ttsLevel={ttsLevel} />
      <OrbitControls enableZoom={false} enableRotate={false} />
    </Canvas>
  )
}
