// 01-26: N pedidos tomados sin señal con el código real de la app -> al reconectar están los N, una sola vez y con el mismo total.
// Uso: npx tsx --tsconfig scripts/ensayo_distribuidora/celular/tsconfig.json scripts/ensayo_distribuidora/celular/sin_senal.ts [vendedor] [pedidos]
import { config } from '@/constants/config';
import { api } from '@/lib/api';
import { evaluar } from '@/lib/actividades';
import { useAuth } from '@/lib/auth';
import { offlineDb } from '@/lib/offline/db';
import { enviarPendientes } from '@/lib/offline/envio';
import { escalaPara, precioEn, totales } from '@/lib/precios';

const COPIA = 'http://127.0.0.1:8099';
const [codigo = '4977', cuantos = '20'] = process.argv.slice(2);
const N = Number(cuantos);
let fallas = 0;
const ver = (ok: boolean, texto: string) => { console.log(`${ok ? 'bien' : 'MAL '}  ${texto}`); if (!ok) fallas++; };

const conSenal = () => { config.apiBaseUrl = `${COPIA}/api/v1/inteliforce`; };
const sinSenal = () => { config.apiBaseUrl = 'http://127.0.0.1:1/api/v1/inteliforce'; };

const v = await (await fetch(`${COPIA}/api/ensayo/vendedor?codigo=${codigo}`)).json();
const rep = v.sales_rep_id as string;
useAuth.setState({ token: v.access_token, user: { id: rep, sales_rep_id: rep, nombre: v.nombre, rol: 'vendedor', company_id: '' } as any });

conSenal();
let t = Date.now();
const texto = await (await fetch(`${config.apiBaseUrl}/paquete`, { headers: { Authorization: `Bearer ${v.access_token}` } })).text();
const p = JSON.parse(texto);
console.log(`paquete: ${p.productos.length} productos, ${Object.keys(p.clientes).length} clientes, ${p.actividades.length} actividades, ${Math.round(texto.length / 1024)} KB, ${Date.now() - t} ms`);

// Clientes: primero los de precio especial, después uno de cada política y el resto en orden.
const clientes = Object.entries<any>(p.clientes);
const especiales = clientes.filter(([, c]) => Object.keys(c.especiales).length).slice(0, 4);
const porPolitica = [...new Map(clientes.map((c) => [c[1].politica, c])).values()];
const elegidos = [...new Map([...especiales, ...porPolitica, ...clientes].map((c) => [c[0], c])).values()].slice(0, N - 1);

const conStock = p.productos.filter((x: any) => x.stock >= 200);
const conEscala = conStock.filter((x: any) => Object.values<any>(x.escalas).some((e) => e.length > 1));
const iva5 = conStock.filter((x: any) => x.iva_tasa === 5);
const exentos = p.productos.filter((x: any) => x.iva_tasa === 0 && x.stock >= 5);
const enActividad = conStock.filter((x: any) => p.actividades.some((a: any) => a.producto_ids.includes(x.id)));
console.log(`con stock: ${conStock.length}; con escala ${conEscala.length}, IVA 5 % ${iva5.length}, exentos ${exentos.length}, en actividad ${enActividad.length}`);

function armar(clienteId: string, i: number, op: string) {
  const c = p.clientes[clienteId];
  const especial = conStock.filter((x: any) => c.especiales[x.id]).slice(0, 1);
  const deActividad = enActividad[i % Math.max(1, enActividad.length)];
  const prods = [...new Set([conStock[i], conEscala[i % Math.max(1, conEscala.length)], iva5[i % Math.max(1, iva5.length)], exentos[i % Math.max(1, exentos.length)], deActividad, ...especial].filter(Boolean))] as any[];
  const cart = prods.map((x, k) => {
    const e = escalaPara(x, c);
    const cantidad = x.iva_tasa === 0 ? 1 : [1, 3, 6, 7][(i + k) % 4];
    const act = x === deActividad ? p.actividades.find((a: any) => a.producto_ids.includes(x.id))?.id ?? null : null;
    return { x, cantidad, precio: precioEn(e, cantidad), act };
  });
  const ev = evaluar(cart.map((l) => ({ product_id: l.x.id, cantidad: l.cantidad, precio: l.precio, actividad_elegida: l.act })), p.actividades);
  const total = totales(cart.map((l, k) => ({ cantidad: l.cantidad, precio: l.precio, descuento: ev[k].descuento_unitario, iva_tasa: l.x.iva_tasa })));
  return {
    total,
    payload: {
      customer_id: clienteId, condicion: 'contado', client_op_id: op,
      items: [
        ...cart.map((l, k) => ({ product_id: l.x.id, cantidad: l.cantidad, precio_unitario: l.precio, descuento_unitario: ev[k].descuento_unitario, actividad_id: ev[k].actividad_id ?? l.act, iva_tasa: l.x.iva_tasa })),
        ...ev.slice(cart.length).map((b) => ({ product_id: b.product_id, cantidad: b.cantidad, precio_unitario: 0, actividad_id: b.actividad_id, bonificada: true })),
      ],
    },
  };
}

const marca = `ens_${Date.now()}`;
sinSenal();
const ops: string[] = [];
const locales = new Map<string, any>();
const encolar = async (cli: string, i: number, op: string) => {
  const { payload, total } = armar(cli, i, op);
  await offlineDb.enqueue(rep, 'create_order', payload, { titulo: cli, total: total.total });
  ops.push(op); locales.set(op, total);
};

