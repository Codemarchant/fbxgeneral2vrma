// VRMA preview: three.js + @pixiv/three-vrm(-animation).
// Mirrors the approach of fbx2vrma-app's PreviewPanel: a VRM model is loaded
// once, and each converted .vrma is retargeted onto it at load time by
// createVRMAnimationClip().

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { FBXLoader } from "three/addons/loaders/FBXLoader.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import {
  VRMAnimationLoaderPlugin,
  createVRMAnimationClip,
} from "@pixiv/three-vrm-animation";

const DEFAULT_VRM_URL = "vrm/default.vrm";

export class VrmaPreview {
  constructor(container, overlay) {
    this.container = container;
    this.overlay = overlay;
    this.vrm = null;
    this.mixer = null;
    this.action = null;
    this.playing = false;
    this.clipDuration = 0;
    this.fbxGroup = null; // skeleton-only FBX preview (SkeletonHelper)
    this.fbxHelper = null;
    this._loadToken = 0;
    this._pendingVrmaUrl = null;
    this._setupScene();
  }

  _setupScene() {
    const w = this.container.clientWidth || 640;
    const h = this.container.clientHeight || 480;

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x0b0e12);

    this.camera = new THREE.PerspectiveCamera(32, w / h, 0.1, 60);
    this.camera.position.set(0, 1.35, 4.2);

    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(w, h);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.container.appendChild(this.renderer.domElement);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.set(0, 1.05, 0);
    this.controls.enableDamping = true;
    this.controls.minDistance = 1.2;
    this.controls.maxDistance = 10;

    this.scene.add(new THREE.HemisphereLight(0xf1f5f9, 0x30343c, 2.4));
    const key = new THREE.DirectionalLight(0xffffff, 2.0);
    key.position.set(2.5, 4, 3);
    this.scene.add(key);
    const rim = new THREE.DirectionalLight(0x88b4ff, 0.7);
    rim.position.set(-3, 2, -3);
    this.scene.add(rim);

    const grid = new THREE.GridHelper(10, 20, 0x2c3542, 0x1b212b);
    this.scene.add(grid);

    this.clock = new THREE.Clock();
    const tick = () => {
      requestAnimationFrame(tick);
      const dt = Math.min(this.clock.getDelta(), 0.1);
      if (this.mixer) this.mixer.update(dt);
      if (this.vrm) this.vrm.update(dt);
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    };
    tick();

    new ResizeObserver(() => {
      const cw = this.container.clientWidth;
      const ch = this.container.clientHeight;
      if (!cw || !ch) return;
      this.camera.aspect = cw / ch;
      this.camera.updateProjectionMatrix();
      this.renderer.setSize(cw, ch);
    }).observe(this.container);
  }

  _setOverlay(text) {
    if (text === null) {
      this.overlay.classList.add("hidden");
    } else {
      this.overlay.classList.remove("hidden");
      this.overlay.textContent = text;
    }
  }

  async loadDefaultVrm() {
    try {
      await this.loadVrm(DEFAULT_VRM_URL);
    } catch {
      this._setOverlay(
        "No preview model found. Click “Load VRM…” and choose a .vrm file " +
          "(or place one at frontend/vrm/default.vrm)."
      );
    }
  }

  async loadVrm(url) {
    const token = ++this._loadToken;
    this._setOverlay("Loading model…");
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    const gltf = await loader.loadAsync(url);
    if (token !== this._loadToken) return;

    if (this.vrm) {
      this.scene.remove(this.vrm.scene);
      VRMUtils.deepDispose(this.vrm.scene);
    }
    this._stopClip();
    this._clearFbx();

    const vrm = gltf.userData.vrm;
    VRMUtils.removeUnnecessaryVertices(gltf.scene);
    VRMUtils.combineSkeletons(gltf.scene);
    VRMUtils.rotateVRM0(vrm); // VRM 0.x faces -Z; flip to face the camera
    this.scene.add(vrm.scene);
    this.vrm = vrm;
    this._setOverlay(null);

    // re-apply the current animation to the new model
    if (this._pendingVrmaUrl) await this.loadVrma(this._pendingVrmaUrl);
  }

  async loadVrma(url) {
    if (!this.vrm) {
      this._pendingVrmaUrl = url;
      return;
    }
    this._pendingVrmaUrl = url;
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMAnimationLoaderPlugin(parser));
    const gltf = await loader.loadAsync(url);
    const vrmAnimation = gltf.userData.vrmAnimations?.[0];
    if (!vrmAnimation) throw new Error("No VRM animation found in file");

    this._stopClip();
    this._clearFbx();
    this.vrm.scene.visible = true;
    const clip = createVRMAnimationClip(vrmAnimation, this.vrm);
    this.clipDuration = clip.duration;
    this.mixer = new THREE.AnimationMixer(this.vrm.scene);
    this.action = this.mixer.clipAction(clip);
    this.action.setLoop(THREE.LoopRepeat, Infinity);
    this.action.play();
    this.playing = true;
  }

  // Skeleton-only FBX: render the animated rig with a SkeletonHelper
  // (there is no mesh to show), hiding the VRM model while active.
  async loadFbx(url) {
    const loader = new FBXLoader();
    const fbx = await loader.loadAsync(url);
    const clip = fbx.animations?.[0];
    if (!clip) throw new Error("No animation found in FBX");

    this._stopClip();
    this._clearFbx();
    if (this.vrm) this.vrm.scene.visible = false;

    fbx.scale.setScalar(0.01); // FBX is authored in centimeters
    this.fbxGroup = fbx;
    this.scene.add(fbx);
    this.fbxHelper = new THREE.SkeletonHelper(fbx);
    this.fbxHelper.material.linewidth = 2;
    this.scene.add(this.fbxHelper);

    this.clipDuration = clip.duration;
    this.mixer = new THREE.AnimationMixer(fbx);
    this.action = this.mixer.clipAction(clip);
    this.action.setLoop(THREE.LoopRepeat, Infinity);
    this.action.play();
    this.playing = true;
    this._setOverlay(null);
  }

  _clearFbx() {
    if (this.fbxHelper) {
      this.scene.remove(this.fbxHelper);
      this.fbxHelper.dispose();
      this.fbxHelper = null;
    }
    if (this.fbxGroup) {
      this.scene.remove(this.fbxGroup);
      this.fbxGroup = null;
    }
  }

  _stopClip() {
    if (this.mixer) {
      this.mixer.stopAllAction();
      this.mixer = null;
      this.action = null;
    }
    this.playing = false;
    this.clipDuration = 0;
  }

  get hasClip() {
    return !!this.action;
  }

  togglePlay() {
    if (!this.mixer) return false;
    this.playing = !this.playing;
    this.mixer.timeScale = this.playing ? 1 : 0;
    return this.playing;
  }

  reset() {
    if (!this.mixer || !this.action) return;
    this.action.reset().play();
    this.mixer.setTime(0);
    this.mixer.timeScale = this.playing ? 1 : 0;
  }
}
