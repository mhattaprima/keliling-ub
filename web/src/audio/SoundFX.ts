import type { TransportMode } from '../types';

/** Zero-dependency synthesized Web Audio feedback (muted by default until user enables audio). */
export class SoundFX {
  private ctx: AudioContext | null = null;
  private enabled = false;
  private humOsc: OscillatorNode | null = null;
  private humGain: GainNode | null = null;

  get isEnabled(): boolean {
    return this.enabled;
  }

  toggle(): boolean {
    this.enabled = !this.enabled;
    if (this.enabled) {
      this.ensureContext();
      this.playClick();
    } else if (this.humGain && this.ctx) {
      this.humGain.gain.setTargetAtTime(0, this.ctx.currentTime, 0.08);
    }
    return this.enabled;
  }

  private ensureContext(): AudioContext | null {
    if (!this.enabled) return null;
    if (!this.ctx) {
      const AudioCtor = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtor) return null;
      this.ctx = new AudioCtor();
      this.humOsc = this.ctx.createOscillator();
      this.humGain = this.ctx.createGain();
      this.humOsc.type = 'triangle';
      this.humOsc.frequency.value = 60;
      this.humGain.gain.value = 0;
      this.humOsc.connect(this.humGain);
      this.humGain.connect(this.ctx.destination);
      this.humOsc.start();
    }
    if (this.ctx.state === 'suspended') {
      void this.ctx.resume();
    }
    return this.ctx;
  }

  updateVehicleHum(mode: TransportMode, speedMs: number): void {
    if (!this.enabled || !this.ctx || !this.humOsc || !this.humGain) return;
    const now = this.ctx.currentTime;
    if (mode === 'beam' && speedMs > 0.3) {
      this.humOsc.type = 'sine';
      this.humOsc.frequency.setTargetAtTime(160 + speedMs * 24, now, 0.1);
      this.humGain.gain.setTargetAtTime(Math.min(0.032, speedMs * 0.004), now, 0.1);
    } else if (mode === 'motor' && speedMs > 0.3) {
      this.humOsc.type = 'sawtooth';
      this.humOsc.frequency.setTargetAtTime(52 + speedMs * 5.2, now, 0.08);
      this.humGain.gain.setTargetAtTime(Math.min(0.025, speedMs * 0.0018), now, 0.1);
    } else {
      this.humGain.gain.setTargetAtTime(0, now, 0.1);
    }
  }

  playBell(mode: TransportMode): void {
    const ctx = this.ensureContext();
    if (!ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();

    if (mode === 'motor') {
      // Friendly short scooter beep
      osc.type = 'square';
      osc.frequency.setValueAtTime(420, now);
      gain.gain.setValueAtTime(0.055, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.17);
    } else {
      // Crisp bicycle / BEAM bell chime
      osc.type = 'sine';
      osc.frequency.setValueAtTime(mode === 'beam' ? 1480 : 1260, now);
      gain.gain.setValueAtTime(0.09, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.48);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.5);
    }
  }

  playDiscovery(): void {
    const ctx = this.ensureContext();
    if (!ctx) return;
    const now = ctx.currentTime;
    const notes = [523.25, 659.25, 783.99];
    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      const t = now + idx * 0.09;
      osc.frequency.setValueAtTime(freq, t);
      gain.gain.setValueAtTime(0.07, t);
      gain.gain.exponentialRampToValueAtTime(0.001, t + 0.35);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.38);
    });
  }

  playClick(): void {
    const ctx = this.ensureContext();
    if (!ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.setValueAtTime(660, now);
    gain.gain.setValueAtTime(0.04, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.06);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.07);
  }

  dispose(): void {
    this.humOsc?.stop();
    void this.ctx?.close();
    this.ctx = null;
  }
}
