export interface MoveAxes {
  forward: number; // -1 (back) .. +1 (forward)
  turn: number;    // -1 (left) .. +1 (right)
  sprint: boolean;
  brakeOrJump: boolean;
  ascend: number;  // -1 (down) .. +1 (up) for drone
}

export interface InputCallbacks {
  onModeHotkey: (modeIndex: 1 | 2 | 3 | 4) => void;
  onToggleCamera: () => void;
  onCycleTime: () => void;
  onToggleMap: () => void;
  onToggleHelp: () => void;
  onBell: () => void;
  onEscape: () => void;
}

export class InputManager {
  private readonly canvas: HTMLCanvasElement;
  private readonly callbacks: InputCallbacks;
  private readonly keys = new Set<string>();
  private modalOpen = false;

  // Virtual joystick input (mobile)
  private joyForward = 0;
  private joyTurn = 0;
  private joySprint = false;

  // Camera orbit deltas accumulated between frames
  private orbitYawDelta = 0;
  private orbitPitchDelta = 0;
  private zoomDelta = 0;

  // Pointer drag tracking
  private activeDragPointerId: number | null = null;
  private lastPointerX = 0;
  private lastPointerY = 0;

  constructor(canvas: HTMLCanvasElement, callbacks: InputCallbacks) {
    this.canvas = canvas;
    this.callbacks = callbacks;

    window.addEventListener('keydown', this.handleKeyDown, { passive: false });
    window.addEventListener('keyup', this.handleKeyUp);
    window.addEventListener('blur', this.handleBlur);

    canvas.addEventListener('pointerdown', this.handlePointerDown);
    window.addEventListener('pointermove', this.handlePointerMove);
    window.addEventListener('pointerup', this.handlePointerUp);
    window.addEventListener('pointercancel', this.handlePointerUp);
    canvas.addEventListener('wheel', this.handleWheel, { passive: false });
    canvas.addEventListener('contextmenu', this.handleContextMenu);
  }

  setModalOpen(open: boolean): void {
    this.modalOpen = open;
    if (open) {
      this.keys.clear();
      this.joyForward = 0;
      this.joyTurn = 0;
      this.activeDragPointerId = null;
    }
  }

  setVirtualJoystick(forward: number, turn: number, sprint = false): void {
    this.joyForward = forward;
    this.joyTurn = turn;
    this.joySprint = sprint;
  }

  getMoveAxes(): MoveAxes {
    if (this.modalOpen) {
      return { forward: 0, turn: 0, sprint: false, brakeOrJump: false, ascend: 0 };
    }
    const fKey =
      (this.keys.has('KeyW') || this.keys.has('ArrowUp') ? 1 : 0) -
      (this.keys.has('KeyS') || this.keys.has('ArrowDown') ? 1 : 0);
    const tKey =
      (this.keys.has('KeyD') || this.keys.has('ArrowRight') ? 1 : 0) -
      (this.keys.has('KeyA') || this.keys.has('ArrowLeft') ? 1 : 0);

    const forward = Math.max(-1, Math.min(1, fKey + this.joyForward));
    const turn = Math.max(-1, Math.min(1, tKey + this.joyTurn));
    const sprint = this.keys.has('ShiftLeft') || this.keys.has('ShiftRight') || this.joySprint;
    const brakeOrJump = this.keys.has('Space');
    const ascend = (this.keys.has('KeyE') || this.keys.has('Space') ? 1 : 0) - (this.keys.has('KeyQ') ? 1 : 0);

    return { forward, turn, sprint, brakeOrJump, ascend };
  }

  consumeOrbit(): { yaw: number; pitch: number; zoom: number } {
    const out = {
      yaw: this.orbitYawDelta,
      pitch: this.orbitPitchDelta,
      zoom: this.zoomDelta,
    };
    this.orbitYawDelta = 0;
    this.orbitPitchDelta = 0;
    this.zoomDelta = 0;
    return out;
  }

  private handleKeyDown = (e: KeyboardEvent): void => {
    const target = e.target as HTMLElement | null;
    const isTyping =
      target !== null &&
      (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable);

    if (e.code === 'Escape') {
      this.callbacks.onEscape();
      return;
    }
    if (isTyping) return;

    if (e.repeat) return;

    if (!this.modalOpen) {
      if (e.code === 'Digit1') {
        this.callbacks.onModeHotkey(1);
        return;
      }
      if (e.code === 'Digit2') {
        this.callbacks.onModeHotkey(2);
        return;
      }
      if (e.code === 'Digit3') {
        this.callbacks.onModeHotkey(3);
        return;
      }
      if (e.code === 'Digit4') {
        this.callbacks.onModeHotkey(4);
        return;
      }
      if (e.code === 'KeyC') {
        this.callbacks.onToggleCamera();
        return;
      }
      if (e.code === 'KeyT') {
        this.callbacks.onCycleTime();
        return;
      }
      if (e.code === 'KeyB') {
        this.callbacks.onBell();
        return;
      }
    }

    if (e.code === 'KeyM') {
      this.callbacks.onToggleMap();
      return;
    }
    if (e.code === 'KeyH') {
      this.callbacks.onToggleHelp();
      return;
    }

    if (
      e.code === 'Space' ||
      e.code === 'ArrowUp' ||
      e.code === 'ArrowDown' ||
      e.code === 'ArrowLeft' ||
      e.code === 'ArrowRight'
    ) {
      e.preventDefault();
    }
    this.keys.add(e.code);
  };

  private handleKeyUp = (e: KeyboardEvent): void => {
    this.keys.delete(e.code);
  };

  private handleBlur = (): void => {
    this.keys.clear();
    this.activeDragPointerId = null;
  };

  private handlePointerDown = (e: PointerEvent): void => {
    if (this.modalOpen) return;
    if (e.button !== 0 && e.button !== 2) return;
    this.activeDragPointerId = e.pointerId;
    this.lastPointerX = e.clientX;
    this.lastPointerY = e.clientY;
  };

  private handlePointerMove = (e: PointerEvent): void => {
    if (this.activeDragPointerId !== e.pointerId || this.modalOpen) return;
    const dx = e.clientX - this.lastPointerX;
    const dy = e.clientY - this.lastPointerY;
    this.lastPointerX = e.clientX;
    this.lastPointerY = e.clientY;

    const sens = e.pointerType === 'touch' ? 0.0068 : 0.0052;
    this.orbitYawDelta -= dx * sens;
    this.orbitPitchDelta += dy * sens;
  };

  private handlePointerUp = (e: PointerEvent): void => {
    if (this.activeDragPointerId === e.pointerId) {
      this.activeDragPointerId = null;
    }
  };

  private handleWheel = (e: WheelEvent): void => {
    if (this.modalOpen) return;
    e.preventDefault();
    this.zoomDelta += Math.sign(e.deltaY) * Math.min(Math.abs(e.deltaY), 120) * 0.015;
  };

  private handleContextMenu = (e: MouseEvent): void => {
    e.preventDefault();
  };

  dispose(): void {
    window.removeEventListener('keydown', this.handleKeyDown);
    window.removeEventListener('keyup', this.handleKeyUp);
    window.removeEventListener('blur', this.handleBlur);
    this.canvas.removeEventListener('pointerdown', this.handlePointerDown);
    window.removeEventListener('pointermove', this.handlePointerMove);
    window.removeEventListener('pointerup', this.handlePointerUp);
    window.removeEventListener('pointercancel', this.handlePointerUp);
    this.canvas.removeEventListener('wheel', this.handleWheel);
    this.canvas.removeEventListener('contextmenu', this.handleContextMenu);
  }
}
