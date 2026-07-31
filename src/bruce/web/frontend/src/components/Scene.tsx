import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { AvatarCore } from './AvatarCore'
import type { AvatarState } from '../hooks/useVoiceEvents'

// Camera work and bloom/particle post-processing are later Phase 6
// slices — this is just the avatar core, its idle motion, and now its
// state-driven color/energy (idle/listening/thinking/speaking/error).
interface SceneProps {
  state: AvatarState
}

export function Scene({ state }: SceneProps) {
  return (
    <Canvas camera={{ position: [0, 0, 4] }}>
      <ambientLight intensity={0.6} />
      <AvatarCore state={state} />
      <OrbitControls enableZoom={false} enableRotate={false} />
    </Canvas>
  )
}
