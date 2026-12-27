import type { Landmark, MinimapRoadsFile, TransportMode } from '../types';

const MODE_ARROW_COLOR: Record<TransportMode, string> = {
  walk: '#0F2B5B',
  bicycle: '#0F6A8B',
  beam: '#6E2CF4',
  motor: '#B83227',
};

export class Minimap {
  readonly canvas: HTMLCanvasElement;
  private readonly ctx: CanvasRenderingContext2D;
  private readonly data: MinimapRoadsFile;
  private readonly landmarks: Landmark[];
  private size = 176;
  private readonly mapMinX: number;
  private readonly mapMaxX: number;
  private readonly mapMinZ: number;
  private readonly mapMaxZ: number;
  private readonly scale: number;
  private readonly offX: number;
  private readonly offZ: number;

  constructor(data: MinimapRoadsFile, landmarks: Landmark[]) {
    this.data = data;
    this.landmarks = landmarks;
    this.canvas = document.createElement('canvas');
    this.canvas.className = 'minimap-canvas';
    this.canvas.setAttribute('aria-hidden', 'true');
    const context = this.canvas.getContext('2d');
    if (!context) throw new Error('2D canvas context unavailable for minimap');
    this.ctx = context;

    const pad = 45;
    this.mapMinX = data.bounds.minX - pad;
    this.mapMaxX = data.bounds.maxX + pad;
    this.mapMinZ = data.bounds.minZ - pad;
    this.mapMaxZ = data.bounds.maxZ + pad;

    const spanX = this.mapMaxX - this.mapMinX;
    const spanZ = this.mapMaxZ - this.mapMinZ;
    const maxSpan = Math.max(spanX, spanZ);
    this.scale = 1 / maxSpan;
    this.offX = (maxSpan - spanX) * 0.5;
    this.offZ = (maxSpan - spanZ) * 0.5;

    this.resize(window.innerWidth <= 640 ? 128 : 172);
  }

  resize(cssSize: number): void {
    this.size = cssSize;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.round(cssSize * dpr);
    this.canvas.height = Math.round(cssSize * dpr);
    this.canvas.style.width = `${cssSize}px`;
    this.canvas.style.height = `${cssSize}px`;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  private project(wx: number, wz: number): [number, number] {
    const s = this.size - 14;
    const x = 7 + (wx - this.mapMinX + this.offX) * this.scale * s;
    const y = 7 + (wz - this.mapMinZ + this.offZ) * this.scale * s;
    return [x, y];
  }

  render(
    playerX: number,
    playerZ: number,
    playerYaw: number,
    mode: TransportMode,
    discovered: Set<string>,
    nearestId: string | null,
  ): void {
    const ctx = this.ctx;
    const S = this.size;

    // Warm architectural ivory map base
    ctx.fillStyle = '#EFECE4';
    ctx.fillRect(0, 0, S, S);

    // Subtle Lapangan Rektorat green patch
    if (this.data.lapangan.length >= 3) {
      ctx.beginPath();
      this.data.lapangan.forEach(([x, z], idx) => {
        const [px, py] = this.project(x, z);
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.closePath();
      ctx.fillStyle = '#B8D4A8';
      ctx.fill();
    }

    // Draw OSM road network by tier
    const drawTier = (tier: string, stroke: string, width: number) => {
      ctx.beginPath();
      ctx.strokeStyle = stroke;
      ctx.lineWidth = width;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      for (const seg of this.data.roads) {
        if (seg.c !== tier) continue;
        seg.p.forEach(([x, z], idx) => {
          const [px, py] = this.project(x, z);
          if (idx === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });
      }
      ctx.stroke();
    };

    drawTier('residential', '#D5D1C7', 0.9);
    drawTier('path', '#DFDBD1', 0.7);
    drawTier('service', '#9FA3A8', 1.45);
    drawTier('secondary', '#7D848E', 2.0);
    drawTier('primary', '#4B5563', 2.8);

    // Bundaran Tugu UB ring highlight
    const [bx, by] = this.project(this.data.bundaran.x, this.data.bundaran.z);
    const br = Math.max(3.2, this.data.bundaran.r * this.scale * (S - 14));
    ctx.beginPath();
    ctx.arc(bx, by, br, 0, Math.PI * 2);
    ctx.fillStyle = '#8FB47B';
    ctx.fill();
    ctx.lineWidth = 1.6;
    ctx.strokeStyle = '#374151';
    ctx.stroke();

    // Landmark pins (Gold = discovered, Navy = undiscovered)
    for (const lm of this.landmarks) {
      const [lx, ly] = this.project(lm.localX, lm.localZ);
      const isDisc = discovered.has(lm.id);
      const isNear = lm.id === nearestId;
      ctx.beginPath();
      ctx.arc(lx, ly, isNear ? 3.8 : lm.tier === 'hero' ? 2.8 : 2.0, 0, Math.PI * 2);
      ctx.fillStyle = isDisc ? '#C8941A' : '#0F2B5B';
      ctx.fill();
      if (isNear) {
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = '#FFFFFF';
        ctx.stroke();
      }
    }

    // Player heading cone & marker
    const [px, py] = this.project(playerX, playerZ);
    const color = MODE_ARROW_COLOR[mode];
    // playerYaw=0 points North (-Z = up on minimap = -Y in canvas)
    const dirX = -Math.sin(playerYaw);
    const dirY = -Math.cos(playerYaw);
    const angle = Math.atan2(dirY, dirX);

    ctx.save();
    ctx.translate(px, py);
    ctx.rotate(angle);

    // View cone
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, 14, -0.45, 0.45);
    ctx.closePath();
    ctx.fillStyle = `${color}38`;
    ctx.fill();

    // Crisp arrow triangle
    ctx.beginPath();
    ctx.moveTo(6.5, 0);
    ctx.lineTo(-4.5, -4.2);
    ctx.lineTo(-2.4, 0);
    ctx.lineTo(-4.5, 4.2);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
    ctx.lineWidth = 1.2;
    ctx.strokeStyle = '#FFFFFF';
    ctx.stroke();

    ctx.restore();

    // Tiny North indicator ("U")
    ctx.fillStyle = '#0F2B5B';
    ctx.font = '700 9px system-ui, -apple-system, sans-serif';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'top';
    ctx.fillText('U', S - 6, 5);
  }
}
