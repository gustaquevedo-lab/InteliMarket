// npx tsx lib/precios.test.ts
import assert from 'node:assert/strict';
import { escalaPara, precioEn, totales } from './precios';

const p = { id: 'x', sku: '', nombre: '', unidad_medida: '', linea_nombre: null, iva_tasa: 10, stock: 1, escalas: { '0': [[0, 1568], [12, 1500]], '2': [[0, 1400]] } } as any;
assert.equal(precioEn(escalaPara(p), 11), 1568);
assert.equal(precioEn(escalaPara(p), 12), 1500);
assert.equal(precioEn(escalaPara(p, { politica: 2, especiales: {} }), 50), 1400);
assert.equal(precioEn(escalaPara(p, { politica: 0, especiales: { x: -3 } }), 1), 1521); // 1520,96 hacia arriba
assert.equal(precioEn(escalaPara(p, { politica: 2, especiales: { x: 10 } }), 1), 1540); // exacto: no suma uno por error de decimales

const t = totales([
  { cantidad: 10, precio: 1568, descuento: 0, iva_tasa: 10 },
  { cantidad: 3, precio: 1000, descuento: 100, iva_tasa: 5 },
  { cantidad: 1, precio: 700, descuento: 0, iva_tasa: 0 },
]);
assert.deepEqual(t, { bruto: 19380, descuento: 300, total: 19080, iva10: 1425, iva5: 129, gravada10: 14255, gravada5: 2571, exenta: 700 });
console.log('precios: bien');