// La jornada empieza sin señal: llegada, pedidos, cierre de la visita.
const visita = `vis_${marca}`;
await offlineDb.enqueue(rep, 'checkin', { customer_id: elegidos[0][0], lat: -25.5, lng: -54.6, accuracy: 20, client_op_id: visita, offline_at: new Date().toISOString() });
for (let i = 0; i < elegidos.length; i++) await encolar(elegidos[i][0], i, `${marca}_${i}`);
// Dos clientes con pedidos de igual contenido: tienen que quedar dos.
const gemelo = elegidos.find(([id, c], i) => i > 0 && c.politica === elegidos.at(-1)![1].politica && id !== elegidos.at(-1)![0]) ?? elegidos[0];
await encolar(gemelo[0], elegidos.length - 1, `${marca}_igual`);
await offlineDb.enqueue(rep, 'checkout', { visit_id: visita, lat: -25.5, lng: -54.6, estado: 'cerrada', notas: `ensayo ${marca}` });

let r = await enviarPendientes();
let c = await offlineDb.contar(rep);
ver(r.processed === 0 && c.pendientes === N + 2 && c.fallidos === 0, `sin señal: ${N} pedidos y la visita quedan guardados (${c.pendientes} por enviar, ${c.fallidos} rechazados)`);

// Un pedido imposible en el medio no puede frenar ni ocultar a los demás.
await offlineDb.enqueue(rep, 'create_order', { customer_id: elegidos[0][0], condicion: 'contado', client_op_id: `${marca}_malo`, items: [{ product_id: conStock[0].id, cantidad: 9999999, precio_unitario: 1 }] }, { titulo: 'imposible', total: 1 });

// Vuelve la señal pero se corta: el servidor carga el segundo pedido y la respuesta nunca llega.
conSenal();
const real = globalThis.fetch;
let n = 0;
globalThis.fetch = (async (u: any, o: any) => { const x = await real(u, o); if (String(u).endsWith('/orders') && ++n === 2) { sinSenal(); throw new Error('corte'); } return x; }) as any;
await enviarPendientes();
globalThis.fetch = real;
// Y la app se cierra mientras enviaba el siguiente.
const siguiente = (await offlineDb.getPendingQueue(rep))[1];
await offlineDb.setQueueStatus(siguiente.id, 'syncing');

conSenal();
t = Date.now();
await enviarPendientes();
c = await offlineDb.contar(rep);
console.log(`envío: ${Date.now() - t} ms`);
const envios = await offlineDb.getEnvios(rep);
const hechos = envios.filter((e) => e.status === 'done');
const fallidos = envios.filter((e) => e.status === 'failed');
for (const f of fallidos.filter((e) => e.titulo !== 'imposible')) console.log('   rechazado:', f.op_type, f.last_error);
ver(hechos.length === N && c.pendientes === 0, `al reconectar: ${hechos.length} de ${N} enviados, ${c.pendientes} por enviar`);
ver(fallidos.length === 1 && fallidos[0].titulo === 'imposible', `el pedido imposible queda a la vista: «${fallidos.find((e) => e.titulo === 'imposible')?.last_error}»`);
const distintos = hechos.filter((e) => e.total_local !== e.total_servidor);
for (const d of distintos) console.log('   distinto:', d.titulo, d.total_local, d.total_servidor);
const suma = (k: 'total_local' | 'total_servidor') => hechos.reduce((s, e) => s + Number(e[k]), 0);
ver(distintos.length === 0, `totales: ${suma('total_local')} en el celular, ${suma('total_servidor')} en el sistema, ${distintos.length} distintos`);

const base = (await (await fetch(`${COPIA}/api/ensayo/pedidos?prefijo=${marca}`)).json()) as any;
for (const b of base.pedidos.filter((x: any) => x.retencion_motivo)) console.log('   retenido:', b.numero, b.retencion_motivo, b.detalle);
ver(base.pedidos.length === N, `en la base hay ${base.pedidos.length} pedidos (sin repetidos)`);
const mal = base.pedidos.filter((b: any) => { const l = locales.get(b.client_op_id); return !l || l.iva10 !== b.iva_10 || l.iva5 !== b.iva_5 || l.total !== b.total; });
for (const m of mal) console.log('   IVA distinto:', m, locales.get(m.client_op_id));
ver(mal.length === 0, `IVA 10 % y 5 % iguales en todos (con 5 %: ${base.pedidos.filter((b: any) => b.iva_5 > 0).length}, con descuento: ${base.pedidos.filter((b: any) => b.descuento > 0).length}); estados: ${JSON.stringify(base.estados)}`);
ver(base.visitas.length === 1 && base.visitas[0].estado === 'cerrada', `la visita sin señal quedó: ${JSON.stringify(base.visitas)}`);
// Reenviar todo otra vez no agrega nada.
const uno = ops[0];
await api.post('/orders', armar(elegidos[0][0], 0, uno).payload);
const otra = (await (await fetch(`${COPIA}/api/ensayo/pedidos?prefijo=${marca}`)).json()) as any;
ver(otra.pedidos.length === N, 'reenviar un pedido ya cargado no lo duplica');
console.log(fallas ? `${fallas} FALLAS` : 'TODO BIEN');
process.exit(fallas ? 1 : 0);
