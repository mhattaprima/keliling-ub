import type {
  CameraMode,
  Landmark,
  LandmarkCategory,
  MinimapRoadsFile,
  TimePreset,
  TransportMode,
} from '../types';
import { Minimap } from './Minimap';

const STORAGE_KEY = 'keliling-ub-discovered-v1';

const CATEGORY_LABELS: Record<'all' | LandmarkCategory, string> = {
  all: 'Semua',
  landmark: 'Landmark',
  fakultas: 'Fakultas',
  gerbang: 'Gerbang',
  fasilitas: 'Fasilitas',
  ibadah: 'Ibadah',
  olahraga: 'Olahraga',
};

const TIME_LABELS: Record<TimePreset, string> = {
  pagi: 'Pagi',
  siang: 'Siang',
  sore: 'Sore',
};

const MODE_LABELS: Record<TransportMode, string> = {
  walk: 'Jalan Kaki',
  bicycle: 'Sepeda',
  beam: 'BEAM UB',
  motor: 'Motor',
};

export interface HudCallbacks {
  onSelectMode: (mode: TransportMode) => void;
  onTeleport: (landmark: Landmark) => void;
  onCycleTime: () => void;
  onToggleCamera: () => void;
  onToggleAudio: () => boolean;
  onBell: () => void;
  onModalStateChange: (open: boolean) => void;
  onDiscoveryUnlocked: (landmark: Landmark) => void;
  onVirtualJoystick: (forward: number, turn: number, sprint: boolean) => void;
}

export class HudController {
  private readonly root: HTMLElement;
  private readonly callbacks: HudCallbacks;
  private readonly landmarks: Landmark[];
  private readonly discovered = new Set<string>();
  private minimap: Minimap | null = null;

  private activeCategory: 'all' | LandmarkCategory = 'all';
  private searchQuery = '';
  private openModal: 'none' | 'map' | 'help' = 'none';
  private toastTimer: number | null = null;

  // DOM references
  private loadingOverlay!: HTMLElement;
  private loadingBarFill!: HTMLElement;
  private loadingText!: HTMLElement;
  private loadingError!: HTMLElement;
  private hudLayer!: HTMLElement;
  private areaNameEl!: HTMLElement;
  private areaMetaEl!: HTMLElement;
  private progressCountEl!: HTMLElement;
  private speedValueEl!: HTMLElement;
  private speedUnitEl!: HTMLElement;
  private beamCapBadge!: HTMLElement;
  private bellBtn!: HTMLButtonElement;
  private timeBtn!: HTMLButtonElement;
  private cameraBtn!: HTMLButtonElement;
  private audioBtn!: HTMLButtonElement;
  private modeButtons = new Map<TransportMode, HTMLButtonElement>();
  private toastEl!: HTMLElement;
  private toastTitle!: HTMLElement;
  private toastDesc!: HTMLElement;
  private toastTag!: HTMLElement;
  private mapModal!: HTMLElement;
  private mapListEl!: HTMLElement;
  private mapSearchInput!: HTMLInputElement;
  private helpModal!: HTMLElement;
  private minimapBtn!: HTMLButtonElement;

  constructor(root: HTMLElement, callbacks: HudCallbacks) {
    this.root = root;
    this.callbacks = callbacks;
    this.landmarks = [];
    this.loadDiscovered();
    this.buildLoadingScreen();
  }

