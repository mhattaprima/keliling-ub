import * as THREE from 'three';

let cachedSoftwareGl: boolean | null = null;

/**
 * Detects software WebGL rasterizers (SwiftShader, llvmpipe, softpipe, WARP)
 * from the GPU renderer string so rendering cost (pixel ratio, shadows, multi-pass
 * post-processing, frame pacing) can adapt without changing scene content or layout.
 */
export function isSoftwareWebGL(): boolean {
  if (cachedSoftwareGl !== null) return cachedSoftwareGl;
  try {
    const canvas = document.createElement('canvas');
    const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
    if (!gl) {
      cachedSoftwareGl = true;
      return true;
    }
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    const param = ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER;
    const gpu = String(gl.getParameter(param) ?? '');
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    cachedSoftwareGl = /SwiftShader|llvmpipe|softpipe|Software|Basic Render/i.test(gpu);
  } catch {
    cachedSoftwareGl = false;
  }
  return cachedSoftwareGl;
}

/**
 * Waits for the current WebGL2 software-rasterized frame to finish via a fence sync,
 * then pauses briefly so the browser main thread and compositor stay responsive.
 */
export function scheduleAfterDraw(
  renderer: THREE.WebGLRenderer,
  callback: () => void,
  delayMs = 80,
): () => void {
  let timerId = 0;
  let cancelled = false;
  const gl = renderer.getContext();

  if (typeof WebGL2RenderingContext !== 'undefined' && gl instanceof WebGL2RenderingContext) {
    const sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
    gl.flush();
    const poll = () => {
      if (cancelled) {
        if (sync) gl.deleteSync(sync);
        return;
      }
      const status = sync ? gl.getSyncParameter(sync, gl.SYNC_STATUS) : gl.SIGNALED;
      if (status === gl.UNSIGNALED) {
        timerId = window.setTimeout(poll, 5);
      } else {
        if (sync) gl.deleteSync(sync);
        timerId = window.setTimeout(() => {
          if (!cancelled) callback();
        }, delayMs);
      }
    };
    timerId = window.setTimeout(poll, 5);
  } else {
    timerId = window.setTimeout(() => {
      if (!cancelled) callback();
    }, delayMs);
  }

  return () => {
    cancelled = true;
    window.clearTimeout(timerId);
  };
}
