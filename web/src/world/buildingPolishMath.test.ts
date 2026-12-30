import test from 'node:test';
import assert from 'node:assert/strict';
import {
  extractRoofRidgesFromTriangles,
  getArchitecturalLightingProfile,
} from './buildingPolishMath';

test('getArchitecturalLightingProfile intensifies warm interior glow at sore and pagi', () => {
  const siang = getArchitecturalLightingProfile('siang');
  const pagi = getArchitecturalLightingProfile('pagi');
  const sore = getArchitecturalLightingProfile('sore');

  assert.ok(siang.interiorGlow < pagi.interiorGlow);
  assert.ok(pagi.interiorGlow < sore.interiorGlow);
  assert.ok(sore.uplightStrength > siang.uplightStrength);
});

test('extractRoofRidgesFromTriangles detects gable ridge and ignores flat roof slabs', () => {
  // Simple pitched roof: 2 opposing sloped rectangles (4 triangles) meeting at y=12 along x in [-5, 5], z=0
  const yEave = 9;
  const yRidge = 12;
  const positions = [
    // South slope (z = +4 -> z = 0)
    -5, yEave, 4,   5, yEave, 4,   5, yRidge, 0,
    -5, yEave, 4,   5, yRidge, 0, -5, yRidge, 0,
    // North slope (z = -4 -> z = 0)
     5, yEave, -4, -5, yEave, -4, -5, yRidge, 0,
     5, yEave, -4, -5, yRidge, 0,  5, yRidge, 0,
    // Flat slab (should be ignored)
    10, 10, 10,  20, 10, 10,  20, 10, 20,
    10, 10, 10,  20, 10, 20,  10, 10, 20,
  ];

  const features = extractRoofRidgesFromTriangles(positions, { minY: 4, minRidgeLength: 1 });
  assert.equal(features.ridges.length, 1);
  assert.ok(Math.abs(features.ridges[0].length - 10) < 0.01);
  assert.equal(features.ridges[0].y0, yRidge);
  assert.equal(features.ridges[0].y1, yRidge);
});

test('extractRoofRidgesFromTriangles detects pyramidal roof apex and 4 hip rafters', () => {
  const e = 8;
  const top = 11.5;
  const positions = [
    -4, e,  4,  4, e,  4,  0, top, 0,
     4, e,  4,  4, e, -4,  0, top, 0,
     4, e, -4, -4, e, -4,  0, top, 0,
    -4, e, -4, -4, e,  4,  0, top, 0,
  ];

  const features = extractRoofRidgesFromTriangles(positions, { minY: 4, minRidgeLength: 1 });
  assert.equal(features.apexes.length, 1);
  assert.equal(features.apexes[0].y, top);
  assert.equal(features.ridges.length, 4);
});