  private loadDiscovered(): void {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const arr = JSON.parse(raw) as unknown;
      if (Array.isArray(arr)) {
        for (const id of arr) {
          if (typeof id === 'string') this.discovered.add(id);
        }
      }
    } catch {
      // Ignore storage errors (private mode / blocked storage)
    }
  }

  private saveDiscovered(): void {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify([...this.discovered]));
    } catch {
      // Ignore storage errors
    }
  }

  private buildLoadingScreen(): void {
    this.loadingOverlay = document.createElement('section');
    this.loadingOverlay.className = 'loading-overlay';
    this.loadingOverlay.setAttribute('aria-label', 'Memuat Keliling UB');
    this.loadingOverlay.innerHTML = `
      <div class="loading-card">
        <img src="./logo-ub.png" alt="Logo Universitas Brawijaya" width="76" height="76" class="loading-logo" />
        <h1 class="loading-title">Keliling UB</h1>
        <p class="loading-sub">Kampus I Universitas Brawijaya, Malang (Skala 1:1 meter)</p>
        <div class="loading-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">
          <div class="loading-bar-fill"></div>
        </div>
        <p class="loading-status">Menyiapkan ruang 3D...</p>
        <div class="loading-error" hidden>
          <p class="loading-error-msg"></p>
          <button type="button" class="btn-primary loading-retry">Muat Ulang</button>
        </div>
      </div>
    `;
    this.loadingBarFill = this.loadingOverlay.querySelector('.loading-bar-fill') as HTMLElement;
    this.loadingText = this.loadingOverlay.querySelector('.loading-status') as HTMLElement;
    this.loadingError = this.loadingOverlay.querySelector('.loading-error') as HTMLElement;
    const retryBtn = this.loadingOverlay.querySelector('.loading-retry') as HTMLButtonElement;
    retryBtn.addEventListener('click', () => window.location.reload());
    this.root.appendChild(this.loadingOverlay);
  }

  updateLoading(percent: number, label: string): void {
    const clamped = Math.max(0, Math.min(100, percent));
    this.loadingBarFill.style.width = `${clamped}%`;
    const bar = this.loadingOverlay.querySelector('.loading-bar');
    bar?.setAttribute('aria-valuenow', String(clamped));
    this.loadingText.textContent = label;
  }

  showLoadingError(message: string): void {
    this.loadingText.textContent = 'Gagal memuat aset 3D Kampus UB.';
    const msgEl = this.loadingError.querySelector('.loading-error-msg') as HTMLElement;
    msgEl.textContent = message;
    this.loadingError.hidden = false;
  }

  mountGameHud(landmarks: Landmark[], minimapRoads: MinimapRoadsFile): void {
    this.landmarks.length = 0;
    this.landmarks.push(...landmarks);

    this.minimap = new Minimap(minimapRoads, landmarks);

    this.hudLayer = document.createElement('div');
    this.hudLayer.className = 'hud-layer';

    // Top-left identity + nearest area + progress
    const topLeft = document.createElement('header');
    topLeft.className = 'hud-top-left';
    topLeft.innerHTML = `
      <div class="brand-strip">
        <img src="./logo-ub.png" alt="" width="28" height="28" class="brand-logo" />
        <div class="brand-copy">
          <strong class="area-name">Gapura Utama UB</strong>
          <span class="area-meta">Jl. Veteran, Malang</span>
        </div>
      </div>
      <div class="progress-strip" aria-live="polite">
        <span class="progress-label">Lokasi dikunjungi</span>
        <strong class="progress-count">0 / ${landmarks.length}</strong>
      </div>
    `;
    this.areaNameEl = topLeft.querySelector('.area-name') as HTMLElement;
    this.areaMetaEl = topLeft.querySelector('.area-meta') as HTMLElement;
    this.progressCountEl = topLeft.querySelector('.progress-count') as HTMLElement;

    // Top-right controls + minimap button
    const topRight = document.createElement('nav');
    topRight.className = 'hud-top-right';
    topRight.setAttribute('aria-label', 'Kontrol navigasi kampus');

    const actionsRow = document.createElement('div');
    actionsRow.className = 'hud-actions';

    this.timeBtn = this.makeActionBtn('Waktu: Siang', 'Ganti waktu pencahayaan (T)', () => this.callbacks.onCycleTime());
    this.cameraBtn = this.makeActionBtn('3rd Person', 'Ganti mode kamera 3rd Person atau Drone (C)', () => this.callbacks.onToggleCamera());
    this.audioBtn = this.makeActionBtn('Suara: Mati', 'Nyalakan atau matikan efek suara', () => {
      const on = this.callbacks.onToggleAudio();
      this.audioBtn.textContent = on ? 'Suara: Nyala' : 'Suara: Mati';
      this.audioBtn.setAttribute('aria-pressed', String(on));
    });
    this.audioBtn.setAttribute('aria-pressed', 'false');
    const helpBtn = this.makeActionBtn('Bantuan', 'Buka panduan kontrol (H)', () => this.toggleHelpModal());
    const mapBtn = this.makeActionBtn('Peta (M)', 'Buka daftar 30 lokasi dan fast travel (M)', () => this.toggleMapModal());

    actionsRow.append(this.timeBtn, this.cameraBtn, this.audioBtn, helpBtn, mapBtn);

    this.minimapBtn = document.createElement('button');
    this.minimapBtn.type = 'button';
    this.minimapBtn.className = 'minimap-wrap';
    this.minimapBtn.setAttribute('aria-label', 'Buka peta besar dan fast travel Kampus UB');
    this.minimapBtn.appendChild(this.minimap.canvas);
    this.minimapBtn.addEventListener('click', () => this.toggleMapModal());

    topRight.append(actionsRow, this.minimapBtn);

    // Bottom-center transport mode dock + speedometer
    const bottomDock = document.createElement('section');
    bottomDock.className = 'hud-bottom-dock';
    bottomDock.setAttribute('aria-label', 'Pilih moda transportasi');

    const modeGroup = document.createElement('div');
    modeGroup.className = 'mode-group';
    modeGroup.setAttribute('role', 'group');
    modeGroup.setAttribute('aria-label', 'Moda transportasi mahasiswa');

    const modeOrder: [TransportMode, string][] = [
      ['walk', '1'],
      ['bicycle', '2'],
      ['beam', '3'],
      ['motor', '4'],
    ];
    for (const [m, key] of modeOrder) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `mode-btn mode-${m}`;
      btn.innerHTML = `<span class="mode-key">${key}</span><span class="mode-name">${MODE_LABELS[m]}</span>`;
      btn.addEventListener('click', () => this.callbacks.onSelectMode(m));
      this.modeButtons.set(m, btn);
      modeGroup.appendChild(btn);
    }

    const telemetryBox = document.createElement('div');
    telemetryBox.className = 'speed-box';
    telemetryBox.innerHTML = `
      <div class="speed-readout">
        <strong class="speed-value">0</strong>
        <span class="speed-unit">km/j</span>
      </div>
      <span class="beam-cap-badge" hidden>Batas UB 25 km/j</span>
      <button type="button" class="bell-btn" title="Lonceng / Klakson (B)" aria-label="Bunyikan lonceng atau klakson">Bel</button>
    `;
    this.speedValueEl = telemetryBox.querySelector('.speed-value') as HTMLElement;
    this.speedUnitEl = telemetryBox.querySelector('.speed-unit') as HTMLElement;
    this.beamCapBadge = telemetryBox.querySelector('.beam-cap-badge') as HTMLElement;
    this.bellBtn = telemetryBox.querySelector('.bell-btn') as HTMLButtonElement;
    this.bellBtn.addEventListener('click', () => this.callbacks.onBell());

    bottomDock.append(modeGroup, telemetryBox);

    // Discovery toast card (non-blocking)
    this.toastEl = document.createElement('aside');
    this.toastEl.className = 'discovery-toast';
    this.toastEl.setAttribute('aria-live', 'polite');
    this.toastEl.hidden = true;
    this.toastEl.innerHTML = `
      <div class="toast-head">
        <span class="toast-tag">Lokasi Ditemukan</span>
        <button type="button" class="toast-close" aria-label="Tutup kartu informasi">Tutup</button>
      </div>
      <strong class="toast-title"></strong>
      <p class="toast-desc"></p>
    `;
    this.toastTag = this.toastEl.querySelector('.toast-tag') as HTMLElement;
    this.toastTitle = this.toastEl.querySelector('.toast-title') as HTMLElement;
    this.toastDesc = this.toastEl.querySelector('.toast-desc') as HTMLElement;
    (this.toastEl.querySelector('.toast-close') as HTMLButtonElement).addEventListener('click', () => {
      this.toastEl.hidden = true;
    });

    // Mobile virtual joystick
    const joystick = this.buildVirtualJoystick();

    // Fast Travel & Campus Map Modal
    this.mapModal = this.buildMapModal();
    this.helpModal = this.buildHelpModal();

    this.hudLayer.append(topLeft, topRight, this.toastEl, bottomDock, joystick, this.mapModal, this.helpModal);
    this.root.appendChild(this.hudLayer);

    this.refreshProgressCount();
    this.setActiveMode('walk');
    this.setTimePreset('siang');
    this.setCameraMode('third-person');

    window.addEventListener('resize', () => {
      this.minimap?.resize(window.innerWidth <= 640 ? 128 : 172);
    });

    // Smoothly fade out loading overlay
    this.loadingOverlay.classList.add('is-done');
    window.setTimeout(() => {
      this.loadingOverlay.hidden = true;
    }, 360);
  }

  private makeActionBtn(label: string, ariaLabel: string, onClick: () => void): HTMLButtonElement {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'hud-action-btn';
    btn.textContent = label;
    btn.setAttribute('aria-label', ariaLabel);
    btn.addEventListener('click', onClick);
    return btn;
  }

  private buildVirtualJoystick(): HTMLElement {
    const wrap = document.createElement('div');
    wrap.className = 'mobile-joystick';
    wrap.setAttribute('aria-label', 'Joystick gerak sentuh');
    const pad = document.createElement('div');
    pad.className = 'joystick-pad';
    const knob = document.createElement('div');
    knob.className = 'joystick-knob';
    pad.appendChild(knob);
    wrap.appendChild(pad);

    let activeId: number | null = null;
    const maxR = 38;

    const updateStick = (clientX: number, clientY: number) => {
      const rect = pad.getBoundingClientRect();
      const cx = rect.left + rect.width * 0.5;
      const cy = rect.top + rect.height * 0.5;
      let dx = clientX - cx;
      let dy = clientY - cy;
      const dist = Math.hypot(dx, dy);
      if (dist > maxR) {
        dx = (dx / dist) * maxR;
        dy = (dy / dist) * maxR;
      }
      knob.style.transform = `translate(${dx}px, ${dy}px)`;
      const forward = -dy / maxR;
      const turn = dx / maxR;
      this.callbacks.onVirtualJoystick(forward, turn, dist >= maxR * 0.88);
    };

    const resetStick = () => {
      activeId = null;
      knob.style.transform = 'translate(0px, 0px)';
      this.callbacks.onVirtualJoystick(0, 0, false);
    };

    pad.addEventListener('pointerdown', (e) => {
      e.stopPropagation();
      activeId = e.pointerId;
      pad.setPointerCapture(e.pointerId);
      updateStick(e.clientX, e.clientY);
    });
    pad.addEventListener('pointermove', (e) => {
      if (activeId !== e.pointerId) return;
      updateStick(e.clientX, e.clientY);
    });
    pad.addEventListener('pointerup', resetStick);
    pad.addEventListener('pointercancel', resetStick);

    return wrap;
  }

  private buildMapModal(): HTMLElement {
    const backdrop = document.createElement('div');
    backdrop.className = 'modal-backdrop';
    backdrop.hidden = true;
    backdrop.innerHTML = `
      <div class="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="map-modal-title">
        <div class="modal-header">
          <div>
            <h2 id="map-modal-title" class="modal-title">Peta & Fast Travel Kampus I UB</h2>
            <p class="modal-subtitle">Pilih salah satu dari ${this.landmarks.length} lokasi untuk berpindah langsung.</p>
          </div>
          <button type="button" class="modal-close" data-close aria-label="Tutup jendela peta">Tutup</button>
        </div>
        <div class="map-toolbar">
          <label class="sr-only" for="landmark-search">Cari gedung atau fakultas</label>
          <input id="landmark-search" type="search" class="map-search" placeholder="Cari fakultas, gedung, atau gerbang..." autocomplete="off" />
          <div class="category-tabs" role="tablist" aria-label="Filter kategori lokasi"></div>
        </div>
        <div class="landmark-list" role="list"></div>
      </div>
    `;

    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) this.closeModals();
    });
    backdrop.querySelector('[data-close]')?.addEventListener('click', () => this.closeModals());

    this.mapSearchInput = backdrop.querySelector('.map-search') as HTMLInputElement;
    this.mapSearchInput.addEventListener('input', () => {
      this.searchQuery = this.mapSearchInput.value.trim().toLowerCase();
      this.renderLandmarkList();
    });

    const tabsEl = backdrop.querySelector('.category-tabs') as HTMLElement;
    const keys: ('all' | LandmarkCategory)[] = ['all', 'landmark', 'fakultas', 'gerbang', 'fasilitas', 'ibadah', 'olahraga'];
    for (const k of keys) {
      const tab = document.createElement('button');
      tab.type = 'button';
      tab.className = `cat-tab${k === 'all' ? ' is-active' : ''}`;
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', String(k === 'all'));
      tab.textContent = CATEGORY_LABELS[k];
      tab.addEventListener('click', () => {
        this.activeCategory = k;
        tabsEl.querySelectorAll('.cat-tab').forEach((el) => {
          const active = el === tab;
          el.classList.toggle('is-active', active);
          el.setAttribute('aria-selected', String(active));
        });
        this.renderLandmarkList();
      });
      tabsEl.appendChild(tab);
    }

    this.mapListEl = backdrop.querySelector('.landmark-list') as HTMLElement;
    this.renderLandmarkList();
    return backdrop;
  }

  private renderLandmarkList(): void {
    const filtered = this.landmarks.filter((lm) => {
      if (this.activeCategory !== 'all' && lm.category !== this.activeCategory) return false;
      if (!this.searchQuery) return true;
      return (
        lm.name.toLowerCase().includes(this.searchQuery) ||
        lm.shortName.toLowerCase().includes(this.searchQuery) ||
        lm.description.toLowerCase().includes(this.searchQuery)
      );
    });

    this.mapListEl.innerHTML = '';
    if (filtered.length === 0) {
      const empty = document.createElement('p');
      empty.className = 'landmark-empty';
      empty.textContent = 'Tidak ada lokasi UB yang cocok dengan pencarian Anda.';
      this.mapListEl.appendChild(empty);
      return;
    }

    for (const lm of filtered) {
      const isDisc = this.discovered.has(lm.id);
      const row = document.createElement('button');
      row.type = 'button';
      row.className = `landmark-item${isDisc ? ' is-visited' : ''}`;
      row.innerHTML = `
        <div class="lm-top">
          <strong class="lm-name">${lm.name}</strong>
          <span class="lm-status">${isDisc ? 'Dikunjungi' : CATEGORY_LABELS[lm.category]}</span>
        </div>
        <p class="lm-desc">${lm.description}</p>
      `;
      row.addEventListener('click', () => {
        this.callbacks.onTeleport(lm);
        this.closeModals();
        this.showLandmarkToast(lm, false);
      });
      this.mapListEl.appendChild(row);
    }
  }

  private buildHelpModal(): HTMLElement {
    const backdrop = document.createElement('div');
    backdrop.className = 'modal-backdrop';
    backdrop.hidden = true;
    backdrop.innerHTML = `
      <div class="modal-dialog modal-help" role="dialog" aria-modal="true" aria-labelledby="help-modal-title">
        <div class="modal-header">
          <h2 id="help-modal-title" class="modal-title">Panduan Kontrol Keliling UB</h2>
          <button type="button" class="modal-close" data-close aria-label="Tutup panduan">Tutup</button>
        </div>
        <div class="help-grid">
          <div class="help-group">
            <h3>Gerak & Kamera</h3>
            <ul>
              <li><kbd>W</kbd> <kbd>A</kbd> <kbd>S</kbd> <kbd>D</kbd> atau panah: bergerak & belok</li>
              <li><kbd>Shift</kbd>: lari / akselerasi lebih cepat</li>
              <li><kbd>Space</kbd>: lompat (jalan kaki) / rem (kendaraan)</li>
              <li>Seret mouse / sentuh: putar kamera</li>
              <li>Scroll mouse: perbesar / perkecil jarak kamera</li>
            </ul>
          </div>
          <div class="help-group">
            <h3>Moda & Pintasan</h3>
            <ul>
              <li><kbd>1</kbd> Jalan Kaki (Jas Almamater UB)</li>
              <li><kbd>2</kbd> Sepeda Kampus</li>
              <li><kbd>3</kbd> BEAM UB (Beam Rover, batas 25 km/j)</li>
              <li><kbd>4</kbd> Motor Harian</li>
              <li><kbd>B</kbd> Bunyikan lonceng / klakson</li>
              <li><kbd>C</kbd> Ganti 3rd Person / Drone (<kbd>E</kbd>/<kbd>Q</kbd> naik-turun)</li>
              <li><kbd>T</kbd> Ganti waktu Pagi / Siang / Sore</li>
              <li><kbd>M</kbd> Buka Peta & Fast Travel</li>
            </ul>
          </div>
        </div>
      </div>
    `;
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) this.closeModals();
    });
    backdrop.querySelector('[data-close]')?.addEventListener('click', () => this.closeModals());
    return backdrop;
  }

  toggleMapModal(): void {
    if (this.openModal === 'map') {
      this.closeModals();
      return;
    }
    this.openModal = 'map';
    this.helpModal.hidden = true;
    this.mapModal.hidden = false;
    this.renderLandmarkList();
    this.callbacks.onModalStateChange(true);
    window.setTimeout(() => this.mapSearchInput.focus(), 40);
  }

  toggleHelpModal(): void {
    if (this.openModal === 'help') {
      this.closeModals();
      return;
    }
    this.openModal = 'help';
    this.mapModal.hidden = true;
    this.helpModal.hidden = false;
    this.callbacks.onModalStateChange(true);
  }

  closeModals(): void {
    if (this.openModal === 'none') return;
    this.openModal = 'none';
    this.mapModal.hidden = true;
    this.helpModal.hidden = true;
    this.callbacks.onModalStateChange(false);
  }

  get isModalOpen(): boolean {
    return this.openModal !== 'none';
  }

  setActiveMode(mode: TransportMode): void {
    for (const [m, btn] of this.modeButtons.entries()) {
      const active = m === mode;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-pressed', String(active));
    }
    this.beamCapBadge.hidden = mode !== 'beam';
    this.bellBtn.hidden = mode === 'walk';
  }

  setTimePreset(preset: TimePreset): void {
    this.timeBtn.textContent = `Waktu: ${TIME_LABELS[preset]}`;
  }

  setCameraMode(mode: CameraMode): void {
    this.cameraBtn.textContent = mode === 'drone' ? 'Kamera: Drone' : '3rd Person';
  }

  private refreshProgressCount(): void {
    this.progressCountEl.textContent = `${this.discovered.size} / ${this.landmarks.length}`;
  }

  private showLandmarkToast(lm: Landmark, isNewDiscovery: boolean): void {
    this.toastTag.textContent = isNewDiscovery ? 'Lokasi Baru Ditemukan' : 'Info Lokasi UB';
    this.toastTag.classList.toggle('is-new', isNewDiscovery);
    this.toastTitle.textContent = lm.name;
    this.toastDesc.textContent = lm.description;
    this.toastEl.hidden = false;
    if (this.toastTimer !== null) window.clearTimeout(this.toastTimer);
    this.toastTimer = window.setTimeout(() => {
      this.toastEl.hidden = true;
    }, 5200);
  }

  updateFrame(
    playerX: number,
    playerZ: number,
    playerYaw: number,
    speedKmh: number,
    mode: TransportMode,
    nearest: Landmark | null,
    nearestDist: number,
  ): void {
    if (!this.hudLayer) return;

    this.speedValueEl.textContent = String(Math.round(speedKmh));
    this.speedUnitEl.textContent = mode === 'beam' ? 'km/j' : 'km/j';

    if (nearest) {
      this.areaNameEl.textContent = nearest.shortName;
      this.areaMetaEl.textContent =
        nearestDist <= 42 ? nearest.name : `${Math.round(nearestDist)} m ke ${nearest.shortName}`;

      if (nearestDist <= 38 && !this.discovered.has(nearest.id)) {
        this.discovered.add(nearest.id);
        this.saveDiscovered();
        this.refreshProgressCount();
        this.showLandmarkToast(nearest, true);
        this.callbacks.onDiscoveryUnlocked(nearest);
      }
    }

    this.minimap?.render(playerX, playerZ, playerYaw, mode, this.discovered, nearest?.id ?? null);
  }
}
