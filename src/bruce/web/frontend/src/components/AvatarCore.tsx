import { useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import { Float, MeshDistortMaterial } from '@react-three/drei'
import type { Mesh } from 'three'

// Abstract, faceless "energy core" avatar — deliberate choice over a
// humanoid face: no rigged/blend-shaped model is buildable in this
// environment, and a procedural face risks the uncanny-valley problem
// the design explicitly avoids. Later slices extend this same object:
// lip-sync becomes audio-reactive distort/speed, emotional states become
// color/speed/glow changes — no face rig ever needed.
export function AvatarCore() {
  const ringA = useRef<Mesh>(null)
  const ringB = useRef<Mesh>(null)

  useFrame((_, delta) => {
    if (ringA.current) ringA.current.rotation.x += delta * 0.4
    if (ringB.current) ringB.current.rotation.y += delta * 0.6
  })

  return (
    <group>
      <pointLight position={[0, 0, 0]} intensity={25} color="#5b8cff" distance={4} />

      <Float speed={1.4} rotationIntensity={0.6} floatIntensity={0.8}>
        <mesh>
          <icosahedronGeometry args={[1.1, 4]} />
          <MeshDistortMaterial
            color="#5b8cff"
            emissive="#5b8cff"
            emissiveIntensity={0.6}
            roughness={0.2}
            metalness={0.1}
            distort={0.35}
            speed={1.8}
          />
        </mesh>
      </Float>

      <mesh ref={ringA} rotation={[Math.PI / 2.2, 0, 0]}>
        <torusGeometry args={[1.7, 0.015, 16, 100]} />
        <meshBasicMaterial color="#5b8cff" transparent opacity={0.35} />
      </mesh>
      <mesh ref={ringB} rotation={[0, 0, Math.PI / 3]}>
        <torusGeometry args={[1.95, 0.01, 16, 100]} />
        <meshBasicMaterial color="#7aaaff" transparent opacity={0.25} />
      </mesh>
    </group>
  )
}
