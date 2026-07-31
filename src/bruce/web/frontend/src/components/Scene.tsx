import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { AvatarCore } from './AvatarCore'

// Lip-sync, emotional/thinking/listening/speaking states, camera work,
// and bloom/particle post-processing are later Phase 6 slices — this is
// just the avatar core and its always-on idle motion.
export function Scene() {
  return (
    <Canvas camera={{ position: [0, 0, 4] }}>
      <ambientLight intensity={0.6} />
      <AvatarCore />
      <OrbitControls enableZoom={false} enableRotate={false} />
    </Canvas>
  )
}
