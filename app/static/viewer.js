import * as THREE from 'three';
import { OrbitControls } from './vendor/OrbitControls.js';

function parseBinarySTL(buffer) {
  const view = new DataView(buffer);
  const triangles = view.getUint32(80, true);
  const positions = new Float32Array(triangles * 9);
  const normals = new Float32Array(triangles * 9);
  let offset = 84;
  for (let i = 0; i < triangles; i++) {
    const nx = view.getFloat32(offset, true);
    const ny = view.getFloat32(offset + 4, true);
    const nz = view.getFloat32(offset + 8, true);
    offset += 12;
    for (let v = 0; v < 3; v++) {
      const p = i * 9 + v * 3;
      positions[p] = view.getFloat32(offset, true);
      positions[p + 1] = view.getFloat32(offset + 4, true);
      positions[p + 2] = view.getFloat32(offset + 8, true);
      normals[p] = nx;
      normals[p + 1] = ny;
      normals[p + 2] = nz;
      offset += 12;
    }
    offset += 2;
  }
  return { positions, normals };
}

function parseAsciiSTL(text) {
  const positions = [];
  const normals = [];
  const vertexRe = /vertex\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)/g;
  const facetRe = /facet\s+normal\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)([\s\S]*?)endfacet/g;
  let facet;
  while ((facet = facetRe.exec(text))) {
    const n = [parseFloat(facet[1]), parseFloat(facet[2]), parseFloat(facet[3])];
    const vs = [];
    let v;
    vertexRe.lastIndex = 0;
    while ((v = vertexRe.exec(facet[4]))) {
      vs.push([parseFloat(v[1]), parseFloat(v[2]), parseFloat(v[3])]);
    }
    for (let i = 0; i + 2 < vs.length; i += 3) {
      for (const p of [vs[i], vs[i + 1], vs[i + 2]]) {
        positions.push(p[0], p[1], p[2]);
        normals.push(n[0], n[1], n[2]);
      }
    }
  }
  return { positions: new Float32Array(positions), normals: new Float32Array(normals) };
}

export function parseSTL(buffer) {
  if (buffer.byteLength >= 84) {
    const view = new DataView(buffer);
    const triangles = view.getUint32(80, true);
    if (84 + triangles * 50 === buffer.byteLength) {
      return parseBinarySTL(buffer);
    }
  }
  const text = new TextDecoder('utf-8', { fatal: false }).decode(buffer);
  return parseAsciiSTL(text);
}

export class CadViewer {
  constructor(canvas) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100000);
    this.camera.position.set(140, 110, 170);

    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.screenSpacePanning = true;
    this.controls.minDistance = 0.01;
    this.controls.maxDistance = 1e6;

    const hemi = new THREE.HemisphereLight(0xeaf4ff, 0x1a2333, 1.15);
    this.scene.add(hemi);
    const key = new THREE.DirectionalLight(0xffffff, 2.1);
    key.position.set(1, 2.2, 1.6);
    this.scene.add(key);
    const fill = new THREE.DirectionalLight(0x9fc4ff, 0.8);
    fill.position.set(-2, -1, -1.5);
    this.scene.add(fill);
    const rim = new THREE.DirectionalLight(0xc4b5fd, 0.7);
    rim.position.set(-1.5, 1.5, -2);
    this.scene.add(rim);

    this.grid = null;
    this.mesh = null;
    this.meshGroup = new THREE.Group();
    this.scene.add(this.meshGroup);

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(canvas.parentElement || canvas);
    this.resize();

    this._animate = this._animate.bind(this);
    this.renderer.setAnimationLoop(this._animate);
  }

  resize() {
    const parent = this.canvas.parentElement;
    if (!parent) return;
    const width = parent.clientWidth;
    const height = parent.clientHeight;
    if (width === 0 || height === 0) return;
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  _animate() {
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }

  clear() {
    if (this.mesh) {
      this.meshGroup.remove(this.mesh);
      this.mesh.geometry.dispose();
      this.mesh.material.dispose();
      this.mesh = null;
    }
    if (this.grid) {
      this.scene.remove(this.grid);
      this.grid.geometry.dispose();
      this.grid.material.dispose();
      this.grid = null;
    }
  }

  async loadURL(url) {
    const response = await fetch(url, { cache: 'no-store' });
    if (!response.ok) throw new Error(`STL 加载失败 (${response.status})`);
    const buffer = await response.arrayBuffer();
    this.setSTL(buffer);
  }

  setSTL(buffer) {
    const { positions, normals } = parseSTL(buffer);
    if (!positions || positions.length === 0) throw new Error('STL 中没有三角面');

    this.clear();

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute('normal', new THREE.BufferAttribute(normals, 3));
    geometry.computeBoundingBox();
    geometry.computeBoundingSphere();

    const material = new THREE.MeshStandardMaterial({
      color: 0x8fd3ff,
      metalness: 0.35,
      roughness: 0.32,
      flatShading: true,
      side: THREE.DoubleSide,
    });

    const mesh = new THREE.Mesh(geometry, material);
    // CAD models are Z-up; three.js is Y-up.
    mesh.rotation.x = -Math.PI / 2;
    this.meshGroup.add(mesh);
    this.mesh = mesh;

    // ground grid at the bottom of the part (after rotation the Z extent maps to Y)
    const box = new THREE.Box3().setFromObject(mesh);
    const size = new THREE.Vector3();
    box.getSize(size);
    const maxDim = Math.max(size.x, size.y, size.z) || 100;
    const gridSize = Math.max(maxDim * 2.2, 40);
    const grid = new THREE.GridHelper(gridSize, 24, 0x2a3d5c, 0x17243a);
    grid.position.y = box.min.y - 0.5;
    this.grid = grid;
    this.scene.add(grid);

    this.fit();
  }

  fit() {
    if (!this.mesh) return;
    const box = new THREE.Box3().setFromObject(this.mesh);
    if (box.isEmpty()) return;
    const center = new THREE.Vector3();
    const size = new THREE.Vector3();
    box.getCenter(center);
    box.getSize(size);
    const maxDim = Math.max(size.x, size.y, size.z) || 100;
    const fov = this.camera.fov * (Math.PI / 180);
    const distance = (maxDim / 2) / Math.sin(fov / 2) * 1.55;

    const direction = new THREE.Vector3(1, 1.05, 1.35).normalize();
    this.camera.near = Math.max(maxDim / 5000, 0.001);
    this.camera.far = Math.max(maxDim * 100, 1000);
    this.camera.updateProjectionMatrix();
    this.camera.position.copy(center).add(direction.multiplyScalar(distance));
    this.controls.target.copy(center);
    this.controls.minDistance = maxDim * 0.05;
    this.controls.maxDistance = maxDim * 20;
    this.controls.update();
  }

  resetView() {
    if (this.mesh) {
      this.camera.position.set(140, 110, 170);
      this.fit();
    }
  }

  setWireframe(enabled) {
    if (this.mesh) this.mesh.material.wireframe = Boolean(enabled);
  }

  dispose() {
    this.renderer.setAnimationLoop(null);
    this.resizeObserver.disconnect();
    this.controls.dispose();
    this.clear();
    this.renderer.dispose();
  }
}
