import { Vector3, type Mesh } from 'three';
import type { Design } from './api';

export interface PegTarget {
  x: number;
  z: number;
  diameter: number;
}

// Plan hints in glTF axes, but still in mm. The triangle collider, not the plan,
// determines whether a cut actually exposes an opening a prop can enter.
export function pegTargets(design: Design): PegTarget[] {
  const targets: PegTarget[] = [];
  if (!design.plan) return targets;
  for (const { mode, shape, origin, size } of design.plan.operations) {
    if (mode !== 'cut' || shape !== 'cylinder_z') continue;
    const diameter = size[0];
    const x = origin[0] + diameter / 2;
    const z = -origin[1] - diameter / 2;
    if (diameter <= 0 || !Number.isFinite(diameter) || !Number.isFinite(x) || !Number.isFinite(z)) continue;
    // Keep the first authored cut at each center, tolerating roundoff in the radius offset.
    if (!targets.some((target) => Math.abs(target.x - x) < 1e-6 && Math.abs(target.z - z) < 1e-6)) {
      targets.push({ x, z, diameter });
    }
  }
  return targets;
}

// The caller supplies only printable meshes and updates their world matrices first.
export function triangleMesh(meshes: readonly Mesh[]): { vertices: Float32Array<ArrayBuffer>; indices: Uint32Array<ArrayBuffer> } {
  let vertexCount = 0;
  let indexCount = 0;
  for (const { geometry } of meshes) {
    const positions = geometry.getAttribute('position');
    if (!positions) continue;
    const index = geometry.getIndex();
    const count = Math.floor((index?.count ?? positions.count) / 3) * 3;
    if (!count) continue;
    vertexCount += index ? positions.count : count;
    indexCount += count;
  }

  const vertices = new Float32Array(vertexCount * 3);
  const indices = new Uint32Array(indexCount);
  const vertex = new Vector3();
  let vertexOffset = 0;
  let indexOffset = 0;
  for (const { geometry, matrixWorld } of meshes) {
    const positions = geometry.getAttribute('position');
    if (!positions) continue;
    const index = geometry.getIndex();
    const count = Math.floor((index?.count ?? positions.count) / 3) * 3;
    if (!count) continue;
    const length = index ? positions.count : count;
    let offset = vertexOffset * 3;
    for (let i = 0; i < length; ++i) {
      vertex.fromBufferAttribute(positions, i).applyMatrix4(matrixWorld);
      vertices[offset++] = vertex.x;
      vertices[offset++] = vertex.y;
      vertices[offset++] = vertex.z;
    }
    // A mirror changes handedness; preserve the authored world-facing winding.
    const second = matrixWorld.determinant() < 0 ? 2 : 1;
    const third = 3 - second;
    for (let i = 0; i < count; i += 3) {
      indices[indexOffset++] = vertexOffset + (index ? index.getX(i) : i);
      indices[indexOffset++] = vertexOffset + (index ? index.getX(i + second) : i + second);
      indices[indexOffset++] = vertexOffset + (index ? index.getX(i + third) : i + third);
    }
    vertexOffset += length;
  }
  return { vertices, indices };
}
