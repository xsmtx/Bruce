import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'

// Placeholder proving the R3F rendering pipeline is live. The real
// holographic avatar (lip-sync, emotional states, particles) is a later
// Phase 6 slice — this just occupies the layout slot it will replace.
export function Scene() {
  return (
    <Canvas camera={{ position: [0, 0, 4] }}>
      <ambientLight intensity={0.6} />
      <pointLight position={[3, 3, 3]} intensity={40} color="#5b8cff" />
      <mesh>
        <icosahedronGeometry args={[1.2, 0]} />
        <meshStandardMaterial color="#5b8cff" wireframe />
      </mesh>
      <OrbitControls enableZoom={false} autoRotate autoRotateSpeed={1.2} />
    </Canvas>
  )
}
